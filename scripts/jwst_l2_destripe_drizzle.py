#!/usr/bin/env python3
"""
OURANOS · IRIS — Upstream Level-2 (_cal.fits) Native-Axis 1/f Destriping & Custom Drizzle Pipeline.

Mandatory gold standard for museum showcase JWST plates:
1. Fetches public MAST JWST Level-2b `_cal.fits` exposures (complete native 2048x2048 SCI + DQ frames).
2. Runs source-masked, DQ-masked, sigma-clipped per-amplifier (4x512 px), per-row, and per-column
   1/f destriping in each exposure's NATIVE UNROTATED detector readout frame BEFORE any WCS rotation.
3. Resamples/drizzles every destriped dither exposure onto a common north-up tangent WCS grid with
   per-pixel sigma-clipped outlier/cosmic-ray rejection.
4. Combines broadband NIRCam filters with cluster-calibrated warm-gold white balance and gentle
   linked-luminance arcsinh stretch (velvet obsidian sky, vivid orange lensing arcs, zero color cast).
5. Runs the 28-metric post-export JPEG anti-striping gate (`scripts/jwst_destripe_qc.py`).

Usage:
    python3 scripts/jwst_l2_destripe_drizzle.py \
        --target A521 --pid 6882 --ra 73.52875 --dec -10.22361 \
        --ps-arcsec 0.036 --out-jpg out/a521_l2.jpg --out-thumb out/a521_l2_thumb.jpg
"""
import argparse
import warnings
warnings.filterwarnings("ignore")
import concurrent.futures
import json
import os
import sys
import time
import urllib.parse
import urllib.request

import numpy as np
import requests
from astropy.io import fits
from astropy.wcs import WCS
from PIL import Image
from scipy.ndimage import gaussian_filter, map_coordinates, median_filter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
from jwst_destripe_qc import audit_jpeg_striping, sigma_clip_sky

UA = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
MAST_INVOKE_URL = "https://mast.stsci.edu/api/v0/invoke"
MAST_DL_URL = "https://mast.stsci.edu/api/v0.1/Download/file?uri="

# JWST DQ bitmasks to exclude from sky statistics and drizzle stack
DQ_DO_NOT_USE = 1 << 0
DQ_SATURATED = 1 << 1
DQ_JUMP_DET = 1 << 2
DQ_DEAD = 1 << 10
DQ_HOT = 1 << 11
DQ_BAD_MASK = DQ_DO_NOT_USE | DQ_SATURATED | DQ_DEAD | DQ_HOT


def mast_invoke(service, params, timeout=90):
    payload = urllib.parse.urlencode(
        {"request": json.dumps({"service": service, "params": params, "format": "json"})}
    ).encode()
    req = urllib.request.Request(
        MAST_INVOKE_URL,
        data=payload,
        headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def http_range(sess, url, start, end, retries=5):
    for attempt in range(retries):
        try:
            r = sess.get(url, headers={"Range": f"bytes={start}-{end}"}, timeout=60, stream=False)
            if r.status_code == 206 and len(r.content) == (end - start + 1):
                return r.content
            if r.status_code == 200 and len(r.content) >= end + 1:
                return r.content[start : end + 1]
        except Exception:
            if attempt == retries - 1:
                raise
        time.sleep(0.35 * (attempt + 1))
    raise RuntimeError(f"Failed HTTP range {start}-{end} for {url}")


def http_range_chunked(sess, url, start, end, chunk_bytes=1500000):
    buf = bytearray()
    pos = start
    while pos <= end:
        stop = min(end, pos + chunk_bytes - 1)
        buf.extend(http_range(sess, url, pos, stop))
        pos = stop + 1
    return bytes(buf)


def parse_fits_header_at(sess, url, pos):
    cards = []
    cur = pos
    for _ in range(16):
        block = http_range(sess, url, cur, cur + 2880 * 4 - 1)
        for bi in range(0, len(block), 2880):
            s = block[bi : bi + 2880].decode("ascii", errors="replace")
            cur += 2880
            for ci in range(0, 2880, 80):
                card = s[ci : ci + 80]
                if card.startswith("END     "):
                    return fits.Header.fromstring("".join(cards)), cur
                cards.append(card)
    raise RuntimeError(f"FITS header END not found starting at {pos}")


def inspect_cal_headers_and_fetch_sci_dq(data_uri, ra0, dec0, half_arcsec=36.0):
    """
    Read FITS headers via HTTP Range. If the detector footprint overlaps the target box,
    download the COMPLETE native unrotated 2048x2048 SCI and DQ extensions.
    Returns (sci, dq, hdr) or None if footprint does not overlap.
    """
    url = MAST_DL_URL + urllib.parse.quote(data_uri, safe="")
    sess = requests.Session()
    sess.headers.update({"User-Agent": UA})

    pos = 0
    sci_info = None
    dq_info = None
    # Walk up to 6 HDUs (PRIMARY, SCI, ERR, DQ, ...)
    for _ in range(6):
        hdr, data_start = parse_fits_header_at(sess, url, pos)
        extname = str(hdr.get("EXTNAME", "")).upper()
        naxis = int(hdr.get("NAXIS", 0))
        bitpix = int(hdr.get("BITPIX", 8))
        nbytes = 0
        if naxis > 0:
            sz = 1
            for ax in range(1, naxis + 1):
                sz *= int(hdr.get(f"NAXIS{ax}", 1))
            nbytes = (abs(bitpix) // 8) * sz

        if extname == "SCI" and naxis == 2:
            # Check WCS footprint overlap before downloading SCI/DQ
            try:
                wcs = WCS(hdr)
                cx, cy = wcs.all_world2pix(ra0, dec0, 0)
                nx, ny = int(hdr["NAXIS1"]), int(hdr["NAXIS2"])
                # Scale-aware margin (half_arcsec + 8" dither buffer)
                scales = np.abs(np.linalg.eigvals(wcs.pixel_scale_matrix)) * 3600.0
                ps = float(np.mean(scales))
                margin_px = (half_arcsec + 8.0) / max(ps, 0.01)
                if not (-margin_px <= float(cx) <= nx + margin_px and -margin_px <= float(cy) <= ny + margin_px):
                    return None
            except Exception:
                return None
            sci_info = (hdr, data_start, nbytes, bitpix)
        elif extname == "DQ" and naxis == 2:
            dq_info = (hdr, data_start, nbytes, bitpix)
            if sci_info is not None:
                break

        pos = data_start + ((nbytes + 2879) // 2880) * 2880

    if sci_info is None:
        return None

    shdr, sstart, snbytes, sbp = sci_info
    nx, ny = int(shdr["NAXIS1"]), int(shdr["NAXIS2"])
    sdtype = ">f4" if sbp == -32 else (">f8" if sbp == -64 else ">i2")
    sci_raw = http_range_chunked(sess, url, sstart, sstart + snbytes - 1, chunk_bytes=2000000)
    sci = np.frombuffer(sci_raw, dtype=sdtype).reshape((ny, nx)).astype(np.float32)

    if dq_info is not None:
        dhdr, dstart, dnbytes, dbp = dq_info
        ddtype = ">u4" if abs(dbp) == 32 else (">u2" if abs(dbp) == 16 else ">u1")
        dq_raw = http_range_chunked(sess, url, dstart, dstart + dnbytes - 1, chunk_bytes=2000000)
        dq = np.frombuffer(dq_raw, dtype=ddtype).reshape((ny, nx)).astype(np.uint32)
    else:
        dq = np.zeros((ny, nx), dtype=np.uint32)

    return sci, dq, shdr


def destripe_native_nircam_cal(sci, dq, n_passes=2, n_amps=4):
    """
    Source-masked, DQ-masked, sigma-clipped 1/f destriping in the NATIVE UNROTATED
    2048x2048 NIRCam detector readout frame (before any WCS rotation or drizzle).

    Steps:
    1. Mask DQ bad/saturated/dead/hot pixels.
    2. Build iterative sigma-clipped sky mask excluding astronomical sources & halo wings.
    3. Subtract per-amplifier median pedestal (4x512 px native readout amplifiers).
    4. Subtract full-row median (native fast-readout 1/f banding) & full-column median
       (slow-readout drift), repeated for `n_passes` with refreshed source mask.
    """
    out = sci.astype(np.float32).copy()
    valid = np.isfinite(out) & ((dq & DQ_BAD_MASK) == 0)
    # Exclude 4-pixel reference border on NIRCam 2048x2048 arrays
    h, w = out.shape
    if h == 2048 and w == 2048:
        valid[:4, :] = False
        valid[-4:, :] = False
        valid[:, :4] = False
        valid[:, -4:] = False

    if valid.sum() < 5000:
        return np.where(valid, out, 0.0), valid

    # Initial global sky estimate
    med, mad = sigma_clip_sky(out[valid], n_iter=3, sigma=2.5)
    sky_mask = valid & (np.abs(out - med) < 2.6 * mad)

    # Step 1: Per-amplifier pedestal equalization (NIRCam has 4 amplifiers of 512 cols)
    amp_w = w // n_amps
    if amp_w >= 128:
        for ai in range(n_amps):
            x0, x1 = ai * amp_w, (ai + 1) * amp_w if ai < n_amps - 1 else w
            m = sky_mask[:, x0:x1]
            if m.sum() >= 500:
                amed = float(np.median(out[:, x0:x1][m]))
                out[:, x0:x1] -= amed

    # Step 2: Iterative full-row & full-column source-masked 1/f destriping
    for _ in range(n_passes):
        med, mad = sigma_clip_sky(out[valid], n_iter=3, sigma=2.5)
        sky_mask = valid & (np.abs(out - med) < 2.5 * mad)

        # Native rows (fast-readout 1/f stripes)
        for i in range(h):
            m = sky_mask[i]
            if m.sum() >= 80:
                vals = out[i, m]
                rm = float(np.median(vals))
                rmad = float(np.median(np.abs(vals - rm)) * 1.4826)
                if rmad > 0:
                    good = np.abs(vals - rm) < 2.5 * rmad
                    if good.sum() >= 40:
                        rm = float(np.median(vals[good]))
                out[i] -= rm

        # Recompute sky mask & native columns (slow-readout drift)
        med, mad = sigma_clip_sky(out[valid], n_iter=3, sigma=2.5)
        sky_mask = valid & (np.abs(out - med) < 2.5 * mad)
        for j in range(w):
            m = sky_mask[:, j]
            if m.sum() >= 80:
                vals = out[m, j]
                cm = float(np.median(vals))
                cmad = float(np.median(np.abs(vals - cm)) * 1.4826)
                if cmad > 0:
                    good = np.abs(vals - cm) < 2.5 * cmad
                    if good.sum() >= 40:
                        cm = float(np.median(vals[good]))
                out[:, j] -= cm

    # Final global sky re-zero
    med_f, _ = sigma_clip_sky(out[valid], n_iter=3, sigma=2.5)
    out = np.where(valid, out - med_f, 0.0)
    # Keep jump-flagged pixels for multi-exposure sigma-clipping (avoids BCG core/snowball G dropouts!)
    drizzle_valid = valid
    return out, drizzle_valid


def drizzle_stack_exposures(frames, ra_grid, dec_grid, size, sigma_rej=3.0):
    """
    Flux-conserving weighted resample + sigma-clipped cosmic-ray/outlier rejection across dithers.
    `frames` is a list of (destriped_sci, drizzle_valid, wcs) tuples.
    """
    if not frames:
        return np.zeros((size, size), dtype=np.float32), np.zeros((size, size), dtype=np.float32)

    stack = []
    weights = []
    for sci, valid, wcs in frames:
        px, py = wcs.all_world2pix(ra_grid, dec_grid, 0)
        h, w = sci.shape
        inb = (px >= 1) & (px <= w - 2) & (py >= 1) & (py <= h - 2)
        if inb.sum() < 1000:
            continue
        # Bilinear weight mask prevents interpolating across bad pixels/CRs
        v_interp = map_coordinates(valid.astype(np.float32), [py, px], order=1, mode="constant", cval=0.0)
        ok = inb & (v_interp > 0.85)
        sampled = map_coordinates(sci, [py, px], order=3, mode="constant", cval=0.0).astype(np.float32)
        # Re-zero small sky offset if any
        if ok.sum() > 500:
            sm, _ = sigma_clip_sky(sampled[ok])
            sampled = np.where(ok, sampled - sm, 0.0)
        stack.append(sampled)
        weights.append(ok.astype(np.float32))

    if not stack:
        return np.zeros((size, size), dtype=np.float32), np.zeros((size, size), dtype=np.float32)

    S = np.stack(stack, axis=0)      # (N, H, W)
    W = np.stack(weights, axis=0)    # (N, H, W)
    n_valid = W.sum(axis=0)

    if len(stack) >= 3:
        # Mask invalid pixels as NaN for robust sigma-clipped median/outlier rejection
        Sn = np.where(W > 0.5, S, np.nan)
        med = np.nanmedian(Sn, axis=0)
        mad = np.nanmedian(np.abs(Sn - med[None, :, :]), axis=0) * 1.4826
        # Keep values within sigma_rej * mad (floor prevents rejecting clean pixels with tiny mad)
        global_mad = float(np.nanmedian(mad[n_valid >= 2])) if (n_valid >= 2).any() else 1e-4
        thresh = np.maximum(mad, max(global_mad * 0.8, 1e-5)) * sigma_rej
        # Do NOT reject real bright stars/cores where exposure count is low or PSF differs slightly
        good = (W > 0.5) & ((np.abs(S - med[None, :, :]) <= thresh[None, :, :]) | (n_valid[None, :, :] <= 2))
        wsum = good.sum(axis=0).astype(np.float32)
        out = np.where(wsum > 0, (S * good).sum(axis=0) / np.maximum(wsum, 1.0), np.where(n_valid > 0, med, 0.0))
        # Inpaint any 0-coverage bad-pixel holes smoothly from local 5x5 median
        holes = n_valid < 0.5
        if holes.any():
            mf5 = median_filter(out, size=5)
            out[holes] = mf5[holes]
        # Suppress isolated single-channel dropouts (e.g. NIRCam snowball/dead pixel leaving magenta dot)
        mf3 = median_filter(out, size=3)
        _, omad = sigma_clip_sky(out)
        bad_drop = (mf3 - out) > 10.0 * max(omad, 1e-4)
        bad_hot = (out - mf3) > 16.0 * max(omad, 1e-4)
        if bad_drop.any():
            out[bad_drop] = mf3[bad_drop]
        if bad_hot.any():
            out[bad_hot] = mf3[bad_hot]
        return out.astype(np.float32), np.maximum(wsum, n_valid).astype(np.float32)
    else:
        out = np.where(n_valid > 0, (S * W).sum(axis=0) / np.maximum(n_valid, 1.0), 0.0)
        return out.astype(np.float32), n_valid.astype(np.float32)


def render_museum_rgb(R_in, G_in, B_in, out_jpg, out_thumb=None, q=120.0, vmax_pct=99.95,
                      sat=1.20, black_base=6.5, jpg_q=95, target_rgb_ratio=(1.14, 1.00, 0.80)):
    """
    Self-calibrated warm-gold elliptical balance + linked-luminance arcsinh stretch
    + pure-sky neutral obsidian floor + soft highlight rolloff.
    """
    r0, _ = sigma_clip_sky(R_in)
    g0, _ = sigma_clip_sky(G_in)
    b0, _ = sigma_clip_sky(B_in)
    R0, G0, B0 = R_in - r0, G_in - g0, B_in - b0

    lum_raw = 0.299 * R0 + 0.587 * G0 + 0.114 * B0
    p95, p995 = np.percentile(lum_raw, [95, 99.5])
    gal_mask = (lum_raw > p95) & (lum_raw < p995) & (R0 > 0) & (G0 > 0) & (B0 > 0)
    if gal_mask.sum() > 200:
        med_r_g = float(np.median(R0[gal_mask] / np.maximum(G0[gal_mask], 1e-6)))
        med_b_g = float(np.median(B0[gal_mask] / np.maximum(G0[gal_mask], 1e-6)))
    else:
        med_r_g, med_b_g = 1.0, 1.0

    tr, tg, tb = target_rgb_ratio
    rr = R0 * (tr / max(med_r_g, 0.1))
    gg = G0 * tg
    bb = B0 * (tb / max(med_b_g, 0.1))

    # Final safety guard: remove any isolated single-channel dropout/hot pixel OR saturated-core cyan/magenta hole
    for arr_c in (rr, gg, bb):
        mf = median_filter(arr_c, size=5)
        _, cmad = sigma_clip_sky(arr_c)
        rel_drop = (mf > 5.0 * max(cmad, 1e-4)) & (arr_c < 0.45 * mf)
        abs_hot = (arr_c - mf) > 15.0 * max(cmad, 1e-4)
        spec = rel_drop | abs_hot
        if spec.any():
            arr_c[spec] = mf[spec]
    # Saturated ULIRG/AGN core guard: if any channel is in the extreme top 0.1% and a sibling drops < 0.35x max,
    # promote the dropped channel to the bright core peak (prevents cyan/magenta DQ_SATURATED holes).
    cmax = np.maximum(np.maximum(rr, gg), bb)
    core_hi = np.percentile(cmax, 99.85)
    core_mask = cmax >= max(core_hi * 0.55, 1e-3)
    for arr_c in (rr, gg, bb):
        hole = core_mask & (arr_c < 0.35 * cmax)
        if hole.any():
            arr_c[hole] = cmax[hole]

    lum_lin = 0.299 * rr + 0.587 * gg + 0.114 * bb
    l_med, l_mad = sigma_clip_sky(lum_lin)
    lum_lin = lum_lin - l_med

    vmax = float(np.percentile(lum_lin, vmax_pct))
    x = np.maximum(lum_lin, 0.0) / max(vmax, 1e-6)
    stretched_l = np.arcsinh(q * x) / np.arcsinh(q)

    eps = max(l_mad * 0.2, 1e-6)
    scale = np.where(lum_lin > eps, stretched_l / np.maximum(lum_lin, eps), 0.0)
    rgb = np.stack([rr * scale, gg * scale, bb * scale], axis=-1)

    # Soft highlight rolloff (prevents flat white clipping in BCG core & bright stars)
    pos = np.maximum(rgb, 0.0)
    rgb = pos / (1.0 + 0.12 * (pos ** 3))
    rgb = np.clip(rgb, 0.0, 1.0)

    # Gentle source-weighted saturation boost
    l_out = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    src_w = np.clip((l_out - 0.04) / 0.14, 0.0, 1.0)
    rgb = l_out[..., None] + (rgb - l_out[..., None]) * (1.0 + (sat - 1.0) * src_w[..., None])
    rgb = np.clip(rgb, 0.0, 1.0)

    # Pure-sky chroma neutralization (keeps velvet obsidian sky zero-cast without touching galaxies)
    sky_w = np.clip((0.06 - l_out) / 0.04, 0.0, 1.0)
    sky_w = gaussian_filter(sky_w, sigma=1.0)
    l_out2 = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    rgb = rgb * (1.0 - 0.75 * sky_w[..., None]) + l_out2[..., None] * (0.75 * sky_w[..., None])

    out = black_base + rgb * (255.0 - black_base)
    lum8 = 0.299 * out[..., 0] + 0.587 * out[..., 1] + 0.114 * out[..., 2]
    smask = lum8 < (float(np.median(lum8)) + 12.0)
    target = float(np.median(lum8[smask]))
    for c in range(3):
        cm = float(np.median(out[..., c][smask]))
        out[..., c] += (target - cm) * 0.95

    img_u8 = np.clip(np.round(out), 0, 255).astype(np.uint8)
    os.makedirs(os.path.dirname(os.path.abspath(out_jpg)), exist_ok=True)
    im = Image.fromarray(img_u8)
    im.save(out_jpg, format="JPEG", quality=jpg_q, subsampling=0)
    if out_thumb:
        os.makedirs(os.path.dirname(os.path.abspath(out_thumb)), exist_ok=True)
        im.resize((400, 400), Image.Resampling.LANCZOS).save(out_thumb, format="JPEG", quality=90)
    return img_u8


def run_target(target_name, pid, ra0, dec0, bands_map, out_jpg, out_thumb=None,
               size=1200, ps_arcsec=0.040, q=120.0, vmax_pct=99.95, sat=1.20, black_base=6.5,
               max_workers=4, max_cals_per_band=None):
    """
    `bands_map`: dict of {FILTER: list_of_cal_data_uris}
    """
    w_out = WCS(naxis=2)
    w_out.wcs.crpix = [size / 2.0, size / 2.0]
    w_out.wcs.cdelt = [-ps_arcsec / 3600.0, ps_arcsec / 3600.0]
    w_out.wcs.crval = [ra0, dec0]
    w_out.wcs.ctype = ["RA---TAN", "DEC--TAN"]
    yy, xx = np.mgrid[0:size, 0:size]
    ra_grid, dec_grid = w_out.all_pix2world(xx, yy, 0)
    half_arcsec = (size * ps_arcsec) / 2.0

    band_images = {}
    t_start = time.time()
    for filt, uris in sorted(bands_map.items()):
        if max_cals_per_band:
            uris = uris[:max_cals_per_band]
        print(f"  [{target_name}] {filt}: checking {len(uris)} L2 _cal.fits exposures...", flush=True)
        frames = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as ex:
            futs = [ex.submit(inspect_cal_headers_and_fetch_sci_dq, u, ra0, dec0, half_arcsec) for u in uris]
            for f in concurrent.futures.as_completed(futs):
                try:
                    res = f.result()
                except Exception as e:
                    print(f"    warn: fetch failed: {e}", flush=True)
                    continue
                if res is None:
                    continue
                sci, dq, shdr = res
                clean, dvalid = destripe_native_nircam_cal(sci, dq, n_passes=2, n_amps=4)
                frames.append((clean, dvalid, WCS(shdr)))
                del sci, dq
        print(f"    -> destriped & keeping {len(frames)} overlapping native frames", flush=True)
        img, wmap = drizzle_stack_exposures(frames, ra_grid, dec_grid, size, sigma_rej=3.0)
        band_images[filt] = img
        del frames

    # Combine broadband NIRCam stacks
    def stack_group(specs):
        num = np.zeros((size, size), dtype=np.float32)
        den = 0.0
        for name, w in specs:
            if name in band_images:
                num += band_images[name] * w
                den += w
        return num / max(den, 1e-6)

    B = stack_group([("F090W", 1.15), ("F115W", 1.05), ("F150W", 0.85)])
    G = stack_group([("F200W", 0.80), ("F210M", 0.70), ("F277W", 1.05), ("F300M", 0.90)])
    R = stack_group([("F356W", 1.00), ("F410M", 1.10), ("F444W", 1.30)])

    render_museum_rgb(R, G, B, out_jpg, out_thumb=out_thumb, q=q, vmax_pct=vmax_pct, sat=sat, black_base=black_base)
    passed, failures, metrics = audit_jpeg_striping(out_jpg)
    dt = time.time() - t_start
    status = "PASS" if passed else "BLOCK"
    print(f"[{status}] {target_name} L2 _cal.fits ({dt:.1f}s) -> {out_jpg}")
    if failures:
        print("  FAILURES:", "; ".join(failures))
    print("  METRICS:", json.dumps(metrics))
    return passed, failures, metrics


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--manifest", required=True, help="JSON mapping target -> {ra, dec, pid, ps_arcsec, q, vmax_pct, bands: {FILT: [uri,...]}}")
    p.add_argument("--target", required=True)
    p.add_argument("--out-jpg", required=True)
    p.add_argument("--out-thumb", default=None)
    p.add_argument("--max-workers", type=int, default=4)
    p.add_argument("--size", type=int, default=1200)
    args = p.parse_args()
    with open(args.manifest) as f:
        m = json.load(f)
    cfg = m[args.target]
    passed, _, _ = run_target(
        args.target,
        cfg["pid"],
        cfg["ra"],
        cfg["dec"],
        cfg["bands"],
        args.out_jpg,
        out_thumb=args.out_thumb,
        size=args.size,
        ps_arcsec=cfg.get("ps_arcsec", 0.040),
        q=cfg.get("q", 120.0),
        vmax_pct=cfg.get("vmax_pct", 99.95),
        sat=cfg.get("sat", 1.20),
        max_workers=args.max_workers,
    )
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
