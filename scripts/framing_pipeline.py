#!/usr/bin/env python3
"""
OURANOS IRIS — Automated Framing & Cropping Pipeline (v1.0)

Enforces museum-grade composition, generous negative space, native-resolution
integrity, and chip-gap/defect avoidance across HST, JWST, Roman WFI, and
Chandra plates (see docs/FRAMING_STANDARD.md).

Key guarantees:
  - Minimum native crop size floor (>= 800 px hard, >= 900 px target)
  - Maximum upscale cap (<= 1.50x) to prevent soft Lanczos postage-stamp zoom
  - Target linear subject fill fraction of 35%–60% (default 45%)
  - Directional asymmetry offset (core anchored opposite faint tidal tail/jet)
  - Flexible aspect ratios ('1:1', '4:3', '3:2', '16:10', '16:9', '4:5', 'auto')
  - Minimal defect-avoidance shifting without shrinking below min_native_px
  - Structured pass/warn/fail QC report with honest provenance metadata
"""
from __future__ import annotations

import argparse
import json
import math
from typing import Dict, List, Optional, Tuple

import numpy as np

ASPECT_RATIOS: Dict[str, float] = {
    "1:1": 1.0,
    "4:3": 4.0 / 3.0,
    "3:2": 3.0 / 2.0,
    "16:10": 16.0 / 10.0,
    "16:9": 16.0 / 9.0,
    "4:5": 4.0 / 5.0,
    "2:3": 2.0 / 3.0,
    "3:4": 3.0 / 4.0,
}

# Hard floors and targets aligned with docs/FRAMING_STANDARD.md
HARD_MIN_NATIVE_PX = 800
TARGET_MIN_NATIVE_PX = 900
MAX_UPSCALE_FACTOR = 1.50
MIN_FILL_FRACTION = 0.20
TARGET_FILL_MIN = 0.35
TARGET_FILL_MAX = 0.60
MAX_FILL_FRACTION = 0.75
MIN_EDGE_MARGIN_PCT = 8.0
MAX_DEFECT_OVERLAP_PCT = 2.0


def _robust_sky_stats(arr: np.ndarray) -> Tuple[float, float]:
    """Return (median, robust_sigma) over finite non-zero pixels."""
    vals = arr[np.isfinite(arr) & (arr != 0)]
    if vals.size < 32:
        return 0.0, 1e-6
    med = float(np.median(vals))
    mad = float(np.median(np.abs(vals - med)))
    sig = max(mad * 1.4826, 1e-6)
    return med, sig


def measure_subject_bbox(
    img: np.ndarray,
    sigma: float = 3.5,
    min_area_px: int = 120,
    smooth_sigma: float = 2.0,
) -> Dict:
    """
    Estimate the extended-emission hero bounding box, flux centroid, and peak core
    while filtering isolated hot pixels and compact foreground point stars.

    Accepts 2D luminance array (H, W) or 3D RGB array (H, W, C).
    """
    from scipy.ndimage import gaussian_filter, label

    a = np.asarray(img, dtype=np.float32)
    if a.ndim == 3:
        lum = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
    else:
        lum = a
    lum = np.nan_to_num(lum, nan=0.0, posinf=0.0, neginf=0.0)
    H, W = lum.shape

    med, sig = _robust_sky_stats(lum)
    smooth = gaussian_filter(lum - med, sigma=smooth_sigma)
    mask = smooth > (sigma * sig)

    labeled, n_feat = label(mask)
    if n_feat == 0:
        # Fallback: central 40% box
        ch, cw = int(H * 0.4), int(W * 0.4)
        y0, x0 = (H - ch) // 2, (W - cw) // 2
        return {
            "bbox": (y0, y0 + ch, x0, x0 + cw),
            "centroid": (H / 2.0, W / 2.0),
            "core": (H / 2.0, W / 2.0),
            "width_px": cw,
            "height_px": ch,
            "area_px": 0,
            "detected": False,
        }

    # Keep extended components above min_area_px, scoring by clipped flux
    # so bright compact stars don't dominate broad galaxies/nebulae.
    clipped = np.clip(smooth, 0.0, 12.0 * sig)
    kept_labels: List[int] = []
    best_label = 0
    best_score = -1.0

    counts = np.bincount(labeled.ravel())
    for lbl in range(1, n_feat + 1):
        area = int(counts[lbl])
        if area < min_area_px:
            continue
        comp_score = float(clipped[labeled == lbl].sum())
        kept_labels.append(lbl)
        if comp_score > best_score:
            best_score = comp_score
            best_label = lbl

    if not kept_labels:
        # Fall back to largest single component
        best_label = int(np.argmax(counts[1:]) + 1)
        hero_mask = labeled == best_label
    else:
        # Keep hero + nearby tidal/companion components whose flux is >= 12% of hero
        hero_mask = np.zeros_like(mask, dtype=bool)
        for lbl in kept_labels:
            if float(clipped[labeled == lbl].sum()) >= 0.12 * max(best_score, 1e-6):
                hero_mask |= labeled == lbl

    ys, xs = np.where(hero_mask)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1

    # Flux-weighted centroid of extended emission (uses clipped flux)
    weights = np.maximum(clipped[ys, xs], 1e-6)
    cy = float(np.sum(ys * weights) / np.sum(weights))
    cx = float(np.sum(xs * weights) / np.sum(weights))

    # Brightest smoothed core inside hero mask
    core_vals = np.where(hero_mask, smooth, -np.inf)
    core_y, core_x = np.unravel_index(int(np.argmax(core_vals)), core_vals.shape)

    return {
        "bbox": (y0, y1, x0, x1),
        "centroid": (round(cy, 1), round(cx, 1)),
        "core": (float(core_y), float(core_x)),
        "width_px": x1 - x0,
        "height_px": y1 - y0,
        "area_px": int(hero_mask.sum()),
        "detected": True,
    }


def choose_aspect_ratio(subject: Dict, requested: str = "auto") -> Tuple[str, float]:
    """Select an aspect ratio matching subject morphology when requested='auto'."""
    if requested != "auto":
        if requested not in ASPECT_RATIOS:
            raise ValueError(f"Unsupported aspect ratio '{requested}'. Choose from {list(ASPECT_RATIOS)}")
        return requested, ASPECT_RATIOS[requested]

    w = max(subject["width_px"], 1)
    h = max(subject["height_px"], 1)
    ratio = w / h
    if ratio >= 1.45:
        return "3:2", ASPECT_RATIOS["3:2"]
    if ratio >= 1.22:
        return "4:3", ASPECT_RATIOS["4:3"]
    if ratio <= 0.69:
        return "2:3", ASPECT_RATIOS["2:3"]
    if ratio <= 0.82:
        return "3:4", ASPECT_RATIOS["3:4"]
    return "1:1", 1.0


def compute_optimal_crop(
    img_shape: Tuple[int, ...],
    subject: Dict,
    out_long_side: int = 1200,
    min_native_px: int = TARGET_MIN_NATIVE_PX,
    target_fill: float = 0.45,
    max_upscale: float = MAX_UPSCALE_FACTOR,
    aspect: str = "auto",
    asymmetry_bias: float = 0.35,
) -> Dict:
    """
    Compute a context-preserving crop rectangle (y0, y1, x0, x1) respecting:
      - minimum native pixel floor (auto-expands crop instead of postage-stamping)
      - hard upscale ceiling (out_long_side / native_long_side <= max_upscale)
      - target linear subject fill fraction (default 0.45 -> ~27.5% margin per side)
      - gentle compositional offset toward the extended emission centroid so
        asymmetric tidal tails and bipolar jets breathe across the frame
    """
    H, W = int(img_shape[0]), int(img_shape[1])
    aspect_label, ar = choose_aspect_ratio(subject, aspect)

    subj_w = max(float(subject["width_px"]), 1.0)
    subj_h = max(float(subject["height_px"]), 1.0)
    tf = float(np.clip(target_fill, TARGET_FILL_MIN, TARGET_FILL_MAX))

    # Desired crop span so subject fills ~target_fill of the frame
    want_w = subj_w / tf
    want_h = subj_h / tf

    # Enforce aspect ratio ar = crop_w / crop_h
    if want_w / max(want_h, 1.0) < ar:
        want_w = want_h * ar
    else:
        want_h = want_w / ar

    # Enforce minimum native resolution AND upscale ceiling on long side
    upscale_floor = math.ceil(out_long_side / max(max_upscale, 1.0))
    required_long = max(float(min_native_px), float(upscale_floor))
    cur_long = max(want_w, want_h)
    if cur_long < required_long:
        scale = required_long / max(cur_long, 1.0)
        want_w *= scale
        want_h *= scale

    # Clamp to available image dimensions while preserving aspect ratio
    if want_w > W or want_h > H:
        clamp_scale = min(W / max(want_w, 1.0), H / max(want_h, 1.0))
        want_w *= clamp_scale
        want_h *= clamp_scale

    crop_w = max(int(round(want_w)), 1)
    crop_h = max(int(round(want_h)), 1)

    # Compositional center: blend peak core with extended emission centroid
    # so asymmetric tails/jets sit cleanly inside the frame rather than edge-clipped.
    cy_cent, cx_cent = subject["centroid"]
    cy_core, cx_core = subject["core"]
    cy_box = (subject["bbox"][0] + subject["bbox"][1]) / 2.0
    cx_box = (subject["bbox"][2] + subject["bbox"][3]) / 2.0

    # Anchor between bbox midpoint and flux centroid, subtly offset from core
    center_y = (1.0 - asymmetry_bias) * cy_box + asymmetry_bias * (cy_cent + 0.25 * (cy_cent - cy_core))
    center_x = (1.0 - asymmetry_bias) * cx_box + asymmetry_bias * (cx_cent + 0.25 * (cx_cent - cx_core))

    y0 = int(round(center_y - crop_h / 2.0))
    x0 = int(round(center_x - crop_w / 2.0))
    y0 = max(0, min(y0, H - crop_h))
    x0 = max(0, min(x0, W - crop_w))
    y1 = y0 + crop_h
    x1 = x0 + crop_w

    return {
        "box": (y0, y1, x0, x1),
        "native_w": crop_w,
        "native_h": crop_h,
        "aspect_ratio": aspect_label,
        "subject_bbox": subject["bbox"],
        "out_long_side": out_long_side,
        "shift_applied": (0, 0),
        "target_fill": tf,
    }


def auto_shift_for_defects(
    crop: Dict,
    img_shape: Tuple[int, ...],
    avoid_mask: Optional[np.ndarray] = None,
    max_shift_frac: float = 0.22,
    steps: int = 9,
) -> Dict:
    """
    Minimally shift the crop window (keeping native width/height unchanged!) to
    reduce overlap with chip gaps, bleed columns, or bad-pixel masks while keeping
    the hero subject inside a safe inner margin.
    """
    if avoid_mask is None:
        return dict(crop)

    H, W = int(img_shape[0]), int(img_shape[1])
    y0, y1, x0, x1 = crop["box"]
    ch, cw = y1 - y0, x1 - x0
    sy0, sy1, sx0, sx1 = crop["subject_bbox"]
    pad = max(12, int(min(ch, cw) * (MIN_EDGE_MARGIN_PCT / 100.0)))

    bad = np.asarray(avoid_mask, dtype=bool)
    base_overlap = float(bad[y0:y1, x0:x1].mean())
    if base_overlap <= 0.001:
        return dict(crop)

    max_dy = int(ch * max_shift_frac)
    max_dx = int(cw * max_shift_frac)
    dys = np.linspace(-max_dy, max_dy, steps, dtype=int)
    dxs = np.linspace(-max_dx, max_dx, steps, dtype=int)

    best_score = base_overlap
    best_pos = (y0, x0)

    for dy in dys:
        for dx in dxs:
            ny0 = int(np.clip(y0 + dy, 0, H - ch))
            nx0 = int(np.clip(x0 + dx, 0, W - cw))
            ny1, nx1 = ny0 + ch, nx0 + cw
            # Ensure hero subject remains safely inside the shifted window
            if sy0 < ny0 + pad or sy1 > ny1 - pad or sx0 < nx0 + pad or sx1 > nx1 - pad:
                continue
            ov = float(bad[ny0:ny1, nx0:nx1].mean())
            dist_penalty = 0.002 * (abs(ny0 - y0) / max(ch, 1) + abs(nx0 - x0) / max(cw, 1))
            score = ov + dist_penalty
            if score < best_score:
                best_score = score
                best_pos = (ny0, nx0)

    by0, bx0 = best_pos
    out = dict(crop)
    out["box"] = (by0, by0 + ch, bx0, bx0 + cw)
    out["shift_applied"] = (by0 - y0, bx0 - x0)
    return out


def validate_framing_qc(
    crop: Dict,
    out_size: Optional[Tuple[int, int]] = None,
    avoid_mask: Optional[np.ndarray] = None,
    pixel_scale_arcsec: Optional[float] = None,
) -> Dict:
    """
    Validate a crop against IRIS Framing & Cropping Standard v1.0.
    Returns structured PASS / WARN / FAIL report + metadata strings.
    """
    y0, y1, x0, x1 = crop["box"]
    cw, ch = x1 - x0, y1 - y0
    sy0, sy1, sx0, sx1 = crop["subject_bbox"]

    if out_size is not None:
        out_w, out_h = int(out_size[0]), int(out_size[1])
    else:
        long_s = int(crop.get("out_long_side", 1200))
        if cw >= ch:
            out_w, out_h = long_s, int(round(long_s * ch / max(cw, 1)))
        else:
            out_h, out_w = long_s, int(round(long_s * cw / max(ch, 1)))

    native_long = max(cw, ch)
    out_long = max(out_w, out_h)
    upscale = out_long / max(native_long, 1)

    fill_x = (sx1 - sx0) / max(cw, 1)
    fill_y = (sy1 - sy0) / max(ch, 1)
    fill_max = max(fill_x, fill_y)

    margin_left = (sx0 - x0) / max(cw, 1) * 100.0
    margin_right = (x1 - sx1) / max(cw, 1) * 100.0
    margin_top = (sy0 - y0) / max(ch, 1) * 100.0
    margin_bottom = (y1 - sy1) / max(ch, 1) * 100.0
    min_margin = min(margin_left, margin_right, margin_top, margin_bottom)

    gap_overlap_pct = 0.0
    if avoid_mask is not None:
        bad = np.asarray(avoid_mask, dtype=bool)
        gap_overlap_pct = float(bad[y0:y1, x0:x1].mean() * 100.0)

    failures: List[str] = []
    warnings: List[str] = []

    if native_long < HARD_MIN_NATIVE_PX:
        failures.append(f"native_long={native_long}px < hard floor {HARD_MIN_NATIVE_PX}px")
    elif native_long < TARGET_MIN_NATIVE_PX:
        warnings.append(f"native_long={native_long}px < target {TARGET_MIN_NATIVE_PX}px")

    if upscale > MAX_UPSCALE_FACTOR + 1e-6:
        failures.append(f"upscale={upscale:.2f}x > max {MAX_UPSCALE_FACTOR:.2f}x")
    elif upscale > 1.25:
        warnings.append(f"upscale={upscale:.2f}x (prefer <= 1.25x when available)")

    if fill_max > MAX_FILL_FRACTION:
        failures.append(f"fill={fill_max:.2f} > max {MAX_FILL_FRACTION:.2f} (too tight)")
    elif fill_max > TARGET_FILL_MAX or fill_max < TARGET_FILL_MIN:
        warnings.append(f"fill={fill_max:.2f} outside ideal {TARGET_FILL_MIN:.2f}-{TARGET_FILL_MAX:.2f}")

    if min_margin < MIN_EDGE_MARGIN_PCT:
        failures.append(f"min_edge_margin={min_margin:.1f}% < {MIN_EDGE_MARGIN_PCT:.1f}% (clipped)")

    if gap_overlap_pct > MAX_DEFECT_OVERLAP_PCT:
        failures.append(f"defect_overlap={gap_overlap_pct:.2f}% > {MAX_DEFECT_OVERLAP_PCT:.2f}%")

    verdict = "FAIL" if failures else ("WARN" if warnings else "PASS")
    meta = {
        "native_px": f"{cw}×{ch}",
        "out_px": f"{out_w}×{out_h}",
        "upscale_factor": round(upscale, 2),
        "aspect_ratio": crop.get("aspect_ratio", "1:1"),
        "fill_fraction": round(fill_max, 3),
        "min_edge_margin_pct": round(min_margin, 1),
        "defect_overlap_pct": round(gap_overlap_pct, 2),
        "shift_applied_px": crop.get("shift_applied", (0, 0)),
        "warnings": warnings,
        "failures": failures,
        "verdict": verdict,
    }
    if pixel_scale_arcsec is not None:
        meta["fov_arcsec"] = f"{cw * pixel_scale_arcsec:.1f}×{ch * pixel_scale_arcsec:.1f}"
    return meta


def audit_legacy_crops(records: List[Dict], out_long_side: int = 1200) -> List[Dict]:
    """Quick helper to audit existing crops given [{'plate', 'native_px', 'note'}]."""
    results = []
    for r in records:
        n = int(r["native_px"])
        up = out_long_side / max(n, 1)
        status = "FAIL" if (n < HARD_MIN_NATIVE_PX or up > MAX_UPSCALE_FACTOR) else (
            "WARN" if n < TARGET_MIN_NATIVE_PX else "PASS"
        )
        results.append({
            "plate": r["plate"],
            "native_px": f"{n}×{n}",
            "upscale_factor": round(up, 2),
            "status": status,
        })
    return results


def _run_selftest() -> int:
    print("Running IRIS framing_pipeline.py selftest...")

    # 1. Legacy postage-stamp crop MUST fail QC
    bad_crop = {
        "box": (100, 390, 100, 390),
        "subject_bbox": (140, 350, 140, 350),
        "aspect_ratio": "1:1",
    }
    r1 = validate_framing_qc(bad_crop, out_size=(1200, 1200))
    assert r1["verdict"] == "FAIL" and r1["upscale_factor"] > 4.0, f"Test 1 failed: {r1}"
    print(f"  [PASS] 1. Postage-stamp 290px->1200px rejected ({r1['upscale_factor']}x upscale)")

    # 2. Synthetic galaxy auto-framing enforces >= 900px native and <= 1.5x upscale
    rng = np.random.default_rng(42)
    img = rng.normal(0.0, 1.0, (2000, 2000)).astype(np.float32)
    yy, xx = np.ogrid[:2000, :2000]
    img += 25.0 * np.exp(-((yy - 1000) ** 2 + (xx - 1000) ** 2) / (2 * 90 ** 2))
    subj = measure_subject_bbox(img, sigma=3.5)
    c2 = compute_optimal_crop(img.shape, subj, out_long_side=1200, aspect="1:1")
    r2 = validate_framing_qc(c2, out_size=(1200, 1200), pixel_scale_arcsec=0.05)
    assert r2["verdict"] in ("PASS", "WARN") and not r2["failures"], f"Test 2 failed: {r2}"
    assert c2["native_w"] >= 900 and r2["upscale_factor"] <= 1.5, f"Test 2 bounds failed: {r2}"
    print(f"  [PASS] 2. Auto-frame compact galaxy -> {r2['native_px']} ({r2['upscale_factor']}x, fill={r2['fill_fraction']})")

    # 3. Asymmetric tidal tail selects wide aspect ratio ('3:2') and stays unclipped
    img3 = rng.normal(0.0, 1.0, (1800, 2400)).astype(np.float32)
    y3, x3 = np.ogrid[:1800, :2400]
    img3 += 30.0 * np.exp(-((y3 - 900) ** 2 + (x3 - 900) ** 2) / (2 * 55 ** 2))
    img3 += 10.0 * np.exp(-((y3 - 900) ** 2 / (2 * 35 ** 2) + (x3 - 1250) ** 2 / (2 * 180 ** 2)))
    subj3 = measure_subject_bbox(img3, sigma=3.5)
    c3 = compute_optimal_crop(img3.shape, subj3, out_long_side=1200, aspect="auto")
    r3 = validate_framing_qc(c3)
    assert c3["aspect_ratio"] in ("3:2", "4:3"), f"Test 3 aspect failed: {c3['aspect_ratio']}"
    assert r3["verdict"] in ("PASS", "WARN") and not r3["failures"] and r3["min_edge_margin_pct"] >= 15.0, f"Test 3 failed: {r3}"
    print(f"  [PASS] 3. Asymmetric tidal tail -> {c3['aspect_ratio']} {r3['native_px']} (margin={r3['min_edge_margin_pct']}%)")

    # 4. Defect avoidance shifts window without shrinking native crop size
    avoid = np.zeros((2000, 2000), dtype=bool)
    avoid[520:600, :] = True  # Simulated horizontal chip gap near top edge
    c4_pre = {
        "box": (530, 1530, 500, 1500),
        "native_w": 1000,
        "native_h": 1000,
        "aspect_ratio": "1:1",
        "subject_bbox": (900, 1180, 860, 1140),
        "out_long_side": 1200,
        "shift_applied": (0, 0),
    }
    c4_post = auto_shift_for_defects(c4_pre, (2000, 2000), avoid_mask=avoid)
    r4 = validate_framing_qc(c4_post, out_size=(1200, 1200), avoid_mask=avoid)
    assert (c4_post["box"][1] - c4_post["box"][0]) == 1000, "Defect shift must NOT shrink crop"
    assert r4["defect_overlap_pct"] == 0.0 and r4["verdict"] in ("PASS", "WARN") and not r4["failures"], f"Test 4 failed: {r4}"
    print(f"  [PASS] 4. Defect shift dodged chip gap cleanly (shift={r4['shift_applied_px']}, overlap={r4['defect_overlap_pct']}%)")

    # 5. Overly tight fill (> 0.75) rejected
    tight = {
        "box": (500, 1500, 500, 1500),
        "subject_bbox": (550, 1450, 550, 1450),
        "aspect_ratio": "1:1",
    }
    r5 = validate_framing_qc(tight, out_size=(1200, 1200))
    assert r5["verdict"] == "FAIL", f"Test 5 failed: {r5}"
    print(f"  [PASS] 5. Over-tight fill ({r5['fill_fraction']}) rejected cleanly")

    print("ALL 5 SELFTEST CHECKS PASSED.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="IRIS Automated Framing & Cropping Pipeline v1.0")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="Run deterministic self-test suite")
    args = ap.parse_args()
    if args.cmd == "selftest":
        return _run_selftest()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
