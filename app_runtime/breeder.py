"""Breeding rules for the user's trained StyleGAN2 generator.

Pure Python on purpose: the web gateway and the tests import this without torch. The GPU maths lives in
breeder_engine.py.

A parent is stored as a W+ latent: one 512-number vector per synthesis layer. Early layers decide the
composition, middle layers the shapes, late layers colour and surface, so a child can take each of
these from a different parent.
"""
from __future__ import annotations

import math
import random
import re
from typing import Any

W_SIZE = 512
NUM_LAYERS = 14
LAYER_GROUPS = {"composition": (0, 4), "shapes": (4, 8), "colors": (8, NUM_LAYERS)}
TAKES = ("all", *LAYER_GROUPS)
MAX_PARENTS = 8
DEFAULT_VARIATION = 0.2
# With several parents every child gets its own proportions around the chosen shares.
SHARE_JITTER = 0.6
# Albums that are never offered as a gene.
BLOCKED_GENE_WORDS = ("NUDE", "EROS", "BALTHUS")
_ID = re.compile(r"[A-Za-z0-9_-]{1,160}")


def gene_allowed(gene_id: str) -> bool:
    return not any(word in gene_id.upper() for word in BLOCKED_GENE_WORDS)


def _vector(raw: Any) -> list[float]:
    if not isinstance(raw, list) or len(raw) != W_SIZE:
        raise ValueError("Neplatný vektor rodiče.")
    values = [float(value) for value in raw]
    if any(not math.isfinite(v) or abs(v) > 1000 for v in values):
        raise ValueError("Neplatný vektor rodiče.")
    return values


def parse_latent(raw: Any) -> dict[str, Any]:
    """Accept a W+ latent (layers x 512) or a flat 512-number z latent from the first Breeder version."""
    if isinstance(raw, list) and len(raw) == NUM_LAYERS and all(isinstance(row, list) for row in raw):
        return {"space": "w", "values": [_vector(row) for row in raw]}
    return {"space": "z", "values": _vector(raw)}


def _number(value: Any, low: float, high: float, message: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(message) from None
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(message)
    return number


def parse_request(payload: dict[str, Any]) -> dict[str, Any]:
    count = payload.get("count", 4)
    if type(count) is not int or count not in (1, 4):
        raise ValueError("Počet obrázků musí být 1 nebo 4.")
    variation = _number(payload.get("variation", DEFAULT_VARIATION), 0, 1, "Odchylka musí být mezi 0 a 1.")

    parents = payload.get("parents", [])
    if not isinstance(parents, list) or len(parents) > MAX_PARENTS:
        raise ValueError("Lze přidat nejvýše osm rodičů.")
    parsed_parents = []
    for parent in parents:
        if not isinstance(parent, dict) or "latent" not in parent:
            raise ValueError("Neplatný rodič.")
        take = parent.get("take", "all")
        if take not in TAKES:
            raise ValueError("Neplatná volba, co z rodiče převzít.")
        try:
            latent = parse_latent(parent["latent"])
        except TypeError:
            raise ValueError("Neplatná data rodiče.") from None
        weight = _number(parent.get("weight", 1), 0, 1, "Podíl rodiče musí být mezi 0 a 1.")
        parsed_parents.append({"latent": latent, "weight": weight, "take": take})

    genes = payload.get("genes", [])
    if not isinstance(genes, list) or len(genes) > 41:
        raise ValueError("Neplatný seznam genů.")
    parsed_genes, seen = [], set()
    for gene in genes:
        if not isinstance(gene, dict) or not isinstance(gene.get("id"), str) or len(gene["id"]) > 200:
            raise ValueError("Neplatný gen.")
        if gene["id"] in seen or not gene_allowed(gene["id"]):
            raise ValueError("Tento gen nelze použít.")
        seen.add(gene["id"])
        strength = _number(gene.get("strength", 0), -2, 2, "Neplatná síla genu.")
        if strength:
            parsed_genes.append((gene["id"], strength))
    return {"count": count, "variation": variation, "parents": parsed_parents, "genes": parsed_genes}


def plan_mix(request: dict[str, Any], rng: random.Random | None = None) -> list[dict[str, list[tuple[int, float]]]]:
    """For each child and layer group: which parents supply it and in what proportion.

    An empty list means no parent supplies that group, so the child's own random image does.
    """
    rng = rng or random.SystemRandom()
    parents = request["parents"]
    plan = []
    for _ in range(request["count"]):
        # One factor per parent and child, so a child leans toward the same parent in every group.
        lean = [1 + rng.uniform(-SHARE_JITTER, SHARE_JITTER) for _ in parents]
        child = {}
        for group in LAYER_GROUPS:
            shares = [(index, parent["weight"] * lean[index]) for index, parent in enumerate(parents)
                      if parent["weight"] > 0 and parent["take"] in ("all", group)]
            total = sum(share for _, share in shares)
            child[group] = [(index, share / total) for index, share in shares]
        plan.append(child)
    return plan


def store_results(result, operation, outputs_dir, recipe=None):
    """Save images beside the other outputs and keep their latents server-side.

    Nothing is added to the Library: the user saves the images worth keeping.
    """
    import json
    from app_runtime.server import persist_generated_images
    images = [result] if operation == "project" else result["images"]
    meta = {"model_id": "breeder", "generation_type": "breeder", "operation": operation, "recipe": recipe or {}}
    payload = {"meta": meta,
               "images": [{"image_base64": image["image"], "format": "png", "width": 256, "height": 256} for image in images]}
    saved = persist_generated_images(payload)
    latents = outputs_dir / "breeder_latents"
    latents.mkdir(parents=True, exist_ok=True)
    for item, image in zip(saved, images):
        (latents / (item["id"] + ".json")).write_text(json.dumps(image["latent"]))
    return saved[0] if operation == "project" else {"images": saved}


def load_parent_latent(outputs_dir, image_id):
    import json
    if not isinstance(image_id, str) or not _ID.fullmatch(image_id):
        raise ValueError("Neplatný rodičovský obrázek.")
    try:
        return json.loads((outputs_dir / "breeder_latents" / (image_id + ".json")).read_text())
    except (OSError, ValueError) as exc:
        raise ValueError("Rodičovský obrázek už není dostupný. Odeber ho a přidej znovu.") from exc
