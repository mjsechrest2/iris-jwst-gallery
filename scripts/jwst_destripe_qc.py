#!/usr/bin/env python3
"""
OURANOS · IRIS — Multi-Orientation JWST Destriping & Zero-Tolerance Post-Export Anti-Striping Gate.

Calibrated directly against Plate 1079 (SPT-CL J2325-4111, clean gold standard)
and Plate 1080 (MACS J2214.9-1359, faint SW/LW 1/f striping caught by user).

Usage:
    python3 scripts/jwst_destripe_qc.py check path/to/final.jpg
    python3 scripts/jwst_destripe_qc.py check images/plate_1079.jpg images/plate_1080.jpg
"""
import json
import sys
import numpy as np
from PIL import Image
from scipy.ndimage import rotate, uniform_filter


# Hard post-export thresholds calibrated on Plate 1079 (PASS) vs Plate 1080 (FAIL)
THRESHOLDS = {
    "lum_row_hp_rms": 0.72,
    "lum_col_hp_rms": 0.72,
    "lum_row_drms": 0.55,
    "lum_col_drms": 0.55,
    "lum_row_p2p": 4.20,
    "lum_col_p2p": 4.20,
    "rg_row_hp_rms": 0.30,
    "rg_col_hp_rms": 0.30,
    "bg_row_hp_rms": 0.48,
    "bg_col_hp_rms": 0.48,
    "bg_row_p2p": 2.80,
    "bg_col_p2p": 2.80,
    "bg_row_drms": 0.36,
    "bg_col_drms": 0.36,
    "dir_hp_lum": 2.50,
    "dir_hp_b": 3.00,
    "aniso_lum": 1.15,
    "aniso_b": 1.18,
    "fft_lum_horiz_ratio": 1.85,
    "fft_lum_vert_ratio": 1.85,
    "fft_b_horiz_ratio": 1.88,
    "fft_b_vert_ratio": 1.88,
    "max_angle_hp_rms": 0.80,
    "med_tile_hp_rms": 0.45,
    "med_sky": 26.0,
    "bg_spread": 3.0,
    "hf_chroma": 8.0,
    "clip_pct": 1.0,
}


def sigma_clip_sky(arr, n_iter=3, sigma=2.5):
    """Return (median, robust_sigma) on finite non-zero pixels."""
    valid = np.isfinite(arr) & (arr != 0)
    if valid.sum() < 100:
        return 0.0, 1.0
    vals = arr[valid]
    med = float(np.median(vals))
    mad = float(np.median(np.abs(vals - med)) * 1.4826)
    for _ in range(n_iter):
        if mad <= 0:
            break
        m = np.abs(vals - med) < sigma * mad
        if m.sum() < 50:
            break
        vals = vals[m]
        med = float(np.median(vals))
        mad = float(np.median(np.abs(vals - med)) * 1.4826)
    return med, max(mad, 1e-6)


def _subtract_axis_stripes(arr, sky_mask, axis=0, block_len=320, min_sky=40):
    """
    Subtract sigma-clipped sky median along rows (axis=0) or columns (axis=1),
    first globally then in overlapping blocks to remove amplifier/quadrant 1/f banding.
    """
    out = arr.copy()
    if axis == 1:
        out = out.T
        mask = sky_mask.T
    else:
        mask = sky_mask

    h, w = out.shape
    # Pass 1: global line median
    for i in range(h):
        m = mask[i]
        if m.sum() >= min_sky:
            vals = out[i, m]
            med = np.median(vals)
            mad = np.median(np.abs(vals - med)) * 1.4826
            if mad > 0:
                good = np.abs(vals - med) < 2.5 * mad
                if good.sum() >= max(16, min_sky // 2):
                    med = np.median(vals[good])
            out[i] -= med

    # Pass 2: smooth overlapping block median to kill localized 1/f bursts
    if block_len and w > block_len:
        step = block_len // 2
        correction = np.zeros_like(out)
        weight = np.zeros_like(out)
        x_coords = np.arange(w)
        for x0 in range(0, w, step):
            x1 = min(w, x0 + block_len)
            bw = x1 - x0
            if bw < 64:
                continue
            win = np.hanning(bw).astype(np.float32)
            win = np.maximum(win, 0.05)
            for i in range(h):
                m = mask[i, x0:x1]
                if m.sum() >= 30:
                    med = np.median(out[i, x0:x1][m])
                    correction[i, x0:x1] += med * win
                    weight[i, x0:x1] += win
        valid_w = weight > 0
        out[valid_w] -= correction[valid_w] / weight[valid_w]

    if axis == 1:
        out = out.T
    return out


def destripe_multi_angle(arr, valid_mask=None, n_passes=2, block_len=None, detect_rotated=True):
    """
    Pre-export robust source-masked directional destriper for raw linear FITS cutouts.
    Removes horizontal, vertical, and optional rotated detector-PA 1/f striping BEFORE arcsinh stretch.
    """
    out = arr.astype(np.float32).copy()
    if valid_mask is None:
        valid_mask = np.isfinite(out) & (out != 0)
    out = np.where(valid_mask, out, 0.0)

    for _ in range(n_passes):
        med, mad = sigma_clip_sky(out[valid_mask])
        sky_mask = valid_mask & (np.abs(out - med) < 2.6 * mad)
        # Subtract horizontal then vertical 1/f banding
        out = _subtract_axis_stripes(out, sky_mask, axis=0, block_len=block_len)
        out = np.where(valid_mask, out, 0.0)
        med, mad = sigma_clip_sky(out[valid_mask])
        sky_mask = valid_mask & (np.abs(out - med) < 2.6 * mad)
        out = _subtract_axis_stripes(out, sky_mask, axis=1, block_len=block_len)
        out = np.where(valid_mask, out, 0.0)

    if detect_rotated:
        med, mad = sigma_clip_sky(out[valid_mask])
        sky_mask = valid_mask & (np.abs(out - med) < 2.5 * mad)
        # Check for strong residual diagonal striping at ±30°, ±45°, ±60°
        best_ang, best_ratio = None, 0.0
        h_std = _axis_hp_std(out - med, sky_mask, axis=0)
        v_std = _axis_hp_std(out - med, sky_mask, axis=1)
        base_std = max(h_std, v_std, 1e-6)
        ds = max(1, min(out.shape) // 400)
        sub_img = np.where(sky_mask, out - med, 0.0)[::ds, ::ds]
        sub_msk = sky_mask[::ds, ::ds].astype(np.float32)
        for ang in (15, 30, 45, 60, 75, 105, 120, 135, 150, 165):
            r_img = rotate(sub_img, ang, reshape=False, order=1, mode="constant", cval=0.0)
            r_msk = rotate(sub_msk, ang, reshape=False, order=0, mode="constant", cval=0.0) > 0.5
            a_std = _axis_hp_std(r_img, r_msk, axis=0)
            if a_std / base_std > best_ratio:
                best_ratio = a_std / base_std
                best_ang = ang
        # Only apply rotated pass if a genuine off-axis stripe spike exceeds 1.65x orthogonal baseline
        if best_ang is not None and best_ratio > 1.65:
            r_img = rotate(out - med, best_ang, reshape=False, order=1, mode="constant", cval=0.0)
            r_msk = rotate(sky_mask.astype(np.float32), best_ang, reshape=False, order=0, mode="constant", cval=0.0) > 0.5
            # Compute only the stripe model (zero-mean along sky) and rotate back
            r_clean = _subtract_axis_stripes(r_img, r_msk, axis=0, block_len=None, min_sky=60)
            stripe_rot = np.where(r_msk, r_img - r_clean, 0.0)
            stripe_back = rotate(stripe_rot, -best_ang, reshape=False, order=1, mode="constant", cval=0.0)
            out = np.where(valid_mask, out - stripe_back, 0.0)

    return out


def _axis_hp_std(arr, mask, axis=0):
    if axis == 1:
        arr = arr.T
        mask = mask.T
    profs = [np.median(arr[i, mask[i]]) for i in range(0, arr.shape[0], 2) if mask[i].sum() >= 100]
    if len(profs) < 40:
        return 0.0
    p = np.array(profs, dtype=np.float64)
    p_hp = p - uniform_filter(p, size=31, mode="nearest")
    return float(np.std(p_hp))


def _hp_profile_stats(prof):
    m = np.isfinite(prof)
    if m.sum() < 120:
        return 0.0, 0.0, 0.0
    p = np.interp(np.arange(len(prof)), np.where(m)[0], prof[m])
    p_hp = p - uniform_filter(p, size=61, mode="nearest")
    rms = float(np.std(p_hp))
    p2p = float(np.percentile(p_hp, 99) - np.percentile(p_hp, 1))
    drms = float(np.std(np.diff(p)))
    return rms, p2p, drms


def measure_jpeg_striping(img_input):
    """
    Compute full multi-orientation anti-striping metrics on the FINAL saved JPEG (path or uint8 RGB array).
    """
    if isinstance(img_input, str):
        arr = np.array(Image.open(img_input).convert("RGB"), dtype=np.float64)
    else:
        arr = np.asarray(img_input, dtype=np.float64)

    lum = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    med_lum = float(np.median(lum))
    sky = lum < (med_lum + 14.0)

    metrics = {"med_sky": round(med_lum, 3)}
    rg = arr[..., 0] - arr[..., 1]
    bg = arr[..., 2] - arr[..., 1]
    metrics["bg_spread"] = round(max(abs(float(np.median(rg[sky]))), abs(float(np.median(bg[sky])))), 3)
    hf_rg = np.abs(rg[1:, :] - rg[:-1, :])
    hf_bg = np.abs(bg[1:, :] - bg[:-1, :])
    metrics["hf_chroma"] = round(float(np.median(np.sqrt(hf_rg ** 2 + hf_bg ** 2)[sky[1:, :]])), 3)
    metrics["clip_pct"] = round(float((arr.max(axis=-1) >= 254).mean() * 100.0), 3)

    # Row/col sky-median banding stats
    for prefix, ch in [("lum", lum), ("rg", rg), ("bg", bg)]:
        row_med = np.array([np.median(ch[i, sky[i]]) if sky[i].sum() >= 60 else np.nan for i in range(ch.shape[0])])
        col_med = np.array([np.median(ch[sky[:, j], j]) if sky[:, j].sum() >= 60 else np.nan for j in range(ch.shape[1])])
        rr, rp, rd = _hp_profile_stats(row_med)
        cr, cp, cd = _hp_profile_stats(col_med)
        metrics[f"{prefix}_row_hp_rms"] = round(rr, 3)
        metrics[f"{prefix}_row_p2p"] = round(rp, 3)
        metrics[f"{prefix}_row_drms"] = round(rd, 3)
        metrics[f"{prefix}_col_hp_rms"] = round(cr, 3)
        metrics[f"{prefix}_col_p2p"] = round(cp, 3)
        metrics[f"{prefix}_col_drms"] = round(cd, 3)

    # Directional high-pass grain & anisotropy
    for prefix, ch in [("lum", lum), ("b", arr[..., 2])]:
        dy = np.abs(ch[1:, :] - ch[:-1, :])
        dx = np.abs(ch[:, 1:] - ch[:, :-1])
        sy = sky[1:, :] & sky[:-1, :]
        sx = sky[:, 1:] & sky[:, :-1]
        my = float(np.mean(dy[sy])) if sy.sum() > 100 else 0.0
        mx = float(np.mean(dx[sx])) if sx.sum() > 100 else 0.0
        metrics[f"dir_hp_{prefix}"] = round(max(my, mx), 3)
        metrics[f"aniso_{prefix}"] = round(max(my / (mx + 1e-9), mx / (my + 1e-9)), 3)

    # 2D FFT axial spike check
    win = np.outer(np.hanning(arr.shape[0]), np.hanning(arr.shape[1]))
    yy, xx = np.ogrid[:arr.shape[0], :arr.shape[1]]
    cy, cx = arr.shape[0] // 2, arr.shape[1] // 2
    rad = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)
    ring = (rad >= 25) & (rad <= min(400, min(cy, cx) - 10))
    v_band = ring & (np.abs(xx - cx) <= 2)  # horizontal stripes in image
    h_band = ring & (np.abs(yy - cy) <= 2)  # vertical stripes in image
    diag_bg = ring & (np.abs(xx - cx) > 20) & (np.abs(yy - cy) > 20)

    for prefix, fld in [
        ("lum", np.where(sky, lum - med_lum, 0.0)),
        ("b", np.where(sky, arr[..., 2] - np.median(arr[..., 2][sky]), 0.0)),
    ]:
        F = np.abs(np.fft.fftshift(np.fft.fft2(fld * win)))
        bg_med = float(np.median(F[diag_bg])) + 1e-9
        metrics[f"fft_{prefix}_horiz_ratio"] = round(float(np.median(F[v_band]) / bg_med), 3)
        metrics[f"fft_{prefix}_vert_ratio"] = round(float(np.median(F[h_band]) / bg_med), 3)

    # Rotated-angle sweep across sky residual (catches diagonal detector-PA striping)
    max_ang_rms = 0.0
    sky_res = np.where(sky, lum - med_lum, 0.0)
    for ang in range(0, 180, 15):
        r_img = rotate(sky_res, ang, reshape=False, order=1, mode="constant", cval=0.0)
        r_msk = rotate(sky.astype(np.float32), ang, reshape=False, order=0, mode="constant", cval=0.0) > 0.5
        sc = _axis_hp_std(r_img, r_msk, axis=0)
        if sc > max_ang_rms:
            max_ang_rms = sc
    metrics["max_angle_hp_rms"] = round(max_ang_rms, 3)

    # Local 200x200 sky-tile stripiness check (median across sky-dominated tiles)
    tile = 200
    tile_scores = []
    for y0 in range(0, arr.shape[0] - tile + 1, tile):
        for x0 in range(0, arr.shape[1] - tile + 1, tile):
            ts = sky[y0:y0 + tile, x0:x0 + tile]
            if ts.mean() < 0.70:
                continue
            tb = bg[y0:y0 + tile, x0:x0 + tile]
            rm = [np.median(tb[i, ts[i]]) for i in range(tile) if ts[i].sum() >= 40]
            cm = [np.median(tb[ts[:, j], j]) for j in range(tile) if ts[:, j].sum() >= 40]
            for prof in (rm, cm):
                if len(prof) >= 80:
                    p = np.array(prof, dtype=np.float64)
                    p_hp = p - uniform_filter(p, size=31, mode="nearest")
                    tile_scores.append(float(np.std(p_hp)))
    metrics["med_tile_hp_rms"] = round(float(np.median(tile_scores)) if tile_scores else 0.0, 3)
    return metrics


def audit_jpeg_striping(img_input, thresholds=None):
    """Run hard anti-striping gate. Returns (passed: bool, failures: list[str], metrics: dict)."""
    th = THRESHOLDS if thresholds is None else thresholds
    metrics = measure_jpeg_striping(img_input)
    failures = []
    for k, limit in th.items():
        val = metrics.get(k, 0.0)
        if val > limit:
            failures.append(f"{k}={val:.3f} > {limit:.3f}")
    return len(failures) == 0, failures, metrics


def main():
    if len(sys.argv) < 3 or sys.argv[1] not in ("check",):
        print("Usage: python3 scripts/jwst_destripe_qc.py check <image1.jpg> [image2.jpg ...]")
        sys.exit(2)
    exit_code = 0
    for path in sys.argv[2:]:
        passed, failures, metrics = audit_jpeg_striping(path)
        status = "PASS" if passed else "BLOCK"
        print(f"[{status}] {path}")
        if failures:
            print("  FAILURES:", "; ".join(failures))
            exit_code = 1
        print("  METRICS:", json.dumps(metrics))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
