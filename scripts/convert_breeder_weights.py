"""Convert the downloaded IC-GAN files to safetensors + JSON for the Breeder worker.

The IC-GAN config checkpoints need a few allow-listed globals, so run this only on files from the official
addresses (SHA-256 below is checked first), preferably in a restricted environment without network.

  python convert_breeder_weights.py --weights DIR_WITH_DOWNLOADS --models DIR_WITH_EXTRACTED_TARS --out OUT

Sources: https://dl.fbaipublicfiles.com/ic_gan/{cc_icgan,icgan}_biggan_imagenet_res256.tar.gz,
https://dl.fbaipublicfiles.com/deepcluster/swav_800ep_pretrain.pth.tar,
https://download.pytorch.org/models/resnet50-0676ba61.pth (torchvision IMAGENET1K_V1).
Upload: modal volume put img2img-models OUT /breeder
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import save_file

DOWNLOADS = {
    "cc_icgan_biggan_imagenet_res256.tar.gz": "7e0119cd417dab7dcf0d584b8a161a07d8fc3ea4e36d83cb93eb212a64446118",
    "icgan_biggan_imagenet_res256.tar.gz": "739d2412f2ce9cbf9c500078ebcae1c8d33a7ef1a2fa57e6660c45009c563870",
    "swav_800ep_pretrain.pth.tar": "029d0b8c2e70bcee3f8beb70cc104ef51585c090224d33fb9c6f51d146cfd1eb",
    "resnet50-0676ba61.pth": "0676ba61b6795bbe1773cffd859882e5e297624d384b6993f7c9e683e722fb8a",
}


def sha256(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def plain(value):
    return value.item() if isinstance(value, np.generic) else value


def main():
    parser = argparse.ArgumentParser()
    for name in ("weights", "models", "out"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    args = parser.parse_args()
    for name, expected in DOWNLOADS.items():
        if sha256(args.weights / name) != expected:
            raise SystemExit(f"SHA-256 mismatch: {name}")
    args.out.mkdir(parents=True, exist_ok=True)
    torch.serialization.add_safe_globals([(np._core.multiarray.scalar, "numpy.core.multiarray.scalar"), np.dtype,
        type(np.dtype("float64")), type(np.dtype("float32")), type(np.dtype("int64")), torch.nn.ReLU])

    def tensors(path):
        return torch.load(path, map_location="cpu", weights_only=True)

    def store(state, name):
        save_file({key: value.contiguous().clone() for key, value in state.items()}, args.out / name)

    for name in ("cc_icgan", "icgan"):
        folder = args.models / f"{name}_biggan_imagenet_res256"
        config = {key: plain(value) for key, value in tensors(folder / "state_dict_best0.pth")["config"].items()}
        kept = {}
        for key, value in config.items():
            try:
                json.dumps(value)
                kept[key] = value
            except TypeError:
                print(name, "left out of the config:", key)  # activation objects; the worker sets G_activation itself
        (args.out / f"{name}.json").write_text(json.dumps(kept, indent=1))
        store(tensors(folder / "G_ema_best0.pth"), f"{name}.safetensors")

    for source, name in (("resnet50-0676ba61.pth", "resnet50.safetensors"), ("swav_800ep_pretrain.pth.tar", "swav.safetensors")):
        state = {key.replace("module.", ""): value for key, value in tensors(args.weights / source).items()}
        wanted = set(__import__("torchvision").models.resnet50().state_dict()) - {"fc.weight", "fc.bias"}
        missing = wanted - set(state)
        if any(not key.endswith("num_batches_tracked") for key in missing):
            raise SystemExit(f"{source}: missing {sorted(missing)[:5]}")
        for key in missing:
            state[key] = torch.tensor(0)
        store({key: state[key] for key in wanted}, name)
    for path in sorted(args.out.iterdir()):
        print(sha256(path), path.name, path.stat().st_size)


if __name__ == "__main__":
    main()
