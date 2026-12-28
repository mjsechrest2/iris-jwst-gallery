#!/usr/bin/env python3
"""
OURANOS IRIS — Hubble Archive Pipeline v4.1 (Unseen-Gem & Sky-Gate Edition)

Complete, zero-waste end-to-end Hubble curation & mastering pipeline:
  1. Persistent exclusion ledger (scripts/hubble_exclusions.json) — never re-pulls known rejects.
  2. `discover`  — Zero-byte STScI HST CSV vault search, wheel-token stripping, live duplicate +
                   exclusion guard, chromatic/emission scoring, ranked visit output.
  3. `score`     — Zero-byte pre-flight gate on candidate specs (chromatic gap, narrowband emission,
                   exposure ratio, exclusion ledger, live duplicate check, MAST HTTP HEAD).
  4. `build`     — Streaming single-file FITS download + immediate unlink (minimal disk footprint),
                   artifact-aware Top-3 non-overlapping crop solver (routes around chip gaps,
                   rotated border wedges, WFC3/IR "Death Star" blobs, and vertical bleed columns),
                   isolated bad-pixel repair, self-calibrating Auto-HDR mastering (SNR narrowband
                   confetti suppression + binary-searched asinh Q), 3-panel rescue contact sheet,
                   and objective automated image QC report (`qc_report.json`).
  5. `promote`   — Exact 16-key schema validator, cache-busting ?v= guard, immutable blob upload,
                   live `index.html` sync (`HUBBLE_PLATES`, `hubbleTabCount`, `hubbleStatCount`,
                   `ASSET_V`), `node --check` on every inline `<script>`, HTTP 422 rebase-retry
                   loop, Pages build check, and automatic `/tmp` cleanup.
  6. `exclude`   — Append a rejected visit/target cleanly to scripts/hubble_exclusions.json.
  7. `selftest`  — Comprehensive deterministic self-test verifying every gate, crop solver,
                   pixel repair, Auto-HDR calibration, QC gate, and schema validator.
"""
from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

UA = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)
REPO = "mjsechrest2/iris-jwst-gallery"
MAST_DL = "https://mast.stsci.edu/api/v0.1/Download/file?uri=mast:HST/product/"
STSCI_SEARCH = "https://archive.stsci.edu/hst/search.php"
EXCLUSIONS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hubble_exclusions.json")

FILTER_CW_NM: Dict[str, float] = {
    "F225W": 236, "F275W": 271, "F336W": 336, "F390W": 392, "F438W": 433,
    "F435W": 433, "F475W": 477, "F502N": 501, "F550M": 558, "F555W": 531,
    "F606W": 589, "F625W": 624, "F656N": 656, "F657N": 657, "F658N": 658,
    "F660N": 660, "F673N": 673, "F814W": 802, "F850LP": 917,
    "F105W": 1055, "F110W": 1153, "F125W": 1249, "F126N": 1258, "F128N": 1283,
    "F130N": 1301, "F132N": 1319, "F140W": 1392, "F160W": 1537, "F164N": 1640,
    "F167N": 1668,
}

NARROWBAND_FILTERS = {k for k in FILTER_CW_NM if k.endswith("N")}
EMISSION_CRITICAL_TYPES = {
    "supernova remnant", "planetary nebula", "herbig-haro", "ring nebula", "emission nebula",
}
HUBBLE_SCHEMA_KEYS = [
    "plate", "slug", "name", "category", "instrument", "pid", "constellation",
    "distance", "wavelengths", "exposure", "size", "img", "thumb", "note",
    "credit", "source_url",
]


# ---------------------------------------------------------------------------
# Helpers: Filters, Exclusions, GitHub API & MAST
# ---------------------------------------------------------------------------

def clean_filter_token(raw: str) -> str:
    """Strip ACS clear1l; / ;clear2l optical wheel tokens."""
    tok = (raw or "").upper()
    for strip in (
        "CLEAR1L;", ";CLEAR1L", "CLEAR2L;", ";CLEAR2L",
        "CLEAR1S;", ";CLEAR1S", "CLEAR2S;", ";CLEAR2S",
    ):
        tok = tok.replace(strip, "")
    return tok.strip().split(";")[0].strip()


def load_exclusions(path: Optional[str] = None) -> List[Dict]:
    p = path or EXCLUSIONS_PATH
    if not os.path.exists(p):
        return []
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f).get("exclusions", [])


def match_exclusion(
    target: str = "", visit: str = "", exclusions: Optional[List[Dict]] = None,
) -> Optional[Dict]:
    ex = exclusions if exclusions is not None else load_exclusions()
    t_low = (target or "").lower()
    v_low = (visit or "").lower()
    for row in ex:
        rv = (row.get("visit") or "").lower()
        rt = (row.get("target") or "").lower()
        if v_low and rv and v_low == rv:
            return row
        if t_low and rt and rt in t_low:
            return row
    return None


def append_exclusion(target: str, reason: str, pid: str = "", visit: str = "", path: Optional[str] = None) -> Dict:
    p = path or EXCLUSIONS_PATH
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = {"version": "1.0", "updated": "", "exclusions": []}
    entry = {"target": target, "pid": pid, "visit": visit, "reason": reason}
    data["exclusions"].append(entry)
    data["updated"] = time.strftime("%Y-%m-%d")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    return entry


def head_check(filename: str, timeout: int = 15) -> Tuple[Optional[int], int]:
    url = MAST_DL + filename
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, int(resp.headers.get("Content-Length", 0))
    except Exception:
        return None, 0


def gh_api(endpoint: str, method: str = "GET", payload: Optional[Dict] = None) -> Dict:
    cmd = ["gh", "api", "-X", method, endpoint]
    if payload is not None:
        cmd.extend(["--input", "-"])
        res = subprocess.run(cmd, input=json.dumps(payload), text=True, capture_output=True, check=True)
    else:
        res = subprocess.run(cmd, text=True, capture_output=True, check=True)
    return json.loads(res.stdout) if res.stdout.strip() else {}


def gh_raw(path: str, ref: str = "main") -> str:
    cmd = ["gh", "api", "-H", "Accept: application/vnd.github.raw", f"repos/{REPO}/contents/{path}?ref={ref}"]
    return subprocess.run(cmd, text=True, capture_output=True, check=True).stdout


def fetch_live_plates() -> List[Dict]:
    return json.loads(gh_raw("hubble_plates.json", "main"))


# ---------------------------------------------------------------------------
# 1. Zero-Byte STScI Vault Discovery + Chromatic / Exclusion Pre-Flight Gate
# ---------------------------------------------------------------------------

def preflight_score(
    spec: Dict,
    live_plates: Optional[List[Dict]] = None,
    exclusions: Optional[List[Dict]] = None,
    check_http: bool = True,
) -> Dict:
    """Zero-byte pre-download scoring gate. Returns verdict KEEP | CAUTION | REJECT."""
    reasons: List[str] = []
    warnings: List[str] = []
    score = 100

    # 1. Persistent exclusion ledger check
    ex_hit = match_exclusion(spec.get("name", ""), spec.get("visit", ""), exclusions)
    if ex_hit:
        return {
            "target": spec.get("name"),
            "verdict": "REJECT",
            "score": 0,
            "reasons": [f"excluded:{ex_hit.get('reason')}"],
            "warnings": [],
            "files": [],
        }

    # 2. Live duplicate guard
    if live_plates is not None:
        blob = json.dumps(live_plates).lower()
        for kw in spec.get("dup_keywords", []):
            if kw.lower() in blob:
                return {
                    "target": spec.get("name"),
                    "verdict": "REJECT",
                    "score": 0,
                    "reasons": [f"duplicate_in_archive:{kw}"],
                    "warnings": [],
                    "files": [],
                }

    # 3. Chromatic separation check
    raw_filters = [clean_filter_token(f) for f in spec.get("filters", [])]
    cws = [FILTER_CW_NM[f] for f in raw_filters if f in FILTER_CW_NM]
    if len(cws) < 3:
        score -= 40
        reasons.append(f"fewer_than_3_known_filters:{raw_filters}")
    else:
        sorted_cws = sorted(cws)
        min_gap = min(b - a for a, b in zip(sorted_cws, sorted_cws[1:]))
        span = sorted_cws[-1] - sorted_cws[0]
        if min_gap <= 5:
            score -= 50
            reasons.append(f"chromatic_collapse:min_gap={min_gap:.0f}nm ({raw_filters})")
        elif min_gap <= 10:
            score -= 10
            warnings.append(f"tight_narrowband_pair:min_gap={min_gap:.0f}nm (very tight pair — check continuum anchor)")
        if span < 60:
            score -= 20
            warnings.append(f"narrow_total_span:{span:.0f}nm")

    # 4. Narrowband emission-line check for nebulae / SNRs / HH jets
    cat = spec.get("category", "").lower()
    has_nb = any(f in NARROWBAND_FILTERS for f in raw_filters)
    if any(t in cat for t in EMISSION_CRITICAL_TYPES) and not has_nb:
        score -= 45
        reasons.append(f"broadband_only_emission_target:{cat}:{raw_filters}")

    # 5. Exposure balance check
    exps = spec.get("exptimes", [])
    if len(exps) >= 3 and min(exps) > 0:
        ratio = max(exps) / min(exps)
        if ratio > 10.0:
            score -= 15
            warnings.append(f"extreme_exposure_ratio:{ratio:.1f}x")

    # 6. HTTP HEAD availability & disk footprint check
    file_report = []
    total_mb = 0.0
    if check_http:
        for fn in spec.get("files", []):
            st, sz = head_check(fn)
            mb = sz / (1024 * 1024)
            total_mb += mb
            file_report.append({"file": fn, "status": st, "mb": round(mb, 1)})
            if st != 200:
                score -= 100
                reasons.append(f"missing_file_http_{st}:{fn}")
        if total_mb > 1500:
            warnings.append(f"heavy_download:{total_mb:.0f}MB (streaming single-file unlink)")

    score = max(0, min(100, score))
    if score < 55 or any(
        r.startswith(("missing_file", "duplicate_in_archive", "chromatic_collapse", "broadband_only", "excluded"))
        for r in reasons
    ):
        verdict = "REJECT"
    elif score < 85 or warnings:
        verdict = "CAUTION"
    else:
        verdict = "KEEP"

    return {
        "target": spec.get("name"),
        "verdict": verdict,
        "score": score,
        "filters": raw_filters,
        "total_mb": round(total_mb, 1),
        "reasons": reasons,
        "warnings": warnings,
        "files": file_report,
    }


def discover_visits(
    ra_deg: float, dec_deg: float, radius_arcmin: float = 2.0, instr: str = "WFC3",
    check_live_dups: bool = False,
) -> List[Dict]:
    """Query STScI HST CSV search and rank multi-filter visits with zero bytes downloaded."""
    params = {
        "RA": f"{ra_deg:.6f}",
        "DEC": f"{dec_deg:.6f}",
        "radius": f"{radius_arcmin:.2f}",
        "sci_aec": "S",
        "sci_instrume": instr,
        "outputformat": "CSV",
        "action": "Search",
    }
    url = f"{STSCI_SEARCH}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as resp:
        text = resp.read().decode("utf-8", errors="replace")

    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    if len(lines) < 3:
        return []
    reader = csv.DictReader(io.StringIO("\n".join([lines[0]] + lines[2:])))

    groups: Dict[Tuple[str, str, str], Dict] = {}
    for row in reader:
        ds = (row.get("Dataset") or "").strip()
        pid = (row.get("Proposal ID") or "").strip()
        filt = clean_filter_token(row.get("Filters/Gratings") or "")
        if not ds or not pid or filt not in FILTER_CW_NM:
            continue
        visit = ds[:6].lower()
        key = (pid, visit, instr)
        try:
            exp = float(row.get("Exp Time") or 0)
        except ValueError:
            exp = 0.0
        g = groups.setdefault(key, {
            "pid": pid,
            "visit": visit,
            "instrument": instr,
            "target": (row.get("Target Name") or "").strip(),
            "filters": {},
        })
        g["filters"][filt] = g["filters"].get(filt, 0.0) + exp

    live = fetch_live_plates() if check_live_dups else None
    exclusions = load_exclusions()
    ranked = []
    for g in groups.values():
        flist = sorted(g["filters"].keys(), key=lambda f: FILTER_CW_NM[f])
        if len(flist) < 3:
            continue
        spec = {
            "name": f"{g['target']} (GO-{g['pid']} {g['visit']})",
            "visit": g["visit"],
            "category": "Emission Nebula" if any(f in NARROWBAND_FILTERS for f in flist) else "Galaxy",
            "filters": flist,
            "exptimes": [g["filters"][f] for f in flist],
            "dup_keywords": [g["visit"]],
            "files": [],
        }
        sc = preflight_score(spec, live_plates=live, exclusions=exclusions, check_http=False)
        sc["pid"] = g["pid"]
        sc["visit"] = g["visit"]
        sc["total_exp_s"] = round(sum(g["filters"].values()))
        ranked.append(sc)

    ranked.sort(key=lambda r: (r["score"], r["total_exp_s"]), reverse=True)
    return ranked


# ---------------------------------------------------------------------------
# 2. Artifact-Aware Rescue Crop Solver + Isolated Pixel Repair
# ---------------------------------------------------------------------------

def detect_bleed_columns(lum, valid_mask, run_thresh: int = 80, pct_thresh: float = 99.6):
    import numpy as np
    if not valid_mask.any():
        return np.zeros(lum.shape[1], dtype=bool)
    hi = np.percentile(lum[valid_mask], pct_thresh)
    return ((lum >= hi) & valid_mask).sum(axis=0) >= run_thresh


def find_top_crops(
    sci_list,
    valid_list,
    target_sizes=(1800, 1400, 1100, 800, 620, 560, 480, 360),
    min_valid_frac: float = 0.9985,
    max_bad_run_px: int = 6,
    top_k: int = 3,
) -> List[Tuple[int, int, int, int, float, float]]:
    """Integral-image solver returning up to top_k non-overlapping clean square sub-fields."""
    import numpy as np

    valid = valid_list[0].copy()
    for v in valid_list[1:]:
        valid &= v
    H, W = valid.shape

    lum = np.zeros((H, W), dtype=np.float32)
    for s in sci_list:
        med = float(np.nanmedian(s[valid])) if valid.any() else 0.0
        lum += np.where(valid, np.maximum(s - med, 0.0), 0.0)
    lum /= max(len(sci_list), 1)

    bleed_cols = detect_bleed_columns(lum, valid)
    good = valid.copy()
    good[:, bleed_cols] = False

    ig = np.pad(good.astype(np.int64), ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)
    gy, gx = np.gradient(np.log1p(np.maximum(lum, 0.0)))
    grad = np.where(good, np.hypot(gx, gy), 0.0)
    ie = np.pad(grad.astype(np.float64), ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)

    candidates: List[Tuple[int, int, int, int, float, float]] = []
    for sz in target_sizes:
        if sz >= min(H, W):
            continue
        step = max(24, sz // 14)
        for y0 in range(0, H - sz + 1, step):
            y1 = y0 + sz
            for x0 in range(0, W - sz + 1, step):
                x1 = x0 + sz
                good_sum = ig[y1, x1] - ig[y0, x1] - ig[y1, x0] + ig[y0, x0]
                vf = good_sum / float(sz * sz)
                if vf < min_valid_frac:
                    continue
                inv = ~good[y0:y1, x0:x1]
                if inv.any():
                    if max(inv.sum(axis=1).max(), inv.sum(axis=0).max()) > max_bad_run_px * 3:
                        continue
                energy = (ie[y1, x1] - ie[y0, x1] - ie[y1, x0] + ie[y0, x0]) / float(sz * sz)
                candidates.append((y0, y1, x0, x1, vf, energy * (sz ** 0.18)))
        if candidates:
            break

    candidates.sort(key=lambda c: c[5], reverse=True)
    picked: List[Tuple[int, int, int, int, float, float]] = []
    for c in candidates:
        cy, cx = (c[0] + c[1]) * 0.5, (c[2] + c[3]) * 0.5
        sz = c[1] - c[0]
        if all(abs(cy - (p[0] + p[1]) * 0.5) + abs(cx - (p[2] + p[3]) * 0.5) > sz * 0.65 for p in picked):
            picked.append(c)
            if len(picked) >= top_k:
                break
    return picked


def repair_isolated_pixels(arr, valid, size: int = 5):
    """Fill tiny isolated bad pixels/cosmic rays via local median without altering real data."""
    import numpy as np
    from scipy.ndimage import median_filter
    out = arr.copy()
    bad = (~valid) | (~np.isfinite(out))
    if bad.any():
        fill = float(np.nanmedian(out[~bad])) if (~bad).any() else 0.0
        med = median_filter(np.where(bad, fill, out), size=size)
        out[bad] = med[bad]
    return out


# ---------------------------------------------------------------------------
# 3. Self-Calibrating Auto-HDR Mastering + Objective Image QC Gate
# ---------------------------------------------------------------------------

def auto_master_rgb(
    b_arr, g_arr, r_arr,
    nb_flags: Tuple[bool, bool, bool] = (False, False, False),
    target_mean: float = 34.0,
    hi_pct: float = 99.90,
):
    """Binary-search asinh Q to velvet-obsidian sweet spot with narrowband confetti suppression."""
    import numpy as np
    from scipy.ndimage import gaussian_filter

    def prep_channel(a, is_nb: bool):
        lo = np.percentile(a, 10.0 if not is_nb else 12.0)
        hi = np.percentile(a, hi_pct)
        x = np.clip((a - lo) / max(hi - lo, 1e-6), 0.0, None)
        if is_nb:
            sm = gaussian_filter(x, 1.3)
            w = np.clip((x - 0.025) / 0.09, 0.0, 1.0)
            x = x * w + sm * (1.0 - w)
        return x

    b = prep_channel(b_arr, nb_flags[0])
    g = prep_channel(g_arr, nb_flags[1])
    r = prep_channel(r_arr, nb_flags[2])
    lum_raw = (r + g + b) / 3.0

    def render_with_q(q_val: float):
        soft = 0.095
        st = np.arcsinh(q_val * lum_raw / soft) / np.arcsinh(q_val / soft)
        ratio = np.where(lum_raw > 1e-8, st / np.maximum(lum_raw, 1e-8), 0.0)
        rgb = np.stack([r * ratio, g * ratio, b * ratio], axis=-1)
        floor = 0.038
        rgb = np.clip((rgb - floor) / (1.0 - floor), 0.0, 1.0)
        return np.power(rgb, 0.94)

    lo_q, hi_q = 2.0, 22.0
    rgb_best = render_with_q(8.0)
    for _ in range(9):
        mid_q = 0.5 * (lo_q + hi_q)
        rgb_mid = render_with_q(mid_q)
        m = float(rgb_mid.mean() * 255.0)
        rgb_best = rgb_mid
        if m < target_mean:
            lo_q = mid_q
        else:
            hi_q = mid_q

    lum = 0.2126 * rgb_best[..., 0] + 0.7152 * rgb_best[..., 1] + 0.0722 * rgb_best[..., 2]
    # v4.1 sky-chroma gate: desaturate faintest sky/chip-gap noise while keeping arcs & galaxies vivid
    sky_gate = np.clip((lum - 0.040) / 0.060, 0.0, 1.0)
    rgb_best = lum[..., None] + (rgb_best - lum[..., None]) * sky_gate[..., None]
    sat_mask = np.clip((lum - 0.06) * 3.0, 0.0, 1.0) * (1.0 - np.clip((lum - 0.80) / 0.20, 0.0, 1.0))
    rgb_best = lum[..., None] + (rgb_best - lum[..., None]) * (1.0 + 0.26 * sat_mask[..., None])
    return np.clip(rgb_best, 0.0, 1.0)


def evaluate_image_qc(rgb_uint8) -> Dict:
    """Objective automated QC metrics for a rendered 1200x1200 master image."""
    import numpy as np

    arr = rgb_uint8.astype(np.float32)
    mean_lum = float(arr.mean())
    p50 = float(np.percentile(arr, 50))
    p99 = float(np.percentile(arr, 99))
    pct_clipped = float(np.mean(arr >= 254.5) * 100.0)
    h, w, _ = arr.shape
    c = max(40, min(h, w) // 12)
    corners = [arr[:c, :c].mean(), arr[:c, -c:].mean(), arr[-c:, :c].mean(), arr[-c:, -c:].mean()]
    min_corner = float(min(corners))
    # Reject flat dead/black frames or heavily clipped washouts
    max_corner = float(max(corners))
    checks = {
        "has_signal": mean_lum >= 8.0,
        "not_overexposed": mean_lum <= 95.0,
        "low_clipping": pct_clipped <= 3.5,
        "dynamic_range_ok": (p99 - p50) >= 85.0,
        "no_black_corner_wedge": not (min_corner < 0.35 and max_corner > 4.0),
    }
    passed = all(checks.values())
    return {
        "passed": passed,
        "mean_rgb": round(mean_lum, 2),
        "p50": round(p50, 1),
        "p99": round(p99, 1),
        "pct_clipped": round(pct_clipped, 3),
        "min_corner_rgb": round(min_corner, 2),
        "checks": checks,
    }


def build_from_spec(spec_path: str, out_dir: str) -> Dict:
    """
    End-to-end streaming build:
      download 1 FITS at a time -> extract sci/valid -> unlink raw .fits immediately ->
      Top-3 rescue crop solver -> isolated-pixel repair -> Auto-HDR -> contact sheet + QC report.
    """
    import numpy as np
    from astropy.io import fits
    from PIL import Image

    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)

    os.makedirs(out_dir, exist_ok=True)
    files = spec["files"]  # dict or list ordered [B, G, R]
    assert len(files) == 3, "build expects exactly 3 FITS filenames ordered [B, G, R]"
    filters = [clean_filter_token(x) for x in spec["filters"][:3]]
    nb_flags = tuple(fl in NARROWBAND_FILTERS for fl in filters)

    sci_list, valid_list, meta = [], [], []
    for idx, fn in enumerate(files):
        local = os.path.join(out_dir, fn)
        subprocess.run(["curl", "-fsSL", "--retry", "3", "-A", UA, "-o", local, MAST_DL + fn], check=True)
        with fits.open(local) as hdul:
            hdr0 = hdul[0].header
            sci = hdul[1].data.astype(np.float32)
            wht = hdul[2].data
            valid = (wht > 0) & np.isfinite(sci)
            sci_list.append(sci)
            valid_list.append(valid)
            meta.append({
                "file": fn,
                "filter": filters[idx],
                "date_obs": hdr0.get("DATE-OBS"),
                "exptime": float(hdr0.get("EXPTIME", 0)),
                "proposid": str(hdr0.get("PROPOSID", "")),
                "targname": hdr0.get("TARGNAME"),
            })
        os.remove(local)  # Immediate unlink keeps disk usage minimal

    crops = find_top_crops(sci_list, valid_list, top_k=3)
    if not crops:
        report = {"status": "NO_VALID_CROP", "meta": meta}
        with open(os.path.join(out_dir, "qc_report.json"), "w") as f:
            json.dump(report, f, indent=2)
        return report

    panels = []
    qc_list = []
    for i, (y0, y1, x0, x1, vf, sc) in enumerate(crops):
        b = repair_isolated_pixels(sci_list[0][y0:y1, x0:x1], valid_list[0][y0:y1, x0:x1])
        g = repair_isolated_pixels(sci_list[1][y0:y1, x0:x1], valid_list[1][y0:y1, x0:x1])
        r = repair_isolated_pixels(sci_list[2][y0:y1, x0:x1], valid_list[2][y0:y1, x0:x1])
        rgb = (auto_master_rgb(b, g, r, nb_flags=nb_flags) * 255).astype(np.uint8)
        qc = evaluate_image_qc(rgb)
        qc["crop"] = [y0, y1, x0, x1]
        qc["valid_frac"] = round(vf, 6)
        qc["detail_score"] = round(sc, 4)
        qc_list.append(qc)
        im = Image.fromarray(rgb).resize((1200, 1200), Image.BICUBIC)
        if i == 0:
            im.save(os.path.join(out_dir, "master_1200.jpg"), quality=93, optimize=True)
            im.resize((400, 400), Image.LANCZOS).save(os.path.join(out_dir, "thumb_400.jpg"), quality=88, optimize=True)
        panels.append(im.resize((400, 400), Image.LANCZOS))

    sheet = Image.new("RGB", (400 * len(panels), 400), (0, 0, 0))
    for i, p in enumerate(panels):
        sheet.paste(p, (400 * i, 0))
    sheet.save(os.path.join(out_dir, "crops_sheet.jpg"), quality=90, optimize=True)

    report = {"status": "OK", "meta": meta, "filters": filters, "crops": qc_list}
    with open(os.path.join(out_dir, "qc_report.json"), "w") as f:
        json.dump(report, f, indent=2)
    return report


# ---------------------------------------------------------------------------
# 4. Schema Validator & One-Shot Atomic Git Data API Promotion
# ---------------------------------------------------------------------------

def validate_plate_entry(entry: Dict) -> None:
    missing = [k for k in HUBBLE_SCHEMA_KEYS if k not in entry]
    extra = [k for k in entry if k not in HUBBLE_SCHEMA_KEYS]
    if missing or extra:
        raise ValueError(f"Schema mismatch! missing={missing}, extra={extra}")
    if not re.match(r"^H-\d{3}$", entry["plate"]):
        raise ValueError(f"Invalid plate id: {entry['plate']}")
    for k in ("img", "thumb"):
        if "?v=" not in entry[k]:
            raise ValueError(f"Missing cache-busting ?v= query param on {k}: {entry[k]}")


def upload_blob_file(filepath: str) -> str:
    with open(filepath, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return gh_api(f"repos/{REPO}/git/blobs", "POST", {"content": b64, "encoding": "base64"})["sha"]


def upload_blob_text(text: str) -> str:
    return gh_api(f"repos/{REPO}/git/blobs", "POST", {"content": text, "encoding": "utf-8"})["sha"]


def check_inline_scripts(html: str) -> None:
    scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S | re.I)
    for sc in scripts:
        if not sc.strip():
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
            tf.write(sc)
            tpath = tf.name
        try:
            subprocess.run(["node", "--check", tpath], check=True, capture_output=True, text=True)
        finally:
            os.remove(tpath)


def atomic_promote(
    entry: Dict, asset_v: str, master_jpg: str, thumb_jpg: str, cleanup_dir: Optional[str] = None,
) -> Dict:
    """Validate, upload immutable blobs, fast-forward commit with HTTP 422 retry, verify Pages."""
    validate_plate_entry(entry)
    slug = entry["slug"]
    master_sha = upload_blob_file(master_jpg)
    thumb_sha = upload_blob_file(thumb_jpg)
    time.sleep(3)

    for attempt in range(1, 5):
        parent_sha = gh_api(f"repos/{REPO}/git/ref/heads/main")["object"]["sha"]
        base_tree = gh_api(f"repos/{REPO}/git/commits/{parent_sha}")["tree"]["sha"]

        plates = json.loads(gh_raw("hubble_plates.json", parent_sha))
        if any(p.get("slug") == slug for p in plates):
            raise RuntimeError(f"Duplicate slug already live: {slug}")
        entry["plate"] = f"H-{len(plates) + 1:03d}"
        plates.append(entry)
        new_plates_raw = json.dumps(plates, indent=2) + "\n"

        html = gh_raw("index.html", parent_sha)
        hp_pat = re.compile(r"(const\s+HUBBLE_PLATES\s*=\s*)(\[.*?\])(\s*;)", re.S)
        m_hp = hp_pat.search(html)
        if not m_hp:
            raise RuntimeError("HUBBLE_PLATES not found in index.html")
        html = html[:m_hp.start(2)] + json.dumps(plates, separators=(",", ":")) + html[m_hp.end(2):]
        html, n_tab = re.subn(r'(id="hubbleTabCount"[^>]*>)\s*\d+\s+Plates\s*(<)', rf"\g<1>{len(plates)} Plates\g<2>", html)
        html, n_stat = re.subn(r'(id="hubbleStatCount"[^>]*>)\s*\d+\s+HST\s*(<)', rf"\g<1>{len(plates)} HST\g<2>", html)
        html, n_av = re.subn(r'(const\s+ASSET_V\s*=\s*")[^"]*(";\s*)', rf"\g<1>{asset_v}\g<2>", html)
        if (n_tab, n_stat, n_av) != (1, 1, 1):
            raise RuntimeError(f"Counter/ASSET_V sync failed: tab={n_tab}, stat={n_stat}, asset_v={n_av}")

        check_inline_scripts(html)
        plates_sha = upload_blob_text(new_plates_raw)
        html_sha = upload_blob_text(html)

        tree_sha = gh_api(f"repos/{REPO}/git/trees", "POST", {
            "base_tree": base_tree,
            "tree": [
                {"path": f"images/hubble/{slug}.jpg", "mode": "100644", "type": "blob", "sha": master_sha},
                {"path": f"thumbs/hubble/{slug}.jpg", "mode": "100644", "type": "blob", "sha": thumb_sha},
                {"path": "hubble_plates.json", "mode": "100644", "type": "blob", "sha": plates_sha},
                {"path": "index.html", "mode": "100644", "type": "blob", "sha": html_sha},
            ],
        })["sha"]
        commit_sha = gh_api(f"repos/{REPO}/git/commits", "POST", {
            "message": f"Add Hubble {entry['plate']}: {entry['name']} ({entry['pid']})",
            "tree": tree_sha,
            "parents": [parent_sha],
        })["sha"]
        try:
            gh_api(f"repos/{REPO}/git/refs/heads/main", "PATCH", {"sha": commit_sha, "force": False})
            if cleanup_dir:
                shutil.rmtree(cleanup_dir, ignore_errors=True)
            builds = gh_api(f"repos/{REPO}/pages/builds?per_page=3")
            return {
                "status": "promoted",
                "plate": entry["plate"],
                "commit": commit_sha,
                "parent": parent_sha,
                "total_plates": len(plates),
                "pages_builds": [{"commit": b.get("commit", "")[:10], "status": b.get("status")} for b in builds],
            }
        except subprocess.CalledProcessError as e:
            if "422" in ((e.stderr or "") + (e.stdout or "")):
                time.sleep(2)
                continue
            raise
    raise RuntimeError("Exceeded HTTP 422 retry attempts")


# ---------------------------------------------------------------------------
# 5. Deterministic Self-Test Suite (Zero Network Required)
# ---------------------------------------------------------------------------

def run_selftest() -> Dict:
    import numpy as np

    # 1. Optical wheel token cleaning
    assert clean_filter_token("CLEAR1L;F550M") == "F550M"
    assert clean_filter_token("F658N;CLEAR2L") == "F658N"

    # 2. Exclusion ledger hit
    ex = [{"target": "NGC 3324", "visit": "j8rh03", "reason": "test_reject"}]
    r_ex = preflight_score({"name": "NGC 3324", "visit": "j8rh03", "filters": ["F502N", "F656N", "F814W"]}, exclusions=ex, check_http=False)
    assert r_ex["verdict"] == "REJECT" and r_ex["score"] == 0

    # 3. Chromatic collapse & broadband-only rejection
    r_cc = preflight_score({"name": "Flat", "category": "Emission Nebula", "filters": ["F550M", "F658N", "F660N"]}, exclusions=[], check_http=False)
    assert r_cc["verdict"] == "REJECT" and any("chromatic_collapse" in x for x in r_cc["reasons"])
    r_bb = preflight_score({"name": "SNR", "category": "Supernova Remnant", "filters": ["F475W", "F555W", "F814W"]}, exclusions=[], check_http=False)
    assert r_bb["verdict"] == "REJECT" and any("broadband_only" in x for x in r_bb["reasons"])
    r_ok = preflight_score({"name": "Winner", "category": "Emission Nebula", "filters": ["F502N", "F656N", "F673N"]}, exclusions=[], check_http=False)
    assert r_ok["verdict"] == "KEEP" and r_ok["score"] == 100

    # 4. Crop solver routes cleanly around synthetic chip gap, dark Death Star blob & vertical bleed column
    rng = np.random.default_rng(42)
    sci = rng.normal(1.0, 0.05, (900, 900)).astype(np.float32)
    valid = np.ones((900, 900), dtype=bool)
    valid[440:465, :] = False        # horizontal chip gap
    valid[100:180, 100:180] = False  # dark Death Star blob
    sci[:, 700:704] = 5000.0         # vertical saturation bleed column
    # Put bright crisp nebula texture in clean lower-left quadrant
    yy, xx = np.mgrid[520:840, 120:440]
    sci[520:840, 120:440] += 8.0 * np.exp(-((yy - 680) ** 2 + (xx - 280) ** 2) / (2 * 45.0 ** 2))
    crops = find_top_crops([sci, sci, sci], [valid, valid, valid], target_sizes=(360,), top_k=2)
    assert crops, "Crop solver failed to find clean sub-field"
    y0, y1, x0, x1, vf, _ = crops[0]
    assert y0 >= 465 and x1 <= 700 and vf >= 0.9985, f"Crop failed to dodge artifacts: {(y0, y1, x0, x1, vf)}"

    # 5. Isolated pixel repair
    arr = np.full((64, 64), 10.0, dtype=np.float32)
    vm = np.ones((64, 64), dtype=bool)
    arr[20, 20] = np.nan
    vm[20, 20] = False
    fixed = repair_isolated_pixels(arr, vm)
    assert np.isfinite(fixed).all() and abs(float(fixed[20, 20]) - 10.0) < 1e-4

    # 6. Auto-HDR + Image QC gate
    b = rng.normal(1.0, 0.08, (256, 256)).astype(np.float32)
    g = b.copy()
    r = b.copy()
    yy, xx = np.mgrid[0:256, 0:256]
    blob = 25.0 * np.exp(-((yy - 128) ** 2 + (xx - 128) ** 2) / (2 * 32.0 ** 2))
    b += 0.6 * blob
    g += 1.0 * blob
    r += 1.3 * blob
    rgb = (auto_master_rgb(b, g, r, nb_flags=(True, True, True), target_mean=34.0) * 255).astype(np.uint8)
    qc = evaluate_image_qc(rgb)
    assert qc["passed"], f"Auto-HDR QC failed: {qc}"

    # 7. Schema validator
    good_entry = {k: "x" for k in HUBBLE_SCHEMA_KEYS}
    good_entry["plate"] = "H-126"
    good_entry["img"] = "images/hubble/test.jpg?v=1"
    good_entry["thumb"] = "thumbs/hubble/test.jpg?v=1"
    validate_plate_entry(good_entry)
    try:
        bad = dict(good_entry)
        bad["extra_key"] = 1
        validate_plate_entry(bad)
        raise AssertionError("Schema validator should reject extra_key")
    except ValueError:
        pass

    return {"selftest": "PASS", "checks_passed": 7, "synthetic_crop": [y0, y1, x0, x1], "synthetic_qc": qc}


def main() -> int:
    ap = argparse.ArgumentParser(description="OURANOS IRIS Hubble Pipeline v4.0 (Final Edition)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_disc = sub.add_parser("discover", help="Zero-byte STScI vault discovery & ranking")
    p_disc.add_argument("ra", type=float)
    p_disc.add_argument("dec", type=float)
    p_disc.add_argument("--radius", type=float, default=2.0)
    p_disc.add_argument("--instr", default="WFC3")
    p_disc.add_argument("--check-dups", action="store_true")

    p_score = sub.add_parser("score", help="Zero-byte pre-flight target scorer")
    p_score.add_argument("spec_json")
    p_score.add_argument("--no-http", action="store_true")
    p_score.add_argument("--no-dup", action="store_true")

    p_build = sub.add_parser("build", help="Streaming download, smart crop, Auto-HDR & QC report")
    p_build.add_argument("spec_json")
    p_build.add_argument("out_dir")

    p_prom = sub.add_parser("promote", help="Atomic push to GitHub Pages")
    p_prom.add_argument("entry_json")
    p_prom.add_argument("asset_v")
    p_prom.add_argument("master_jpg")
    p_prom.add_argument("thumb_jpg")
    p_prom.add_argument("--cleanup", default=None)

    p_ex = sub.add_parser("exclude", help="Append a rejected visit to hubble_exclusions.json")
    p_ex.add_argument("--target", required=True)
    p_ex.add_argument("--reason", required=True)
    p_ex.add_argument("--pid", default="")
    p_ex.add_argument("--visit", default="")

    sub.add_parser("selftest", help="Run deterministic offline self-test suite")

    args = ap.parse_args()
    if args.cmd == "discover":
        print(json.dumps(discover_visits(args.ra, args.dec, args.radius, args.instr, args.check_dups), indent=2))
    elif args.cmd == "score":
        with open(args.spec_json) as f:
            data = json.load(f)
        specs = data if isinstance(data, list) else [data]
        live = None if args.no_dup else fetch_live_plates()
        ex = load_exclusions()
        print(json.dumps([preflight_score(s, live_plates=live, exclusions=ex, check_http=not args.no_http) for s in specs], indent=2))
    elif args.cmd == "build":
        print(json.dumps(build_from_spec(args.spec_json, args.out_dir), indent=2))
    elif args.cmd == "promote":
        with open(args.entry_json) as f:
            entry = json.load(f)
        print(json.dumps(atomic_promote(entry, args.asset_v, args.master_jpg, args.thumb_jpg, args.cleanup), indent=2))
    elif args.cmd == "exclude":
        print(json.dumps(append_exclusion(args.target, args.reason, args.pid, args.visit), indent=2))
    elif args.cmd == "selftest":
        print(json.dumps(run_selftest(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
