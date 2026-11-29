"""Breeder: IC-GAN (256 px, CPU). New images related to an input picture, optionally pushed to an ImageNet category.

The generator code is facebookresearch/ic_gan (mostly CC BY-NC, personal non-commercial use only). It is not copied
into this repository: the Modal image fetches it at the pinned commit below. Weights are safetensors made by
scripts/convert_breeder_weights.py, so nothing is unpickled here.
"""
import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any, Callable

from . import core
from .core import GenerationInput, ProgressCallback, report_progress

IC_GAN_COMMIT = "8eff2f7390e385e801993211a941f3592c50984d"
BREEDER_MODEL_ID = "icgan_breeder"
BREEDER_MODEL_NAME = "Breeder · IC-GAN"
NOISE_SIZE = 128
SIDE = 256
_MODELS: dict[str, Any] = {}


def weights_dir() -> Path:
    return Path(os.getenv("BREEDER_DIR", "/models/breeder"))


def code_dir() -> str:
    return os.getenv("BREEDER_CODE_DIR", "/opt/ic_gan")


def ensure_models(with_class: bool):
    """(generator, feature extractor) for the class-conditional or the free variant, loaded once per container."""
    name = "cc_icgan" if with_class else "icgan"
    if name in _MODELS:
        return _MODELS[name]
    folder = weights_dir()
    extractor_file = "resnet50.safetensors" if with_class else "swav.safetensors"
    missing = [item for item in (f"{name}.safetensors", f"{name}.json", extractor_file) if not (folder / item).is_file()]
    if missing:
        raise RuntimeError(f"Breeder weights are missing in {folder}: {', '.join(missing)}")
    torch = core.get_torch()
    import torchvision
    from safetensors.torch import load_file
    if code_dir() not in sys.path:
        sys.path.append(code_dir())
    from BigGAN_PyTorch.BigGAN import Generator

    config = json.loads((folder / f"{name}.json").read_text())
    config.update(G_activation=torch.nn.ReLU(inplace=False), skip_init=True, no_optim=True)
    generator = Generator(**config)
    generator.load_state_dict(load_file(folder / f"{name}.safetensors"), strict=True)
    extractor = torchvision.models.resnet50()
    extractor.fc = torch.nn.Identity()
    extractor.load_state_dict(load_file(folder / extractor_file), strict=True)
    _MODELS[name] = (generator.eval(), extractor.eval())
    return _MODELS[name]


def square_source(image):
    """The middle square of the picture at the model's size; the rest is not seen by the model."""
    from PIL import Image
    side = min(image.size)
    left, top = (image.width - side) // 2, (image.height - side) // 2
    return image.convert("RGB").crop((left, top, left + side, top + side)).resize((SIDE, SIDE), Image.Resampling.BILINEAR)


def source_features(extractor, image):
    torch = core.get_torch()
    from torchvision.transforms import functional
    pixels = functional.normalize(functional.to_tensor(square_source(image)), (0.485, 0.456, 0.406), (0.229, 0.224, 0.225))
    pixels = torch.nn.functional.interpolate(pixels[None], 224, mode="bicubic", align_corners=True)
    with torch.no_grad():
        features = extractor(pixels)
    return features / features.norm(dim=-1, keepdim=True)


def noise(seed: int, chaos: float):
    """Normal noise cut at 2 standard deviations and scaled by chaos (as in the tests the artist judged)."""
    torch = core.get_torch()
    generator = torch.Generator().manual_seed(seed)
    z = torch.randn(1, NOISE_SIZE, generator=generator)
    while (outside := z.abs() > 2).any():
        z[outside] = torch.randn(int(outside.sum()), generator=generator)
    return z * chaos


def render(generator, features, class_index: int, seed: int, chaos: float):
    torch = core.get_torch()
    from PIL import Image
    label = None if class_index < 0 else torch.tensor([class_index])
    with torch.no_grad():
        out = generator(noise(seed, chaos), label, features)[0]
    return Image.fromarray(((out.clamp(-1, 1) + 1) * 127.5).round().byte().permute(1, 2, 0).numpy())


def generate_breeder(generation_input: GenerationInput, progress_callback: ProgressCallback | None = None,
                     image_callback: Callable | None = None, extra_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    started = time.monotonic()
    class_index = generation_input.breeder_class
    generator, extractor = ensure_models(class_index >= 0)
    features = source_features(extractor, core.decode_image(generation_input.image_base64))
    setup_seconds = round(time.monotonic() - started, 2)
    report_progress(progress_callback, 0.3, "Breeder: obrázek přečten")
    base_seed = random.randint(0, 2**32 - 1) if generation_input.seed == -1 else generation_input.seed
    meta = {"generation_type": "breeder", "model_id": BREEDER_MODEL_ID, "model_name": BREEDER_MODEL_NAME, "lora_id": "none",
            "breeder_class": class_index, "breeder_chaos": generation_input.breeder_chaos, "demo_mode": False,
            "generation_width": SIDE, "generation_height": SIDE, "output_width": SIDE, "output_height": SIDE,
            "setup_seconds": setup_seconds}
    images = []
    count = generation_input.num_images
    for index in range(count):
        seed = (base_seed + index) % 2**32
        result = render(generator, features, class_index, seed, generation_input.breeder_chaos)
        image_meta = {**meta, "seed": seed, "generation_and_save_seconds": round(time.monotonic() - started, 2),
                      **(extra_meta or {})}
        images.append({**core.encode_image(result, image_meta), "generation_meta": image_meta})
        if image_callback is not None:
            image_callback(images[-1], image_meta)
        report_progress(progress_callback, 0.3 + 0.68 * (index + 1) / count, f"Breeder: {index + 1}/{count}")
    report_progress(progress_callback, 1.0, "Generation complete")
    return {"images": images, "meta": {**meta, "seed": base_seed}}
