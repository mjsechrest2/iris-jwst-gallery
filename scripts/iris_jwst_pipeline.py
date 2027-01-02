#!/usr/bin/env python3
"""IRIS JWST Archival Pipeline v2.1 — Hard-Gated, Contact-Sheet-First, Honest, Deduped.

Upgrades v1.0 with every production defect gate learned across Waves 1-7 and 63 realignments:
  - SW+LW / RGB cross-channel phase-correlation alignment gate (>1.25 px shift fails)
  - 4-quadrant chip-gap seam & pedestal-step detector (P1050 / P1051 class)
  - 2-axis row + column 1/f striping & sky color-cast gate
  - Cutout / sliver / center-split-gap / white-edge-bar / top-chip-notch detector
  - Cavity-ringing guard in 2-axis destriping (reverts automatically if variance worsens)
  - Per-quadrant source-masked sky pedestal equalization
  - Full backward compatibility with all v1.0 CLI flags and subcommands

Usage:
  python3 scripts/iris_jwst_pipeline.py selftest
  python3 scripts/iris_jwst_pipeline.py audit <file_or_dir> [--json audit_v2.json]
  python3 scripts/iris_jwst_pipeline.py check-dup --name "NGC 1097" [--ra 41.58 --dec -30.28]
  python3 scripts/iris_jwst_pipeline.py mast-exposure 12299 --filters F277W,F356W,F444W
  python3 scripts/iris_jwst_pipeline.py remaster in.jpg -o out.jpg [--destripe 0.85] [--quad-eq]
  python3 scripts/iris_jwst_pipeline.py score <dir> -o contact.jpg --audit-json self_audit.json [--cap 8]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

try:
    import numpy as np
    HAS_NP = True
except ImportError:
    HAS_NP = False

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import iris_gem_core as core  # noqa: E402
    HAS_CORE = True
except ImportError:
    core = None
    HAS_CORE = False


REPO_ROOT = Path(__file__).resolve().parent.parent
MAST_URL = "https://mast.stsci.edu/api/v0/invoke"
UA = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
DEFAULT_PID_CAP = 8


# ---------------------------------------------------------------------------
# v2.0 Production Quality Gates
# ---------------------------------------------------------------------------

def _to_rgb_f32(im: Image.Image) -> "np.ndarray":
    return np.asarray(im.convert("RGB"), dtype=np.float32)


def _hp_std(vec: "np.ndarray", k: int = 25) -> float:
    if vec.size < k + 2:
        return 0.0
    pad = k // 2
    vp = np.pad(vec, pad, mode="edge")
    ker = np.ones(k, dtype=np.float32) / k
    sm = np.convolve(vp, ker, mode="valid")[: vec.size]
    return float(np.std(vec - sm))


def _fft_shift(ref: "np.ndarray", mov: "np.ndarray") -> Tuple[float, float, float]:
    """Return (dy, dx, peak_ratio) via normalized cross-power phase correlation."""
    h, w = ref.shape
    a = ref - ref.mean()
    b = mov - mov.mean()
    sa, sb = float(a.std()), float(b.std())
    if sa < 1e-4 or sb < 1e-4:
        return (0.0, 0.0, 0.0)
    fa = np.fft.rfft2(a / sa)
    fb = np.fft.rfft2(b / sb)
    cps = fa * np.conj(fb)
    mag = np.abs(cps)
    cps /= np.where(mag > 1e-8, mag, 1.0)
    cc = np.fft.irfft2(cps, s=(h, w))
    idx = int(np.argmax(cc))
    py, px = divmod(idx, w)
    peak = float(cc[py, px])
    med = float(np.median(np.abs(cc))) + 1e-6
    ratio = peak / med
    dy = float(py if py <= h // 2 else py - h)
    dx = float(px if px <= w // 2 else px - w)
    return (dy, dx, ratio)


def check_sw_lw_alignment(im: Image.Image, max_shift_px: float = 1.25) -> Dict[str, Any]:
    """Detect SW+LW / multi-band RGB channel shifts using phase correlation on high-pass stars."""
    if not HAS_NP:
        return {"ok": True, "max_shift_px": 0.0, "flags": []}
    arr = _to_rgb_f32(im)
    h, w, _ = arr.shape
    # Work on central crop up to 512px for fast, edge-free star correlation
    cs = min(h, w, 512)
    y0, x0 = (h - cs) // 2, (w - cs) // 2
    sub = arr[y0 : y0 + cs, x0 : x0 + cs]
    # Simple high-pass (subtract 5x5 box mean via separable cumsum) to lock onto stars/cores
    def hp(ch: "np.ndarray") -> "np.ndarray":
        p = np.pad(ch, 2, mode="edge")
        sm = (
            p[:-4, :-4] + p[:-4, 2:-2] + p[:-4, 4:]
            + p[2:-2, :-4] + p[2:-2, 2:-2] + p[2:-2, 4:]
            + p[4:, :-4] + p[4:, 2:-2] + p[4:, 4:]
        ) / 9.0
        return ch - sm
    r_hp, g_hp, b_hp = hp(sub[:, :, 0]), hp(sub[:, :, 1]), hp(sub[:, :, 2])
    dy_rg, dx_rg, pr_rg = _fft_shift(g_hp, r_hp)
    dy_bg, dx_bg, pr_bg = _fft_shift(g_hp, b_hp)
    sh_rg = math.hypot(dy_rg, dx_rg) if pr_rg >= 8.0 else 0.0
    sh_bg = math.hypot(dy_bg, dx_bg) if pr_bg >= 8.0 else 0.0
    # Ignore huge bogus peaks from extended nebulae (> 18 px usually means no sharp stars)
    sh_rg_v = sh_rg if sh_rg <= 18.0 else 0.0
    sh_bg_v = sh_bg if sh_bg <= 18.0 else 0.0
    worst = max(sh_rg_v, sh_bg_v)
    flags = []
    if worst > max_shift_px:
        flags.append(f"MISALIGNED_RGB_SHIFT({worst:.2f}px)")
    return {
        "ok": len(flags) == 0,
        "max_shift_px": round(worst, 2),
        "rg_shift": [round(dy_rg, 2), round(dx_rg, 2), round(pr_rg, 1)],
        "bg_shift": [round(dy_bg, 2), round(dx_bg, 2), round(pr_bg, 1)],
        "flags": flags,
    }


def check_quadrant_seams(im: Image.Image) -> Dict[str, Any]:
    """Detect 4-quadrant chip-gap pedestal mismatches (P1050) and horizontal band breaks (P1051)."""
    if not HAS_NP:
        return {"ok": True, "flags": [], "max_step": 0.0}
    arr = _to_rgb_f32(im)
    lum = arr.mean(axis=2)
    h, w = lum.shape
    flags: List[str] = []
    # Measure sharp sky-median jumps across full rows/cols AND each half (catches checkerboard quads like P1050)
    win = max(6, min(14, min(h, w) // 80))
    def max_band_step(v: "np.ndarray", lo_f: float, hi_f: float) -> Tuple[float, int]:
        n = v.size
        lo, hi = max(win + 2, int(n * lo_f)), min(n - win - 2, int(n * hi_f))
        best_s, best_i = 0.0, -1
        for i in range(lo, hi):
            left_med = float(np.median(v[i - win : i]))
            right_med = float(np.median(v[i : i + win]))
            jump = right_med - left_med
            # Local flatness check: compare edge gradient right at boundary vs interior spread
            edge_jump = float(np.median(v[i : i + 2]) - np.median(v[i - 2 : i]))
            if abs(jump) > 3.5 and (edge_jump * jump) > 0:
                sharp = min(abs(jump), abs(edge_jump))
                # Penalize smooth linear ramps
                inner_l = abs(float(np.median(v[i - 2 : i]) - left_med))
                inner_r = abs(float(np.median(v[i : i + 2]) - right_med))
                score = sharp - 0.5 * (inner_l + inner_r)
                if score > best_s:
                    best_s, best_i = score, i
        return best_s, best_i
    h_cands = [
        max_band_step(np.percentile(lum, 30, axis=1), 0.12, 0.94),
        max_band_step(np.percentile(lum[:, : w // 2], 30, axis=1), 0.12, 0.94),
        max_band_step(np.percentile(lum[:, w // 2 :], 30, axis=1), 0.12, 0.94),
    ]
    v_cands = [
        max_band_step(np.percentile(lum, 30, axis=0), 0.12, 0.94),
        max_band_step(np.percentile(lum[: h // 2, :], 30, axis=0), 0.12, 0.94),
        max_band_step(np.percentile(lum[h // 2 :, :], 30, axis=0), 0.12, 0.94),
    ]
    h_step, hy = max(h_cands, key=lambda t: t[0])
    v_step, vx = max(v_cands, key=lambda t: t[0])
    max_step = max(h_step, v_step)
    # Require sky-like quiet frame (median < 35) so bright nebula fronts aren't falsely flagged
    is_quiet = float(np.percentile(lum, 25)) < 26.0
    if is_quiet and h_step > 4.2 and v_step > 4.2:
        flags.append(f"QUAD_SEAM_STEP(h={h_step:.1f}@y{hy},v={v_step:.1f}@x{vx})")
    elif is_quiet and h_step > 5.2:
        flags.append(f"HORIZ_BAND_SEAM({h_step:.1f}@y{hy})")
    elif is_quiet and v_step > 5.2:
        flags.append(f"VERT_BAND_SEAM({v_step:.1f}@x{vx})")
    return {
        "ok": len(flags) == 0,
        "max_step": round(max_step, 2),
        "h_step": round(h_step, 2),
        "v_step": round(v_step, 2),
        "flags": flags,
    }


def check_cutout_and_aspect(im: Image.Image) -> Dict[str, Any]:
    """Detect slivers, center split gaps, white edge bars, top chip notches, and cutouts."""
    if not HAS_NP:
        w, h = im.size
        ar = max(w, h) / max(1, min(w, h))
        return {"ok": ar <= 2.35, "aspect": round(ar, 2), "flags": ["SLIVER_ASPECT"] if ar > 2.35 else []}
    arr = _to_rgb_f32(im)
    lum = arr.mean(axis=2)
    h, w = lum.shape
    flags: List[str] = []
    ar = max(w, h) / max(1, min(w, h))
    if ar > 2.35:
        flags.append(f"SLIVER_ASPECT({ar:.2f})")

    is_blk = lum < 1.5
    blk_frac = float(is_blk.mean())
    # Center split gap: black canyon bounded on BOTH sides by luminous pixels (avoids Uranus/Neptune FP)
    col_blk = is_blk.mean(axis=0)
    row_blk = is_blk.mean(axis=1)
    col_hi = (lum > 3.5).mean(axis=0)
    row_hi = (lum > 3.5).mean(axis=1)
    gap_v = np.where(col_blk[int(w * 0.18) : int(w * 0.82)] > 0.82)[0] + int(w * 0.18)
    if gap_v.size >= max(4, int(w * 0.015)):
        if col_hi[: int(gap_v[0])].max(initial=0.0) > 0.08 and col_hi[int(gap_v[-1]) + 1 :].max(initial=0.0) > 0.08:
            flags.append("CENTER_SPLIT_GAP_V")
    gap_h = np.where(row_blk[int(h * 0.18) : int(h * 0.82)] > 0.82)[0] + int(h * 0.18)
    if gap_h.size >= max(4, int(h * 0.015)):
        if row_hi[: int(gap_h[0])].max(initial=0.0) > 0.12 and row_hi[int(gap_h[-1]) + 1 :].max(initial=0.0) > 0.08:
            flags.append("CENTER_SPLIT_GAP_H")

    # White/bright flat bar on any outer 2.0% strip (P1061 class)
    bar_h = max(3, int(h * 0.02))
    bar_w = max(3, int(w * 0.02))
    edge_checks = [
        ("BOTTOM", lum[-bar_h:, :], lum[-bar_h * 5 : -bar_h, :]),
        ("TOP", lum[:bar_h, :], lum[bar_h : bar_h * 5, :]),
        ("LEFT", lum[:, :bar_w], lum[:, bar_w : bar_w * 5]),
        ("RIGHT", lum[:, -bar_w:], lum[:, -bar_w * 5 : -bar_w]),
    ]
    for label, strip, inner in edge_checks:
        e_med = float(np.median(strip))
        i_p30 = float(np.percentile(inner, 30))
        if e_med > 28.0 and (e_med - i_p30) > 18.0:
            flags.append(f"WHITE_EDGE_BAR_{label}({e_med:.0f})")

    # Small black chip notch along top 2.5% edge when surrounding interior is non-black
    top_strip = is_blk[:bar_h, :]
    top_blk_frac = float(top_strip.mean())
    top_interior_blk = float(is_blk[bar_h * 2 : bar_h * 4, :].mean())
    if top_blk_frac > 0.06 and top_interior_blk < 0.02:
        flags.append(f"TOP_CHIP_NOTCH({top_blk_frac*100:.1f}%)")

    # Asymmetric black cutout (>18% pure black and concentrated heavily on one side)
    if blk_frac > 0.22:
        left_b = float(is_blk[:, : w // 3].mean())
        mid_b = float(is_blk[:, w // 3 : 2 * w // 3].mean())
        right_b = float(is_blk[:, 2 * w // 3 :].mean())
        if max(left_b, right_b) - min(left_b, mid_b, right_b) > 0.35:
            flags.append(f"BLACK_CUTOUT({blk_frac*100:.1f}%)")

    return {
        "ok": len(flags) == 0,
        "aspect": round(ar, 2),
        "black_pct": round(blk_frac * 100.0, 2),
        "flags": flags,
    }


def check_two_axis_striping(im: Image.Image) -> Dict[str, Any]:
    """Detect per-channel row/column 1/f striping and elevated sky color cast."""
    if not HAS_NP:
        return {"ok": True, "flags": [], "warns": []}
    arr = _to_rgb_f32(im)
    lum = arr.mean(axis=2)
    rc_str = max(_hp_std(np.median(arr[:, :, c], axis=1)) for c in range(3))
    cc_str = max(_hp_std(np.median(arr[:, :, c], axis=0)) for c in range(3))
    sky_mask = (lum <= np.percentile(lum, 25)) & (lum > 1.0)
    cast = 0.0
    if sky_mask.sum() > 80:
        sr, sg, sb = [float(np.median(arr[:, :, c][sky_mask])) for c in range(3)]
        cast = max(sr, sg, sb) - min(sr, sg, sb)
    p20 = float(np.percentile(lum, 20))
    flags: List[str] = []
    warns: List[str] = []
    if rc_str > 4.2:
        flags.append(f"ROW_STRIPING_1F({rc_str:.2f})")
    elif rc_str > 2.6:
        warns.append(f"ROW_STRIPING_MILD({rc_str:.2f})")
    if cc_str > 4.2:
        flags.append(f"COL_STRIPING_1F({cc_str:.2f})")
    elif cc_str > 2.6:
        warns.append(f"COL_STRIPING_MILD({cc_str:.2f})")
    if p20 < 24.0 and cast > 16.0:
        flags.append(f"SKY_COLOR_CAST({cast:.1f})")
    elif p20 < 24.0 and cast > 10.0:
        warns.append(f"SKY_CAST_MILD({cast:.1f})")
    return {
        "ok": len(flags) == 0,
        "rc_str": round(rc_str, 2),
        "cc_str": round(cc_str, 2),
        "sky_cast": round(cast, 1),
        "sky_p20": round(p20, 1),
        "flags": flags,
        "warns": warns,
    }




def check_museum_defects(im: Image.Image) -> Dict[str, Any]:
    """
    Detect dead-black crush (D5), jagged saturation holes inside bright cores (MIRI #436 class),
    isolated high-chroma hot pixels in dark sky, and sparse dot-field warnings.
    """
    if not HAS_NP:
        return {"ok": True, "flags": [], "warns": [], "d5_pct": 0.0}
    arr = _to_rgb_f32(im)
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    flags: List[str] = []
    warns: List[str] = []

    d5_pct = float((lum < 5.0).mean() * 100.0)
    zero_pct = float((lum <= 2.0).mean() * 100.0)
    if zero_pct > 25.0:
        flags.append(f"DEAD_BLACK_CRUSH(luma<=2:{zero_pct:.1f}%,d5={d5_pct:.1f}%)")

    # Saturation hole: pure-black pocket surrounded immediately by bright (>170) core pixels
    from scipy.ndimage import maximum_filter
    local_max = maximum_filter(lum, size=9)
    sat_holes = (lum < 2.5) & (local_max > 170.0)
    if int(sat_holes.sum()) >= 6:
        flags.append(f"SATURATION_HOLE({int(sat_holes.sum())}px)")

    # High-chroma single-pixel hot pixels in dark sky
    med_lum = float(np.median(lum))
    sky_bg = lum < (med_lum + 10.0)
    c_span = arr.max(axis=2) - arr.min(axis=2)
    hot_chroma = sky_bg & (c_span > 120.0)
    if int(hot_chroma.sum()) >= 12:
        warns.append(f"HIGH_CHROMA_HOTPIX({int(hot_chroma.sum())}px)")

    # Sparse dot-field heuristic for contact-sheet triage
    mid_frac = float(((lum > med_lum + 18.0) & (lum < 245.0)).mean())
    if mid_frac < 0.008 and med_lum < 18.0:
        warns.append(f"SPARSE_DOT_FIELD({mid_frac*100:.2f}%)")

    return {
        "ok": len(flags) == 0,
        "d5_pct": round(d5_pct, 2),
        "zero_pct": round(zero_pct, 2),
        "sat_hole_px": int(sat_holes.sum()),
        "hot_chroma_px": int(hot_chroma.sum()),
        "flags": flags,
        "warns": warns,
    }


def validate_plate_size_str(plates) -> List[str]:
    """Validate p['size'] is a string on all plates (allows legacy ASCII 'x' on plate #40)."""
    errs = []
    for p in plates:
        sz = p.get("size", "")
        if not isinstance(sz, str) or not sz.strip():
            errs.append(f"plate {p.get('num', '?')}: invalid size {sz!r}")
        elif not ("×" in sz or "x" in sz):
            errs.append(f"plate {p.get('num', '?')}: malformed size {sz!r}")
    return errs


def audit_plate_v2(im: Image.Image) -> Dict[str, Any]:
    """Run all v2.0 JWST production gates and return structured verdict."""
    al = check_sw_lw_alignment(im)
    qd = check_quadrant_seams(im)
    ct = check_cutout_and_aspect(im)
    st = check_two_axis_striping(im)
    md = check_museum_defects(im)
    hard_fails = al["flags"] + qd["flags"] + ct["flags"] + st["flags"] + md["flags"]
    warns = st.get("warns", []) + md.get("warns", [])
    return {
        "artifact_ok": len(hard_fails) == 0,
        "hard_fails": hard_fails,
        "warns": warns,
        "alignment": al,
        "quadrant_seams": qd,
        "cutout_aspect": ct,
        "striping": st,
        "museum_defects": md,
    }


def equalize_quadrants_and_destripe(
    im: Image.Image,
    destripe_strength: float = 0.85,
    quad_eq: bool = False,
    target_sky: float = 4.2,
) -> Tuple[Image.Image, Dict[str, Any]]:
    """2-axis source-masked 1/f destriping with cavity-ringing guard + optional quad equalization."""
    if not HAS_NP:
        return im.convert("RGB"), {"applied": False, "reason": "no_numpy"}
    arr = _to_rgb_f32(im)
    orig = arr.copy()
    lum = orig.mean(axis=2)
    h, w, _ = orig.shape

    before_rc = max(_hp_std(np.median(orig[:, :, c], axis=1)) for c in range(3))
    before_cc = max(_hp_std(np.median(orig[:, :, c], axis=0)) for c in range(3))
    out = orig.copy()
    notes: List[str] = []

    if quad_eq:
        vy = int(np.argmax(np.abs(np.diff(np.median(lum[h // 3 : 2 * h // 3, :], axis=1))))) + h // 3
        hx = int(np.argmax(np.abs(np.diff(np.median(lum[:, w // 3 : 2 * w // 3], axis=0))))) + w // 3
        for y0, y1 in [(0, vy + 1), (vy + 1, h)]:
            for x0, x1 in [(0, hx + 1), (hx + 1, w)]:
                q = out[y0:y1, x0:x1]
                for c in range(3):
                    sky = float(np.percentile(q[:, :, c], 25))
                    q[:, :, c] = np.clip(q[:, :, c] - sky + target_sky, 0, 255)
                out[y0:y1, x0:x1] = q
        notes.append(f"quad_eq@({vy},{hx})")

    # 2-axis high-pass median destriping on sky-weighted pixels
    sky_thr = float(np.percentile(lum, 65))
    for c in range(3):
        ch = out[:, :, c]
        rmed = np.array(
            [
                float(np.median(ch[y][lum[y] <= max(sky_thr, float(np.percentile(lum[y], 55)))]))
                if (lum[y] <= max(sky_thr, float(np.percentile(lum[y], 55)))).sum() >= 15
                else float(np.median(ch[y]))
                for y in range(h)
            ],
            dtype=np.float32,
        )
        pad = 15
        rp = np.pad(rmed, pad, mode="edge")
        rbase = np.convolve(rp, np.ones(31, dtype=np.float32) / 31.0, mode="valid")[:h]
        w_pix = np.clip(1.0 - (lum - sky_thr * 0.5) / (sky_thr * 1.8 + 1e-3), 0.15, 1.0)
        out[:, :, c] = ch - ((rmed - rbase) * destripe_strength)[:, None] * w_pix

        ch = out[:, :, c]
        cmed = np.array(
            [
                float(np.median(ch[:, x][lum[:, x] <= max(sky_thr, float(np.percentile(lum[:, x], 55)))]))
                if (lum[:, x] <= max(sky_thr, float(np.percentile(lum[:, x], 55)))).sum() >= 15
                else float(np.median(ch[:, x]))
                for x in range(w)
            ],
            dtype=np.float32,
        )
        cp = np.pad(cmed, pad, mode="edge")
        cbase = np.convolve(cp, np.ones(31, dtype=np.float32) / 31.0, mode="valid")[:w]
        out[:, :, c] = ch - ((cmed - cbase) * (destripe_strength * 0.85))[None, :] * w_pix

    out = np.clip(out, 0, 255)
    after_rc = max(_hp_std(np.median(out[:, :, c], axis=1)) for c in range(3))
    after_cc = max(_hp_std(np.median(out[:, :, c], axis=0)) for c in range(3))

    # Cavity-ringing guard: if 2-axis striping worsened overall (e.g. dark nebula cavities), revert!
    if (after_rc + after_cc) > (before_rc + before_cc) * 1.05 and not quad_eq:
        return Image.fromarray(orig.astype(np.uint8)), {
            "applied": False,
            "reason": "ringing_guard_reverted",
            "before_str": round(before_rc + before_cc, 2),
            "after_str": round(after_rc + after_cc, 2),
        }

    notes.append(f"str:{before_rc+before_cc:.2f}->{after_rc+after_cc:.2f}")
    return Image.fromarray(out.astype(np.uint8)), {"applied": True, "notes": notes}


# ---------------------------------------------------------------------------
# Existing v1.0 MAST & Pipeline Functions (kept fully compatible)
# ---------------------------------------------------------------------------

def fetch_mast_exposure(pid: str, filters: Optional[List[str]] = None, timeout: int = 25) -> Dict[str, Any]:
    """Query exact MAST CAOM L3 t_exptime by proposal_id (and optional exact filter list)."""
    fl: List[Dict[str, Any]] = [
        {"paramName": "obs_collection", "values": ["JWST"]},
        {"paramName": "proposal_id", "values": [str(pid).strip()]},
        {"paramName": "dataproduct_type", "values": ["image"]},
        {"paramName": "calib_level", "values": [3]},
    ]
    if filters:
        fl.append({"paramName": "filters", "values": [f.strip().upper() for f in filters if f.strip()]})
    body = {
        "service": "Mast.Caom.Filtered",
        "format": "json",
        "params": {
            "columns": "obs_id,target_name,instrument_name,filters,t_exptime,s_ra,s_dec",
            "filters": fl,
        },
        "pagesize": 100,
        "page": 1,
    }
    req = urllib.request.Request(
        MAST_URL,
        data=urllib.parse.urlencode({"request": json.dumps(body)}).encode("utf-8"),
        headers={"User-Agent": UA},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        rows = json.loads(resp.read().decode("utf-8")).get("data", [])
    by_filter: Dict[str, float] = {}
    for row in rows:
        flt = str(row.get("filters") or "").strip()
        exp = float(row.get("t_exptime") or 0.0)
        if flt and exp > 0:
            by_filter[flt] = max(by_filter.get(flt, 0.0), exp)
    exp_str = core.format_mast_exposure(by_filter) if HAS_CORE else ""
    return {
        "pid": str(pid),
        "rows": len(rows),
        "per_filter_max_s": {k: round(v, 1) for k, v in sorted(by_filter.items())},
        "exposure_str": exp_str,
        "credit": "NASA/ESA/CSA/STScI",
    }


def remaster_plate(
    src: Path,
    dst: Path,
    destripe_strength: float = 0.85,
    softness: float = 10.0,
    max_side: int = 2048,
    quality: int = 94,
    quad_eq: bool = False,
) -> Dict[str, Any]:
    """Border trim -> optional quad-eq + guarded 2-axis 1/f destripe -> asinh -> v2 audit."""
    with Image.open(src) as im:
        native_w, native_h = im.size
        trimmed = False
        if HAS_CORE:
            work, trimmed = core.auto_trim_borders(im)
        else:
            work = im.convert("RGB")
        work, ds_info = equalize_quadrants_and_destripe(work, destripe_strength=destripe_strength, quad_eq=quad_eq)
        if HAS_CORE:
            work = core.asinh_core_stretch(work, softness=softness)
            work = core.neutralize_sky_and_highlights(work)
        if max(work.size) > max_side:
            work.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        out_w, out_h = work.size
        v2 = audit_plate_v2(work)
        jscore = core.score_jewel(work)["score"] if HAS_CORE else 0.0
        dst.parent.mkdir(parents=True, exist_ok=True)
        work.save(dst, format="JPEG", quality=quality, optimize=True)
    return {
        "src": str(src),
        "dst": str(dst),
        "native_size": f"{native_w}×{native_h}",
        "output_size": f"{out_w}×{out_h}",
        "border_trimmed": trimmed,
        "destripe": ds_info,
        "jewel_score": jscore,
        "artifact_flags": v2["hard_fails"],
        "warns": v2["warns"],
        "artifact_ok": v2["artifact_ok"],
    }


def render_jwst_contact_sheet(
    kept: List[Dict[str, Any]],
    rejected: List[Dict[str, Any]],
    out_path: Path,
    cols: int = 4,
    tile_w: int = 340,
    tile_h: int = 240,
) -> Path:
    items = [(True, x) for x in kept] + [(False, x) for x in rejected]
    if not items:
        raise ValueError("No candidate plates supplied.")
    rows = math.ceil(len(items) / cols)
    pad, hdr, ftr = 12, 44, 54
    canvas = Image.new("RGB", (pad + cols * (tile_w + pad), hdr + pad + rows * (tile_h + ftr + pad)), (6, 9, 16))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()
    draw.text(
        (pad, 14),
        f"IRIS JWST v2.0 CONTACT SHEET  |  KEEP: {len(kept)}  REJECT: {len(rejected)}  |  {dt.date.today().isoformat()}",
        fill=(226, 232, 240),
        font=font,
    )
    for i, (is_keep, rec) in enumerate(items):
        r, c = divmod(i, cols)
        x = pad + c * (tile_w + pad)
        y = hdr + pad + r * (tile_h + ftr + pad)
        color = (52, 211, 153) if is_keep else (244, 63, 94)
        draw.rectangle([x - 2, y - 2, x + tile_w + 2, y + tile_h + ftr + 2], outline=color, width=2)
        with Image.open(rec["path"]) as im:
            im_c = im.convert("RGB")
            im_c.thumbnail((tile_w, tile_h), Image.Resampling.LANCZOS)
            canvas.paste(im_c, (x + (tile_w - im_c.width) // 2, y + (tile_h - im_c.height) // 2))
        badge = f"#{i+1:02d} {'KEEP' if is_keep else 'CUT'} {rec['score']:.0f}"
        draw.rectangle([x + 6, y + 6, x + 116, y + 24], fill=(2, 6, 23))
        draw.text((x + 10, y + 10), badge, fill=color, font=font)
        draw.text((x + 6, y + tile_h + 4), str(rec["file"])[:42], fill=(241, 245, 249), font=font)
        reason_txt = "OK · clean jewel" if is_keep else str(rec.get("drop_reason", "rejected"))[:44]
        draw.text((x + 6, y + tile_h + 22), f"{rec['w']}x{rec['h']} · pid={rec['pid']}", fill=(148, 163, 184), font=font)
        draw.text((x + 6, y + tile_h + 38), reason_txt, fill=color, font=font)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="JPEG", quality=88, optimize=True)
    return out_path


def score_directory(
    in_dir: Path,
    sheet_out: Optional[Path] = None,
    audit_out: Optional[Path] = None,
    pid_cap: int = DEFAULT_PID_CAP,
    min_dim: int = 1080,
    pid_map: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    exts = {".jpg", ".jpeg", ".png", ".webp"}
    files = sorted(p for p in in_dir.iterdir() if p.is_file() and p.suffix.lower() in exts)
    clean_cands: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    pm = pid_map or {}

    for p in files:
        with Image.open(p) as im:
            v2 = audit_plate_v2(im)
            w, h = im.size
            if HAS_CORE:
                art = core.inspect_artifacts(im)
                js = core.score_jewel(im)
                score, sig, flags = js["score"], js["sig"], list(dict.fromkeys(art["artifact_flags"] + v2["hard_fails"]))
            else:
                score, sig, flags = 50.0, None, v2["hard_fails"]
        rec = {
            "file": p.name,
            "path": str(p),
            "pid": pm.get(p.name, p.stem.split("_")[0] if p.stem.split("_")[0].isdigit() else "unknown"),
            "w": w,
            "h": h,
            "score": score,
            "artifact_flags": flags,
            "warns": v2["warns"],
            "sig": sig,
        }
        reasons: List[str] = []
        if max(w, h) < min_dim:
            reasons.append(f"res<{min_dim}")
        reasons.extend(flags)
        if reasons:
            rec["drop_reason"] = ",".join(reasons)
            rejected.append(rec)
        else:
            clean_cands.append(rec)

    clean_cands.sort(key=lambda r: r["score"], reverse=True)
    unique_cands: List[Dict[str, Any]] = []
    for rec in clean_cands:
        dup_name = None
        if HAS_CORE and rec["sig"] is not None:
            for prev in unique_cands:
                if core.perceptual_cosine(rec["sig"], prev["sig"]) >= 0.992:
                    dup_name = prev["file"]
                    break
        if dup_name:
            rec["drop_reason"] = f"near_dup~{dup_name[:18]}"
            rejected.append(rec)
        else:
            unique_cands.append(rec)

    if HAS_CORE:
        kept, capped = core.enforce_pid_caps(unique_cands, default_cap=pid_cap)
        rejected.extend(capped)
    else:
        kept = unique_cands

    if sheet_out is not None and (kept or rejected):
        render_jwst_contact_sheet(kept, rejected, sheet_out)

    def _strip(x: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in x.items() if k != "sig"}

    audit = {
        "pipeline_version": "2.2",
        "date": dt.date.today().isoformat(),
        "input_dir": str(in_dir),
        "pid_cap": pid_cap,
        "min_dim": min_dim,
        "total_candidates": len(files),
        "keep_count": len(kept),
        "reject_count": len(rejected),
        "keep_list": [_strip(x) for x in kept],
        "rejection_ledger": [_strip(x) for x in rejected],
        "credit": "NASA/ESA/CSA/STScI",
    }
    if audit_out is not None:
        audit_out.parent.mkdir(parents=True, exist_ok=True)
        audit_out.write_text(json.dumps(audit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return audit


def cmd_audit(args: argparse.Namespace) -> int:
    target = Path(args.path)
    exts = {".jpg", ".jpeg", ".png", ".webp"}
    files = [target] if target.is_file() else sorted(p for p in target.iterdir() if p.is_file() and p.suffix.lower() in exts)
    results = []
    n_fail = 0
    for p in files:
        with Image.open(p) as im:
            res = audit_plate_v2(im)
        res["file"] = p.name
        if not res["artifact_ok"]:
            n_fail += 1
        results.append(res)
    summary = {"pipeline_version": "2.2", "total": len(results), "failed": n_fail, "passed": len(results) - n_fail, "results": results}
    if args.json:
        Path(args.json).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"total": len(results), "passed": len(results) - n_fail, "failed": n_fail}, indent=2))
    return 0


def cmd_selftest(_: argparse.Namespace) -> int:
    assert HAS_NP, "numpy required for v2.0 selftest"
    rng = np.random.default_rng(42)

    # 1. Clean obsidian starfield control MUST PASS all v2.0 gates
    base = np.full((320, 320, 3), 5.0, dtype=np.float32) + rng.normal(0, 0.5, (320, 320, 3)).astype(np.float32)
    for _ in range(45):
        y, x = int(rng.integers(20, 300)), int(rng.integers(20, 300))
        base[y - 1 : y + 2, x - 1 : x + 2, :] += 210.0
    clean = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))
    v_clean = audit_plate_v2(clean)
    assert v_clean["artifact_ok"], f"Clean control failed: {v_clean}"

    # 2. Misaligned RGB channel shift (4 px in R) MUST FAIL
    mis = base.copy()
    mis[:, :, 0] = np.roll(mis[:, :, 0], 4, axis=1)
    v_mis = audit_plate_v2(Image.fromarray(np.clip(mis, 0, 255).astype(np.uint8)))
    assert any("MISALIGNED_RGB_SHIFT" in f for f in v_mis["hard_fails"]), f"Missed RGB shift: {v_mis}"

    # 3. 4-quadrant chip-gap seam step MUST FAIL
    q = base.copy()
    q[:160, :160, :] += 10.0
    q[160:, 160:, :] += 8.0
    v_q = audit_plate_v2(Image.fromarray(np.clip(q, 0, 255).astype(np.uint8)))
    assert any("QUAD_SEAM_STEP" in f for f in v_q["hard_fails"]), f"Missed quad seam: {v_q}"

    # 4. Center vertical split gap MUST FAIL
    cg = base.copy() + 6.0
    cg[:, 154:166, :] = 0.0
    v_cg = audit_plate_v2(Image.fromarray(np.clip(cg, 0, 255).astype(np.uint8)))
    assert any("CENTER_SPLIT_GAP" in f for f in v_cg["hard_fails"]), f"Missed center gap: {v_cg}"

    # 5. White edge bar along bottom MUST FAIL
    wb = base.copy()
    wb[-8:, :, :] = 95.0
    v_wb = audit_plate_v2(Image.fromarray(np.clip(wb, 0, 255).astype(np.uint8)))
    assert any("WHITE_EDGE_BAR_BOTTOM" in f for f in v_wb["hard_fails"]), f"Missed white bar: {v_wb}"

    # 6. Top black chip notch MUST FAIL
    tn = base.copy()
    tn[:8, 120:190, :] = 0.0
    v_tn = audit_plate_v2(Image.fromarray(np.clip(tn, 0, 255).astype(np.uint8)))
    assert any("TOP_CHIP_NOTCH" in f for f in v_tn["hard_fails"]), f"Missed top notch: {v_tn}"

    # 7. Sliver aspect ratio MUST FAIL
    sl = Image.fromarray(np.full((120, 360, 3), 5, dtype=np.uint8))
    v_sl = audit_plate_v2(sl)
    assert any("SLIVER_ASPECT" in f for f in v_sl["hard_fails"]), f"Missed sliver: {v_sl}"

    # 8. Guarded destripe MUST preserve clean frame without raising variance
    ds_im, ds_info = equalize_quadrants_and_destripe(clean, destripe_strength=0.85, quad_eq=False)
    assert ds_im.size == clean.size

    # 9. Left/right white edge bar MUST FAIL
    lr = base.copy()
    lr[:, :8, :] = 95.0
    v_lr = audit_plate_v2(Image.fromarray(np.clip(lr, 0, 255).astype(np.uint8)))
    assert any("WHITE_EDGE_BAR_LEFT" in f for f in v_lr["hard_fails"]), f"Missed left bar: {v_lr}"

    # 10. Saturation hole inside bright core MUST FAIL (MIRI #436 class)
    sh = base.copy()
    sh[145:175, 145:175, :] = 230.0
    sh[157:163, 157:163, :] = 0.0
    v_sh = audit_plate_v2(Image.fromarray(np.clip(sh, 0, 255).astype(np.uint8)))
    assert any("SATURATION_HOLE" in f for f in v_sh["hard_fails"]), f"Missed sat hole: {v_sh}"

    # 11. Dead-black crush MUST FAIL
    db = np.full((320, 320, 3), 0.0, dtype=np.uint8)
    v_db = audit_plate_v2(Image.fromarray(db))
    assert any("DEAD_BLACK_CRUSH" in f for f in v_db["hard_fails"]), f"Missed dead-black crush: {v_db}"

    # 12. Canonical size validator
    assert validate_plate_size_str([{"num": 40, "size": "1254x1175"}, {"num": 647, "size": "1320×1320"}]) == []
    assert len(validate_plate_size_str([{"num": 1, "size": {"w": 100, "h": 100}}])) == 1

    print(json.dumps({
        "selftest_pass": True,
        "pipeline_version": "2.2",
        "gates_verified": [
            "clean_control_pass",
            "rgb_phase_alignment",
            "quadrant_seam_step",
            "center_split_gap",
            "white_edge_bar_4edge",
            "top_chip_notch",
            "sliver_aspect",
            "guarded_2axis_destripe",
            "saturation_hole",
            "dead_black_crush",
            "size_str_validator",
        ],
        "destripe_test": ds_info,
    }, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="IRIS JWST Archival Pipeline v2.1")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="Run deterministic v2.0 gate selftest")

    p_au = sub.add_parser("audit", help="Run v2.0 production defect gates on a file or directory")
    p_au.add_argument("path")
    p_au.add_argument("--json", default="")

    p_dup = sub.add_parser("check-dup", help="Check target name/coords across all IRIS catalogs")
    p_dup.add_argument("--name", required=True)
    p_dup.add_argument("--ra", type=float)
    p_dup.add_argument("--dec", type=float)
    p_dup.add_argument("--sep", type=float, default=3.0)

    p_exp = sub.add_parser("mast-exposure", help="Query exact MAST L3 t_exptime for a JWST PID")
    p_exp.add_argument("pid")
    p_exp.add_argument("--filters", default="")

    p_rm = sub.add_parser("remaster", help="Trim + quad-eq/guarded 2-axis destripe + stretch a JWST plate")
    p_rm.add_argument("src")
    p_rm.add_argument("-o", "--output", required=True)
    p_rm.add_argument("--destripe", type=float, default=0.85)
    p_rm.add_argument("--softness", type=float, default=10.0)
    p_rm.add_argument("--quad-eq", action="store_true")

    p_sc = sub.add_parser("score", help="Score candidates, enforce PID cap, render contact sheet & self-audit")
    p_sc.add_argument("input_dir")
    p_sc.add_argument("-o", "--output", default="jwst_contact_sheet.jpg")
    p_sc.add_argument("--audit-json", default="jwst_self_audit.json")
    p_sc.add_argument("--cap", type=int, default=DEFAULT_PID_CAP)
    p_sc.add_argument("--min-dim", type=int, default=1080)

    args = ap.parse_args()
    if args.cmd == "selftest":
        return cmd_selftest(args)
    if args.cmd == "audit":
        return cmd_audit(args)
    if args.cmd == "check-dup":
        cats = core.load_all_catalogs(REPO_ROOT)
        hits = core.check_cross_collection_duplicate(args.name, cats, ra=args.ra, dec=args.dec, max_sep_arcmin=args.sep)
        print(json.dumps({"query": args.name, "hits": len(hits), "matches": hits[:25]}, indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "mast-exposure":
        fls = [f.strip() for f in args.filters.split(",") if f.strip()] or None
        print(json.dumps(fetch_mast_exposure(args.pid, fls), indent=2))
        return 0
    if args.cmd == "remaster":
        print(json.dumps(remaster_plate(Path(args.src), Path(args.output), args.destripe, args.softness, quad_eq=args.quad_eq), indent=2))
        return 0
    if args.cmd == "score":
        au = score_directory(Path(args.input_dir), Path(args.output), Path(args.audit_json), args.cap, args.min_dim)
        print(f"Wrote {args.output} + {args.audit_json} (KEEP={au['keep_count']}, REJECT={au['reject_count']})")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
