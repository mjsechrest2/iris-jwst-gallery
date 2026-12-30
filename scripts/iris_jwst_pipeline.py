#!/usr/bin/env python3
"""IRIS JWST Archival Pipeline v1.0 — Contact-Sheet-First, Honest, Deduped.

Brings JWST up to full pipeline parity with Roman WFI, Hubble, and Chandra:
  - Cross-collection pre-render duplicate check (JWST + Chandra + Roman + Hubble by
    normalized target name AND RA/Dec coordinates)
  - Hard per-PID diversity cap (default max 8 plates/PID/round)
  - Artifact rejection (1/f horizontal banding, blue detector-gap bars, chromatic
    fringing, spike dominance) + jewel scoring via scripts/iris_gem_core.py
  - Core-protected Lupton asinh stretch + row-median destriping + sky neutralization
  - Real MAST CAOM exact t_exptime query (never range queries!)
  - Contact sheet first + machine-readable self-audit JSON with every round

Usage:
  python3 scripts/iris_jwst_pipeline.py selftest
  python3 scripts/iris_jwst_pipeline.py check-dup --name "NGC 1097" [--ra 41.58 --dec -30.28]
  python3 scripts/iris_jwst_pipeline.py mast-exposure 12299 --filters F277W,F356W,F444W
  python3 scripts/iris_jwst_pipeline.py remaster in.jpg -o out.jpg [--destripe 0.85]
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
from typing import Any, Dict, List, Optional

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import iris_gem_core as core  # noqa: E402


REPO_ROOT = Path(__file__).resolve().parent.parent
MAST_URL = "https://mast.stsci.edu/api/v0/invoke"
UA = "IRIS-Ouranos-JWST-Pipeline/1.0 (educational archive)"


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
    return {
        "pid": str(pid),
        "rows": len(rows),
        "per_filter_max_s": {k: round(v, 1) for k, v in sorted(by_filter.items())},
        "exposure_str": core.format_mast_exposure(by_filter),
        "credit": "NASA/ESA/CSA/STScI",
    }


def remaster_plate(
    src: Path,
    dst: Path,
    destripe_strength: float = 0.85,
    softness: float = 10.0,
    max_side: int = 2048,
    quality: int = 94,
) -> Dict[str, Any]:
    """Run border trim -> row destripe -> core-protected asinh stretch -> sky neutralization."""
    with Image.open(src) as im:
        native_w, native_h = im.size
        work, trimmed = core.auto_trim_borders(im)
        work = core.destripe_rows(work, strength=destripe_strength)
        work = core.asinh_core_stretch(work, softness=softness)
        work = core.neutralize_sky_and_highlights(work)
        if max(work.size) > max_side:
            work.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        out_w, out_h = work.size
        art = core.inspect_artifacts(work)
        jscore = core.score_jewel(work)
        dst.parent.mkdir(parents=True, exist_ok=True)
        work.save(dst, format="JPEG", quality=quality, optimize=True)
    return {
        "src": str(src),
        "dst": str(dst),
        "native_size": f"{native_w}×{native_h}",
        "output_size": f"{out_w}×{out_h}",
        "border_trimmed": trimmed,
        "jewel_score": jscore["score"],
        "artifact_flags": art["artifact_flags"],
        "artifact_ok": art["artifact_ok"],
    }


def render_jwst_contact_sheet(
    kept: List[Dict[str, Any]],
    rejected: List[Dict[str, Any]],
    out_path: Path,
    cols: int = 4,
    tile_w: int = 340,
    tile_h: int = 240,
) -> Path:
    """Render a numbered contact sheet showing KEEP first (green), then REJECT (red)."""
    items = [(True, x) for x in kept] + [(False, x) for x in rejected]
    if not items:
        raise ValueError("No candidate plates supplied.")
    rows = math.ceil(len(items) / cols)
    pad = 12
    hdr = 44
    ftr = 54
    canvas = Image.new("RGB", (pad + cols * (tile_w + pad), hdr + pad + rows * (tile_h + ftr + pad)), (6, 9, 16))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()
    draw.text(
        (pad, 14),
        f"IRIS JWST CONTACT SHEET  |  KEEP: {len(kept)}  REJECT: {len(rejected)}  |  {dt.date.today().isoformat()}",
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
    pid_cap: int = core.DEFAULT_PID_CAP,
    min_dim: int = 1080,
    pid_map: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Score candidate images, reject artifacts/low-res/near-dupes, enforce PID cap, emit audit."""
    exts = {".jpg", ".jpeg", ".png", ".webp"}
    files = sorted(p for p in in_dir.iterdir() if p.is_file() and p.suffix.lower() in exts)
    clean_cands: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    pm = pid_map or {}

    for p in files:
        with Image.open(p) as im:
            art = core.inspect_artifacts(im)
            js = core.score_jewel(im)
        rec = {
            "file": p.name,
            "path": str(p),
            "pid": pm.get(p.name, p.stem.split("_")[0] if p.stem.split("_")[0].isdigit() else "unknown"),
            "w": js["w"],
            "h": js["h"],
            "score": js["score"],
            "artifact_flags": art["artifact_flags"],
            "sig": js["sig"],
        }
        reasons: List[str] = []
        if max(js["w"], js["h"]) < min_dim:
            reasons.append(f"res<{min_dim}")
        reasons.extend(art["artifact_flags"])
        if reasons:
            rec["drop_reason"] = ",".join(reasons)
            rejected.append(rec)
        else:
            clean_cands.append(rec)

    # Suppress perceptual near-duplicates (keep highest-scoring copy)
    clean_cands.sort(key=lambda r: r["score"], reverse=True)
    unique_cands: List[Dict[str, Any]] = []
    for rec in clean_cands:
        dup_name = None
        for prev in unique_cands:
            if core.perceptual_cosine(rec["sig"], prev["sig"]) >= 0.992:
                dup_name = prev["file"]
                break
        if dup_name:
            rec["drop_reason"] = f"near_dup~{dup_name[:18]}"
            rejected.append(rec)
        else:
            unique_cands.append(rec)

    kept, capped = core.enforce_pid_caps(unique_cands, default_cap=pid_cap)
    rejected.extend(capped)

    if sheet_out is not None and (kept or rejected):
        render_jwst_contact_sheet(kept, rejected, sheet_out)

    def _strip(x: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in x.items() if k != "sig"}

    audit = {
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


def cmd_selftest(_: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        in_dir = d / "cands"
        in_dir.mkdir()
        clean = core._make_clean_galaxy(1120, 1120)
        for i in range(10):
            clean.save(in_dir / f"5594_plate_{i:02d}.jpg", quality=92)
        # Wait: make 10 distinct hues/scales so they aren't collapsed by perceptual cosine
        for i in range(10):
            c = clean.copy()
            r_b, g_b, b_b = c.split()
            r_b = r_b.point(lambda v, s=i: min(255, int(v * (0.45 + 0.08 * s))))
            b_b = b_b.point(lambda v, s=i: min(255, int(v * (1.25 - 0.08 * s))))
            Image.merge("RGB", (r_b, g_b, b_b)).save(in_dir / f"5594_plate_{i:02d}.jpg", quality=92)
        # Add 1 low-res plate
        clean.resize((600, 600)).save(in_dir / "1234_small.jpg", quality=90)
        # Test remaster end-to-end
        rem_out = d / "remastered.jpg"
        rm = remaster_plate(in_dir / "5594_plate_00.jpg", rem_out)
        assert rem_out.exists() and rm["output_size"] == "1120×1120", rm
        # Test score + PID cap + contact sheet + self-audit JSON
        audit = score_directory(in_dir, sheet_out=d / "sheet.jpg", audit_out=d / "audit.json", pid_cap=8, min_dim=1080)
        assert (d / "sheet.jpg").exists() and (d / "audit.json").exists(), audit
        assert audit["keep_count"] <= 8, audit
        assert any(r["file"] == "1234_small.jpg" for r in audit["rejection_ledger"]), audit
        print(json.dumps({
            "selftest_pass": True,
            "mode": "numpy" if core.HAS_NUMPY else "pure-pil",
            "keep": audit["keep_count"],
            "reject": audit["reject_count"],
            "remaster_score": rm["jewel_score"],
        }, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="IRIS JWST Archival Pipeline v1.0")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="Run deterministic pipeline selftest")

    p_dup = sub.add_parser("check-dup", help="Check target name/coords across all 10 IRIS catalogs")
    p_dup.add_argument("--name", required=True)
    p_dup.add_argument("--ra", type=float)
    p_dup.add_argument("--dec", type=float)
    p_dup.add_argument("--sep", type=float, default=3.0)

    p_exp = sub.add_parser("mast-exposure", help="Query exact MAST L3 t_exptime for a JWST PID")
    p_exp.add_argument("pid")
    p_exp.add_argument("--filters", default="")

    p_rm = sub.add_parser("remaster", help="Destripe + core-protected asinh stretch a JWST plate")
    p_rm.add_argument("src")
    p_rm.add_argument("-o", "--output", required=True)
    p_rm.add_argument("--destripe", type=float, default=0.85)
    p_rm.add_argument("--softness", type=float, default=10.0)

    p_sc = sub.add_parser("score", help="Score candidates, enforce PID cap, render contact sheet & self-audit")
    p_sc.add_argument("input_dir")
    p_sc.add_argument("-o", "--output", default="jwst_contact_sheet.jpg")
    p_sc.add_argument("--audit-json", default="jwst_self_audit.json")
    p_sc.add_argument("--cap", type=int, default=core.DEFAULT_PID_CAP)
    p_sc.add_argument("--min-dim", type=int, default=1080)

    args = ap.parse_args()
    if args.cmd == "selftest":
        return cmd_selftest(args)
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
        print(json.dumps(remaster_plate(Path(args.src), Path(args.output), args.destripe, args.softness), indent=2))
        return 0
    if args.cmd == "score":
        au = score_directory(Path(args.input_dir), Path(args.output), Path(args.audit_json), args.cap, args.min_dim)
        print(f"Wrote {args.output} + {args.audit_json} (KEEP={au['keep_count']}, REJECT={au['reject_count']})")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
