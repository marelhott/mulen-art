import base64
import gc
import io
import json
import math
import os
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageEnhance, ImageFilter, ImageOps
from PIL.PngImagePlugin import PngInfo


QUALITY_TO_STEPS = {
    "fast": 15,
    "balanced": 25,
    "high": 35,
    "maximum": 50,
}

# One GPU job renders at most this many images. The studio sends at most 8 per job and the batch endpoint
# splits any larger count into one job per image, so this only stops a hand-made single-job request
# (or a direct worker call) from asking one GPU for an unbounded amount of work.
MAX_IMAGES_PER_JOB = 16
MIN_SCALE = 0.5
MAX_SCALE = 4.0
DEFAULT_CONFIG_PATH = Path(__file__).parent.parent / "config" / "models.json"
SAMPLER_OPTIONS = {"dpmpp_2m", "dpmpp_2m_sde", "euler_a", "ddim"}
SCHEDULE_OPTIONS = {"karras", "normal"}

# Loaded pipelines by model id, most recently used last. Only Atelier "photo" mode asks for
# two resident pipelines (SDXL Base + artist checkpoint); everything else keeps one in VRAM.
PIPELINES: dict[str, Any] = {}
# Decompression-bomb guard for uploaded sources (pixels, not bytes).
MAX_INPUT_PIXELS = int(os.getenv("MAX_INPUT_PIXELS", str(48_000_000)))
Image.MAX_IMAGE_PIXELS = MAX_INPUT_PIXELS
MODEL_CONFIG = None
MODEL_CONFIG_MTIME_NS = None
TORCH_MODULE = None
DIFFUSERS_MODULES = None
ProgressCallback = Callable[[float, str], None]


@dataclass(frozen=True)
class GenerationInput:
    image_base64: str
    model_id: str
    lora_id: str
    denoise: float
    lora_strength: float
    cfg: float
    steps: int
    sampler: str
    schedule: str
    scale: float
    num_images: int
    use_realsrgan: bool = False
    output_upscaler: str = 'lanczos'
    restormer_mode: str = 'off'
    render_mode: str = "quick"
    seed: int = -1
    prompt: str = ""
    negative_prompt: str = ""
    max_side: int = 1536
    detail_strength: float = 0.25
    detail_steps: int = 15
    conditioning_mode: str = "style"
    input_scale: float = 1.0
    generation_type: str = "img2img"
    atelier_mode: str = "noise"
    atelier_theme: str = "all"
    atelier_framing: str = "crop"  # "whole" drops the crop wording of the curated subjects
    atelier_archive: str = "hofmann"
    atelier_photo_source: str = "generated"
    atelier_photo_collection: str = "malba"
    atelier_photo_id: str = ""
    atelier_color_level: int = 2  # 0 off, 1 archive-like palette, 2 vivid
    atelier_color_text: str = ""
    atelier_color_cfg: float = 0.0  # 0 = the level's default guidance
    atelier_color_until: float = 0.2  # fraction of the steps the colour hint is active; 1 = all steps
    repaint_cfg_floor: float = 3.0  # lowest guidance of a repaint with a trigger token; 0 lets the requested cfg through
    vae_tiling: bool = True  # tiled VAE decode (the long-standing default); off only for A/B comparison
    width: int = 1024
    height: int = 1024
    noise_level: int = 0  # Reimagine (SD 2.1 unCLIP): 0 = faithful variations, higher = looser (0-500)
    reimagine_mode: str = "unclip"  # "unclip" (SD 2.1 unCLIP) or "metamorph" (SDXL Base img2img + IP-Adapter)
    ip_scale: float = 0.8  # metamorph: how strongly the source picture steers the result
    ip_variant: str = "plus"  # metamorph: "plus" (keeps texture and style) or "plain" IP-Adapter
    long_side: int = 768  # unclip: output long side; 1024 gives more detail (the init latents keep it coherent)
    nano_model: str = "nano-pro"  # Vari / Koláž: id from app_runtime/nano/models.py
    nano_distance: str = "middle"  # Vari: near | middle | far | weird
    pre_unclip: str = ""  # Vari: run the source through unCLIP first ("free" or "loose"), then make the variants from that
    pre_unclip_glitch: str = ""  # Vari: damage the unCLIP model in the first part of that pre-stage (app_runtime/glitch.py GLITCH_OPS)
    glitch: str = ""  # Ateliér and unCLIP: "" off, else a glitch operation; the UNet is damaged in the first part of the run only
    glitch_until: float = 0.3  # fraction of the UNet calls that are damaged; a healthy model finishes the rest
    collage_fuse: bool = True  # Koláž: fuse all inputs into one picture (False = each input on its own)
    extra_source_ids: list = field(default_factory=list)  # Koláž: stored sources beyond the first (64 hex chars each)
    breeder_class: int = -1  # Breeder: ImageNet category 0-999 the picture is pushed to; -1 = none (related images only)
    breeder_chaos: float = 0.7  # Breeder: size of the noise (BigGAN truncation)


def check_job_size(num_images: int) -> None:
    if num_images > MAX_IMAGES_PER_JOB:
        raise ValueError(f"A single job renders at most {MAX_IMAGES_PER_JOB} images; send several jobs instead")


def generate(payload: dict[str, Any], progress_callback: ProgressCallback | None = None,
             image_callback: Callable | None = None, extra_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    started = time.monotonic()
    generation_input = parse_input(payload)
    check_job_size(generation_input.num_images)
    report_progress(progress_callback, 0.02, "Input validated")

    if generation_input.generation_type == "atelier":
        if use_demo_mode():
            raise ValueError("Ateliér requires a cloud GPU; demo filters cannot verify this mode.")
        from .atelier import generate_study
        return generate_study(generation_input, progress_callback, image_callback)

    if generation_input.generation_type == "breeder":
        if use_demo_mode():
            raise ValueError("Breeder potřebuje svůj model; demo filtry ho nenahradí.")
        from .breeder import generate_breeder
        return generate_breeder(generation_input, progress_callback, image_callback, extra_meta)

    if generation_input.generation_type in {"vari", "collage"}:
        if use_demo_mode():
            raise ValueError("Vari a Koláž volají cloudové poskytovatele; v demo režimu nejde spustit.")
        from .nano import run as nano_run
        runner = nano_run.generate_variants if generation_input.generation_type == "vari" else nano_run.generate_collage
        return runner(generation_input, progress_callback, image_callback, extra_meta)

    if generation_input.generation_type == "reimagine":
        if use_demo_mode():
            raise ValueError("Reimagine requires a cloud GPU; demo filters cannot reproduce it.")
        from .unclip import generate_variations
        return generate_variations(generation_input, progress_callback, image_callback, extra_meta)

    if use_demo_mode():
        return build_demo_response(generation_input, progress_callback)

    torch = get_torch()
    report_progress(progress_callback, 0.06, "Torch runtime ready")
    pipe = ensure_pipeline(generation_input.model_id)
    report_progress(progress_callback, 0.18, f"Model ready: {generation_input.model_id}")
    pipe.scheduler = make_scheduler(pipe.scheduler.config, generation_input.sampler, generation_input.schedule)
    report_progress(progress_callback, 0.22, f"Scheduler ready: {generation_input.sampler} / {generation_input.schedule}")
    ensure_lora(pipe, generation_input.lora_id, generation_input.lora_strength)
    set_vae_tiling(pipe, generation_input.vae_tiling)
    report_progress(progress_callback, 0.28, f"LoRA ready: {generation_input.lora_id}")
    setup_seconds = time.monotonic() - started

    source_image = decode_image(generation_input.image_base64)
    source_image = prepare_source(source_image, generation_input.input_scale, min(generation_input.max_side, 1024) if generation_input.render_mode == "detail" else generation_input.max_side)
    report_progress(progress_callback, 0.34, f"Source normalized to {source_image.width}x{source_image.height}")

    steps = generation_input.steps
    guidance_scale = generation_input.cfg
    output_images = []
    meta = {
        "model_id": generation_input.model_id, "model_name": get_config_item("models", generation_input.model_id)["name"], "lora_id": generation_input.lora_id,
        "denoise": generation_input.denoise, "lora_strength": generation_input.lora_strength,
        "steps": steps, "scale": generation_input.scale, "guidance_scale": guidance_scale,
        "sampler": generation_input.sampler, "schedule": generation_input.schedule,
        "demo_mode": False, "recipe": runtime_recipe(pipe), "vae_tiling": generation_input.vae_tiling,
        "render_mode": generation_input.render_mode,
        "input_scale": generation_input.input_scale,
        "conditioning_mode": generation_input.conditioning_mode,
        "prompt": generation_input.prompt, "negative_prompt": generation_input.negative_prompt,
        "max_side": generation_input.max_side,
        "generation_width": source_image.width, "generation_height": source_image.height,
        "steps_mode": "schedule" if generation_input.render_mode == "quick" else "actual",
        "detail_strength": generation_input.detail_strength, "detail_steps": generation_input.detail_steps,
        "upscaler": "swinir_realsr_gan_x4" if generation_input.use_realsrgan else ("sdxl_second_pass" if generation_input.render_mode == "detail" else "lanczos"),

    }

    inference_started = time.monotonic()
    for index in range(generation_input.num_images):
        seed = random.randint(0, 2**32 - 1) if generation_input.seed == -1 else (generation_input.seed + index) % 2**32
        generator = torch.Generator(device="cuda").manual_seed(seed)
        base_progress = 0.35 + (index / generation_input.num_images) * 0.55
        span = 0.55 / generation_input.num_images
        detail = generation_input.render_mode == "detail"
        schedule_steps, strength = inference_schedule(steps, generation_input.denoise, generation_input.render_mode != "quick")
        # An explicit empty negative prompt is encoded, unlike None (zero embeddings in SDXL).
        conditioning = {"prompt": generation_input.prompt,
                        "negative_prompt": generation_input.negative_prompt if generation_input.conditioning_mode == "encoded" or generation_input.negative_prompt else None}
        report_progress(progress_callback, base_progress, f"Generating image {index + 1}/{generation_input.num_images}")
        result = pipe(
            **conditioning, image=source_image, strength=strength,
            guidance_scale=guidance_scale, num_inference_steps=schedule_steps,
            generator=generator,
            callback_on_step_end=build_step_callback(progress_callback, base_progress, generation_input.num_images, index, steps,
                                                     span=span * (0.45 if detail else 1), stage="Base" if detail else ""),
            callback_on_step_end_tensor_inputs=[],
        ).images[0]
        actual_steps = int(pipe.num_timesteps)
        effective_strength = strength
        effective_detail_strength = None
        if detail:
            target = detail_dimensions(result.size, generation_input.scale)
            result = result.resize(target, Image.Resampling.LANCZOS)
            schedule_steps, strength = inference_schedule(generation_input.detail_steps, generation_input.detail_strength, True)
            effective_detail_strength = strength
            result = pipe(
                **conditioning, image=result, strength=strength,
                guidance_scale=guidance_scale, num_inference_steps=schedule_steps,
                generator=generator,
                callback_on_step_end=build_step_callback(progress_callback, base_progress + span * 0.45,
                    generation_input.num_images, index, generation_input.detail_steps, span=span * 0.55, stage="Detail"),
                callback_on_step_end_tensor_inputs=[],
            ).images[0]
        result, actual_upscaler = apply_output_upscaler(
            result, 1.0 if detail else generation_input.scale, generation_input.use_realsrgan,
            generation_input.output_upscaler, generation_input.restormer_mode)
        image_meta = {**meta, "seed": seed, "actual_steps": actual_steps,
                      "effective_strength": effective_strength,
                      "effective_detail_strength": effective_detail_strength,
                      "actual_detail_steps": int(pipe.num_timesteps) if detail else 0,
                      "output_width": result.width, "output_height": result.height,
                      "upscaler": actual_upscaler if not detail else ("sdxl_second_pass+" + actual_upscaler if actual_upscaler != 'lanczos' else 'sdxl_second_pass'),
                      "restormer_mode": generation_input.restormer_mode,
                      # Known per image, so the stored record has them too (they used to be added only after the save).
                      "setup_seconds": round(setup_seconds, 2),
                      "generation_and_save_seconds": round(time.monotonic() - inference_started, 2),
                      **(extra_meta or {})}
        output_images.append({**encode_image(result, image_meta), "generation_meta": image_meta})
        if image_callback is not None:
            image_callback(output_images[-1], image_meta)
        meta.update(image_meta)
        report_progress(progress_callback, base_progress + span, f"Image {index + 1}/{generation_input.num_images} saved")

    meta["setup_seconds"] = round(setup_seconds, 2)
    meta["generation_and_save_seconds"] = round(time.monotonic() - inference_started, 2)
    report_progress(progress_callback, 1.0, "Generation complete")
    return {
        "images": output_images,
        "meta": meta,
}


def nano_models():
    from .nano import models
    return models


def get_options() -> dict[str, Any]:
    config = load_config()
    return {
        "models": [{"id": item["id"], "name": item["name"], "kind": item.get("kind", "checkpoint"),
                    **({"atelier": bool(item["atelier"])} if "atelier" in item else {})} for item in config.get("models", [])],
        "loras": [{"id": item["id"], "name": item["name"]} for item in config.get("loras", [])],
        # Only expose a cost rate that was configured; never invent a price.
        "gpu_hourly_usd": float(os.getenv("GPU_HOURLY_USD", "0")) or None,
        # Vari / Koláž models with key availability in this process; the cloud gateway replaces it with the answer of the
        # job function, the only place that holds the provider keys.
        "nano_models": nano_models().availability(os.environ),
        "samplers": [
            {"id": "dpmpp_2m", "name": "DPM++ 2M"},
            {"id": "dpmpp_2m_sde", "name": "DPM++ 2M SDE"},
            {"id": "euler_a", "name": "Euler a"},
            {"id": "ddim", "name": "DDIM"},
        ],
        "schedules": [
            {"id": "karras", "name": "Karras"},
            {"id": "normal", "name": "Normal"},
        ],
    }


def use_demo_mode() -> bool:
    return (
        os.getenv("IMG2IMG_DEMO_MODE", "false").lower() == "true"
    )


def get_torch():
    global TORCH_MODULE
    if TORCH_MODULE is None:
        import torch

        TORCH_MODULE = torch
    return TORCH_MODULE


def get_diffusers():
    global DIFFUSERS_MODULES
    if DIFFUSERS_MODULES is None:
        from diffusers import DDIMScheduler, DPMSolverMultistepScheduler, EulerAncestralDiscreteScheduler, StableDiffusionXLImg2ImgPipeline, StableDiffusionXLPipeline

        DIFFUSERS_MODULES = {
            "scheduler": DPMSolverMultistepScheduler,
            "ddim_scheduler": DDIMScheduler,
            "euler_a_scheduler": EulerAncestralDiscreteScheduler,
            "pipeline": StableDiffusionXLImg2ImgPipeline,
            "text_pipeline": StableDiffusionXLPipeline,
        }
    return DIFFUSERS_MODULES


def is_cuda_oom(exc: Exception) -> bool:
    return exc.__class__.__name__ == "OutOfMemoryError" and exc.__class__.__module__.startswith("torch")


def reimagine_fields(payload: dict[str, Any]) -> dict[str, Any]:
    mode = str(payload.get("reimagine_mode", "unclip"))
    variant = str(payload.get("ip_variant", "plus"))
    long_side = int(payload.get("long_side", 768))
    if mode not in {"unclip", "metamorph"} or variant not in {"plus", "plain"} or long_side not in {768, 1024}:
        raise ValueError("Unknown unCLIP mode, IP-Adapter variant or size")
    return {"reimagine_mode": mode, "ip_variant": variant, "long_side": long_side,
            "ip_scale": clamp(float(payload.get("ip_scale", 0.8)), 0.0, 1.5)}


def breeder_fields(payload: dict[str, Any]) -> dict[str, Any]:
    raw = payload.get("breeder_class", -1)
    if isinstance(raw, bool) or not isinstance(raw, int) or not -1 <= raw <= 999:
        raise ValueError("breeder_class must be an ImageNet category 0-999, or -1 for none")
    return {"breeder_class": raw, "breeder_chaos": clamp(float(payload.get("breeder_chaos", 0.7)), 0.2, 1.0)}


def nano_input_fields(payload: dict[str, Any], generation_type: str) -> dict[str, Any]:
    models = nano_models()
    model_id = str(payload.get("nano_model", "nano-pro"))
    distance = str(payload.get("nano_distance", "middle"))
    from .nano.plans import DISTANCES
    if model_id not in models.BY_ID or distance not in DISTANCES:
        raise ValueError("Unknown Vari model or distance")
    extra = payload.get("extra_source_ids") or []
    if not isinstance(extra, list) or len(extra) > models.MAX_SOURCES - 1 or any(not isinstance(item, str) or not re.fullmatch(r"[0-9a-f]{64}", item) for item in extra):
        raise ValueError("extra_source_ids must be a list of stored source ids")
    if extra and generation_type != "collage":
        raise ValueError("Only Koláž takes more than one input")
    pre = str(payload.get("pre_unclip") or "")
    if pre not in {"", "free", "loose"} or (pre and generation_type != "vari"):
        raise ValueError("Unknown unCLIP pre-stage")
    pre_glitch = str(payload.get("pre_unclip_glitch") or "")
    if pre_glitch and (generation_type != "vari" or not pre):
        raise ValueError("The unCLIP glitch needs the Vari unCLIP pre-stage")
    glitch_fields = {"pre_unclip_glitch": pre_glitch}
    if pre_glitch:
        glitch_fields.update(glitch_fields_for(pre_glitch, payload.get("glitch_until")))
        glitch_fields.pop("glitch", None)  # the main Vari job calls API models; the pre-stage job gets the glitch
    return {"nano_model": model_id, "nano_distance": distance, "pre_unclip": pre, "collage_fuse": bool(payload.get("collage_fuse", True)), "extra_source_ids": list(extra), **glitch_fields}


def glitch_fields_for(op: Any, until: Any) -> dict[str, Any]:
    """Validated glitch settings ("" = off) for a job that runs a UNet of ours."""
    from .glitch import GLITCH_OPS, GLITCH_UNTIL_DEFAULT, GLITCH_UNTIL_RANGE
    op = str(op or "")
    if op and op not in GLITCH_OPS:
        raise ValueError("Unknown glitch operation")
    return {"glitch": op, "glitch_until": clamp(float(until if until not in (None, "") else GLITCH_UNTIL_DEFAULT), *GLITCH_UNTIL_RANGE)}


def parse_input(payload: dict[str, Any]) -> GenerationInput:
    generation_type = str(payload.get("generation_type", "img2img"))
    if generation_type not in {"img2img", "atelier", "reimagine", "vari", "collage", "breeder"}:
        raise ValueError("Unknown generation type")
    if generation_type in {"img2img", "reimagine", "vari", "collage", "breeder"} and not payload.get("image_base64"):
        raise ValueError("image_base64 is required.")

    scale = clamp(float(payload.get("scale", 1.0)), MIN_SCALE, MAX_SCALE)
    upscaler = payload.get('output_upscaler', 'swinir' if payload.get('use_realsrgan') is True else 'lanczos')
    restormer_mode = payload.get('restormer_mode', 'off')
    if upscaler not in {'lanczos', 'swinir', 'realesrgan'} or restormer_mode not in {'off', 'motion', 'defocus'}:
        raise ValueError('Unknown output restoration setting')

    quality = str(payload.get("quality", "balanced")).lower()
    if quality not in QUALITY_TO_STEPS:
        quality = "balanced"

    sampler = str(payload.get("sampler", "dpmpp_2m")).lower()
    if sampler not in SAMPLER_OPTIONS:
        sampler = "dpmpp_2m"

    schedule = str(payload.get("schedule", "karras")).lower()
    if schedule not in SCHEDULE_OPTIONS:
        schedule = "karras"

    steps = int(clamp(int(payload.get("steps", QUALITY_TO_STEPS[quality])), 1, 150))
    cfg = clamp(float(payload.get("cfg", os.getenv("DEFAULT_GUIDANCE_SCALE", "1.8"))), 0.5, 20.0)

    nano_fields: dict[str, Any] = {}
    if generation_type in {"vari", "collage"}:
        nano_fields = nano_input_fields(payload, generation_type)
        model_id, lora_id, model = f"nano_{nano_fields['nano_model']}", "none", {}
    elif generation_type == "breeder":
        model_id, lora_id, model = "icgan_breeder", "none", {}
    elif generation_type == "reimagine":
        # Not an SDXL checkpoint, so it has no entry in config/models.json (and stays out of every picker).
        model_id, lora_id = "sd21_unclip", "none"
        model = {}
    else:
        model_id = str(payload.get("model_id", "tuymans_sdxl"))
        lora_id = str(payload.get("lora_id", "none"))
        model = get_config_item("models", model_id)
        get_config_item("loras", lora_id)
    if generation_type not in {"reimagine", "vari", "collage", "breeder"} and model.get("kind") == "base" and lora_id == "none":
        raise ValueError("Select a trained LoRA for SDXL Base.")
    if generation_type not in {"reimagine", "vari", "collage", "breeder"} and model.get("kind") != "base" and lora_id != "none":
        raise ValueError("Trained checkpoints run without LoRA. Use SDXL Base for LoRA mode.")

    raw_count = payload.get("num_images", 1)
    num_images = int(raw_count)
    if isinstance(raw_count, bool) or num_images < 1 or str(raw_count).strip() != str(num_images):
        raise ValueError("num_images must be a positive integer")

    render_mode = str(payload.get("render_mode", "quick"))
    if render_mode not in {"quick", "faithful", "detail"}:
        raise ValueError("Unknown render mode")
    conditioning_mode = str(payload.get("conditioning_mode", "style"))
    if conditioning_mode not in {"style", "encoded"}:
        raise ValueError("Unknown conditioning mode")
    seed_value = payload.get("seed", -1)
    seed = int(seed_value)
    if isinstance(seed_value, bool) or seed != float(seed_value) or not -1 <= seed <= 2**32 - 1:
        raise ValueError("Seed must be -1 (random) or an integer from 0 to 4294967295")
    if render_mode == "detail" and scale > 2:
        raise ValueError("Detail mode supports up to 2x; use quick/faithful mode for larger resizing")
    if sampler in {"euler_a", "ddim"}:
        schedule = "normal"  # These Diffusers schedulers do not implement Karras sigmas.
    prompt = str(payload.get("prompt", ""))
    negative_prompt = str(payload.get("negative_prompt", ""))
    if max(len(prompt), len(negative_prompt)) > 4000:
        raise ValueError("Prompt is too long")
    atelier_mode = str(payload.get("atelier_mode", "noise"))
    atelier_theme = str(payload.get("atelier_theme", "all"))
    atelier_framing = "whole" if payload.get("atelier_framing") == "whole" else "crop"
    width, height = 1024, 1024
    if generation_type == "atelier":
        from .atelier import MODES, THEMES, is_atelier_model
        if atelier_mode not in MODES or atelier_theme not in THEMES:
            raise ValueError("Invalid atelier mode or theme")
        if not is_atelier_model(model_id) or lora_id != "none":
            raise ValueError("Ateliér uses trained artist checkpoints")
        if atelier_mode == "archive" and payload.get("atelier_archive", "hofmann") not in {"hofmann", "tuymans", "mulen"}:
            raise ValueError("Unknown reference archive")
        if atelier_mode == "photo":
            if payload.get("atelier_photo_source", "generated") not in {"generated", "library"}:
                raise ValueError("Unknown Atelier photo source")
            if payload.get("atelier_photo_collection", "malba") not in {"malba", "artists"}:
                raise ValueError("Unknown Atelier photo collection")
        dimensions = [payload.get("width", 1024), payload.get("height", 1024)]
        if any(isinstance(v, bool) or int(v) != float(v) or not 512 <= int(v) <= 1536 or int(v) % 8 for v in dimensions):
            raise ValueError("Atelier dimensions must be multiples of 8 from 512 to 1536")
        width, height = map(int, dimensions)
        if render_mode != "quick":
            raise ValueError("Ateliér does not use AI detail enhancement")
    from .repaint import DEFAULT_REPAINT_DENOISE
    default_denoise = DEFAULT_REPAINT_DENOISE if generation_type == "atelier" and atelier_mode in {"photo", "archive"} else (0.6 if generation_type == "reimagine" else 0.35)
    return GenerationInput(
        image_base64=str(payload.get("image_base64", "")),
        model_id=model_id,
        lora_id=lora_id,
        denoise=clamp(float(payload.get("denoise", default_denoise)), 0.05, 0.99 if generation_type == "atelier" else 1.0),
        lora_strength=clamp(float(payload.get("lora_strength", 0.8)), 0.0, 2.0),
        cfg=cfg,
        steps=steps,
        sampler=sampler,
        schedule=schedule,
        scale=scale,
        num_images=num_images,
        use_realsrgan=payload.get("use_realsrgan", False) is True,
        output_upscaler=upscaler,
        restormer_mode=restormer_mode,
        conditioning_mode=conditioning_mode,
        input_scale=clamp(float(payload.get("input_scale", 1.0)), 1.0, 4.0),
        render_mode=render_mode, seed=seed, prompt=prompt, negative_prompt=negative_prompt,
        max_side=int(clamp(int(payload.get("max_side", 1536)), 512, 2048)),
        detail_strength=clamp(float(payload.get("detail_strength", 0.25)), 0.05, 0.6),
        detail_steps=int(clamp(int(payload.get("detail_steps", 15)), 1, 80)),
        generation_type=generation_type, atelier_mode=atelier_mode, atelier_theme=atelier_theme, atelier_framing=atelier_framing,
        noise_level=int(clamp(int(payload.get("noise_level", 0)), 0, 500)),
        **(reimagine_fields(payload) if generation_type == "reimagine" else {}),
        **(glitch_fields_for(payload.get("glitch"), payload.get("glitch_until")) if generation_type in {"atelier", "reimagine"} else {}),
        **nano_fields,
        **(breeder_fields(payload) if generation_type == "breeder" else {}),
        width=width, height=height, atelier_archive=str(payload.get("atelier_archive", "hofmann")),
        atelier_photo_source=str(payload.get("atelier_photo_source", "generated")),
        atelier_photo_collection=str(payload.get("atelier_photo_collection", "malba")),
        atelier_photo_id=str(payload.get("atelier_photo_id", "")),
        atelier_color_level=0 if payload.get("atelier_color") is False else int(clamp(int(payload.get("atelier_color_level", 2)), 0, 2)),
        atelier_color_text=str(payload.get("atelier_color_text", ""))[:80],
        atelier_color_cfg=clamp(float(payload.get("atelier_color_cfg", 0.0)), 0.0, 8.0),
        atelier_color_until=clamp(float(payload.get("atelier_color_until", 0.2)), 0.1, 1.0),
        repaint_cfg_floor=clamp(float(payload.get("repaint_cfg_floor", 3.0)), 0.0, 8.0),
        vae_tiling=payload.get("vae_tiling", True) is not False,
    )


def release_upscalers() -> None:
    """The optional restoration models stay on the GPU between jobs; free them whenever a pipeline is evicted
    so a large SDXL checkpoint never has to share a 24 GB card with them."""
    try:
        from . import realsrgan, restormer
        realsrgan.release()
        restormer.release()
    except Exception:
        pass


def ensure_pipeline(model_id: str, resident: int = 1):
    resident = max(1, resident)
    cached = PIPELINES.pop(model_id, None)
    if cached is not None:
        PIPELINES[model_id] = cached  # mark as most recently used
        set_vae_tiling(cached, True)  # a request that switched tiling off must not leak into the next one
        while len(PIPELINES) > resident:
            PIPELINES.pop(next(iter(PIPELINES)))
            release_upscalers()
            clear_cuda()
        return cached

    model = get_config_item("models", model_id)

    while PIPELINES and len(PIPELINES) >= resident:
        PIPELINES.pop(next(iter(PIPELINES)))
        release_upscalers()
        clear_cuda()

    torch = get_torch()
    pipe = build_mixed_pipeline(model["mix"]) if model.get("mix") else load_checkpoint_pipeline(model_id, model.get("path"))
    pipe.scheduler = make_scheduler(pipe.scheduler.config, "dpmpp_2m", "karras")
    pipe = pipe.to("cuda")
    pipe.enable_vae_tiling()

    pipe._studio_xformers = True
    try:
        pipe.enable_xformers_memory_efficient_attention()
    except Exception:
        pipe._studio_xformers = False  # recorded in the output's recipe; attention then differs slightly

    if os.getenv("ENABLE_CPU_OFFLOAD", "false").lower() == "true":
        pipe.enable_model_cpu_offload()

    pipe._studio_lora = ("none", 0.0)
    PIPELINES[model_id] = pipe
    return pipe


def load_checkpoint_pipeline(model_id: str, model_path: str | None):
    """One checkpoint as an fp16 pipeline on the CPU."""
    if not model_path or not Path(model_path).exists():
        raise FileNotFoundError(f"Model checkpoint not found for '{model_id}': {model_path}")
    torch = get_torch()
    return get_diffusers()["pipeline"].from_single_file(model_path, torch_dtype=torch.float16, use_safetensors=True)


MIX_MODULES = ("unet", "text_encoder", "text_encoder_2")  # the VAE comes from the first checkpoint


def build_mixed_pipeline(parts: list[tuple[str, int]]):
    """Weighted average of the checkpoints' weights, computed on the CPU one checkpoint at a time.

    All fine-tunes here start from SDXL, so their tensors line up; a mismatch aborts with a clear error.
    """
    torch = get_torch()
    first_id, first_weight = parts[0]
    pipe = load_checkpoint_pipeline(first_id, get_config_item("models", first_id).get("path"))
    targets = {name: getattr(pipe, name).state_dict() for name in MIX_MODULES}
    with torch.no_grad():
        for state in targets.values():
            for tensor in state.values():
                if tensor.is_floating_point():
                    tensor.copy_((tensor.float() * (first_weight / 100)).to(tensor.dtype))
        for part_id, weight in parts[1:]:
            other = load_checkpoint_pipeline(part_id, get_config_item("models", part_id).get("path"))
            for name, state in targets.items():
                source = getattr(other, name).state_dict()
                if source.keys() != state.keys():
                    raise ValueError(f"Checkpoint '{part_id}' does not match '{first_id}' and cannot be mixed")
                for key, tensor in state.items():
                    if tensor.is_floating_point():
                        tensor.copy_((tensor.float() + source[key].float() * (weight / 100)).to(tensor.dtype))
            del other, source
            gc.collect()
    return pipe


def set_vae_tiling(pipe, enabled: bool) -> None:
    vae = getattr(pipe, "vae", None)
    if vae is not None:
        (vae.enable_tiling if enabled else vae.disable_tiling)()


def runtime_recipe(pipe=None) -> dict[str, Any]:
    """Library versions and switches that change the pixels, stored with every output so a drift can be traced."""
    from importlib import metadata
    recipe: dict[str, Any] = {"recipe_version": 1}
    for name in ("torch", "diffusers", "transformers", "xformers", "peft", "accelerate"):
        try:
            recipe[name] = metadata.version(name)
        except Exception:
            recipe[name] = None
    try:
        torch = get_torch()
        recipe["gpu"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except Exception:
        recipe["gpu"] = None
    recipe["xformers_attention"] = getattr(pipe, "_studio_xformers", None)
    recipe["cpu_offload"] = os.getenv("ENABLE_CPU_OFFLOAD", "false").lower() == "true"
    return recipe


def ensure_lora(pipe, lora_id: str, lora_strength: float) -> None:
    current_id, current_strength = getattr(pipe, "_studio_lora", ("none", 0.0))

    if lora_id == "none":
        if current_id != "none":
            pipe.unload_lora_weights()
            pipe._studio_lora = ("none", 0.0)
        return

    lora = get_config_item("loras", lora_id)
    lora_path = lora.get("path")
    if not lora_path or not Path(lora_path).exists():
        raise FileNotFoundError(f"LoRA not found for '{lora_id}': {lora_path}")

    if current_id != lora_id:
        if current_id != "none":
            pipe.unload_lora_weights()
        pipe.load_lora_weights(lora_path, adapter_name="default")
        current_id, current_strength = lora_id, None

    if current_strength != lora_strength:
        pipe.set_adapters(["default"], adapter_weights=[lora_strength])
        current_strength = lora_strength
    pipe._studio_lora = (current_id, current_strength)


def make_scheduler(config: Any, sampler: str, schedule: str):
    diffusers = get_diffusers()
    if sampler == "euler_a":
        return diffusers["euler_a_scheduler"].from_config(config)

    if sampler == "ddim":
        return diffusers["ddim_scheduler"].from_config(config)

    return diffusers["scheduler"].from_config(
        config,
        algorithm_type="sde-dpmsolver++" if sampler == "dpmpp_2m_sde" else "dpmsolver++",
        solver_order=2,
        use_karras_sigmas=schedule == "karras",
    )


def decode_image(image_base64: str) -> Image.Image:
    if "," in image_base64:
        image_base64 = image_base64.split(",", 1)[1]
    raw = base64.b64decode(image_base64)
    image = Image.open(io.BytesIO(raw))
    if image.width * image.height > MAX_INPUT_PIXELS:
        raise ValueError(f"Image is too large ({image.width}x{image.height}); the limit is {MAX_INPUT_PIXELS // 1_000_000} megapixels")
    image = ImageOps.exif_transpose(image)
    return image.convert("RGB")


def normalize_dimensions(image: Image.Image, max_side: int | None = None) -> Image.Image:
    max_side = max_side or int(os.getenv("MAX_IMAGE_SIDE", "1536"))
    width, height = image.size

    if max(width, height) > max_side:
        ratio = max_side / max(width, height)
        width = int(width * ratio)
        height = int(height * ratio)

    width = max(64, (width // 8) * 8)
    height = max(64, (height // 8) * 8)
    return image.resize((width, height), Image.Resampling.LANCZOS)


def prepare_source(image: Image.Image, scale: float, max_side: int) -> Image.Image:
    longest = max(image.width, image.height)
    automatic = 1016 / longest if longest < 1000 else 1.0
    width, height = image.width * automatic * scale, image.height * automatic * scale
    ratio = min(1.0, max_side / max(width, height))
    size = (max(64, math.floor(width * ratio / 8) * 8), max(64, math.floor(height * ratio / 8) * 8))
    return image.resize(size, Image.Resampling.LANCZOS)


def inference_schedule(steps: int, strength: float, actual: bool) -> tuple[int, float]:
    if not actual:
        return max(steps, math.ceil(1 / strength)), strength
    # Diffusers slices the schedule to floor(N * strength). Preserve requested actual steps.
    total = math.ceil(steps / strength)
    return total, min(1.0, (steps + 1e-6) / total)


def detail_dimensions(size: tuple[int, int], scale: float) -> tuple[int, int]:
    return tuple(max(64, round(side * scale / 8) * 8) for side in size)


def upscale_if_needed(image: Image.Image, scale: float) -> Image.Image:
    if scale == 1.0:
        return image
    width, height = image.size
    from PIL import ImageFilter
    resized = image.resize((round(width * scale), round(height * scale)), Image.Resampling.LANCZOS)
    return resized.filter(ImageFilter.UnsharpMask(radius=0.6, percent=45, threshold=3)) if scale > 1 else resized


def apply_output_upscaler(image: Image.Image, scale: float, use_realsrgan: bool = False,
                          output_upscaler: str | None = None, restormer_mode: str = 'off') -> tuple[Image.Image, str]:
    """Upscale an output, optionally using the tested SwinIR real-world GAN model."""
    target = (round(image.width * scale), round(image.height * scale))
    upscaler = output_upscaler if output_upscaler is not None else ('swinir' if use_realsrgan else 'lanczos')
    if restormer_mode != 'off':
        from .restormer import deblur
        image = deblur(image, restormer_mode)
    if upscaler in {'swinir', 'realesrgan'}:
        from .realsrgan import upscale
        result = upscale(image) if upscaler == 'swinir' else upscale(image, 'realesrgan')
        if result.size != target:
            result = result.resize(target, Image.Resampling.LANCZOS)
        return result, 'swinir_realsr_gan_x4' if upscaler == 'swinir' else 'realesrgan_x4plus'
    return upscale_if_needed(image, scale), "lanczos"


def encode_image(image: Image.Image, metadata: dict | None = None, output_format: str | None = None) -> dict[str, Any]:
    output_format = (output_format or os.getenv("OUTPUT_FORMAT", "PNG")).upper()
    if output_format not in {"PNG", "WEBP"}:
        output_format = "PNG"

    buffer = io.BytesIO()
    save_kwargs = {"format": output_format}
    if output_format == "PNG" and metadata is not None:
        info = PngInfo()
        info.add_text("sdxl_studio", json.dumps(metadata, ensure_ascii=False))
        # Forge's PNG Info can read these common fields; engine-specific settings remain in JSON.
        sampler_names = {"dpmpp_2m": "DPM++ 2M", "dpmpp_2m_sde": "DPM++ 2M SDE", "euler_a": "Euler a", "ddim": "DDIM"}
        info.add_text("parameters", f"{metadata.get('prompt', '')}\nNegative prompt: {metadata.get('negative_prompt', '')}\n"
                      f"Steps: {metadata.get('steps')}, Sampler: {sampler_names.get(metadata.get('sampler'), metadata.get('sampler'))}, "
                      f"Schedule type: {metadata.get('schedule', '').title()}, CFG scale: {metadata.get('guidance_scale')}, "
                      f"Seed: {metadata.get('seed')}, Size: {metadata.get('generation_width')}x{metadata.get('generation_height')}, "
                      f"Model: {metadata.get('model_id')}, Denoising strength: {metadata.get('denoise')}")
        save_kwargs["pnginfo"] = info
    if output_format == "WEBP":
        save_kwargs.update({"quality": 95, "method": 6})
    image.save(buffer, **save_kwargs)

    return {
        "image_base64": base64.b64encode(buffer.getvalue()).decode("utf-8"),
        "width": image.width,
        "height": image.height,
        "format": output_format.lower(),
    }


def build_demo_response(generation_input: GenerationInput, progress_callback: ProgressCallback | None = None) -> dict[str, Any]:
    source_image = decode_image(generation_input.image_base64)
    source_image = prepare_source(source_image, generation_input.input_scale, min(generation_input.max_side, 1024) if generation_input.render_mode == "detail" else generation_input.max_side)
    report_progress(progress_callback, 0.12, f"Demo source normalized to {source_image.width}x{source_image.height}")
    output_images = []

    for index in range(generation_input.num_images):
        base_progress = 0.18 + (index / max(1, generation_input.num_images)) * 0.65
        report_progress(progress_callback, base_progress, f"Demo stylizing image {index + 1}/{generation_input.num_images}")
        time.sleep(0.12)
        result = apply_demo_style(source_image, generation_input, index)
        report_progress(progress_callback, base_progress + 0.18, f"Demo filters applied to image {index + 1}")
        time.sleep(0.08)
        result = upscale_if_needed(result, generation_input.scale)
        output_images.append(encode_image(result))
        report_progress(progress_callback, base_progress + 0.35, f"Demo image {index + 1} encoded")

    report_progress(progress_callback, 1.0, "Demo generation complete")
    return {
        "images": output_images,
        "meta": {
            "model_id": generation_input.model_id,
            "lora_id": generation_input.lora_id,
            "denoise": generation_input.denoise,
            "lora_strength": generation_input.lora_strength,
            "steps": generation_input.steps,
            "scale": generation_input.scale,
            "guidance_scale": generation_input.cfg,
            "sampler": generation_input.sampler,
            "schedule": generation_input.schedule,
            "demo_mode": True,
        },
    }


def apply_demo_style(image: Image.Image, generation_input: GenerationInput, index: int) -> Image.Image:
    denoise = generation_input.denoise
    lora_strength = generation_input.lora_strength
    stylized = image.copy()

    detail_layer = stylized.filter(ImageFilter.DETAIL)
    smooth_layer = stylized.filter(ImageFilter.GaussianBlur(radius=1 + denoise * 4))
    stylized = Image.blend(detail_layer, smooth_layer, min(0.75, denoise * 0.9))

    contrast = 1.0 + denoise * 0.35 + index * 0.05
    color = 1.0 + min(lora_strength, 2.0) * 0.28
    sharpness = 1.0 + denoise * 0.4

    stylized = ImageEnhance.Contrast(stylized).enhance(contrast)
    stylized = ImageEnhance.Color(stylized).enhance(color)
    stylized = ImageEnhance.Sharpness(stylized).enhance(sharpness)

    if index % 2 == 0:
        stylized = ImageOps.posterize(stylized, bits=6)
    else:
        stylized = ImageOps.autocontrast(stylized, cutoff=min(12, int(denoise * 20)))

    if generation_input.lora_id != "none":
        overlay = Image.new("RGB", stylized.size, color=(228, 216 + index * 6, 205))
        stylized = Image.blend(stylized, overlay, min(0.24, 0.08 + lora_strength * 0.08))

    return stylized


# A checkpoint mix is addressed by its id alone, e.g. "mix:mulen_mara=60,tuymans_modal_2400=40":
# two to four fine-tuned checkpoints blended by weight (percent, summing to 100). Everything that takes
# a model id (img2img, Atelier modes, worker routing, presets) therefore accepts a mix unchanged.
MIX_PATTERN = re.compile(r"^mix:[a-z0-9_]+=\d{1,3}(,[a-z0-9_]+=\d{1,3}){1,3}$")


def is_mix_id(model_id: str) -> bool:
    return isinstance(model_id, str) and model_id.startswith("mix:")


def parse_mix_id(model_id: str) -> list[tuple[str, int]]:
    if not MIX_PATTERN.fullmatch(model_id or ""):
        raise ValueError("Invalid checkpoint mix")
    parts = [(key, int(value)) for key, value in (part.split("=") for part in model_id[4:].split(","))]
    ids = [key for key, _ in parts]
    if len(set(ids)) != len(ids) or any(weight < 1 for _, weight in parts) or sum(weight for _, weight in parts) != 100:
        raise ValueError("A checkpoint mix needs distinct checkpoints with weights summing to 100 %")
    for part_id, _ in parts:
        if get_config_item("models", part_id).get("kind") == "base":
            raise ValueError("Base models cannot be part of a mix")
    return parts


def get_config_item(section: str, item_id: str) -> dict[str, Any]:
    if section == "models" and is_mix_id(item_id):
        parts = parse_mix_id(item_id)
        names = [f"{get_config_item('models', part_id)['name']} {weight} %" for part_id, weight in parts]
        return {"id": item_id, "name": "Fúze: " + " + ".join(names), "path": None, "mix": parts}
    config = load_config()
    for item in config.get(section, []):
        if item.get("id") == item_id:
            return item
    raise ValueError(f"Unknown {section[:-1]} id: {item_id}")


def load_config() -> dict[str, Any]:
    global MODEL_CONFIG, MODEL_CONFIG_MTIME_NS

    configured = os.getenv("MODEL_CONFIG_PATH", "").strip()
    if configured and not Path(configured).is_file():
        # An explicitly configured path that does not exist is a deployment mistake: never fall back to
        # another file and quietly serve a different model list.
        raise FileNotFoundError(f"MODEL_CONFIG_PATH points to a missing file: {configured}")
    config_path = Path(configured) if configured else DEFAULT_CONFIG_PATH
    # The cache key includes the path, so pointing the variable at another file is noticed too.
    key = (str(config_path), config_path.stat().st_mtime_ns)

    if MODEL_CONFIG is not None and MODEL_CONFIG_MTIME_NS == key:
        return MODEL_CONFIG

    with config_path.open("r", encoding="utf-8") as config_file:
        MODEL_CONFIG = json.load(config_file)
    MODEL_CONFIG_MTIME_NS = key
    return MODEL_CONFIG


def clear_cuda() -> None:
    torch = get_torch()
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.ipc_collect()


def clamp(value: float, minimum: float, maximum: float) -> float:
    # min/max silently pass NaN through and +-inf clamp to a bound the caller never asked for.
    if not math.isfinite(value):
        raise ValueError("Numeric settings must be finite numbers")
    return min(max(value, minimum), maximum)


def report_progress(progress_callback: ProgressCallback | None, progress: float, message: str) -> None:
    if progress_callback is not None:
        progress_callback(min(max(progress, 0.0), 1.0), message)


def build_step_callback(progress_callback: ProgressCallback | None, base_progress: float, total_images: int, image_index: int, steps: int, *, span: float | None = None, stage: str = ""):
    if progress_callback is None:
        return None

    image_span = span if span is not None else 0.55 / max(1, total_images)

    def step_callback(_pipe, step_index, _timestep, _kwargs):
        actual_steps = max(1, int(getattr(_pipe, "num_timesteps", steps)))
        fraction = min(1, (step_index + 1) / actual_steps)
        progress = base_progress + fraction * image_span
        report_progress(progress_callback, progress, f"Image {image_index + 1}/{total_images}: {stage + ' · ' if stage else ''}step {step_index + 1}/{actual_steps}")
        return _kwargs

    return step_callback
