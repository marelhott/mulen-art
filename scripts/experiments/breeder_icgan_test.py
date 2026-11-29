"""IC-GAN on CPU: images related to an input photo (or a stored instance), optionally pushed to a class.

Third-party code and weights: run only in a restricted environment (macOS sandbox-exec without network
or access to /Users). --root holds code/ic_gan, models/ and weights/.
"""
import sys, argparse
from pathlib import Path
import numpy as np, torch, torchvision
from torchvision import transforms
from PIL import Image, ImageDraw

p = argparse.ArgumentParser(); p.add_argument("--root", required=True); p.add_argument("--photos", nargs="+", required=True); p.add_argument("--out", required=True)
a = p.parse_args(); root = Path(a.root); sys.path.append(str(root / "code/ic_gan"))
from BigGAN_PyTorch.BigGAN import Generator

torch.serialization.add_safe_globals([(np._core.multiarray.scalar, "numpy.core.multiarray.scalar"), np.dtype,
    type(np.dtype("float64")), type(np.dtype("float32")), type(np.dtype("int64")), torch.nn.ReLU])

def generator(name):
    folder = root / "models" / name
    config = torch.load(folder / "state_dict_best0.pth", map_location="cpu", weights_only=True)["config"]
    config.update(skip_init=True, no_optim=True)
    G = Generator(**config)
    result = G.load_state_dict(torch.load(folder / "G_ema_best0.pth", map_location="cpu", weights_only=True), strict=False)
    print(name, "missing", len(result.missing_keys), "unexpected", len(result.unexpected_keys), result.missing_keys[:3], result.unexpected_keys[:3])
    return G.eval()

def extractor(kind):
    net = torchvision.models.resnet50()
    if kind == "classification":
        state = torch.load(root / "weights/resnet50-0676ba61.pth", map_location="cpu", weights_only=True)
    else:
        state = torch.load(root / "weights/swav_800ep_pretrain.pth.tar", map_location="cpu", weights_only=True)
        state = {k.replace("module.", ""): v for k, v in state.items()}
    result = net.load_state_dict(state, strict=False)
    print(kind, "extractor missing", result.missing_keys)
    net.fc = torch.nn.Identity()
    return net.eval()

mean, std = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)
def prepare(path):
    image = Image.open(path).convert("RGB")
    side = min(image.size)
    image = transforms.functional.center_crop(image, side).resize((256, 256), Image.BILINEAR)
    x = transforms.Normalize(mean, std)(transforms.ToTensor()(image))[None]
    return image, torch.nn.functional.interpolate(x, 224, mode="bicubic", align_corners=True)

def features(net, x):
    with torch.no_grad():
        f = net(x)
    return f / f.norm(dim=-1, keepdim=True)

def noise(n, truncation, seed=1):
    g = torch.Generator().manual_seed(seed)
    z = torch.randn(n, 128, generator=g)
    while (o := z.abs() > 2).any():
        z[o] = torch.randn(int(o.sum()), generator=g)
    return z * truncation

def render(G, feats, label=None, n=4, truncation=0.7):
    labels = None if label is None else torch.full((n,), label, dtype=torch.long)
    with torch.no_grad():
        out = G(noise(n, truncation), labels, feats.repeat(n, 1))
    return [Image.fromarray(((i.clamp(-1, 1) + 1) * 127.5).round().byte().permute(1, 2, 0).numpy()) for i in out]

def sheet(rows, path, cell=256, label=24):
    canvas = Image.new("RGB", (cell * max(len(r[1]) for r in rows) + 12, (cell + label) * len(rows)), "white")
    d = ImageDraw.Draw(canvas)
    for y, (title, images) in enumerate(rows):
        top = y * (cell + label); d.text((6, top + 6), title, fill="black")
        for x, im in enumerate(images):
            canvas.paste(im, (x * cell + (12 if x else 0), top + label))
    canvas.save(path, quality=92)

photos = [(Path(f).stem, *prepare(f)) for f in a.photos]
stored = lambda kind: np.load(root / f"models/stored_instances/imagenet_res256_rn50_{kind}_kmeans_k1000_instance_features.npy", allow_pickle=True).item()

G, net = generator("icgan_biggan_imagenet_res256"), extractor("selfsupervised")
rows = [(f"input (left) -> related images: {name}", [im] + render(G, features(net, x))) for name, im, x in photos]
data = stored("selfsupervised")
for index in (3, 500):
    rows.append((f"stored example {index} (no input picture)", [Image.new("RGB", (256, 256), "gray")] + render(G, torch.tensor(data["instance_features"][index:index + 1], dtype=torch.float32))))
sheet(rows, Path(a.out) / "7_icgan.jpg")

G, net = generator("cc_icgan_biggan_imagenet_res256"), extractor("classification")
classes = [(980, "volcano"), (972, "cliff"), (975, "lakeside"), (497, "church"), (947, "mushroom")]
for name, im, x in photos:
    f = features(net, x)
    sheet([(f"input: {name} + class {label} (3 noises)", [im] + render(G, f, index, n=3)) for index, label in classes], Path(a.out) / f"8_icgan_class_{name}.jpg")
print("done")
