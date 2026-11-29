"""StyleGAN-XL ImageNet on CPU. Its mapping takes one class (argmax), so genes are mixed as a weighted sum of per-class w.

The .pkl runs arbitrary code when loaded: run only in a restricted environment (macOS sandbox-exec without
network or access to /Users). Needs timm==0.4.12. --root holds code/sgxl and weights/imagenet512.pkl.
"""
import sys, os, shutil, time, argparse
from pathlib import Path
import numpy as np, torch
from PIL import Image, ImageDraw
p = argparse.ArgumentParser(); p.add_argument("--root", required=True); p.add_argument("--out", required=True)
a = p.parse_args(); root = Path(a.root); out = Path(a.out).resolve(); code = root / "code/sgxl"
sys.path.append(str(code))
import legacy
os.chdir(code)  # the generator opens in_embeddings/ by relative path while it is rebuilt
with open(root / "weights/imagenet512.pkl", "rb") as f:
    G = legacy.load_network_pkl(f)["G_ema"].eval().requires_grad_(False).float()
print("loaded", G.img_resolution, G.z_dim, G.c_dim)

def w_class(index, seed, psi):
    z = torch.from_numpy(np.random.RandomState(seed).randn(1, G.z_dim)).float()
    w = G.mapping(z, torch.nn.functional.one_hot(torch.tensor([index]), 1000).float())
    avg = G.mapping.w_avg[index][None, None]
    return avg + (w - avg) * psi

def w_genes(genes, seed, psi, scale_negative=1.0, normalise=True):
    weights = {i: (v if v > 0 else v * scale_negative) / 100 for i, v in genes.items()}
    total = sum(v for v in weights.values() if v > 0) if normalise else 1.0
    return sum(w_class(i, seed, psi) * (v / total) for i, v in weights.items() if v)

def render(w):
    t = time.time()
    img = G.synthesis(w, noise_mode="const", force_fp32=True)
    print(f"image {time.time() - t:.1f}s", flush=True)
    return Image.fromarray(((img[0] + 1) * 127.5).clamp(0, 255).byte().permute(1, 2, 0).numpy())

def sheet(rows, path, cell=384, label=26):
    canvas = Image.new("RGB", (cell * max(len(r[1]) for r in rows), (cell + label) * len(rows)), "white")
    d = ImageDraw.Draw(canvas)
    for y, (title, images) in enumerate(rows):
        top = y * (cell + label); d.text((8, top + 7), title, fill="black")
        for x, im in enumerate(images):
            canvas.paste(im.resize((cell, cell), Image.LANCZOS), (x * cell, top + label))
    canvas.save(path, quality=92)

GENES = {736: -15, 285: 15, 107: 16, 968: 20, 903: 23, 645: 27, 499: 33, 284: 42, 987: -47, 422: -67, 25: -68, 84: 69}
SEEDS = [1, 2, 3, 4]
with torch.no_grad():
    rows = [(title, [render(w_genes(GENES, s, 0.7, k)) for s in SEEDS]) for title, k in
            (("your genes, negative x 0", 0.0), ("your genes, negative x 0.25", 0.25), ("your genes, negative x 1", 1.0))]
    sheet(rows, out / "9_sgxl_genes.jpg")
    mixes = [("volcano + church", {980: 50, 497: 50}), ("cliff + wig + jellyfish", {972: 40, 903: 30, 107: 30}),
             ("lakeside + mushroom - church", {975: 60, 947: 60, 497: -50})]
    sheet([(t, [render(w_genes(g, s, 0.7)) for s in SEEDS]) for t, g in mixes], out / "10_sgxl_places.jpg")
print("done")
