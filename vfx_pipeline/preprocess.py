"""Deterministic visual pre-processor (0 LLM tokens).

Downscales static references to optimal VLM tile size (max 768px),
packs animated/multi-frame references into a single 2x2 temporal contact sheet,
and extracts a dominant color palette + blend-mode heuristic using numpy K-Means.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageSequence

VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".avi"}


@dataclass(frozen=True)
class VisualPreprocessResult:
    processed_image_path: str
    width: int
    height: int
    is_temporal_grid: bool
    extracted_palette_hex: List[str]
    estimated_blend: str
    peak_luminance_ratio: float
    dominant_aspect_hint: str

    def to_compact_prompt_dict(self) -> dict:
        return asdict(self)


def _rgb_to_hex(rgb: np.ndarray) -> str:
    r, g, b = (int(np.clip(round(x), 0, 255)) for x in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _extract_palette_and_luminance(
    image: Image.Image, k: int = 4, max_samples: int = 4096, seed: int = 42
) -> Tuple[List[str], float, str]:
    """Extracts dominant bright/mid/edge palette and blend-mode hint via numpy K-Means."""
    rgb_img = image.convert("RGBA")
    arr = np.asarray(rgb_img, dtype=np.float32)

    # Filter out near-transparent or pure black background pixels so VFX colors dominate
    rgb = arr[..., :3]
    alpha = arr[..., 3]
    luma = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]

    fg_mask = (alpha > 16) & (luma > 18.0)
    fg_pixels = rgb[fg_mask]

    if len(fg_pixels) < k:
        fg_pixels = rgb.reshape(-1, 3)

    if len(fg_pixels) > max_samples:
        rng = np.random.default_rng(seed)
        idx = rng.choice(len(fg_pixels), size=max_samples, replace=False)
        samples = fg_pixels[idx]
    else:
        samples = fg_pixels

    # Deterministic K-Means initialization via luminance quantiles
    sample_luma = 0.2126 * samples[:, 0] + 0.7152 * samples[:, 1] + 0.0722 * samples[:, 2]
    quantiles = np.linspace(0.95, 0.15, k)
    centroids = np.array(
        [samples[np.argmin(np.abs(sample_luma - np.quantile(sample_luma, q)))] for q in quantiles],
        dtype=np.float32,
    )

    for _ in range(12):
        dists = np.sum((samples[:, None, :] - centroids[None, :, :]) ** 2, axis=2)
        labels = np.argmin(dists, axis=1)
        new_centroids = centroids.copy()
        for ci in range(k):
            cluster = samples[labels == ci]
            if len(cluster) > 0:
                new_centroids[ci] = cluster.mean(axis=0)
        if np.allclose(new_centroids, centroids, atol=0.5):
            break
        centroids = new_centroids

    # Sort brightest-to-darkest (core -> mid -> outer fade)
    centroid_luma = (
        0.2126 * centroids[:, 0] + 0.7152 * centroids[:, 1] + 0.0722 * centroids[:, 2]
    )
    order = np.argsort(-centroid_luma)
    sorted_hex: List[str] = []
    for c in centroids[order]:
        h = _rgb_to_hex(c)
        if h not in sorted_hex:
            sorted_hex.append(h)

    # Estimate Additive vs AlphaBlend from foreground luminance distribution + border darkness
    border = np.concatenate([luma[0, :], luma[-1, :], luma[:, 0], luma[:, -1]])
    dark_bg = float(np.mean(border < 28.0)) > 0.7
    high_luma_ratio = float(np.mean(sample_luma > 180.0)) if len(sample_luma) else 0.0

    if dark_bg and high_luma_ratio >= 0.18:
        blend = "Additive (dark background + bright emissive core)"
    elif high_luma_ratio < 0.08:
        blend = "AlphaBlend (soft/smoke low-peak luminance)"
    else:
        blend = "Additive or AlphaBlend (mixed core & smoke)"

    return sorted_hex[:3] or ["#FFFFFF", "#FF8000", "#330800"], round(high_luma_ratio, 3), blend


def _resize_fit(img: Image.Image, max_edge: int) -> Image.Image:
    w, h = img.size
    if max(w, h) <= max_edge:
        return img
    scale = max_edge / float(max(w, h))
    new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
    return img.resize(new_size, Image.Resampling.LANCZOS)


def _aspect_hint(w: int, h: int) -> str:
    ratio = w / max(1.0, float(h))
    if ratio > 1.35:
        return "horizontal_wide"
    if ratio < 0.74:
        return "vertical_tall"
    return "1:1_radial"


def _build_2x2_grid(frames: Sequence[Image.Image], tile_size: int = 384) -> Image.Image:
    """Packs 4 keyframes into a single 768x768 2x2 contact sheet with T0..T3 markers."""
    canvas = Image.new("RGB", (tile_size * 2, tile_size * 2), (18, 18, 22))
    draw = ImageDraw.Draw(canvas)
    positions = [(0, 0), (tile_size, 0), (0, tile_size), (tile_size, tile_size)]
    labels = ["T0_spawn", "T1_peak", "T2_sustain", "T3_fade"]

    for i in range(4):
        src = frames[min(i, len(frames) - 1)].convert("RGB")
        fitted = _resize_fit(src, tile_size)
        px, py = positions[i]
        ox = px + (tile_size - fitted.width) // 2
        oy = py + (tile_size - fitted.height) // 2
        canvas.paste(fitted, (ox, oy))
        draw.rectangle([px + 4, py + 4, px + 76, py + 20], fill=(0, 0, 0))
        draw.text((px + 8, py + 6), labels[i], fill=(240, 240, 240))

    return canvas


def download_reference_url(
    url: str,
    output_dir: str | Path,
) -> Tuple[Path, Optional[str]]:
    """Downloads low-res video stream via yt-dlp without audio and fetches video title."""
    yt_dlp = shutil.which("yt-dlp")
    if not yt_dlp:
        raise RuntimeError(
            "yt-dlp is required to process video URLs. Install yt-dlp or provide a local clip."
        )
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    title_proc = subprocess.run(
        [yt_dlp, "--no-playlist", "--get-title", url],
        capture_output=True,
        text=True,
        timeout=30,
    )
    title = title_proc.stdout.strip() if title_proc.returncode == 0 else None

    out_tpl = str(out_dir / "url_ref.%(ext)s")
    dl_proc = subprocess.run(
        [
            yt_dlp,
            "--no-playlist",
            "-f",
            "bestvideo[height<=480]/worstvideo/best[height<=480]/best",
            "--max-filesize",
            "25M",
            "-o",
            out_tpl,
            url,
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    if dl_proc.returncode != 0:
        raise RuntimeError(f"yt-dlp failed: {dl_proc.stderr.strip()}")

    downloaded = sorted(out_dir.glob("url_ref.*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not downloaded:
        raise RuntimeError("yt-dlp completed but no video file was written")
    return downloaded[0], title


def sample_video_keyframes(
    video_path: Path,
    tile_size: int = 384,
    fps: int = 4,
) -> List[Image.Image]:
    """Extracts 4 chronological keyframes covering the strongest active VFX burst."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required to sample keyframes from video files.")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(video_path),
                "-vf",
                f"fps={fps},scale={tile_size}:-1",
                str(tmp_dir / "f_%04d.png"),
            ],
            capture_output=True,
            check=True,
            timeout=60,
        )
        frame_files = sorted(tmp_dir.glob("f_*.png"))
        if not frame_files:
            raise RuntimeError(f"No frames extracted from {video_path}")

        arrs = [np.asarray(Image.open(f).convert("RGB"), dtype=np.float32) for f in frame_files]
        if len(arrs) <= 4:
            return [Image.open(f).copy() for f in frame_files]

        bg = np.median(np.stack(arrs, axis=0), axis=0)
        fg_energy = [float(np.mean(np.abs(a - bg))) for a in arrs]
        peak = int(np.argmax(fg_energy))
        thresh = 0.25 * fg_energy[peak]

        cluster = [peak]
        for i in range(peak - 1, -1, -1):
            if fg_energy[i] >= thresh:
                cluster.insert(0, i)
            else:
                break
        for i in range(peak + 1, len(arrs)):
            if fg_energy[i] >= thresh:
                cluster.append(i)
            else:
                break

        if len(cluster) < 4:
            start = max(0, peak - 1)
            end = min(len(arrs) - 1, start + 3)
            picks = list(range(start, end + 1))
        else:
            picks = [
                cluster[min(len(cluster) - 1, int(round(q * (len(cluster) - 1))))]
                for q in (0.0, 0.33, 0.66, 1.0)
            ]
        return [Image.open(frame_files[i]).copy() for i in picks]


def preprocess_reference(
    input_paths: Sequence[str | Path],
    output_dir: str | Path,
    max_edge: int = 768,
) -> VisualPreprocessResult:
    """Processes an image, video, animated GIF/WebP, or keyframe sequence into a single VLM-ready PNG."""
    if not input_paths:
        raise ValueError("At least one reference path is required")

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    first_path = Path(input_paths[0])

    frames: List[Image.Image] = []
    if len(input_paths) == 1 and first_path.suffix.lower() in VIDEO_EXTS:
        frames = sample_video_keyframes(first_path, tile_size=max_edge // 2)
    elif len(input_paths) == 1:
        with Image.open(first_path) as im:
            n_frames = getattr(im, "n_frames", 1)
            if n_frames > 1:
                indices = [
                    min(n_frames - 1, max(0, int(round(frac * (n_frames - 1)))))
                    for frac in (0.05, 0.30, 0.60, 0.90)
                ]
                all_frames = [f.copy() for f in ImageSequence.Iterator(im)]
                frames = [all_frames[i] for i in indices]
            else:
                frames = [im.copy()]
    else:
        picks = [0, len(input_paths) // 3, (2 * len(input_paths)) // 3, len(input_paths) - 1]
        for idx in picks:
            with Image.open(input_paths[idx]) as im:
                frames.append(im.copy())

    is_grid = len(frames) > 1
    if is_grid:
        final_img = _build_2x2_grid(frames, tile_size=max_edge // 2)
        out_name = f"{first_path.stem}_2x2.png"
        palette_source = frames[1]  # Peak frame gives cleanest emissive palette
    else:
        final_img = _resize_fit(frames[0], max_edge).convert("RGB")
        out_name = f"{first_path.stem}_norm.png"
        palette_source = frames[0]

    out_path = out_dir / out_name
    final_img.save(out_path, format="PNG", optimize=True)

    palette_hex, peak_ratio, blend_hint = _extract_palette_and_luminance(palette_source)
    return VisualPreprocessResult(
        processed_image_path=str(out_path),
        width=final_img.width,
        height=final_img.height,
        is_temporal_grid=is_grid,
        extracted_palette_hex=palette_hex,
        estimated_blend=blend_hint,
        peak_luminance_ratio=peak_ratio,
        dominant_aspect_hint=_aspect_hint(palette_source.width, palette_source.height),
    )
