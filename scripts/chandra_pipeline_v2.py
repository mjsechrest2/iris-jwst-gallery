"""Upgraded Chandra Museum Pipeline v2.2.

Features added over v1:
- Gentle concurrent downloader with HTTP 503 exponential backoff & disk cache
- Automatic press-border detection & synchronized crop across aligned layer sets
- Ambient background pedestal subtraction for vintage tinted TIFs
- FFT phase-correlation alignment verifier & automated FOV mismatch guard
- Bright-core sparse-canvas detector (`suggest_core_crop`) for tiny-knot X-ray cores
- Automatic red/cyan anaglyph + mastered 5x5 QA contact sheet generators
- Safe dynamic index.html count-sync (never corrupts sibling observatory arrays or exposure strings)
"""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Sequence

import numpy as np
import requests
from PIL import Image, ImageDraw

Image.MAX_IMAGE_PIXELS = None

HDR = {"User-Agent": "IRIS-Ouranos-Museum/2.0 (educational archive)"}


def fetch_page_tifs(slug: str, timeout: int = 15) -> list[str]:
    """Return sorted TIF filenames linked on index or more.html of a CXC release."""
    base = f"https://chandra.harvard.edu/photo/{slug}/"
    found: set[str] = set()
    for sub in ("", "more.html"):
        for attempt in range(2):
            try:
                r = requests.get(base + sub, headers=HDR, timeout=timeout)
                if r.status_code == 503:
                    time.sleep(1.5 + attempt * 1.5)
                    continue
                if r.status_code == 200:
                    for t in re.findall(r'href="([^"]+\.tif)"', r.text, re.I):
                        if not t.startswith("http"):
                            t = ("https://chandra.harvard.edu" + t) if t.startswith("/") else (base + t)
                        if f"/{slug}/" in t:
                            found.add(t.split("/")[-1])
                break
            except Exception:
                if attempt == 0:
                    time.sleep(1.0)
    return sorted(found)


def fetch_fast_facts(slug: str, timeout: int = 20) -> dict:
    """Extract clean NASA/CXC Fast Facts text from a release page."""
    url = f"https://chandra.harvard.edu/photo/{slug}/"
    out = {"slug": slug, "url": url}
    try:
        r = requests.get(url, headers=HDR, timeout=timeout)
        if r.status_code != 200:
            out["status"] = r.status_code
            return out
        html = r.text
        clean = re.sub(r"<script.*?</script>|<style.*?</style>|<!--.*?-->", " ", html, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", "\n", clean)
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
        lines = [ln for ln in lines if ln and ln != "&nbsp;"]
        joined = "\n".join(lines)
        mt = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
        out["title"] = re.sub(r"\s+", " ", mt.group(1)).strip() if mt else ""
        idx = joined.find("Fast Facts")
        if idx < 0:
            idx = joined.find("Release Date")
        out["ff_block"] = joined[max(0, idx - 40) : idx + 1800] if idx >= 0 else joined[-2000:]
    except Exception as e:
        out["error"] = str(e)
    return out


def download_tif(url: str, dest: Path, retries: int = 3) -> tuple[str, int]:
    """Download a single uncompressed TIF with HTTP 503 backoff and atomic rename."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 10000:
        return "cached", dest.stat().st_size
    for attempt in range(retries):
        try:
            with requests.get(url, headers=HDR, stream=True, timeout=60) as r:
                if r.status_code == 503:
                    time.sleep(2.0 + attempt * 2.5)
                    continue
                if r.status_code != 200:
                    return f"http-{r.status_code}", 0
                tmp = dest.with_suffix(".part")
                total = 0
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(262144):
                        if chunk:
                            f.write(chunk)
                            total += len(chunk)
                tmp.replace(dest)
                return "ok", total
        except Exception as e:
            if attempt == retries - 1:
                return f"err:{e}", 0
            time.sleep(1.5 + attempt)
    return "failed", 0


def detect_white_border(arr: np.ndarray, max_px: int = 40, thresh: float = 140.0) -> tuple[int, int, int, int]:
    """Return safe (left, top, right, bottom) crop box stripping outer white/light press borders."""
    h, w = arr.shape[:2]
    gray = arr.mean(axis=2) if arr.ndim == 3 else arr
    top = 0
    while top < min(max_px, h // 8) and gray[top].mean() > thresh:
        top += 1
    bot = h
    while bot > h - min(max_px, h // 8) and gray[bot - 1].mean() > thresh:
        bot -= 1
    lft = 0
    while lft < min(max_px, w // 8) and gray[:, lft].mean() > thresh:
        lft += 1
    rgt = w
    while rgt > w - min(max_px, w // 8) and gray[:, rgt - 1].mean() > thresh:
        rgt -= 1
    # Add small inset only if an actual border was detected
    if top > 0 or bot < h or lft > 0 or rgt < w:
        top = min(top + 4, h // 4)
        bot = max(bot - 4, 3 * h // 4)
        lft = min(lft + 4, w // 4)
        rgt = max(rgt - 4, 3 * w // 4)
    return lft, top, rgt, bot


def trim_border_if_needed(src: Path, dst: Path) -> bool:
    """Copy or hardlink `src` -> `dst`, auto-trimming white press frame borders when found."""
    import os, shutil

    with Image.open(src) as im:
        rgb = im.convert("RGB")
        arr = np.asarray(rgb)
        lft, top, rgt, bot = detect_white_border(arr)
        w, h = rgb.size
        if (lft, top, rgt, bot) != (0, 0, w, h):
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                dst.unlink()
            rgb.crop((lft, top, rgt, bot)).save(dst)
            return True
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)
    return False


def phase_align_score(path_a: Path, path_b: Path, size: int = 256) -> dict:
    """Estimate normalized FFT phase-correlation offset (dx, dy) & peak sharpness."""
    a = np.asarray(Image.open(path_a).convert("L").resize((size, size), Image.BILINEAR), dtype=np.float32)
    b = np.asarray(Image.open(path_b).convert("L").resize((size, size), Image.BILINEAR), dtype=np.float32)
    a -= a.mean()
    b -= b.mean()
    fa = np.fft.fft2(a)
    fb = np.fft.fft2(b)
    cc = np.fft.ifft2((fa * np.conj(fb)) / (np.abs(fa * np.conj(fb)) + 1e-6)).real
    y, x = np.unravel_index(np.argmax(cc), cc.shape)
    if y > size // 2:
        y -= size
    if x > size // 2:
        x -= size
    peak = float(cc.max())
    # Also compute simple Pearson r on luminance
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    corr = float((a * b).sum() / denom) if denom > 1e-6 else 0.0
    return {"dx": int(x), "dy": int(y), "peak": round(peak, 4), "corr": round(corr, 4)}


def build_anaglyph_sheet(pairs: Sequence[tuple[str, Path, Path]], out_path: Path, cell: int = 280, cols: int = 4) -> None:
    """Render a red/cyan anaglyph contact sheet (R=base, C=overlay) for fast human alignment QA."""
    rows = (len(pairs) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * cell, rows * (cell + 22)), (10, 12, 16))
    draw = ImageDraw.Draw(canvas)
    for i, (label, p1, p2) in enumerate(pairs):
        im1 = Image.open(p1).convert("RGB")
        im1.thumbnail((cell - 6, cell - 6))
        im2 = Image.open(p2).convert("RGB").resize(im1.size, Image.BILINEAR)
        l1 = np.asarray(im1, dtype=np.float32).mean(axis=2)
        l2 = np.asarray(im2, dtype=np.float32).mean(axis=2)
        l1 = l1 / max(float(l1.max()), 1e-5) * 255.0
        l2 = l2 / max(float(l2.max()), 1e-5) * 255.0
        ov = Image.fromarray(np.stack([l1, l2, l2], axis=2).clip(0, 255).astype(np.uint8))
        r, c = divmod(i, cols)
        x, y = c * cell, r * (cell + 22)
        canvas.paste(ov, (x + 3, y + 19))
        draw.text((x + 6, y + 3), label[:32], fill=(250, 230, 140))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, quality=88)


def build_gallery_sheet(plates: Sequence[dict], repo_dir: Path, out_path: Path, cell: int = 310, cols: int = 5) -> None:
    """Render a mastered plates QA contact sheet."""
    rows = (len(plates) + cols - 1) // cols
    canvas = Image.new("RGB", (cols * cell, rows * (cell + 24)), (8, 10, 14))
    draw = ImageDraw.Draw(canvas)
    for i, p in enumerate(plates):
        r, c = divmod(i, cols)
        x, y = c * cell, r * (cell + 24)
        im = Image.open(repo_dir / p["img"]).convert("RGB")
        im.thumbnail((cell - 8, cell - 8))
        canvas.paste(im, (x + (cell - im.width) // 2, y + 20 + (cell - im.height) // 2))
        draw.text((x + 6, y + 4), f"{p['plate']} {p['short_name']}"[:32], fill=(245, 224, 150))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, quality=90)


def clean_bg_pedestal(src: Path, dst: Path, pct: float = 30.0, min_rgb: float = 18.0) -> tuple[bool, list[float]]:
    """Subtract ambient color pedestal from vintage TIFs when background median exceeds min_rgb."""
    with Image.open(src) as im:
        arr = np.asarray(im.convert("RGB"), dtype=np.float32)
    med = np.percentile(arr, pct, axis=(0, 1))
    if float(med.max()) < min_rgb:
        return False, [round(float(x), 1) for x in med]
    cleaned = np.clip((arr - med) * (255.0 / np.maximum(255.0 - med, 1.0)), 0, 255).astype(np.uint8)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    Image.fromarray(cleaned).save(dst)
    return True, [round(float(x), 1) for x in med]


def extract_all_fast_facts(slug: str, timeout: int = 20) -> list[str]:
    """Return every 'Fast Facts' block from a single or multi-object Chandra release page."""
    url = f"https://chandra.harvard.edu/photo/{slug}/"
    try:
        r = requests.get(url, headers=HDR, timeout=timeout)
        if r.status_code != 200:
            return []
        clean = re.sub(r"<script.*?</script>|<style.*?</style>|<!--.*?-->", " ", r.text, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", "\n", clean)
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines() if ln.strip() and ln.strip() != "&nbsp;"]
        joined = "\n".join(lines)
        blocks = []
        idx = joined.find("Fast Facts")
        while idx >= 0:
            nxt = joined.find("Fast Facts", idx + 20)
            end = min(nxt, idx + 1400) if nxt >= 0 else idx + 1400
            blocks.append(joined[idx:end].replace("\n", " | "))
            idx = nxt
        return blocks
    except Exception:
        return []


def audit_layer_pair(path_a: Path, path_b: Path, min_peak: float = 0.08, max_ar_diff: float = 0.05) -> dict:
    """Guard against stacking mismatched-FOV or different-aspect-ratio layers by default."""
    with Image.open(path_a) as ia, Image.open(path_b) as ib:
        wa, ha = ia.size
        wb, hb = ib.size
    ar_a, ar_b = wa / max(ha, 1), wb / max(hb, 1)
    ar_diff = abs(ar_a - ar_b) / max(ar_a, ar_b, 1e-6)
    score = phase_align_score(path_a, path_b)
    aligned = (ar_diff <= max_ar_diff) and (abs(score["dx"]) <= 2) and (abs(score["dy"]) <= 2) and (score["peak"] >= min_peak)
    return {
        "size_a": (wa, ha),
        "size_b": (wb, hb),
        "ar_diff": round(ar_diff, 4),
        **score,
        "aligned_ok": aligned,
    }


def suggest_core_crop(src: Path, thr: int = 40, min_fill: float = 0.30, pad_frac: float = 0.45) -> dict:
    """Detect sparse black-canvas X-ray TIFs and suggest a centered square core crop box."""
    with Image.open(src) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        arr = np.asarray(rgb)
    lum = arr.max(axis=2)
    ys, xs = np.where(lum > thr)
    if len(xs) < 200:
        return {"sparse": False, "size": (w, h), "fill": 1.0}
    x0, x1 = int(np.percentile(xs, 0.5)), int(np.percentile(xs, 99.5))
    y0, y1 = int(np.percentile(ys, 0.5)), int(np.percentile(ys, 99.5))
    span_w, span_h = max(x1 - x0, 1), max(y1 - y0, 1)
    fill = max(span_w / max(w, 1), span_h / max(h, 1))
    if fill >= min_fill:
        return {"sparse": False, "size": (w, h), "fill": round(fill, 3), "bbox": (x0, y0, x1, y1)}
    side = int(max(span_w, span_h) * (1.0 + 2.0 * pad_frac))
    side = max(side, 600)
    side = min(side, min(w, h))
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    lft = max(0, min(cx - side // 2, w - side))
    top = max(0, min(cy - side // 2, h - side))
    return {
        "sparse": True,
        "size": (w, h),
        "fill": round(fill, 3),
        "bbox": (x0, y0, x1, y1),
        "crop": (lft, top, lft + side, top + side),
        "crop_size": side,
        "scale_frac": round(side / max(w, h), 4),
    }


def sync_index_counts(idx_path: Path, new_ch: int) -> tuple[int, int, int, int]:
    """Safely sync Chandra count and global live total across index.html without touching sibling arrays."""
    html = idx_path.read_text(encoding="utf-8")
    m_ch = re.search(r'id="portalChandraCount"[^>]*>([\d,]+)\s+Plates<', html)
    m_tot = re.search(r'(v\d+\.\d+)\s*·\s*([\d,]+)\s*Total', html)
    assert m_ch and m_tot, "Could not locate portalChandraCount or vX.Y Total badge in index.html"
    ver = m_tot.group(1)
    old_ch = int(m_ch.group(1).replace(",", ""))
    old_tot = int(m_tot.group(2).replace(",", ""))
    delta = new_ch - old_ch
    new_tot = old_tot + delta
    old_ch_s, new_ch_s = f"{old_ch:,}", f"{new_ch:,}"
    old_tot_s, new_tot_s = f"{old_tot:,}", f"{new_tot:,}"

    repls = [
        (f"({old_tot_s} Plates)", f"({new_tot_s} Plates)"),
        (f"of {old_tot_s} calibrated", f"of {new_tot_s} calibrated"),
        (f'content="{old_tot_s} calibrated', f'content="{new_tot_s} calibrated'),
        (f"{ver} · {old_tot_s} Total", f"{ver} · {new_tot_s} Total"),
        (f"{old_tot_s} live plates across 10 collections", f"{new_tot_s} live plates across 10 collections"),
        (f"{old_tot_s} live plates across 9 tabs", f"{new_tot_s} live plates across 10 collections"),
        (f"({old_tot_s} live ·", f"({new_tot_s} live ·"),
        (f"{old_tot_s} in JSON", f"{new_tot_s} in JSON"),
        (f"Chandra ({old_ch_s})", f"Chandra ({new_ch_s})"),
        (f"Chandra X-Ray ({old_ch_s})", f"Chandra X-Ray ({new_ch_s})"),
        (f"(Chandra, {old_ch_s})", f"(Chandra, {new_ch_s})"),
        (f"(Chandra X-Ray, {old_ch_s})", f"(Chandra X-Ray, {new_ch_s})"),
        (f'id="portalChandraCount">{old_ch_s} Plates<', f'id="portalChandraCount">{new_ch_s} Plates<'),
        (f'id="chandraTabCount">{old_ch_s} Plates<', f'id="chandraTabCount">{new_ch_s} Plates<'),
        (f'id="chandraStatCount">{old_ch_s} CXC<', f'id="chandraStatCount">{new_ch_s} CXC<'),
    ]
    for a, b in repls:
        if a in html:
            html = html.replace(a, b)
    idx_path.write_text(html, encoding="utf-8")
    return old_ch, new_ch, old_tot, new_tot
