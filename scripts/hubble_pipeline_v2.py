#!/usr/bin/env python3
"""
OURANOS IRIS — Hubble Archive Pipeline v3.0
End-to-end zero-waste discovery, scoring, rescue-crop contact sheets,
self-calibrated Auto-HDR mastering, and atomic GitHub Pages promotion.

Subcommands:
  discover <ra_deg> <dec_deg> [--radius 2.0]   Live STScI vault discovery + zero-byte ranking
  score    <spec.json>                         Zero-byte pre-flight gate (dup + chromatic + HTTP)
  promote  <spec.json> <master.jpg> <thumb.jpg> Atomic Git Data API push + schema & JS checks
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


def clean_filter_token(raw: str) -> str:
    """Strip ACS clear1l; / ;clear2l optical wheel tokens."""
    tok = (raw or "").upper()
    for strip in ("CLEAR1L;", ";CLEAR1L", "CLEAR2L;", ";CLEAR2L", "CLEAR1S;", ";CLEAR1S", "CLEAR2S;", ";CLEAR2S"):
        tok = tok.replace(strip, "")
    return tok.strip().split(";")[0].strip()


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
# 1. Zero-byte STScI Vault Discovery + Chromatic/Emission Pre-Flight Gate
# ---------------------------------------------------------------------------

def discover_visits(ra_deg: float, dec_deg: float, radius_arcmin: float = 2.0, instr: str = "WFC3") -> List[Dict]:
    """Query STScI HST CSV search and rank multi-filter visits before downloading any FITS."""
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
    # STScI CSV includes a datatype row right after the header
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
            "count": 0,
        })
        g["filters"][filt] = g["filters"].get(filt, 0.0) + exp
        g["count"] += 1

    ranked = []
    for g in groups.values():
        flist = sorted(g["filters"].keys(), key=lambda f: FILTER_CW_NM[f])
        if len(flist) < 3:
            continue
        spec = {
            "name": f"{g['target']} (GO-{g['pid']} {g['visit']})",
            "category": "Emission Nebula" if any(f in NARROWBAND_FILTERS for f in flist) else "Galaxy",
            "filters": flist,
            "exptimes": [g["filters"][f] for f in flist],
            "dup_keywords": [g["visit"]],
            "files": [],
        }
        sc = preflight_score(spec, live_plates=None, check_http=False)
        sc["pid"] = g["pid"]
        sc["visit"] = g["visit"]
        sc["total_exp_s"] = round(sum(g["filters"].values()))
        ranked.append(sc)

    ranked.sort(key=lambda r: (r["score"], r["total_exp_s"]), reverse=True)
    return ranked


def preflight_score(spec: Dict, live_plates: Optional[List[Dict]] = None, check_http: bool = True) -> Dict:
    """Zero-byte pre-download quality, duplicate, chromatic & HTTP gate."""
    reasons: List[str] = []
    warnings: List[str] = []
    score = 100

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
        elif min_gap <= 18:
            score -= 10
            warnings.append(f"tight_narrowband_pair:min_gap={min_gap:.0f}nm (use broadband anchor)")
        if span < 60:
            score -= 20
            warnings.append(f"narrow_total_span:{span:.0f}nm")

    cat = spec.get("category", "").lower()
    has_nb = any(f in NARROWBAND_FILTERS for f in raw_filters)
    if any(t in cat for t in EMISSION_CRITICAL_TYPES) and not has_nb:
        score -= 45
        reasons.append(f"broadband_only_emission_target:{cat}:{raw_filters}")

    exps = spec.get("exptimes", [])
    if len(exps) >= 3 and min(exps) > 0:
        ratio = max(exps) / min(exps)
        if ratio > 10.0:
            score -= 15
            warnings.append(f"extreme_exposure_ratio:{ratio:.1f}x")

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
            warnings.append(f"heavy_download:{total_mb:.0f}MB (use single-file streaming unlink)")

    score = max(0, min(100, score))
    if score < 55 or any(
        r.startswith(("missing_file", "duplicate_in_archive", "chromatic_collapse", "broadband_only"))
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


# ---------------------------------------------------------------------------
# 2. Artifact-Aware Rescue Crop Solver (Top-K Non-Overlapping Sub-Fields)
# ---------------------------------------------------------------------------

def detect_bleed_columns(lum, valid_mask, run_thresh: int = 80, pct_thresh: float = 99.6):
    import numpy as np
    if not valid_mask.any():
        return np.zeros(lum.shape[1], dtype=bool)
    hi = np.percentile(lum[valid_mask], pct_thresh)
    col_counts = ((lum >= hi) & valid_mask).sum(axis=0)
    return col_counts >= run_thresh


def find_top_crops(
    sci_list,
    valid_list,
    target_sizes=(1800, 1400, 1100, 800, 620, 560, 480, 360),
    min_valid_frac: float = 0.9985,
    max_bad_run_px: int = 6,
    top_k: int = 3,
) -> List[Tuple[int, int, int, int, float, float]]:
    """Return up to top_k well-separated valid square crops so rescue frames aren't discarded."""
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
# 3. Self-Calibrating Auto-HDR Mastering (One-Shot Velvet Obsidian)
# ---------------------------------------------------------------------------

def auto_master_rgb(
    b_arr, g_arr, r_arr,
    nb_flags: Tuple[bool, bool, bool] = (False, False, False),
    target_mean: float = 34.0,
    hi_pct: float = 99.90,
):
    """
    Self-calibrated asinh HDR stretch with automatic narrowband confetti suppression.
    Binary-searches Q so image mean luminance lands near target_mean (in [24, 48])
    without clipping filament cores or lifting sky noise.
    """
    import numpy as np
    from scipy.ndimage import gaussian_filter

    def prep_channel(a, is_nb: bool):
        lo = np.percentile(a, 10.0 if not is_nb else 12.0)
        hi = np.percentile(a, hi_pct)
        x = np.clip((a - lo) / max(hi - lo, 1e-6), 0.0, None)
        if is_nb:
            # Smooth narrowband shot noise strictly in faint low-signal sky (< 0.09)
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
    sat_mask = np.clip((lum - 0.04) * 3.0, 0.0, 1.0) * (1.0 - np.clip((lum - 0.80) / 0.20, 0.0, 1.0))
    rgb_best = lum[..., None] + (rgb_best - lum[..., None]) * (1.0 + 0.26 * sat_mask[..., None])
    return np.clip(rgb_best, 0.0, 1.0)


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


def atomic_promote(entry: Dict, asset_v: str, master_jpg: str, thumb_jpg: str, cleanup_dir: Optional[str] = None) -> str:
    """Upload blobs, rebase-safe commit with HTTP 422 retry, validate JS, and clean staging."""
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
            return commit_sha
        except subprocess.CalledProcessError as e:
            if "422" in ((e.stderr or "") + (e.stdout or "")):
                time.sleep(2)
                continue
            raise
    raise RuntimeError("Exceeded HTTP 422 retry attempts")


def main() -> int:
    ap = argparse.ArgumentParser(description="OURANOS IRIS Hubble Pipeline v3.0")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_disc = sub.add_parser("discover", help="Zero-byte STScI vault discovery & ranking")
    p_disc.add_argument("ra", type=float)
    p_disc.add_argument("dec", type=float)
    p_disc.add_argument("--radius", type=float, default=2.0)
    p_disc.add_argument("--instr", default="WFC3")

    p_score = sub.add_parser("score", help="Zero-byte pre-flight target scorer")
    p_score.add_argument("spec_json")
    p_score.add_argument("--no-http", action="store_true")
    p_score.add_argument("--no-dup", action="store_true")

    p_prom = sub.add_parser("promote", help="Atomic push to GitHub Pages")
    p_prom.add_argument("entry_json")
    p_prom.add_argument("asset_v")
    p_prom.add_argument("master_jpg")
    p_prom.add_argument("thumb_jpg")
    p_prom.add_argument("--cleanup", default=None)

    args = ap.parse_args()
    if args.cmd == "discover":
        print(json.dumps(discover_visits(args.ra, args.dec, args.radius, args.instr), indent=2))
    elif args.cmd == "score":
        with open(args.spec_json) as f:
            data = json.load(f)
        specs = data if isinstance(data, list) else [data]
        live = None if args.no_dup else fetch_live_plates()
        print(json.dumps([preflight_score(s, live_plates=live, check_http=not args.no_http) for s in specs], indent=2))
    elif args.cmd == "promote":
        with open(args.entry_json) as f:
            entry = json.load(f)
        sha = atomic_promote(entry, args.asset_v, args.master_jpg, args.thumb_jpg, args.cleanup)
        print(json.dumps({"status": "promoted", "commit": sha, "plate": entry["plate"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
