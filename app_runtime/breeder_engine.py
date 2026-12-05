"""GPU maths of the Breeder. Imports torch, so only the Breeder worker may import it."""
from __future__ import annotations

import base64
import io
import json
import pickle
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageOps

from app_runtime.breeder import LAYER_GROUPS, NUM_LAYERS, gene_allowed, parse_request, plan_mix

CHECKPOINT = "/results/gan256/00009-dataset-paper256-kimg200-noaug-resumecustom/network-snapshot-000200.pkl"
GENES = "/results/gan256/genes/genes.json"
# Truncation of freshly drawn images: a little under 1 drops the most broken outliers and keeps variety.
RANDOM_PSI = 0.9
# Length of a gene step at strength 1, in standard deviations of W (a whole random image is about 22).
GENE_STEP = 7.0
PROJECT_STEPS = 500


class Engine:
    def __init__(self, checkpoint: str = CHECKPOINT, genes: str = GENES):
        if "/opt/stylegan2-ada" not in sys.path:
            sys.path.insert(0, "/opt/stylegan2-ada")
        with open(checkpoint, "rb") as handle:
            networks = pickle.load(handle)
        self.G = networks["G_ema"].eval().requires_grad_(False).cuda()
        self.D = networks["D"].eval().requires_grad_(False).cuda()
        if self.G.num_ws != NUM_LAYERS:
            raise RuntimeError(f"Unexpected generator: {self.G.num_ws} layers")
        seeded = torch.Generator(device="cuda").manual_seed(20261201)
        z = torch.randn((4000, 512), generator=seeded, device="cuda")
        with torch.no_grad():
            samples = self.G.mapping(z, None)[:, 0]
        self.w_avg = samples.mean(0)
        self.w_std = (samples - self.w_avg).std(0).clamp_min(1e-4)
        self.genes = self._load_genes(Path(genes), z[:1000], samples[:1000])

    @torch.no_grad()
    def _load_genes(self, path, z, w):
        """Carry the stored z-space album directions into W, using only the model itself."""
        if not path.exists():
            return {}
        result = {}
        for gene in json.loads(path.read_text())["genes"]:
            if not gene_allowed(gene["id"]):
                continue
            direction = torch.tensor(gene["direction"], dtype=torch.float32, device="cuda")
            delta = (self.G.mapping(z + direction, None)[:, 0] - w).mean(0)
            length = (delta / self.w_std).norm()
            if torch.isfinite(length) and length > 1e-6:
                result[gene["id"]] = delta * (GENE_STEP / length)
        return result

    @torch.no_grad()
    def to_w(self, latent):
        values = torch.tensor(latent["values"], dtype=torch.float32, device="cuda")
        if latent["space"] == "w":
            return values
        return self.G.mapping(values[None], None)[0]

    def render(self, ws):
        return self.G.synthesis(ws, noise_mode="const", force_fp32=True)

    @staticmethod
    def encode(image, latent):
        pixels = (image.permute(1, 2, 0) * 127.5 + 128).clamp(0, 255).to(torch.uint8).cpu().numpy()
        buffer = io.BytesIO()
        Image.fromarray(pixels, "RGB").save(buffer, format="PNG")
        rows = [[round(value, 5) for value in row] for row in latent.cpu().tolist()]
        return {"latent": rows, "image": base64.b64encode(buffer.getvalue()).decode("ascii")}

    @torch.no_grad()
    def generate(self, payload, seed=None):
        request = parse_request(payload)
        missing = [gene for gene, _ in request["genes"] if gene not in self.genes]
        if missing:
            raise ValueError("Neznámý gen.")
        random_source = torch.Generator(device="cuda")
        if seed is None:
            random_source.seed()
        else:
            random_source.manual_seed(seed)
        z = torch.randn((request["count"], 512), generator=random_source, device="cuda")
        fresh = self.G.mapping(z, None, truncation_psi=RANDOM_PSI)
        parents = [self.to_w(parent["latent"]) for parent in request["parents"]]
        children = fresh.clone()
        for child, groups in zip(children, plan_mix(request)):
            for name, shares in groups.items():
                if not shares:
                    continue
                low, high = LAYER_GROUPS[name]
                mixed = sum(parents[index][low:high] * share for index, share in shares)
                child[low:high] = torch.lerp(mixed, child[low:high], request["variation"])
        for gene, strength in request["genes"]:
            children = children + strength * self.genes[gene]
        images = self.render(children)
        return {"images": [self.encode(image, latent) for image, latent in zip(images, children)]}

    def _features(self, image):
        x, rgb, features = None, image, []
        for resolution in self.D.block_resolutions[:5]:
            x, rgb = getattr(self.D, f"b{resolution}")(x, rgb, force_fp32=True)
            features.append(x / (x.square().sum(1, keepdim=True).sqrt() + 1e-6))
        return features

    def project(self, picture: Image.Image, steps: int = PROJECT_STEPS):
        """Find the W+ latent whose image is closest to the picture (centre square crop).

        Compared at several sizes (layout and colour) and through the discriminator's features
        (strokes and edges). A weak pull toward the average keeps the latent usable for breeding.
        """
        picture = ImageOps.fit(picture, (256, 256), method=Image.Resampling.LANCZOS)
        array = np.asarray(picture, dtype=np.float32) / 127.5 - 1
        target = torch.tensor(array, device="cuda").permute(2, 0, 1)[None]
        with torch.no_grad():
            target_features = self._features(target)
        latent = self.w_avg.repeat(1, NUM_LAYERS, 1).clone().requires_grad_(True)
        optimizer = torch.optim.Adam([latent], lr=0.05)
        for step in range(steps):
            progress = step / steps
            optimizer.param_groups[0]["lr"] = 0.05 * min(1.0, (step + 1) / 25) * min(1.0, (1 - progress) / 0.25)
            optimizer.zero_grad(set_to_none=True)
            image = self.render(latent)
            pixels = sum(F.mse_loss(F.adaptive_avg_pool2d(image, side), F.adaptive_avg_pool2d(target, side))
                         for side in (8, 16, 32, 64, 128))
            features = sum((a - b).square().sum(1).mean()
                           for a, b in zip(self._features(image), target_features)) / len(target_features)
            pull = ((latent - self.w_avg) / self.w_std).square().mean()
            (pixels + 0.15 * features + 0.005 * pull).backward()
            optimizer.step()
        with torch.no_grad():
            final = self.render(latent)
        return self.encode(final[0], latent[0].detach())
