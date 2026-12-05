"""Estimate album directions by relating CLIP image embeddings to StyleGAN latents."""
import modal

app = modal.App("mulen-breeder-genes")
image = (modal.Image.from_registry("nvidia/cuda:11.8.0-devel-ubuntu22.04", add_python="3.11")
    .apt_install("git", "build-essential")
    .pip_install("torch==2.0.1", "torchvision==0.15.2", "numpy<2", "pillow", "click", "requests", "tqdm", "ninja", "imageio", "imageio-ffmpeg", "psutil", "scipy", "transformers==4.44.2")
    .run_commands("git clone https://github.com/NVlabs/stylegan2-ada-pytorch.git /opt/stylegan2-ada"))
data = modal.Volume.from_name("mulen-training-data")
results = modal.Volume.from_name("mulen-training-results")

@app.function(image=image, gpu=["L4", "A10", "A100-40GB"], timeout=7200, memory=16384,
              volumes={"/data": data, "/results": results})
def prepare():
    import base64
    import io
    import json
    import pickle
    import sys
    import zipfile
    from collections import Counter
    from pathlib import Path
    import numpy as np
    import torch
    from PIL import Image, ImageOps
    from transformers import CLIPModel, CLIPProcessor

    sys.path.insert(0, "/opt/stylegan2-ada")
    torch.set_grad_enabled(False)
    checkpoint = "/results/gan256/00009-dataset-paper256-kimg200-noaug-resumecustom/network-snapshot-000200.pkl"
    with open(checkpoint, "rb") as handle:
        generator = pickle.load(handle)["G_ema"].eval().requires_grad_(False).cuda()
    clip = CLIPModel.from_pretrained("openai/clip-vit-base-patch32").eval().cuda()
    processor = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")
    index = json.loads(Path('/data/gan256/index.json').read_text())
    album_names = sorted({album for row in index.values() for album in row['albums']})
    sums = {album: np.zeros(512, dtype=np.float64) for album in album_names}
    counts = Counter()
    thumbnails = {}
    global_sum = np.zeros(512, dtype=np.float64)
    total = 0

    def features(images):
        batch = processor(images=images, return_tensors='pt')['pixel_values'].cuda()
        values = clip.get_image_features(pixel_values=batch).float()
        return torch.nn.functional.normalize(values, dim=1).cpu().numpy()

    names = list(index)
    with zipfile.ZipFile('/data/gan256/dataset.zip') as archive:
        for start in range(0, len(names), 32):
            batch_names = names[start:start + 32]
            images = []
            for name in batch_names:
                with Image.open(io.BytesIO(archive.read(name))) as source:
                    images.append(source.convert('RGB'))
            embeddings = features(images)
            for name, picture, embedding in zip(batch_names, images, embeddings):
                global_sum += embedding
                total += 1
                for album in index[name]['albums']:
                    sums[album] += embedding
                    counts[album] += 1
                    if album not in thumbnails:
                        thumb = ImageOps.fit(picture, (128, 128), method=Image.Resampling.LANCZOS)
                        buffer = io.BytesIO()
                        thumb.save(buffer, format='JPEG', quality=82)
                        thumbnails[album] = base64.b64encode(buffer.getvalue()).decode('ascii')
            if start % 640 == 0:
                print(f'Album images {start}/{len(names)}', flush=True)
    del index
    generator_seeds = np.random.RandomState(20261201)
    latents, generated_features = [], []
    for start in range(0, 2048, 16):
        z = generator_seeds.randn(16, 512).astype(np.float32)
        images = generator(torch.from_numpy(z).cuda(), None, truncation_psi=1, noise_mode='const')
        pixels = (images.permute(0, 2, 3, 1) * 127.5 + 128).clamp(0, 255).to(torch.uint8).cpu().numpy()
        generated_features.append(features([Image.fromarray(row, 'RGB') for row in pixels]))
        latents.append(z)
        if start % 256 == 0:
            print(f'Generated reference images {start}/2048', flush=True)
    latents = np.concatenate(latents)
    embeddings = np.concatenate(generated_features)
    output = []
    for album in album_names:
        other_count = total - counts[album]
        if counts[album] < 2 or other_count < 2:
            continue
        direction = sums[album] / counts[album] - (global_sum - sums[album]) / other_count
        scores = embeddings @ direction
        scores -= scores.mean()
        vector = (latents.T @ scores) / len(scores)
        rms = float(np.sqrt(np.mean(vector ** 2)))
        if not np.isfinite(rms) or rms < 1e-8:
            continue
        vector = vector / rms
        output.append({'id': album, 'name': album.split('/')[-1], 'album': album,
                       'count': counts[album], 'thumbnail': thumbnails[album],
                       'direction': vector.astype(np.float32).tolist()})
    target = Path('/results/gan256/genes')
    target.mkdir(parents=True, exist_ok=True)
    temporary = target / 'genes.tmp'
    temporary.write_text(json.dumps({'version': 1, 'sample_count': 2048, 'genes': output}, ensure_ascii=False))
    temporary.replace(target / 'genes.json')
    results.commit()
    print(f'Saved {len(output)} album directions', flush=True)

@app.local_entrypoint()
def main():
    prepare.remote()
