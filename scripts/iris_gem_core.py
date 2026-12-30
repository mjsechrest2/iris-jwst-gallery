#!/usr/bin/env python3
"""IRIS Gem Core v1.0 — Unified quality, artifact, dedup, mastering & metadata library.

Runs in dual mode:
  - Fast numpy mode when numpy is installed (e.g. Ubuntu CI / Linux workstations)
  - Zero-dependency pure-PIL fallback when only Pillow is installed (e.g. Windows)

Enforces the IRIS curation & rendering standards across JWST, Roman, Hubble, and Chandra:
  1. Artifact detection: horizontal 1/f banding, detector-gap bars, chromatic fringing,
     diffraction-spike dominance.
  2. Mastering helpers: row-median destriping, core-protected asinh stretch, sky/highlight
     neutralization, border auto-trim.
  3. Selection & dedup: jewel scoring (0-100), perceptual color cosine similarity,
     canonical object-key grouping, angular separation (RA/Dec) cross-collection dedup
     against all 10 IRIS catalogs, and per-PID diversity caps (default max 8/PID/round).
  4. Metadata honesty: hype-word guard, exposure-time validation, "Pure 3+" filter-count
     check, credit check, and spike-as-jet wording warning.

Usage:
  python3 scripts/iris_gem_core.py selftest
"""
from __future__ import annotations

import argparse
import colorsys
import json
import math
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PIL import Image, ImageFilter, ImageStat

try:
    import numpy as np  # type: ignore

    HAS_NUMPY = True
except ImportError:
    np = None  # type: ignore
    HAS_NUMPY = False


# ---------------------------------------------------------------------------
# Constants & Patterns
# ---------------------------------------------------------------------------

CATALOG_FILES: Tuple[Tuple[str, str, str], ...] = (
    ("JWST", "plates.json", "PLATES"),
    ("ROMAN", "roman_plates.json", "ROMAN_PLATES"),
    ("CHANDRA", "chandra_plates.json", "CHANDRA_PLATES"),
    ("HUBBLE", "hubble_plates.json", "HUBBLE_PLATES"),
    ("EMERALD", "hubble_emerald_plates.json", "EMERALD_PLATES"),
    ("SAPPHIRE", "hubble_sapphire_plates.json", "SAPPHIRE_PLATES"),
    ("AMBER", "hubble_amber_plates.json", "AMBER_PLATES"),
    ("RUBY", "hubble_ruby_plates.json", "RUBY_PLATES"),
    ("VIOLET", "hubble_violet_plates.json", "VIOLET_PLATES"),
    ("ANOMALY", "anomalies_plates.json", "__ANOMALIES_PLATES"),
)

DEFAULT_PID_CAP = 8

HYPE_RE = re.compile(
    r"\b(unseen|never[- ]released|never[- ]seen|world[- ]first|first[- ]ever|discovery|discoveries)\b",
    re.I,
)
TIME_UNIT_RE = re.compile(
    r"\b\d[\d,]*(\.\d+)?\s*(s|sec|secs|seconds?|m|min|mins|minutes?|h|hr|hrs|hours?|ks|ms|d|days?|orbits?)\b",
    re.I,
)
FILTER_TOKEN_RE = re.compile(r"^F\d{3,4}[A-Z0-9]*$", re.I)
NON_TIME_HINT_RE = re.compile(
    r"(crop|native|mosaic|official release|calibrated master|\bly\b|\bkpc\b|\bmpc\b|arcmin|arcsec|×|\bpx\b)",
    re.I,
)
JET_CLAIM_RE = re.compile(r"\b(relativistic jet|blue jet|plasma jet|jet spine|diffraction ray)\b", re.I)

RA_DEC_RE = re.compile(
    r"RA\s*([+-]?\d+(?:\.\d+)?)\s*°?[,\s]+Dec\s*([+-]?\d+(?:\.\d+)?)\s*°?",
    re.I,
)


# ---------------------------------------------------------------------------
# Basic Image Helpers (numpy fast path + pure-PIL fallback)
# ---------------------------------------------------------------------------

def _to_rgb_small(img: Image.Image, max_side: int = 256) -> Image.Image:
    sm = img.convert("RGB")
    sm.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
    return sm


def _rgb_pixels(img: Image.Image) -> Tuple[int, int, List[Tuple[int, int, int]]]:
    rgb = img.convert("RGB")
    w, h = rgb.size
    return w, h, list(rgb.getdata())


def _median(vals: Sequence[float]) -> float:
    if not vals:
        return 0.0
    if HAS_NUMPY:
        return float(np.median(np.asarray(vals, dtype=np.float32)))
    return float(statistics.median(vals))


def _percentile(vals: Sequence[float], q: float) -> float:
    if not vals:
        return 0.0
    if HAS_NUMPY:
        return float(np.percentile(np.asarray(vals, dtype=np.float32), q))
    s = sorted(vals)
    idx = (len(s) - 1) * (q / 100.0)
    lo = int(math.floor(idx))
    hi = min(lo + 1, len(s) - 1)
    frac = idx - lo
    return float(s[lo] * (1.0 - frac) + s[hi] * frac)


# ---------------------------------------------------------------------------
# Artifact Detectors
# ---------------------------------------------------------------------------

def detect_banding(img: Image.Image) -> Dict[str, Any]:
    """Detect horizontal 1/f readout banding via high-pass row-median energy."""
    sm = _to_rgb_small(img, 256)
    g = sm.convert("L")
    w, h = g.size
    if h < 12 or w < 12:
        return {"banding_score": 0.0, "banding_flag": False}

    if HAS_NUMPY:
        arr = np.asarray(g, dtype=np.float32)
        row_med = np.median(arr, axis=1)
        pad = np.pad(row_med, 4, mode="edge")
        base = np.convolve(pad, np.ones(9, dtype=np.float32) / 9.0, mode="valid")
        hp = row_med - base
        # Use horizontal pixel-difference MAD so stripe amplitude does not inflate noise!
        dh = np.abs(np.diff(arr, axis=1))
        noise = max(1.5, float(np.median(dh) * 1.4826 / math.sqrt(2.0)))
        hp_std = float(np.std(hp))
        score = hp_std / noise
        peak = float(np.max(np.abs(hp)) / noise)
        col_med = np.median(arr, axis=0)
        cpad = np.pad(col_med, 4, mode="edge")
        cbase = np.convolve(cpad, np.ones(9, dtype=np.float32) / 9.0, mode="valid")
        col_score = float(np.std(col_med - cbase) / noise)
        aniso = score / max(col_score, 0.05)
    else:
        px = list(g.getdata())
        rows = [px[y * w : (y + 1) * w] for y in range(h)]
        row_med = [float(statistics.median(r)) for r in rows]
        cols = [px[x::w] for x in range(w)]
        col_med = [float(statistics.median(c)) for c in cols]
        # Horizontal diff noise estimate (immune to horizontal striping)
        diffs = [abs(px[y * w + x + 1] - px[y * w + x]) for y in range(0, h, 2) for x in range(0, w - 1, 2)]
        noise = max(1.5, float(statistics.median(diffs)) * 1.4826 / math.sqrt(2.0)) if diffs else 1.5

        def _hp_stats(seq: List[float]) -> Tuple[float, float, float]:
            n = len(seq)
            hp = []
            for i in range(n):
                lo, hi = max(0, i - 4), min(n, i + 5)
                hp.append(seq[i] - sum(seq[lo:hi]) / (hi - lo))
            std_v = math.sqrt(sum(v * v for v in hp) / max(1, n))
            return std_v, std_v / noise, max(abs(v) for v in hp) / noise

        hp_std, score, peak = _hp_stats(row_med)
        _, col_score, _ = _hp_stats(col_med)
        aniso = score / max(col_score, 0.05)

    flagged = (score >= 1.25 and hp_std >= 2.2 and aniso >= 1.8) or (peak >= 4.0 and aniso >= 2.0)
    return {
        "banding_hp_std": round(hp_std, 3),
        "banding_score": round(score, 3),
        "banding_peak": round(peak, 3),
        "banding_anisotropy": round(aniso, 2),
        "banding_flag": bool(flagged),
    }


def detect_gap_bars(img: Image.Image) -> Dict[str, Any]:
    """Detect straight detector-gap bars (solid blue/cyan bars or hard black/white seams)."""
    sm = _to_rgb_small(img, 256)
    w, h = sm.size
    if w < 16 or h < 16:
        return {"gap_bar_flag": False, "blue_bar_frac": 0.0, "dead_seam_frac": 0.0}

    if HAS_NUMPY:
        arr = np.asarray(sm, dtype=np.float32)
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
        blue_bar = (b - np.maximum(r, g * 0.85) > 55.0) & (b > 95.0)
        row_blue = float(blue_bar.mean(axis=1).max())
        col_blue = float(blue_bar.mean(axis=0).max())
        # Dead interior bar: entire row/col nearly pure zero or pure 255 in the interior
        luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
        ih0, ih1 = max(2, h // 12), min(h - 2, h - h // 12)
        iw0, iw1 = max(2, w // 12), min(w - 2, w - w // 12)
        dead_row = ((luma[ih0:ih1] <= 1.0).mean(axis=1) > 0.96) & (luma.mean() > 8.0)
        dead_col = ((luma[:, iw0:iw1] <= 1.0).mean(axis=0) > 0.96) & (luma.mean() > 8.0)
        white_row = (luma[ih0:ih1] >= 250.0).mean(axis=1) > 0.92
        white_col = (luma[:, iw0:iw1] >= 250.0).mean(axis=0) > 0.92
        dead_frac = float(max(dead_row.mean(), dead_col.mean(), white_row.mean(), white_col.mean()))
        blue_frac = max(row_blue, col_blue)
    else:
        _, _, px = _rgb_pixels(sm)
        mean_lum = sum(0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in px) / len(px)
        row_blue = 0.0
        col_blue = 0.0
        dead_rows = 0
        white_rows = 0
        for y in range(h):
            row = px[y * w : (y + 1) * w]
            bc = sum(1 for r, g, b in row if (b - max(r, g * 0.85) > 55.0) and b > 95.0)
            row_blue = max(row_blue, bc / w)
            if h // 12 <= y < h - h // 12:
                dc = sum(1 for r, g, b in row if max(r, g, b) <= 1)
                wc = sum(1 for r, g, b in row if min(r, g, b) >= 250)
                if dc / w > 0.96 and mean_lum > 8.0:
                    dead_rows += 1
                if wc / w > 0.92:
                    white_rows += 1
        dead_cols = 0
        white_cols = 0
        for x in range(w):
            col = px[x::w]
            bc = sum(1 for r, g, b in col if (b - max(r, g * 0.85) > 55.0) and b > 95.0)
            col_blue = max(col_blue, bc / h)
            if w // 12 <= x < w - w // 12:
                dc = sum(1 for r, g, b in col if max(r, g, b) <= 1)
                wc = sum(1 for r, g, b in col if min(r, g, b) >= 250)
                if dc / h > 0.96 and mean_lum > 8.0:
                    dead_cols += 1
                if wc / h > 0.92:
                    white_cols += 1
        blue_frac = max(row_blue, col_blue)
        dead_frac = max(
            dead_rows / max(1, h - 2 * (h // 12)),
            dead_cols / max(1, w - 2 * (w // 12)),
            white_rows / max(1, h - 2 * (h // 12)),
            white_cols / max(1, w - 2 * (w // 12)),
        )

    flagged = (blue_frac >= 0.45) or (dead_frac >= 0.015)
    return {
        "blue_bar_frac": round(blue_frac, 3),
        "dead_seam_frac": round(dead_frac, 3),
        "gap_bar_flag": bool(flagged),
    }


def detect_fringing(img: Image.Image) -> Dict[str, Any]:
    """Detect severe blue/orange chromatic fringing from unbalanced 2-filter SW+LW composites."""
    sm = _to_rgb_small(img, 192)
    if HAS_NUMPY:
        arr = np.asarray(sm, dtype=np.float32)
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
        lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
        # Fringe pixels sit in medium-bright halos with strong R-B split and depleted G
        halo = (lum >= 25.0) & (lum <= 215.0)
        n_halo = int(halo.sum())
        if n_halo < 50:
            return {"fringe_score": 0.0, "fringe_flag": False}
        orange = halo & (r - b > 85.0) & (r - g > 30.0)
        blue = halo & (b - r > 85.0) & (b - g > 25.0)
        o_frac = float(orange.sum() / n_halo)
        b_frac = float(blue.sum() / n_halo)
    else:
        _, _, px = _rgb_pixels(sm)
        n_halo = 0
        o_cnt = 0
        b_cnt = 0
        for r, g, b in px:
            lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
            if 25.0 <= lum <= 215.0:
                n_halo += 1
                if (r - b > 85.0) and (r - g > 30.0):
                    o_cnt += 1
                elif (b - r > 85.0) and (b - g > 25.0):
                    b_cnt += 1
        if n_halo < 50:
            return {"fringe_score": 0.0, "fringe_flag": False}
        o_frac = o_cnt / n_halo
        b_frac = b_cnt / n_halo

    # Strong bipolar presence of BOTH extreme orange and blue edges signals fringing
    pair_score = min(o_frac, b_frac) * 2.0 + 0.15 * max(o_frac, b_frac)
    flagged = (o_frac >= 0.08 and b_frac >= 0.08) or (pair_score >= 0.24)
    return {
        "fringe_orange_frac": round(o_frac, 3),
        "fringe_blue_frac": round(b_frac, 3),
        "fringe_score": round(pair_score, 3),
        "fringe_flag": bool(flagged),
    }


def detect_spike_dominance(img: Image.Image) -> Dict[str, Any]:
    """Detect frames dominated by bright straight diffraction spikes crossing the image."""
    sm = _to_rgb_small(img, 192).convert("L")
    w, h = sm.size
    if w < 24 or h < 24:
        return {"spike_ratio": 0.0, "spike_flag": False}

    # Measure high-gradient energy at 0/90° and ±30/60° (JWST hexagonal 6-spike signature)
    cx, cy = w / 2.0, h / 2.0
    if HAS_NUMPY:
        arr = np.asarray(sm, dtype=np.float32)
        hi_thr = max(140.0, float(np.percentile(arr, 98.5)))
        yy, xx = np.indices((h, w))
        dx, dy = xx - cx, yy - cy
        rad = np.hypot(dx, dy)
        ring = (rad > min(w, h) * 0.12) & (rad < min(w, h) * 0.48)
        bright = (arr >= hi_thr) & ring
        n_bright = int(bright.sum())
        if n_bright < 20:
            return {"spike_ratio": 0.0, "spike_flag": False}
        ang = (np.degrees(np.arctan2(dy, dx)) + 360.0) % 180.0
        # Axial spike rays cluster near 0, 30, 60, 90, 120, 150 deg (relative to center)
        dist_30 = np.minimum(ang % 30.0, 30.0 - (ang % 30.0))
        on_ray = bright & (dist_30 <= 3.5)
        ray_frac = float(on_ray.sum() / n_bright)
        # Also detect long straight bright lines anywhere in the frame
        line_hit = float(max((arr >= 180.0).mean(axis=1).max(), (arr >= 180.0).mean(axis=0).max()))
    else:
        px = list(sm.getdata())
        thr_vals = sorted(px)
        hi_thr = max(140.0, float(thr_vals[int(len(thr_vals) * 0.985)]))
        min_r = min(w, h) * 0.12
        max_r = min(w, h) * 0.48
        n_bright = 0
        n_ray = 0
        row_hi = [0] * h
        col_hi = [0] * w
        for y in range(h):
            dy = y - cy
            row_off = y * w
            for x in range(w):
                v = px[row_off + x]
                if v >= 180:
                    row_hi[y] += 1
                    col_hi[x] += 1
                if v >= hi_thr:
                    dx = x - cx
                    rad = math.hypot(dx, dy)
                    if min_r < rad < max_r:
                        n_bright += 1
                        ang = (math.degrees(math.atan2(dy, dx)) + 360.0) % 180.0
                        m30 = ang % 30.0
                        if min(m30, 30.0 - m30) <= 3.5:
                            n_ray += 1
        if n_bright < 20:
            return {"spike_ratio": 0.0, "spike_flag": False}
        ray_frac = n_ray / n_bright
        line_hit = max(max(row_hi) / w, max(col_hi) / h)

    # Expected uniform fraction within ±3.5° of every 30° tick is 7/30 = 0.233
    flagged = (ray_frac >= 0.62 and n_bright >= 45) or (line_hit >= 0.55)
    return {
        "spike_ratio": round(ray_frac, 3),
        "spike_line_frac": round(line_hit, 3),
        "spike_flag": bool(flagged),
    }


def inspect_artifacts(img: Image.Image) -> Dict[str, Any]:
    """Run all four artifact detectors and return a combined summary."""
    b = detect_banding(img)
    g = detect_gap_bars(img)
    f = detect_fringing(img)
    s = detect_spike_dominance(img)
    flags: List[str] = []
    if b["banding_flag"]:
        flags.append("banding")
    if g["gap_bar_flag"]:
        flags.append("gap_bar")
    if f["fringe_flag"]:
        flags.append("fringing")
    if s["spike_flag"]:
        flags.append("spike_dominated")
    return {**b, **g, **f, **s, "artifact_flags": flags, "artifact_ok": len(flags) == 0}


# ---------------------------------------------------------------------------
# Mastering Helpers (core-protected asinh + destriping + sky neutralization)
# ---------------------------------------------------------------------------

def destripe_rows(img: Image.Image, strength: float = 0.85, bg_pct: float = 82.0) -> Image.Image:
    """Remove horizontal 1/f readout banding per RGB channel using background row medians."""
    rgb = img.convert("RGB")
    if HAS_NUMPY:
        arr = np.asarray(rgb, dtype=np.float32)
        out = arr.copy()
        for c in range(3):
            ch = arr[:, :, c]
            hi_cut = float(np.percentile(ch, bg_pct))
            # Use masked row median over sky pixels so bright galaxies do not pull rows dark
            row_med = np.empty(ch.shape[0], dtype=np.float32)
            global_med = float(np.median(ch[ch <= hi_cut])) if (ch <= hi_cut).any() else float(np.median(ch))
            for y in range(ch.shape[0]):
                r = ch[y]
                bg = r[r <= hi_cut]
                row_med[y] = float(np.median(bg)) if bg.size >= max(8, ch.shape[1] // 10) else global_med
            pad = np.pad(row_med, 12, mode="edge")
            smooth = np.convolve(pad, np.ones(25, dtype=np.float32) / 25.0, mode="valid")
            delta = (row_med - smooth) * strength
            # Keep full correction across sky/faint rows (<= 100) so stripes cancel cleanly,
            # tapering only across bright cores (100..235)
            prot = np.clip((235.0 - ch) / 135.0, 0.0, 1.0)
            out[:, :, c] = np.clip(ch - delta[:, None] * prot, 0.0, 255.0)
        return Image.fromarray(out.astype(np.uint8), mode="RGB")

    # Pure-PIL fallback
    w, h = rgb.size
    bands = list(rgb.split())
    new_bands = []
    for ch in bands:
        px = list(ch.getdata())
        sample = sorted(px[:: max(1, len(px) // 8000)])
        hi_cut = sample[min(len(sample) - 1, int(len(sample) * (bg_pct / 100.0)))]
        g_bg = [v for v in sample if v <= hi_cut]
        g_med = float(statistics.median(g_bg)) if g_bg else float(statistics.median(sample))
        row_med = []
        for y in range(h):
            r = px[y * w : (y + 1) * w]
            bg = [v for v in r if v <= hi_cut]
            row_med.append(float(statistics.median(bg)) if len(bg) >= max(8, w // 10) else g_med)
        out_px = bytearray(w * h)
        for y in range(h):
            lo, hi = max(0, y - 12), min(h, y + 13)
            sm = sum(row_med[lo:hi]) / (hi - lo)
            d = (row_med[y] - sm) * strength
            off = y * w
            for x in range(w):
                v = px[off + x]
                prot = 1.0 if v <= 100 else max(0.0, (235.0 - v) / 135.0)
                out_px[off + x] = max(0, min(255, int(round(v - d * prot))))
        new_bands.append(Image.frombytes("L", (w, h), bytes(out_px)))
    return Image.merge("RGB", tuple(new_bands))


def asinh_core_stretch(
    img: Image.Image,
    black_pct: float = 20.0,
    white_pct: float = 99.92,
    softness: float = 10.0,
    core_rolloff: float = 0.72,
) -> Image.Image:
    """Core-protected Lupton-style asinh stretch that lifts faint arcs without blowing cores."""
    rgb = img.convert("RGB")
    if HAS_NUMPY:
        arr = np.asarray(rgb, dtype=np.float32) / 255.0
        luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
        bp = float(np.percentile(luma, black_pct))
        wp = max(bp + 0.05, float(np.percentile(luma, white_pct)))
        ln = np.clip((luma - bp) / (wp - bp), 0.0, 2.5)
        stretched = np.arcsinh(softness * ln) / math.asinh(softness)
        # Smooth tanh shoulder above core_rolloff to preserve core detail
        over = np.maximum(stretched - core_rolloff, 0.0)
        denom = max(1.0 - core_rolloff, 0.12)
        target_l = np.where(
            stretched <= core_rolloff,
            stretched,
            core_rolloff + denom * np.tanh(over / denom * 0.92),
        )
        scale = target_l / np.maximum(luma, 1e-4)
        out = np.clip(arr * scale[:, :, None], 0.0, 1.0)
        # Desaturate only extreme star-core tips (>0.92) to avoid blue/orange clipping rings
        tip = np.clip((target_l - 0.88) / 0.12, 0.0, 0.82)[:, :, None]
        out = out * (1.0 - tip) + target_l[:, :, None] * tip
        return Image.fromarray((out * 255.0).round().astype(np.uint8), mode="RGB")

    # Fast pure-PIL LUT fallback (luminance-preserving approximation)
    _, _, px = _rgb_pixels(rgb)
    step = max(1, len(px) // 16000)
    lums = sorted((0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0 for r, g, b in px[::step])
    bp = lums[int((len(lums) - 1) * (black_pct / 100.0))]
    wp = max(bp + 0.05, lums[int((len(lums) - 1) * (white_pct / 100.0))])
    norm_s = math.asinh(softness)
    denom = max(1.0 - core_rolloff, 0.12)
    lut = [0] * 256
    for i in range(256):
        lv = i / 255.0
        ln = max(0.0, min(2.5, (lv - bp) / (wp - bp)))
        st = math.asinh(softness * ln) / norm_s
        if st > core_rolloff:
            st = core_rolloff + denom * math.tanh((st - core_rolloff) / denom * 0.92)
        lut[i] = max(0, min(255, int(round(st * 255.0))))
    return rgb.point(lut * 3)


def neutralize_sky_and_highlights(img: Image.Image, target_sky: int = 7) -> Image.Image:
    """Neutralize tinted faint sky backgrounds while softly rolling off extreme chromatic tips."""
    rgb = img.convert("RGB")
    if HAS_NUMPY:
        arr = np.asarray(rgb, dtype=np.float32)
        luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
        sky_mask = luma <= max(18.0, float(np.percentile(luma, 35.0)))
        out = arr.copy()
        if sky_mask.sum() >= 50:
            for c in range(3):
                med_c = float(np.median(arr[:, :, c][sky_mask]))
                # Gently shift sky pedestal toward neutral obsidian target_sky
                out[:, :, c] = np.clip((arr[:, :, c] - med_c) * (255.0 / max(255.0 - med_c, 1.0)) + target_sky, 0.0, 255.0)
        new_luma = 0.2126 * out[:, :, 0] + 0.7152 * out[:, :, 1] + 0.0722 * out[:, :, 2]
        # Sky chroma gate: suppress color speckle in darkest sky (< 18/255)
        gate = np.clip((new_luma - 10.0) / 16.0, 0.0, 1.0)[:, :, None]
        out = new_luma[:, :, None] + (out - new_luma[:, :, None]) * gate
        return Image.fromarray(np.clip(out, 0.0, 255.0).astype(np.uint8), mode="RGB")

    # Pure-PIL per-channel dark-pedestal neutralization via LUT
    w, h = rgb.size
    stat = ImageStat.Stat(rgb.resize((min(128, w), min(128, h))))
    meds = stat.median
    luts: List[int] = []
    for mc in meds:
        shift = min(mc, 36.0) * 0.7
        for i in range(256):
            v = (i - shift) * (255.0 / max(255.0 - shift, 1.0)) + target_sky * 0.5
            luts.append(max(0, min(255, int(round(v)))))
    return rgb.point(luts)


def auto_trim_borders(img: Image.Image, thresh: int = 242, max_frac: float = 0.12) -> Tuple[Image.Image, bool]:
    """Trim outer bright white/light press borders if detected. Returns (image, trimmed)."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    max_y = max(1, int(h * max_frac))
    max_x = max(1, int(w * max_frac))
    if HAS_NUMPY:
        g = np.asarray(rgb.convert("L"))
        top = 0
        while top < max_y and float(g[top].mean()) > thresh:
            top += 1
        bot = h
        while bot > h - max_y and float(g[bot - 1].mean()) > thresh:
            bot -= 1
        lft = 0
        while lft < max_x and float(g[:, lft].mean()) > thresh:
            lft += 1
        rgt = w
        while rgt > w - max_x and float(g[:, rgt - 1].mean()) > thresh:
            rgt -= 1
    else:
        g = rgb.convert("L")
        px = list(g.getdata())
        top = 0
        while top < max_y and sum(px[top * w : (top + 1) * w]) / w > thresh:
            top += 1
        bot = h
        while bot > h - max_y and sum(px[(bot - 1) * w : bot * w]) / w > thresh:
            bot -= 1
        lft = 0
        while lft < max_x and sum(px[lft::w]) / h > thresh:
            lft += 1
        rgt = w
        while rgt > w - max_x and sum(px[rgt - 1 :: w]) / h > thresh:
            rgt -= 1
    if (lft, top, rgt, bot) == (0, 0, w, h) or (rgt - lft) < w // 2 or (bot - top) < h // 2:
        return rgb, False
    return rgb.crop((lft, top, rgt, bot)), True


# ---------------------------------------------------------------------------
# Jewel Scoring & Perceptual Repeat Detection
# ---------------------------------------------------------------------------

def score_jewel(img: Image.Image) -> Dict[str, Any]:
    """Compute a 0-100 visual jewel score + perceptual color signature (no external deps)."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    sm = rgb.resize((128, 128), Image.Resampling.BILINEAR)
    px = list(sm.getdata())
    n = len(px)

    sat_vals: List[float] = []
    hue_bins = [0] * 12
    for r, g, b in px:
        rf, gf, bf = r / 255.0, g / 255.0, b / 255.0
        lum = 0.2126 * rf + 0.7152 * gf + 0.0722 * bf
        if lum > 0.08:
            hv, sv, _ = colorsys.rgb_to_hsv(rf, gf, bf)
            sat_vals.append(sv)
            if sv > 0.18:
                hue_bins[int(hv * 12) % 12] += 1

    mean_sat = sum(sat_vals) / max(1, len(sat_vals))
    cov_frac = len(sat_vals) / max(1, n)
    h_tot = sum(hue_bins)
    h_ent = (
        -sum((c / h_tot) * math.log2(c / h_tot) for c in hue_bins if c > 0) / math.log2(12)
        if h_tot > 20
        else 0.0
    )

    gray = sm.convert("L")
    edge_mean = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0] / 255.0
    lum_std = ImageStat.Stat(gray).stddev[0] / 255.0
    rgb_stat = ImageStat.Stat(sm).mean
    rgb_sum = max(1.0, sum(rgb_stat))
    sig = [c / max(1, h_tot) for c in hue_bins] + [v / rgb_sum for v in rgb_stat] + [cov_frac]

    score = 100.0 * (
        0.24 * min(1.0, mean_sat / 0.55)
        + 0.22 * min(1.0, h_ent / 0.62)
        + 0.22 * min(1.0, cov_frac / 0.35)
        + 0.18 * min(1.0, edge_mean / 0.14)
        + 0.14 * min(1.0, lum_std / 0.22)
    )
    return {
        "score": round(score, 1),
        "sat": round(mean_sat, 3),
        "hue_ent": round(h_ent, 3),
        "fill": round(cov_frac, 3),
        "detail": round(edge_mean, 3),
        "contrast": round(lum_std, 3),
        "sig": [round(v, 4) for v in sig],
        "w": w,
        "h": h,
    }


def perceptual_cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / max(1e-9, na * nb)


# ---------------------------------------------------------------------------
# Cross-Collection Dedup & PID Diversity Caps
# ---------------------------------------------------------------------------

def normalize_target_key(name: str) -> str:
    """Normalize an astronomical target name for cross-collection duplicate matching."""
    head = re.split(r"\s*[—–]\s*|\s+\(", str(name or ""))[0].strip()
    return re.sub(r"[^a-z0-9]", "", head.lower())


def parse_ra_dec(text: str) -> Optional[Tuple[float, float]]:
    """Parse 'RA 123.4°, Dec -56.7°' style coordinate strings if present."""
    if not text:
        return None
    m = RA_DEC_RE.search(str(text))
    if not m:
        return None
    return float(m.group(1)), float(m.group(2))


def angular_sep_arcmin(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    """Great-circle angular separation in arcminutes (Haversine formula)."""
    r1, d1, r2, d2 = map(math.radians, (ra1, dec1, ra2, dec2))
    sin_d = math.sin((d2 - d1) / 2.0)
    sin_r = math.sin((r2 - r1) / 2.0)
    a = min(1.0, sin_d * sin_d + math.cos(d1) * math.cos(d2) * sin_r * sin_r)
    deg = math.degrees(2.0 * math.asin(math.sqrt(a)))
    return deg * 60.0


def load_all_catalogs(repo_root: Path) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    for label, fn, _ in CATALOG_FILES:
        p = repo_root / fn
        if p.exists():
            out[label] = json.loads(p.read_text(encoding="utf-8"))
    return out


def check_cross_collection_duplicate(
    name: str,
    catalogs: Dict[str, List[Dict[str, Any]]],
    ra: Optional[float] = None,
    dec: Optional[float] = None,
    max_sep_arcmin: float = 3.0,
    collections: Optional[Iterable[str]] = None,
) -> List[Dict[str, Any]]:
    """Search IRIS catalogs by normalized target name, substring token, and optional RA/Dec."""
    key = normalize_target_key(name)
    col_filter = set(collections) if collections else None
    hits: List[Dict[str, Any]] = []
    for col, items in catalogs.items():
        if col_filter and col not in col_filter:
            continue
        for item in items:
            iname = str(item.get("name", ""))
            ikey = normalize_target_key(iname)
            itarget = normalize_target_key(str(item.get("target", "")))
            match_kind = None
            sep = None
            if len(key) >= 4 and (key == ikey or key == itarget):
                match_kind = "exact_target"
            elif len(key) >= 5 and (key in ikey or (len(ikey) >= 5 and ikey in key)):
                match_kind = "name_overlap"
            if ra is not None and dec is not None:
                coord = parse_ra_dec(
                    " ".join(str(item.get(k, "")) for k in ("constellation", "coords"))
                )
                if coord is not None:
                    sep = angular_sep_arcmin(ra, dec, coord[0], coord[1])
                    if sep <= max_sep_arcmin:
                        match_kind = "coord_match" if not match_kind else f"{match_kind}+coord"
            if match_kind:
                hits.append({
                    "collection": col,
                    "plate": item.get("plate"),
                    "name": iname,
                    "match": match_kind,
                    "sep_arcmin": round(sep, 2) if sep is not None else None,
                })
    return hits


def enforce_pid_caps(
    candidates: Sequence[Dict[str, Any]],
    default_cap: int = DEFAULT_PID_CAP,
    overrides: Optional[Dict[str, int]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Keep top-scoring candidates per PID up to cap (default max 8/PID/round)."""
    ov = overrides or {}
    ordered = sorted(candidates, key=lambda x: float(x.get("score", 0.0)), reverse=True)
    counts: Dict[str, int] = defaultdict(int)
    kept: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []
    for c in ordered:
        pid = str(c.get("pid", "unknown")).strip() or "unknown"
        cap = int(ov.get(pid, default_cap))
        if counts[pid] >= cap:
            dc = dict(c)
            dc["drop_reason"] = f"pid_cap({pid}:{cap})"
            dropped.append(dc)
        else:
            counts[pid] += 1
            kept.append(c)
    return kept, dropped


# ---------------------------------------------------------------------------
# Metadata Honesty & MAST Exposure Formatting
# ---------------------------------------------------------------------------

def format_mast_exposure(per_filter_seconds: Dict[str, float]) -> str:
    """Format honest exposure string from real MAST t_exptime values."""
    clean = [(k.strip(), float(v)) for k, v in per_filter_seconds.items() if v and float(v) > 0]
    if not clean:
        return ""
    total = sum(v for _, v in clean)
    parts = " / ".join(f"{k} {v:,.0f}s" for k, v in sorted(clean))
    return f"{total:,.0f}s total ({parts})"


def count_explicit_filters(filter_str: str) -> int:
    """Count distinct explicit Fxxx filter tokens in a filter string."""
    toks = [t.upper() for t in re.split(r"[\s,;+/·|]+", str(filter_str or "")) if t.strip()]
    return len({t for t in toks if FILTER_TOKEN_RE.match(t)})


def audit_plate_metadata(item: Dict[str, Any], collection: str = "JWST") -> List[str]:
    """Return list of metadata honesty issues for a single plate object."""
    issues: List[str] = []
    name = str(item.get("name", ""))
    edition = str(item.get("edition", ""))
    note = str(item.get("note", ""))
    exp = str(item.get("exposure", ""))
    credit = str(item.get("credit", "")).strip()
    filters = str(item.get("filters") or item.get("wavelengths") or "")

    # 1. Hype-word check
    check_txt = f"{name} | {edition} | {note}"
    m_hype = HYPE_RE.search(check_txt)
    if m_hype:
        issues.append(f"hype:{m_hype.group(0).lower()}")

    # 2. Exposure honesty check (dimensions/release text should not masquerade as exposure)
    if exp and not TIME_UNIT_RE.search(exp):
        if NON_TIME_HINT_RE.search(exp):
            issues.append("non_time_exposure")

    # 3. Credit presence
    if not credit:
        issues.append("missing_credit")

    # 4. Pure 3+ label vs actual filter count
    if collection == "JWST":
        is_pure = bool(item.get("pure_band")) or ("pure 3+" in edition.lower())
        if is_pure:
            nf = count_explicit_filters(filters)
            if 0 < nf < 3:
                issues.append(f"pure3_lt3_filters({nf})")

    # 5. Spike/jet wording warning (requires manual visual confirmation)
    if JET_CLAIM_RE.search(name):
        issues.append("verify_jet_not_spike")

    return issues


# ---------------------------------------------------------------------------
# Deterministic Selftest
# ---------------------------------------------------------------------------

def _make_clean_galaxy(w: int = 320, h: int = 320) -> Image.Image:
    cx, cy = w / 2.0, h / 2.0
    data = bytearray(w * h * 3)
    idx = 0
    for y in range(h):
        dy = y - cy
        for x in range(w):
            dx = x - cx
            r = math.hypot(dx, dy)
            ang = math.atan2(dy, dx)
            arm = 1.0 + 0.45 * math.sin(2.0 * ang + r / 18.0)
            sig = 155.0 * math.exp(-r / 42.0) * arm
            data[idx] = min(240, max(0, int(10 + sig * 1.05)))
            data[idx + 1] = min(240, max(0, int(10 + sig * 0.78)))
            data[idx + 2] = min(240, max(0, int(12 + sig * (0.45 + 0.65 * math.exp(-r / 90.0)))))
            idx += 3
    return Image.frombytes("RGB", (w, h), bytes(data))


def run_selftest() -> int:
    clean = _make_clean_galaxy()

    # 1. Clean galaxy passes artifact gates and gets solid jewel score
    art_clean = inspect_artifacts(clean)
    js_clean = score_jewel(clean)
    assert art_clean["artifact_ok"], f"Clean galaxy falsely flagged: {art_clean}"
    assert js_clean["score"] >= 30.0, f"Unexpectedly low jewel score: {js_clean}"

    # 2. Horizontal banding caught & reduced by destripe_rows
    banded = clean.copy()
    bpx = list(banded.getdata())
    bw, bh = banded.size
    for y in range(bh):
        off = 22 if (y % 4 < 2) else -8
        for x in range(bw):
            r, g, b = bpx[y * bw + x]
            bpx[y * bw + x] = (
                max(0, min(255, r + off)),
                max(0, min(255, g + off)),
                max(0, min(255, b + off)),
            )
    banded.putdata(bpx)
    b_before = detect_banding(banded)
    assert b_before["banding_flag"], f"Banding detector missed stripes: {b_before}"
    fixed = destripe_rows(banded, strength=0.95)
    b_after = detect_banding(fixed)
    assert b_after["banding_hp_std"] < b_before["banding_hp_std"] * 0.25 and not b_after["banding_flag"], (
        f"Destriper ineffective: before={b_before} after={b_after}"
    )

    # 3. Solid blue detector-gap bar caught
    gap = clean.copy()
    gpx = list(gap.getdata())
    for y in range(bh):
        for x in range(120, 126):
            gpx[y * bw + x] = (15, 65, 235)
    gap.putdata(gpx)
    assert detect_gap_bars(gap)["gap_bar_flag"], "Gap-bar detector missed blue detector bar"

    # 4. Chromatic fringing caught (bipolar extreme orange + blue halos)
    fringe = clean.copy()
    fpx = list(fringe.getdata())
    for y in range(bh):
        for x in range(bw):
            if 50 <= x < 140 and 80 <= y < 220:
                fpx[y * bw + x] = (205, 85, 20)
            elif 180 <= x < 270 and 80 <= y < 220:
                fpx[y * bw + x] = (20, 80, 210)
    fringe.putdata(fpx)
    assert detect_fringing(fringe)["fringe_flag"], "Fringing detector missed blue/orange split"

    # 5. Core-protected asinh stretch preserves non-zero dynamic range & doesn't whiteout
    st = asinh_core_stretch(clean)
    assert ImageStat.Stat(st).stddev[0] > 15.0, "asinh_core_stretch crushed contrast"
    ns = neutralize_sky_and_highlights(clean)
    assert ns.size == clean.size

    # 6. Auto-trim strips white press borders
    wb = Image.new("RGB", (340, 340), (252, 252, 252))
    wb.paste(clean, (10, 10))
    trimmed, did_trim = auto_trim_borders(wb)
    assert did_trim and trimmed.size == (320, 320), f"Border trim failed: {did_trim} {trimmed.size}"

    # 7. PID diversity cap (default 8) + cross-collection dedup + RA/Dec sep
    cands = [{"pid": "5594", "score": 90 - i, "id": i} for i in range(12)]
    kept, dropped = enforce_pid_caps(cands, default_cap=8)
    assert len(kept) == 8 and len(dropped) == 4, f"PID cap failed: {len(kept)}/{len(dropped)}"
    cats = {
        "JWST": [{"plate": 1, "name": "NGC 1097 — Barred Spiral", "constellation": "RA 41.579°, Dec -30.275°"}],
        "CHANDRA": [{"plate": "CH-1", "name": "Cassiopeia A — SNR", "coords": "RA 350.85°, Dec +58.815°"}],
    }
    assert check_cross_collection_duplicate("NGC-1097 Wide", cats), "Name dedup failed"
    assert check_cross_collection_duplicate("Unknown Knot", cats, ra=350.85, dec=58.82), "Coord dedup failed"
    assert angular_sep_arcmin(0.0, 0.0, 0.0, 1.0) > 59.9

    # 8. Metadata honesty checks
    bad_meta = {
        "name": "3C 66B — Blue Relativistic Jet",
        "edition": "ESA/Webb Official · Unseen Target",
        "filters": "F150W / F322W2",
        "pure_band": True,
        "exposure": "Pure 2-band clean crop (1,080×1,080)",
        "credit": "",
    }
    issues = audit_plate_metadata(bad_meta, "JWST")
    for expected in ("hype:unseen", "non_time_exposure", "missing_credit", "pure3_lt3_filters(2)", "verify_jet_not_spike"):
        assert expected in issues, f"Missing expected metadata issue {expected}: {issues}"
    exp_s = format_mast_exposure({"F277W": 2104, "F356W": 601, "F444W": 515})
    assert exp_s == "3,220s total (F277W 2,104s / F356W 601s / F444W 515s)", exp_s

    print(json.dumps({
        "selftest_pass": True,
        "mode": "numpy" if HAS_NUMPY else "pure-pil",
        "clean_score": js_clean["score"],
        "banding_reduction": f"{b_before['banding_score']}->{b_after['banding_score']}",
        "checks": 8,
    }, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="IRIS Gem Core v1.0")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="Run deterministic core library self-tests")
    args = ap.parse_args()
    if args.cmd == "selftest":
        return run_selftest()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
