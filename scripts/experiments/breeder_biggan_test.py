"""Breeder test: mix ImageNet class genes in BigGAN-deep, the way Artbreeder's Splicer "general" appears to.

Artbreeder does not publish its formulas, so gene scaling and the meaning of "chaos" are hypotheses
compared side by side here. The noise of the original image is unknown, so it cannot be reproduced exactly.

  python breeder_biggan_test.py --weights biggan-deep-512-pytorch_model.bin \
      --config biggan-deep-512-config.json --out results
"""
import argparse
from pathlib import Path

import torch
from PIL import Image, ImageDraw
from pytorch_pretrained_biggan import BigGAN, BigGANConfig

# Gene values read from one of the artist's Splicer images (ImageNet class index: value in percent).
GENES = {
    736: -15,  # pool table
    285: 15,   # Egyptian cat
    107: 16,   # jellyfish
    968: 20,   # cup
    903: 23,   # wig
    645: 27,   # maypole
    499: 33,   # cleaver
    284: 42,   # Siamese cat
    987: -47,  # corn
    422: -67,  # barbell
    25: -68,   # European fire salamander
    84: 69,    # peacock
}
SEEDS = [1, 2, 3, 4]


def class_vector(genes, scaling):
    vector = torch.zeros(1, 1000)
    for index, value in genes.items():
        vector[0, index] = value / 100
    if scaling == "normalised":  # positive genes add up to 1, like a single class does in training
        vector /= vector.clamp(min=0).sum().clamp(min=1e-6)
    elif scaling == "absolute":
        vector /= vector.abs().sum().clamp(min=1e-6)
    elif scaling == "largest":
        vector /= vector.abs().max().clamp(min=1e-6)
    return vector


def noise(seed, truncation, size=128):
    """Truncated normal in [-2, 2], scaled by the truncation value (the BigGAN "truncation trick")."""
    generator = torch.Generator().manual_seed(seed)
    z = torch.randn(1, size, generator=generator)
    while (outside := z.abs() > 2).any():
        z[outside] = torch.randn(int(outside.sum()), generator=generator)
    return z * truncation


def render(model, vector, z, truncation):
    with torch.no_grad():
        out = model(z, vector, truncation)[0]
    pixels = ((out.clamp(-1, 1) + 1) * 127.5).round().byte().permute(1, 2, 0).numpy()
    return Image.fromarray(pixels)


def sheet(rows, path, cell=384, label=28):
    """rows = [(title, [images])] -> one contact sheet."""
    width = cell * max(len(images) for _, images in rows)
    canvas = Image.new("RGB", (width, (cell + label) * len(rows)), "white")
    draw = ImageDraw.Draw(canvas)
    for row, (title, images) in enumerate(rows):
        top = row * (cell + label)
        draw.text((8, top + 8), title, fill="black")
        for column, image in enumerate(images):
            canvas.paste(image.resize((cell, cell), Image.LANCZOS), (column * cell, top + label))
    canvas.save(path, quality=92)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--weights", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--out", default="results")
    parser.add_argument("--experiment", choices=["first", "negatives"], default="first")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    model = BigGAN(BigGANConfig.from_json_file(args.config))
    # weights_only: the file is a pickle; refuse anything but tensors.
    model.load_state_dict(torch.load(args.weights, map_location="cpu", weights_only=True))
    model.eval()

    def row(title, genes, scaling, truncation):
        vector = class_vector(genes, scaling)
        return title, [render(model, vector, noise(seed, truncation), truncation) for seed in SEEDS]

    positive = {index: value for index, value in GENES.items() if value > 0}
    if args.experiment == "negatives":
        scaled = lambda factor: {i: v if v > 0 else v * factor for i, v in GENES.items()}
        # 5) weaker negative genes, raw values
        sheet([row(f"negative genes x {f}", scaled(f) if f else positive, "raw", 0.67) for f in (0, 0.25, 0.5, 1)],
              out / "5_negative_strength.jpg")
        # 6) other ways of rescaling the whole vector
        sheet([row("positive only, positives sum to 1", positive, "normalised", 0.67),
               row("all genes / sum of absolute values", GENES, "absolute", 0.67),
               row("negative x 0.25, positives sum to 1", scaled(0.25), "normalised", 0.67),
               row("all genes / largest absolute value", GENES, "largest", 0.67)],
              out / "6_rescaling.jpg")
        print("done:", sorted(p.name for p in out.glob("*.jpg")))
        return
    # 1) how the genes are scaled
    sheet([row("raw values, chaos 0.67", GENES, "raw", 0.67),
           row("normalised, chaos 0.67", GENES, "normalised", 0.67)], out / "1_scaling.jpg")
    # 2) what the negative genes do
    sheet([row("positive genes only", positive, "raw", 0.67),
           row("with negative genes", GENES, "raw", 0.67),
           row("negative genes doubled", {i: v if v > 0 else v * 2 for i, v in GENES.items()}, "raw", 0.67)],
          out / "2_negative.jpg")
    # 3) chaos as truncation
    sheet([row(f"chaos (truncation) {t}", GENES, "raw", t) for t in (0.2, 0.4, 0.67, 1.0)], out / "3_chaos.jpg")
    # 4) breeding: blend two parents (genes and noise)
    parents = [(class_vector(GENES, "raw"), noise(1, 0.67)),
               (class_vector({84: 40, 903: 60, 107: 40, 25: -50}, "raw"), noise(3, 0.67))]
    blend = [render(model, torch.lerp(parents[0][0], parents[1][0], w), torch.lerp(parents[0][1], parents[1][1], w), 0.67)
             for w in (0, 0.25, 0.5, 0.75, 1)]
    sheet([("parent A -> parent B", blend)], out / "4_breeding.jpg")
    print("done:", sorted(p.name for p in out.glob("*.jpg")))


if __name__ == "__main__":
    main()
