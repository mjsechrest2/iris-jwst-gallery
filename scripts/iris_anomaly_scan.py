#!/usr/bin/env python3
"""
OURANOS IRIS — Quantitative Multi-Band Anomaly Scanner v1.3
Scans real 5-band Roman WFI L3 coadds (F062/F106/F146/F158/F213) for:
  1. ULTRA_RED_DROPOUT      - Extended F213-bright source vanishing in F062 (LRD / high-z dropout)
  2. BLUE_TRANSIENT_OR_ELG  - Extended F062-bright source vanishing in F213 (transient / ELG)
  3. SINGLE_BAND_ORPHAN     - Extended strong peak in F106 absent from flanking bands
  4. EXTENDED_ARC_OR_RING   - High-aspect-ratio curved filament / gravitational-lens arc candidate

v1.1: enforces area >= 12 px on all classes to reject 2-pixel cosmic-ray / hot-pixel hits.
v1.2:
  - Wide-band F146 SED consistency gate: rejects physically impossible stationary-source
    outliers where SNR(F106 or F158) > 2.86 * SNR(F146) (kills unmasked CRs / hot pixels
    overlapping faint sources, such as Wave 2 #5/#6/#8).
  - Distance-based bright-star diffraction-spike exclusion: rejects candidates within
    180 px of hyper-bright cores (F146 > 400 sigma) or 100 px of bright cores (> 200 sigma)
    to eliminate 12-spike rays (Wave 2 #7).
  - Logs explicit per-scan QC rejection counts in stdout and meta.json.
"""
import argparse, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from scipy import ndimage
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import iris_roman_line_v4 as v4


def load_5band(pid, skycell):
    cache = v4.get_cached_index([pid], max_pages=40)
    keys = cache[pid][skycell]
    bands = ["F062", "F106", "F146", "F158", "F213"]
    missing = [b for b in bands if b not in keys]
    if missing:
        raise RuntimeError(f"Skycell {skycell} missing bands: {missing}")
    raw = {}
    def _fetch(b):
        npy = f"/tmp/_anom_{pid}_{skycell}_{b}.npy"
        k = keys[b][0] if isinstance(keys[b], list) else keys[b]
        v4.download_and_extract_one(k, npy, b)
        arr = np.load(npy)
        os.remove(npy)
        return b, arr
    with ThreadPoolExecutor(max_workers=5) as ex:
        for b, arr in ex.map(_fetch, bands):
            raw[b] = arr
    return raw, keys


def calibrate_band(arr):
    valid = np.isfinite(arr) & (arr != 0)
    if valid.sum() < 1000:
        return np.zeros_like(arr, dtype=np.float32), 1.0, valid
    sample = arr[valid]
    med = float(np.median(sample))
    mad = float(np.median(np.abs(sample - med))) * 1.4826
    sigma = max(mad, 1e-6)
    bg = ndimage.uniform_filter(np.where(valid, np.clip(arr, med - 3*sigma, med + 3*sigma), med).astype(np.float32), size=128)
    sub = np.where(valid, arr - bg, 0.0).astype(np.float32)
    return sub, sigma, valid


def build_rgb_crop(subs, sigmas, x0, y0, size=1200):
    sl = (slice(y0, y0 + size), slice(x0, x0 + size))
    crop = {b: subs[b][sl] for b in ["F062", "F106", "F146", "F158", "F213"]}
    return v4.master_rgb_v4(crop, sigmas, "ipac_5band")[0]


def sed_consistent(b_snr):
    """Wide F146 (0.93-2.00 um) spans F106 and F158. Reject impossible ratios."""
    f146 = b_snr["F146"]
    mx_in = max(b_snr["F106"], b_snr["F158"])
    if mx_in >= 10.0 and f146 < 0.35 * mx_in:
        return False
    return True


def build_star_exclusion(snr_f146):
    """Returns a boolean mask True where diffraction spikes are likely."""
    hyper = snr_f146 > 400.0
    bright = snr_f146 > 200.0
    mask = np.zeros_like(hyper, dtype=bool)
    if np.any(hyper):
        mask |= (ndimage.distance_transform_edt(~hyper) <= 240.0)
    if np.any(bright):
        mask |= (ndimage.distance_transform_edt(~bright) <= 100.0)
    return mask


def scan_anomalies(subs, sigmas, valid_all, margin=220, max_per_class=4):
    H, W = subs["F146"].shape
    snr = {b: subs[b] / max(sigmas[b], 1e-6) for b in ["F062", "F106", "F146", "F158", "F213"]}

    star_excl = build_star_exclusion(snr["F146"])
    edge_bad = ~ndimage.binary_erosion(valid_all, iterations=18)
    ok_base = ~edge_bad
    ok_base[:margin, :] = False; ok_base[-margin:, :] = False
    ok_base[:, :margin] = False; ok_base[:, -margin:] = False
    ok_mask = ok_base & (~star_excl)

    qc = {
        "rejected_sed_mismatch": 0,
        "rejected_near_bright_star": 0,
        "rejected_area_lt_12": 0,
        "rejected_low_f146": 0,
        "rejected_edge_crop": 0,
    }

    def pick_peaks(score_map, label, thresh, min_dist=260, min_f146=0.0):
        candidates = []
        sm = np.where(ok_base, score_map, 0.0)
        lbl, n = ndimage.label(sm >= thresh)
        if n == 0:
            return []
        slices = ndimage.find_objects(lbl)
        objs = []
        for idx, sl in enumerate(slices, start=1):
            if sl is None:
                continue
            ys, xs = np.where(lbl[sl] == idx)
            area = len(ys)
            if area < 12:
                qc["rejected_area_lt_12"] += 1
                continue
            if area > 4000:
                continue
            vals = sm[sl][ys, xs]
            bi = int(np.argmax(vals))
            cy = int(sl[0].start + ys[bi])
            cx = int(sl[1].start + xs[bi])
            if star_excl[cy, cx]:
                qc["rejected_near_bright_star"] += 1
                continue
            peak = float(vals[bi])
            h = sl[0].stop - sl[0].start
            w = sl[1].stop - sl[1].start
            elong = max(h, w) / max(1, min(h, w))
            py0, py1 = max(0, cy-4), min(H, cy+5)
            px0, px1 = max(0, cx-4), min(W, cx+5)
            b_snr = {b: float(np.max(snr[b][py0:py1, px0:px1])) for b in snr}
            if b_snr["F146"] < min_f146:
                qc["rejected_low_f146"] += 1
                continue
            if not sed_consistent(b_snr):
                qc["rejected_sed_mismatch"] += 1
                continue
            cx0 = max(0, min(W - 1200, cx - 600))
            cy0 = max(0, min(H - 1200, cy - 600))
            if float(valid_all[cy0:cy0+1200, cx0:cx0+1200].mean()) < 0.90:
                qc["rejected_edge_crop"] += 1
                continue
            objs.append({
                "class": label,
                "cx": cx,
                "cy": cy,
                "score": round(peak, 2),
                "area": area,
                "elong": round(elong, 2),
                "snr": {b: round(v, 1) for b, v in b_snr.items()},
            })
        objs.sort(key=lambda d: -d["score"])
        for o in objs:
            if all((o["cx"] - c["cx"])**2 + (o["cy"] - c["cy"])**2 >= min_dist**2 for c in candidates):
                candidates.append(o)
                if len(candidates) >= max_per_class:
                    break
        return candidates

    red_map = np.where((snr["F213"] >= 14) & (snr["F158"] >= 8) & (snr["F062"] < 2.2),
                       snr["F213"] / np.maximum(snr["F062"], 0.8), 0.0)
    c_red = pick_peaks(red_map, "ULTRA_RED_DROPOUT", thresh=10.0, min_f146=8.0)

    blue_map = np.where((snr["F062"] >= 14) & (snr["F213"] < 2.5),
                        snr["F062"] / np.maximum(snr["F213"], 0.8), 0.0)
    c_blue = pick_peaks(blue_map, "BLUE_TRANSIENT_OR_ELG", thresh=10.0, min_f146=6.0)

    f106_orph = np.where((snr["F106"] >= 20) & (snr["F062"] < 3.0) & (snr["F213"] < 3.0),
                         snr["F106"] / np.maximum(np.maximum(snr["F062"], snr["F213"]), 1.0), 0.0)
    c_orph = pick_peaks(f106_orph, "SINGLE_BAND_ORPHAN", thresh=9.0, min_f146=5.0)

    arc_mask = (snr["F146"] >= 6.0) & ok_mask
    lbl, n = ndimage.label(arc_mask)
    c_arcs = []
    if n > 0:
        slices = ndimage.find_objects(lbl)
        raw_arcs = []
        for idx, sl in enumerate(slices, start=1):
            if sl is None:
                continue
            ys, xs = np.where(lbl[sl] == idx)
            area = len(ys)
            if area < 90 or area > 3500:
                continue
            if np.std(xs) < 1e-3 and np.std(ys) < 1e-3:
                continue
            pts = np.vstack([xs - xs.mean(), ys - ys.mean()])
            cov = np.cov(pts)
            evals = np.linalg.eigvalsh(cov)
            ratio = float(np.sqrt(max(evals[-1], 1e-6) / max(evals[0], 1e-6)))
            if ratio < 4.5:
                continue
            cy = int(sl[0].start + ys.mean())
            cx = int(sl[1].start + xs.mean())
            py0, py1 = max(0, cy-6), min(H, cy+7)
            px0, px1 = max(0, cx-6), min(W, cx+7)
            b_snr = {b: float(np.max(snr[b][py0:py1, px0:px1])) for b in snr}
            if not sed_consistent(b_snr):
                qc["rejected_sed_mismatch"] += 1
                continue
            cx0 = max(0, min(W - 1200, cx - 600))
            cy0 = max(0, min(H - 1200, cy - 600))
            if float(valid_all[cy0:cy0+1200, cx0:cx0+1200].mean()) < 0.90:
                qc["rejected_edge_crop"] += 1
                continue
            raw_arcs.append({
                "class": "EXTENDED_ARC_OR_RING",
                "cx": cx,
                "cy": cy,
                "score": round(ratio, 2),
                "area": area,
                "elong": round(ratio, 2),
                "snr": {b: round(v, 1) for b, v in b_snr.items()},
            })
        raw_arcs.sort(key=lambda d: -d["score"])
        for o in raw_arcs:
            if all((o["cx"] - c["cx"])**2 + (o["cy"] - c["cy"])**2 >= 300**2 for c in c_arcs):
                c_arcs.append(o)
                if len(c_arcs) >= max_per_class:
                    break

    return c_red + c_blue + c_orph + c_arcs, qc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pid", required=True)
    ap.add_argument("--skycell", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--max-per-class", type=int, default=4)
    args = ap.parse_args()

    out_dir = args.out or f"/tmp/anom_scan_{args.pid}_{args.skycell}"
    os.makedirs(out_dir, exist_ok=True)
    t0 = time.time()
    print(f"=== ANOMALY SCAN v1.3 | PID {args.pid} | {args.skycell} ===")
    raw, keys = load_5band(args.pid, args.skycell)
    subs, sigmas = {}, {}
    valid_all = None
    for b in ["F062", "F106", "F146", "F158", "F213"]:
        s, sg, v = calibrate_band(raw[b])
        subs[b], sigmas[b] = s, sg
        valid_all = v if valid_all is None else (valid_all & v)
        print(f"  [calib] {b}: sigma={sg:.5f} valid={100.0*v.mean():.1f}%")

    cands, qc = scan_anomalies(subs, sigmas, valid_all, max_per_class=args.max_per_class)
    print(f"  [QC] rejected: sed_mismatch={qc['rejected_sed_mismatch']} near_bright_star={qc['rejected_near_bright_star']} area<12={qc['rejected_area_lt_12']} low_f146={qc['rejected_low_f146']} edge_crop={qc['rejected_edge_crop']}")
    print(f"  [scan] Found {len(cands)} clean candidate anomalies")
    H, W = subs["F146"].shape
    saved = []
    panels = []

    for i, c in enumerate(cands, start=1):
        cx, cy = c["cx"], c["cy"]
        size = 1200
        x0 = max(0, min(W - size, cx - size // 2))
        y0 = max(0, min(H - size, cy - size // 2))
        rgb = build_rgb_crop(subs, sigmas, x0, y0, size=size)
        fname = f"anom_{i:02d}_{c['class'].lower()}_{cx}_{cy}.jpg"
        fpath = os.path.join(out_dir, fname)
        Image.fromarray(rgb).save(fpath, quality=94, optimize=True)

        zx0 = max(0, min(W - 360, cx - 180))
        zy0 = max(0, min(H - 360, cy - 180))
        zrgb = build_rgb_crop(subs, sigmas, zx0, zy0, size=360)
        zimg = Image.fromarray(zrgb).resize((480, 480), Image.Resampling.LANCZOS)
        dr = ImageDraw.Draw(zimg)
        rx = int((cx - zx0) * 480 / 360)
        ry = int((cy - zy0) * 480 / 360)
        dr.ellipse((rx - 28, ry - 28, rx + 28, ry + 28), outline=(255, 80, 80), width=2)
        dr.rectangle((0, 0, 480, 40), fill=(0, 0, 0))
        dr.text((8, 6), f"#{i} {c['class']} sc={c['score']} ({cx},{cy})", fill=(255, 220, 120))
        dr.text((8, 22), f"SNR B/J/W/H/K={c['snr']['F062']}/{c['snr']['F106']}/{c['snr']['F146']}/{c['snr']['F158']}/{c['snr']['F213']}", fill=(190, 220, 255))
        panels.append(zimg)

        c["idx"] = i
        c["crop_origin"] = [x0, y0]
        c["path"] = fpath
        saved.append(c)
        print(f"  [CAND #{i}] {c['class']} @ ({cx},{cy}) sc={c['score']} area={c['area']} elong={c['elong']} SNR={c['snr']}")

    if panels:
        cols = 4
        rows = (len(panels) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * 480, rows * 480), (10, 10, 14))
        for idx, p in enumerate(panels):
            r, col = divmod(idx, cols)
            sheet.paste(p, (col * 480, r * 480))
        sheet_path = os.path.join(out_dir, "sheet.jpg")
        sheet.save(sheet_path, quality=92)
        print(f"=== DONE in {time.time()-t0:.1f}s | sheet={sheet_path} ===")
    else:
        print(f"=== DONE in {time.time()-t0:.1f}s | 0 candidates ===")

    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump({"scanner_version": "1.3", "pid": args.pid, "skycell": args.skycell, "keys": keys, "qc": qc, "candidates": saved}, f, indent=2)


if __name__ == "__main__":
    main()
