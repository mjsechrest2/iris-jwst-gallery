#!/usr/bin/env python3
"""
OURANOS · IRIS — NASA/STScI-Style Roman WFI Chromatic Mastering Engine (v2.0)

Transforms raw calibrated 32-bit float Roman WFI Level-3 `_coadd.asdf` arrays
into press-release-grade LRGB composites featuring:
  1. Multi-band chromatic synthesis (3, 4, or 5+ WFI filters)
  2. Inverse-variance-weighted super-luminance channel
  3. 2D iterative sigma-clipped sky modeling & gradient flattening
  4. Automated hot-pixel rejection & saturated star-core artifact healing
  5. Dual-stage Generalized arcsinh + HDR highlight core roll-off
  6. Multi-scale local contrast / wavelet detail boost (midtone + bright core)
  7. Color-preserving LRGB chrominance transfer with SCNR & obsidian floor
"""

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.parse
import warnings

warnings.filterwarnings("ignore")

import asdf
import numpy as np
from PIL import Image
from scipy import ndimage

UA = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
S3_BASE = "https://stpubdata.s3.amazonaws.com/"
PAT = re.compile(r'_(\d+[pm]\d+x\d+y\d+)_(f\d{3})_coadd\.asdf$', re.I)

# STScI / IPAC-inspired 5-band smooth chromatic weight matrix (normalized per RGB output)
PALETTES = {
    "ipac_5band": {
        "F062": (0.00, 0.14, 0.90),  # Deep sapphire / cyan-blue
        "F106": (0.08, 0.42, 0.48),  # Sky blue / teal bridge
        "F146": (0.34, 0.40, 0.18),  # Neutral luminance bridge (wide)
        "F158": (0.58, 0.34, 0.04),  # Warm gold / amber
        "F213": (0.95, 0.16, 0.00),  # Deep amber / crimson-red
    },
    "fornax_3band": {
        "F062": (0.00, 0.15, 1.00),
        "F158": (0.35, 0.85, 0.10),
        "F213": (1.00, 0.18, 0.00),
    },
}


def index_pid(pid, max_pages=10):
    all_keys = {}
    token = None
    for _ in range(max_pages):
        u = f"{S3_BASE}?list-type=2&prefix=roman/public/{pid}/L3/&max-keys=1000"
        if token:
            u += "&continuation-token=" + urllib.parse.quote(token, safe="")
        out = subprocess.check_output(
            ["curl", "-sS", "-L", "--http1.1", "--max-time", "25", "-A", UA, u],
            text=True,
        )
        for m in re.finditer(r"<Key>([^<]+_coadd\.asdf)</Key>.*?<Size>(\d+)</Size>", out, re.S):
            k, sz = m.group(1), int(m.group(2))
            mm = PAT.search(k.split("/")[-1])
            if not mm:
                continue
            sc, filt = mm.group(1), mm.group(2).upper()
            prev = all_keys.setdefault(sc, {}).get(filt)
            if prev is None or sz > prev[1]:
                all_keys[sc][filt] = (k, sz)
        mt = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", out)
        if mt and "<IsTruncated>true</IsTruncated>" in out:
            token = mt.group(1)
        else:
            break
    return all_keys


def subtract_bg_2d(arr, mask, bin_sz=125):
    H, W = arr.shape
    bh, bw = H // bin_sz, W // bin_sz
    grid = np.zeros((bh, bw), dtype=np.float32)
    for j in range(bh):
        for i in range(bw):
            tile = arr[j * bin_sz:(j + 1) * bin_sz, i * bin_sz:(i + 1) * bin_sz]
            tm = mask[j * bin_sz:(j + 1) * bin_sz, i * bin_sz:(i + 1) * bin_sz]
            vals = tile[tm]
            if vals.size < 200:
                grid[j, i] = np.nan
                continue
            med = float(np.median(vals))
            mad = float(np.median(np.abs(vals - med))) * 1.4826
            for _ in range(3):
                keep = vals[np.abs(vals - med) < 2.5 * max(mad, 1e-6)]
                if keep.size < 100:
                    break
                med = float(np.median(keep))
                mad = float(np.median(np.abs(keep - med))) * 1.4826
            grid[j, i] = med
    gmed = float(np.nanmedian(grid)) if np.isfinite(grid).any() else 0.0
    grid = np.where(np.isfinite(grid), grid, gmed)
    grid = ndimage.gaussian_filter(grid, sigma=1.3)
    bg = ndimage.zoom(grid, (H / max(bh, 1), W / max(bw, 1)), order=1)[:H, :W]
    return arr - bg


def clean_hot_and_sat_cores(ch, mask):
    """Reject isolated hot pixels AND heal zero/inverted pixels inside saturated star cores."""
    med3 = ndimage.median_filter(ch, size=3)
    diff = ch - med3
    s = diff[::4, ::4]
    sig = float(np.median(np.abs(s - np.median(s)))) * 1.4826
    # Isolated positive hot pixels
    cleaned = np.where(diff > 6.5 * max(sig, 1e-6), med3, ch)
    # Heal BOTH masked and unmasked saturated star-core dropouts using valid neighbors only
    dil = ndimage.maximum_filter(cleaned, size=9)
    s_ch = cleaned[::4, ::4]
    bg_med = float(np.median(s_ch))
    bg_mad = float(np.median(np.abs(s_ch - bg_med))) * 1.4826
    bad_hole = ((~mask) | (cleaned <= bg_med + 0.5 * max(bg_mad, 1e-6))) & (dil > bg_med + 12.0 * max(bg_mad, 1e-6))
    if bad_hole.any():
        valid = (~bad_hole).astype(np.float32)
        work = cleaned.astype(np.float32, copy=True)
        work[bad_hole] = 0.0
        for _ in range(4):
            num = ndimage.uniform_filter(work * valid, size=7)
            den = ndimage.uniform_filter(valid, size=7)
            fill_mask = bad_hole & (den > 1e-4)
            if not fill_mask.any():
                break
            work[fill_mask] = num[fill_mask] / den[fill_mask]
            valid[fill_mask] = 1.0
            bad_hole = bad_hole & (~fill_mask)
        cleaned = np.where(valid > 0.5, work, cleaned)
    return cleaned


def fetch_band(key, work_dir):
    fd_tmp, tmp = tempfile.mkstemp(dir=work_dir, prefix="iris_band_", suffix=".asdf")
    os.close(fd_tmp)
    t0 = time.time()
    try:
        subprocess.check_call(
            ["curl", "-sS", "-L", "--http1.1", "--max-time", "90", "--retry", "2", "-A", UA, "-o", tmp, S3_BASE + key]
        )
        with asdf.open(tmp, lazy_load=True, memmap=True) as af:
            r = af["roman"]
            data = np.asarray(r["data"], dtype=np.float32).copy()
            w = np.asarray(r["weight"], dtype=np.float32).copy()
            exp = float(r["meta"].get("coadd_info", {}).get("exposure_time", 0))
            mask = np.isfinite(data) & (w > 0)
            med_fill = float(np.median(data[mask])) if mask.any() else 0.0
            data[~mask] = med_fill
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    bg_sub = subtract_bg_2d(data, mask, bin_sz=125)
    clean = clean_hot_and_sat_cores(bg_sub, mask)
    s = clean[::4, ::4]
    med = float(np.median(s))
    mad = float(np.median(np.abs(s - med))) * 1.4826
    print(f"    {os.path.basename(key)} ({time.time()-t0:.1f}s) exp={exp:.0f}s mad={mad:.5f}")
    return clean, med, max(mad, 1e-6), exp


def hdr_stretch_luminance(lum, q=10.0, hi_scale=42.0, shoulder=0.62, detail_amt=0.35):
    """
    STScI-style dual-stage HDR stretch:
      - Stage 1: arcsinh lift (brings up faint outer arms & tidal plumes)
      - Stage 2: smooth log/tanh core compression above `shoulder`
      - Stage 3: multi-scale local contrast boost on midtones & bright cores
    """
    x = np.clip(lum / hi_scale, 0.0, 4.0)
    # Primary arcsinh stretch (handles wide dynamic range gracefully)
    base = np.arcsinh(x * q) / np.arcsinh(q * 1.4)
    # Smooth highlight roll-off so bright galaxy nuclei keep gradients instead of clipping flat white
    over = np.maximum(base - shoulder, 0.0)
    compressed = np.where(
        base <= shoulder,
        base,
        shoulder + (1.0 - shoulder) * np.tanh(over / max(1.0 - shoulder, 0.15) * 0.95),
    )
    # Multi-scale local structure (wavelet-like Difference-of-Gaussians)
    g1 = ndimage.gaussian_filter(compressed, sigma=1.4)
    g2 = ndimage.gaussian_filter(compressed, sigma=6.0)
    detail = (g1 - g2)
    # Apply detail mainly inside resolved galaxies (midtones + bright cores), never sky noise
    w_mask = np.clip((compressed - 0.12) / 0.18, 0.0, 1.0) * np.clip((0.99 - compressed) / 0.12, 0.25, 1.0)
    out = np.clip(compressed + detail_amt * w_mask * detail, 0.0, 1.0)
    return out


def master_lrgb(bands_dict, palette_name="ipac_5band", q=10.0, hi_scale=42.0, sig_lo=0.65, sat_boost=1.22, detail_amt=0.36):
    """
    bands_dict: {filter_name: (arr_2d, med, mad)}
    Returns uint8 (H, W, 3) press-release mastered RGB image.
    """
    pal = PALETTES[palette_name]
    avail = [f for f in bands_dict if f in pal]
    if not avail:
        raise ValueError(f"No matching filters for palette {palette_name}")

    # Normalize each band in units of its own sky sigma (SNR units!)
    snr_bands = {}
    for f in avail:
        arr, med, mad = bands_dict[f]
        snr_bands[f] = np.maximum((arr - (med + sig_lo * mad)) / mad, 0.0)

    # 1. Build Super-Luminance (equal-SNR inverse-variance blend across ALL bands!)
    lum_sum = np.zeros_like(next(iter(snr_bands.values())), dtype=np.float32)
    w_sum = 0.0
    for f in avail:
        wt = 1.35 if f == "F146" else 1.0  # F146 wide filter gets extra SNR weight
        lum_sum += snr_bands[f] * wt
        w_sum += wt
    super_lum = lum_sum / w_sum

    # 2. Build raw linear chromatic RGB from multi-band palette
    H, W = super_lum.shape
    r_lin = np.zeros((H, W), dtype=np.float32)
    g_lin = np.zeros((H, W), dtype=np.float32)
    b_lin = np.zeros((H, W), dtype=np.float32)
    rw = gw = bw = 0.0
    for f in avail:
        wr, wg, wb = pal[f]
        r_lin += snr_bands[f] * wr
        g_lin += snr_bands[f] * wg
        b_lin += snr_bands[f] * wb
        rw += wr; gw += wg; bw += wb
    r_lin /= max(rw, 1e-6)
    g_lin /= max(gw, 1e-6)
    b_lin /= max(bw, 1e-6)

    # Slight white-balance polish to keep elliptical galaxy light creamy white-gold
    r_lin *= 1.04
    g_lin *= 0.94
    b_lin *= 1.02

    # 3. Stretch Super-Luminance with HDR core roll-off + local structure
    L_out = hdr_stretch_luminance(super_lum, q=q, hi_scale=hi_scale, shoulder=0.60, detail_amt=detail_amt)

    # 4. Heal tiny single-channel color outliers inside ultra-bright saturated cores
    rgb_mean = np.maximum((r_lin + g_lin + b_lin) / 3.0, 1e-6)
    core_blend = np.clip((super_lum - 180.0) / 260.0, 0.0, 0.88)
    rn = r_lin / rgb_mean
    gn = g_lin / rgb_mean
    bn = b_lin / rgb_mean
    # Desaturate smoothly into creamy-white only at the very tip of saturated stars
    rn = rn * (1.0 - core_blend) + 1.0 * core_blend
    gn = gn * (1.0 - core_blend) + 1.0 * core_blend
    bn = bn * (1.0 - core_blend) + 1.0 * core_blend

    # Mild SCNR green suppression
    gn = np.minimum(gn, 0.5 * (rn + bn) + 0.05)

    # Chroma boost strictly inside real signal (obsidian chroma floor for sky)
    snr_mask = np.clip((L_out - 0.05) / 0.14, 0.0, 1.0)
    sat = 1.0 + (sat_boost - 1.0) * snr_mask
    # Keep faint sky neutral velvet-black (desaturate below L=0.05)
    rn = 1.0 + (rn - 1.0) * sat * snr_mask
    gn = 1.0 + (gn - 1.0) * sat * snr_mask
    bn = 1.0 + (bn - 1.0) * sat * snr_mask

    # Soft ceiling to prevent neon channel clipping
    rn = np.clip(rn, 0.0, 2.2)
    gn = np.clip(gn, 0.0, 2.0)
    bn = np.clip(bn, 0.0, 2.2)

    # Re-normalize chromaticity so L is preserved accurately
    c_mean = np.maximum((rn + gn + bn) / 3.0, 1e-6)
    rf = np.clip((rn / c_mean) * L_out, 0.0, 1.0)
    gf = np.clip((gn / c_mean) * L_out, 0.0, 1.0)
    bf = np.clip((bn / c_mean) * L_out, 0.0, 1.0)

    # Final subtle obsidian black-point lift/floor (deep space #030406 feel)
    bp = 0.022
    rf = np.clip((rf - bp) / (1.0 - bp), 0.0, 1.0)
    gf = np.clip((gf - bp) / (1.0 - bp), 0.0, 1.0)
    bf = np.clip((bf - bp) / (1.0 - bp), 0.0, 1.0)

    return np.stack(
        [(rf * 255).astype(np.uint8), (gf * 255).astype(np.uint8), (bf * 255).astype(np.uint8)],
        axis=2,
    )


def bin4_stats(arr):
    h = (arr.shape[0] // 4) * 4
    w = (arr.shape[1] // 4) * 4
    b = arr[:h, :w].reshape(h // 4, 4, w // 4, 4).mean(axis=(1, 3))
    s = b[::2, ::2]
    med = float(np.median(s))
    mad = float(np.median(np.abs(s - med))) * 1.4826
    return b, med, max(mad, 1e-6)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pid", default="1061")
    p.add_argument("--skycell", required=True)
    p.add_argument("--crop", default="", help="Optional x0:x1,y0:y1 crop for 1:1 close-up")
    p.add_argument("--out-prefix", required=True)
    p.add_argument("--work-dir", default="/tmp/roman_master_v2")
    p.add_argument("--filters", default="F062,F106,F146,F158,F213")
    p.add_argument("--palette", default="ipac_5band")
    args = p.parse_args()

    os.makedirs(args.work_dir, exist_ok=True)
    keys = index_pid(args.pid, max_pages=10)
    fd = keys.get(args.skycell, {})
    req = [f.strip().upper() for f in args.filters.split(",") if f.strip()]
    avail = [f for f in req if f in fd]
    print(f"\n=== MASTERING {args.skycell} (PID {args.pid}) using {len(avail)} bands: {avail} ===")

    # Memory-friendly streaming: only keep the crop slice OR binned full frame per band!
    crop_box = None
    if args.crop:
        xs, ys = args.crop.split(",")
        x0, x1 = map(int, xs.split(":"))
        y0, y1 = map(int, ys.split(":"))
        crop_box = (x0, x1, y0, y1)

    full_bands = {}
    crop_bands = {}
    exps = {}
    for f in avail:
        arr, med, mad, exp = fetch_band(fd[f][0], args.work_dir)
        exps[f] = round(exp)
        full_bands[f] = bin4_stats(arr)
        if crop_box:
            x0, x1, y0, y1 = crop_box
            sub = arr[y0:y1, x0:x1].copy()
            crop_bands[f] = (sub, med, mad)
        del arr

    rgb_full = master_lrgb(full_bands, palette_name=args.palette, q=10.5, hi_scale=36.0, sig_lo=0.6, sat_boost=1.24, detail_amt=0.38)
    out_full = f"{args.out_prefix}_{len(avail)}band_full.jpg"
    Image.fromarray(rgb_full).save(out_full, quality=95)
    print(f"  SAVED FULL: {out_full} ({rgb_full.shape[1]}x{rgb_full.shape[0]})")

    if crop_bands:
        rgb_crop = master_lrgb(crop_bands, palette_name=args.palette, q=11.0, hi_scale=44.0, sig_lo=0.65, sat_boost=1.26, detail_amt=0.42)
        out_crop = f"{args.out_prefix}_{len(avail)}band_closeup.jpg"
        Image.fromarray(rgb_crop).save(out_crop, quality=96)
        print(f"  SAVED CLOSEUP: {out_crop} ({rgb_crop.shape[1]}x{rgb_crop.shape[0]})")

    meta_path = f"{args.out_prefix}_meta.json"
    with open(meta_path, "w") as mf:
        json.dump({"pid": args.pid, "skycell": args.skycell, "filters": avail, "exposures": exps, "crop": args.crop}, mf, indent=2)
    print(f"  SAVED META: {meta_path}")


if __name__ == "__main__":
    main()
