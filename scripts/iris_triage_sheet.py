#!/usr/bin/env python3
"""IRIS Museum-Quality Contact-Sheet Triage Previewer & Full-Archive Gate (v2.0).

Dual-mode (fast numpy when available, pure-PIL fallback on environments without numpy).
Integrates scripts/iris_gem_core.py for horizontal 1/f banding, detector-gap bar,
chromatic fringing, and diffraction-spike dominance checks.

Usage:
  python3 scripts/iris_triage_sheet.py selftest
  python3 scripts/iris_triage_sheet.py sheet <input_dir> -o triage.jpg [--cols 4] [--min-dim 1200] [--strict-artifacts]
  python3 scripts/iris_triage_sheet.py audit-json <plates.json> [--min-dim 1200]
  python3 scripts/iris_triage_sheet.py audit-all [--strict-counts] [--check-files] [--git-tree] [--json out.json]
  python3 scripts/iris_triage_sheet.py reject <exclusions.json> <id> --reason "soft / sparse"
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import random
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import iris_gem_core as core  # noqa: E402

try:
    import numpy as np  # type: ignore

    HAS_NUMPY = True
except ImportError:
    np = None  # type: ignore
    HAS_NUMPY = False

# Hard museum-grade defaults (aligned with docs/MUSEUM_QUALITY_STANDARD.md)
DEFAULTS = {
    "min_valid_pct": 98.0,       # >= 98% non-black/non-NaN sky coverage
    "max_clip_pct": 0.25,        # < 0.25% saturated/clipped pixels (255 across RGB)
    "max_black_crush_pct": 25.0, # <= 25% pure crushed black (luma <= 2) outside borders
    "min_snr": 12.0,             # rough signal-to-noise proxy (p99 - median) / (1.4826 * MAD)
    "min_sharpness": 18.0,       # Laplacian variance on normalized 512px grayscale
    "min_dim_hero": 1200,        # hero plates must be >= 1200px on long side
    "max_dup_hamming": 6,        # 64-bit dHash distance <= 6 flags probable duplicate
}


def compute_dhash(img: Image.Image, size: int = 8) -> int:
    """64-bit perceptual difference hash for fast duplicate/overlap flagging."""
    g = img.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    px = list(g.getdata())
    w = size + 1
    bits = 0
    for y in range(size):
        off = y * w
        for x in range(size):
            bits = (bits << 1) | int(px[off + x + 1] > px[off + x])
    return bits


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def measure_image(
    path: Path,
    cfg: Dict[str, Any] = DEFAULTS,
    strict_artifacts: bool = False,
) -> Dict[str, Any]:
    """Compute museum-gate quality + artifact metrics on a candidate preview or mastered plate."""
    with Image.open(path) as im:
        im_rgb = im.convert("RGB")
        w, h = im_rgb.size
        dhash = compute_dhash(im_rgb)
        artifacts = core.inspect_artifacts(im_rgb)

        scale_img = im_rgb.copy()
        scale_img.thumbnail((512, 512), Image.Resampling.LANCZOS)
        sw, sh = scale_img.size

        if HAS_NUMPY:
            arr = np.asarray(scale_img, dtype=np.float32)
            luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
            valid_mask = np.any(arr > 1.0, axis=2)
            valid_pct = float(valid_mask.mean() * 100.0)
            clip_pct = float(np.all(arr >= 253.0, axis=2).mean() * 100.0)
            if valid_mask.any():
                vl = luma[valid_mask]
                med = float(np.median(vl))
                mad = float(np.median(np.abs(vl - med)))
                noise = max(1.0, 1.4826 * mad)
                p99 = float(np.percentile(vl, 99.0))
                snr = (p99 - med) / noise
                black_crush_pct = float((vl <= 2.0).mean() * 100.0)
            else:
                snr = 0.0
                black_crush_pct = 100.0
            lap = (
                np.roll(luma, 1, axis=0)
                + np.roll(luma, -1, axis=0)
                + np.roll(luma, 1, axis=1)
                + np.roll(luma, -1, axis=1)
                - 4.0 * luma
            )
            lap_int = lap[1:-1, 1:-1]
            sharpness = float(np.var(lap_int)) if lap_int.size else 0.0
            chroma_g = arr[:, :, 1] - 0.5 * (arr[:, :, 0] + arr[:, :, 2])
            chroma_r = arr[:, :, 0] - 0.5 * (arr[:, :, 1] + arr[:, :, 2])
            line_artifact = bool(
                (np.mean(chroma_g > 60.0, axis=1).max() > 0.65)
                or (np.mean(chroma_g > 60.0, axis=0).max() > 0.65)
                or (np.mean(chroma_r > 70.0, axis=1).max() > 0.70)
                or (np.mean(chroma_r > 70.0, axis=0).max() > 0.70)
            )
        else:
            px = list(scale_img.getdata())
            n = len(px)
            luma_list = [0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in px]
            valid_lums = [luma_list[i] for i, (r, g, b) in enumerate(px) if r > 1 or g > 1 or b > 1]
            valid_pct = (len(valid_lums) / max(1, n)) * 100.0
            clip_cnt = sum(1 for r, g, b in px if r >= 253 and g >= 253 and b >= 253)
            clip_pct = (clip_cnt / max(1, n)) * 100.0
            if valid_lums:
                sample = valid_lums[:: max(1, len(valid_lums) // 12000)]
                med = float(statistics.median(sample))
                mad = float(statistics.median(abs(v - med) for v in sample))
                noise = max(1.0, 1.4826 * mad)
                ss = sorted(sample)
                p99 = ss[min(len(ss) - 1, int(len(ss) * 0.99))]
                snr = (p99 - med) / noise
                black_crush_pct = (sum(1 for v in valid_lums if v <= 2.0) / len(valid_lums)) * 100.0
            else:
                snr = 0.0
                black_crush_pct = 100.0
            # Pure-Python interior Laplacian variance (256px max side already fast)
            lap_vals: List[float] = []
            step_y = 2 if sh > 256 else 1
            step_x = 2 if sw > 256 else 1
            for y in range(1, sh - 1, step_y):
                ro = y * sw
                for x in range(1, sw - 1, step_x):
                    lap_vals.append(
                        luma_list[ro - sw + x]
                        + luma_list[ro + sw + x]
                        + luma_list[ro + x - 1]
                        + luma_list[ro + x + 1]
                        - 4.0 * luma_list[ro + x]
                    )
            if lap_vals:
                lmu = sum(lap_vals) / len(lap_vals)
                sharpness = sum((v - lmu) ** 2 for v in lap_vals) / len(lap_vals)
            else:
                sharpness = 0.0
            line_artifact = False
            for y in range(sh):
                row = px[y * sw : (y + 1) * sw]
                if sum(1 for r, g, b in row if g - 0.5 * (r + b) > 60.0) / sw > 0.65:
                    line_artifact = True
                    break
                if sum(1 for r, g, b in row if r - 0.5 * (g + b) > 70.0) / sw > 0.70:
                    line_artifact = True
                    break
            if not line_artifact:
                for x in range(sw):
                    col = px[x::sw]
                    if sum(1 for r, g, b in col if g - 0.5 * (r + b) > 60.0) / sh > 0.65:
                        line_artifact = True
                        break
                    if sum(1 for r, g, b in col if r - 0.5 * (g + b) > 70.0) / sh > 0.70:
                        line_artifact = True
                        break

    reasons: List[str] = []
    if max(w, h) < cfg["min_dim_hero"]:
        reasons.append(f"res<{cfg['min_dim_hero']}")
    if valid_pct < cfg["min_valid_pct"]:
        reasons.append(f"valid={valid_pct:.1f}%")
    if clip_pct > cfg["max_clip_pct"]:
        reasons.append(f"clip={clip_pct:.2f}%")
    if black_crush_pct > cfg["max_black_crush_pct"]:
        reasons.append(f"crush={black_crush_pct:.1f}%")
    if snr < cfg["min_snr"]:
        reasons.append(f"snr={snr:.1f}")
    if sharpness < cfg["min_sharpness"]:
        reasons.append(f"soft={sharpness:.1f}")
    if line_artifact:
        reasons.append("line_artifact")
    if strict_artifacts:
        reasons.extend(artifacts["artifact_flags"])

    score = round(
        (min(snr, 60.0) * 1.2)
        + (min(sharpness, 250.0) * 0.25)
        + (valid_pct * 0.5)
        - (clip_pct * 25.0)
        - (len(reasons) * 35.0),
        2,
    )

    return {
        "file": path.name,
        "path": str(path),
        "w": w,
        "h": h,
        "valid_pct": round(valid_pct, 2),
        "clip_pct": round(clip_pct, 3),
        "black_crush_pct": round(black_crush_pct, 2),
        "snr": round(snr, 2),
        "sharpness": round(sharpness, 2),
        "line_artifact": line_artifact,
        "artifact_flags": artifacts["artifact_flags"],
        "banding_score": artifacts["banding_score"],
        "fringe_score": artifacts["fringe_score"],
        "spike_ratio": artifacts["spike_ratio"],
        "dhash": dhash,
        "score": score,
        "pass": len(reasons) == 0,
        "reasons": reasons,
    }


def flag_duplicates(metrics: List[Dict[str, Any]], max_hamming: int = DEFAULTS["max_dup_hamming"]) -> None:
    """Annotate probable near-duplicate candidates (keeps highest-scoring copy)."""
    ordered = sorted(metrics, key=lambda m: m["score"], reverse=True)
    seen: List[Tuple[str, int]] = []
    for m in ordered:
        dup_of = None
        for name, hval in seen:
            if hamming(m["dhash"], hval) <= max_hamming:
                dup_of = name
                break
        if dup_of:
            m["pass"] = False
            m["reasons"].append(f"dup~{dup_of[:16]}")
            m["duplicate_of"] = dup_of
        else:
            seen.append((m["file"], m["dhash"]))


def render_contact_sheet(
    metrics: List[Dict[str, Any]],
    out_path: Path,
    cols: int = 4,
    tile_w: int = 360,
    tile_h: int = 240,
    footer_h: int = 58,
) -> Path:
    """Render numbered contact sheet (#01..#NN) with PASS/REJECT border & metric strip."""
    if not metrics:
        raise ValueError("No candidate images supplied for contact sheet.")
    rows = math.ceil(len(metrics) / cols)
    pad = 12
    header_h = 44
    W = pad + cols * (tile_w + pad)
    H = header_h + pad + rows * (tile_h + footer_h + pad)

    canvas = Image.new("RGB", (W, H), (8, 12, 22))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    n_pass = sum(1 for m in metrics if m["pass"])
    n_fail = len(metrics) - n_pass
    title = (
        f"IRIS MUSEUM TRIAGE SHEET  |  {len(metrics)} candidates  |  "
        f"PASS: {n_pass}  REJECT: {n_fail}  |  {dt.date.today().isoformat()}"
    )
    draw.text((pad, 14), title, fill=(226, 232, 240), font=font)

    for idx, m in enumerate(metrics):
        r, c = divmod(idx, cols)
        x = pad + c * (tile_w + pad)
        y = header_h + pad + r * (tile_h + footer_h + pad)
        border = (52, 211, 153) if m["pass"] else (244, 63, 94)

        draw.rectangle([x - 2, y - 2, x + tile_w + 2, y + tile_h + footer_h + 2], outline=border, width=2)
        with Image.open(m["path"]) as im:
            im = im.convert("RGB")
            im.thumbnail((tile_w, tile_h), Image.Resampling.LANCZOS)
            ox = x + (tile_w - im.width) // 2
            oy = y + (tile_h - im.height) // 2
            canvas.paste(im, (ox, oy))

        tag = f"#{idx+1:02d} {'PASS' if m['pass'] else 'KILL'}"
        draw.rectangle([x + 6, y + 6, x + 88, y + 26], fill=(2, 6, 23))
        draw.text((x + 12, y + 10), tag, fill=border, font=font)

        fy = y + tile_h + 4
        name_short = m["file"][:42]
        line1 = f"{name_short} ({m['w']}x{m['h']})"
        line2 = f"val={m['valid_pct']:.1f}% clip={m['clip_pct']:.2f}% snr={m['snr']:.1f} shp={m['sharpness']:.0f}"
        line3 = "OK · museum candidate" if m["pass"] else "KILL: " + ", ".join(m["reasons"])[:44]
        draw.text((x + 6, fy), line1, fill=(241, 245, 249), font=font)
        draw.text((x + 6, fy + 17), line2, fill=(148, 163, 184), font=font)
        draw.text((x + 6, fy + 34), line3, fill=border, font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="JPEG", quality=88, optimize=True)
    return out_path


def _extract_inline_array(html: str, var_name: str) -> Optional[List[Dict[str, Any]]]:
    m = re.search(rf"(?:const|let|var|window\.)\s*{re.escape(var_name)}\s*=\s*(\[)", html)
    if not m:
        return None
    arr, _ = json.JSONDecoder().raw_decode(html, m.start(1))
    return arr


def audit_all_collections(
    repo_root: Path,
    strict_counts: bool = False,
    check_files: bool = False,
    use_git_tree: bool = False,
) -> Dict[str, Any]:
    """Comprehensive audit across ALL 10 IRIS collections, index.html, and audit_report.json."""
    html_path = repo_root / "index.html"
    html = html_path.read_text(encoding="utf-8")

    git_files: Optional[set[str]] = None
    if use_git_tree:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "ls-tree", "-r", "--name-only", "HEAD"],
            text=True,
        )
        git_files = {ln.strip() for ln in out.splitlines() if ln.strip()}

    errors: List[str] = []
    warnings: List[str] = []
    per_col: Dict[str, Dict[str, Any]] = {}
    grand_total = 0

    for label, json_fn, js_var in core.CATALOG_FILES:
        jp = repo_root / json_fn
        if not jp.exists():
            errors.append(f"Missing catalog JSON: {json_fn}")
            continue
        data = json.loads(jp.read_text(encoding="utf-8"))
        grand_total += len(data)
        inline = _extract_inline_array(html, js_var)
        if inline is None:
            errors.append(f"Missing inline JS array {js_var} in index.html")
            inline_len = -1
            parity_diffs = -1
        else:
            inline_len = len(inline)
            if label == "ANOMALY":
                # Inline subset is intentionally compact; full list hydrates from JSON.
                parity_diffs = 0 if inline_len <= len(data) and inline == data[:inline_len] else 1
                if inline_len > len(data):
                    errors.append(f"ANOMALY inline ({inline_len}) > JSON ({len(data)})")
                elif inline != data[:inline_len]:
                    errors.append(f"ANOMALY inline first {inline_len} items differ from {json_fn}")
            else:
                if inline_len != len(data):
                    errors.append(f"{label} length mismatch: JSON={len(data)} vs index.html={inline_len}")
                    parity_diffs = abs(len(data) - inline_len)
                else:
                    parity_diffs = sum(1 for a, b in zip(data, inline) if a != b)
                    if parity_diffs > 0:
                        errors.append(f"{label} content mismatch: {parity_diffs} items differ between {json_fn} and {js_var}")

        ids = [str(x.get("plate", "")) for x in data]
        dup_ids = len(ids) - len(set(ids))
        imgs = [str(x.get("img", "")) for x in data]
        dup_imgs = len(imgs) - len(set(imgs))
        miss_req = sum(1 for x in data if any(not x.get(k) for k in ("plate", "name", "img", "thumb")))
        if dup_ids:
            errors.append(f"{label}: {dup_ids} duplicate plate IDs")
        if dup_imgs:
            errors.append(f"{label}: {dup_imgs} duplicate img URLs")
        if miss_req:
            errors.append(f"{label}: {miss_req} entries missing required plate/name/img/thumb")

        missing_files = 0
        if check_files or use_git_tree:
            for x in data:
                for key in ("img", "thumb"):
                    rel = str(x.get(key, "")).split("?", 1)[0].split("#", 1)[0].lstrip("/")
                    if not rel or rel.startswith("http"):
                        continue
                    exists = (rel in git_files) if git_files is not None else (repo_root / rel).exists()
                    if not exists:
                        missing_files += 1
            if missing_files:
                errors.append(f"{label}: {missing_files} missing local img/thumb files")

        # Soft metadata honesty metrics
        hype_cnt = 0
        miss_credit = 0
        non_time_exp = 0
        pure_mislab = 0
        jet_warn = 0
        for x in data:
            issues = core.audit_plate_metadata(x, label)
            for iss in issues:
                if iss.startswith("hype:"):
                    hype_cnt += 1
                elif iss == "missing_credit":
                    miss_credit += 1
                elif iss == "non_time_exposure":
                    non_time_exp += 1
                elif iss.startswith("pure3_lt3_filters"):
                    pure_mislab += 1
                elif iss == "verify_jet_not_spike":
                    jet_warn += 1

        if label == "JWST" and (miss_credit or pure_mislab):
            warnings.append(f"JWST metadata: missing_credit={miss_credit}, pure3_mislab={pure_mislab}")
        if hype_cnt:
            warnings.append(f"{label} hype wording: {hype_cnt} plates")

        per_col[label] = {
            "json_file": json_fn,
            "count": len(data),
            "inline_count": inline_len,
            "parity_diffs": parity_diffs,
            "dup_ids": dup_ids,
            "dup_imgs": dup_imgs,
            "missing_required": miss_req,
            "missing_files": missing_files,
            "hype_warnings": hype_cnt,
            "missing_credit": miss_credit,
            "non_time_exposure": non_time_exp,
            "pure3_mislabels": pure_mislab,
            "jet_verify_warnings": jet_warn,
        }

    # Check duplicate DOM IDs in index.html
    dom_ids = re.findall(r'\bid="([^"]+)"', html)
    dup_dom = sorted({i for i in dom_ids if dom_ids.count(i) > 1})
    if dup_dom:
        errors.append(f"index.html duplicate DOM IDs: {dup_dom[:10]}")

    # Check top-level synced counts in index.html
    total_s = f"{grand_total:,}"
    count_checks = {
        "title_total": f"({total_s} Plates)" in html,
        "badge_total": f"{total_s} Total" in html,
        "catalog_summary_total": f"({total_s} live · {total_s} in JSON" in html,
        "meta_desc_total": f"of {total_s} calibrated" in html,
    }
    stale_counts = [k for k, ok in count_checks.items() if not ok]
    if stale_counts:
        msg = f"index.html stale top-level count markers (expected {total_s}): {stale_counts}"
        if strict_counts:
            errors.append(msg)
        else:
            warnings.append(msg)

    # Check audit_report.json alignment
    ar_path = repo_root / "audit_report.json"
    ar_ok = False
    if ar_path.exists():
        ar = json.loads(ar_path.read_text(encoding="utf-8"))
        ar_total = ar.get("combined_observatory_plates")
        ar_jwst = ar.get("total_plates")
        ar_roman = ar.get("roman_total_plates")
        ar_ok = (
            ar_total == grand_total
            and ar_jwst == per_col.get("JWST", {}).get("count")
            and ar_roman == per_col.get("ROMAN", {}).get("count")
        )
        if not ar_ok:
            msg = f"audit_report.json stale: combined={ar_total} (live={grand_total}), jwst={ar_jwst}, roman={ar_roman}"
            if strict_counts:
                errors.append(msg)
            else:
                warnings.append(msg)
    else:
        errors.append("Missing audit_report.json")

    return {
        "ok": len(errors) == 0,
        "date": dt.date.today().isoformat(),
        "mode": "numpy" if HAS_NUMPY else "pure-pil",
        "grand_total": grand_total,
        "collections": per_col,
        "dup_dom_ids": dup_dom,
        "count_checks": count_checks,
        "audit_report_synced": ar_ok,
        "errors": errors,
        "warnings": warnings,
    }


def cmd_sheet(args: argparse.Namespace) -> int:
    in_dir = Path(args.input_dir)
    exts = {".jpg", ".jpeg", ".png", ".webp"}
    files = sorted(p for p in in_dir.iterdir() if p.is_file() and p.suffix.lower() in exts)
    if not files:
        print(f"No images found in {in_dir}", file=sys.stderr)
        return 1
    cfg = dict(DEFAULTS)
    cfg["min_dim_hero"] = args.min_dim
    metrics = [measure_image(p, cfg, strict_artifacts=args.strict_artifacts) for p in files]
    flag_duplicates(metrics, cfg["max_dup_hamming"])
    metrics.sort(key=lambda m: (not m["pass"], -m["score"]))
    out = render_contact_sheet(metrics, Path(args.output), cols=args.cols)
    if args.json:
        clean = [{k: v for k, v in m.items() if k != "dhash"} for m in metrics]
        Path(args.json).write_text(json.dumps(clean, indent=2), encoding="utf-8")
    n_pass = sum(1 for m in metrics if m["pass"])
    print(f"Wrote {out} ({len(metrics)} candidates, {n_pass} PASS, {len(metrics)-n_pass} KILL)")
    return 0


def cmd_audit_json(args: argparse.Namespace) -> int:
    p = Path(args.json_path)
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        print("Expected JSON array of plate objects", file=sys.stderr)
        return 1
    ids = [str(x.get("plate", "")) for x in data]
    seen, dups = set(), []
    for pid in ids:
        if pid in seen:
            dups.append(pid)
        seen.add(pid)
    missing_req = sum(1 for x in data if any(not x.get(k) for k in ("plate", "name", "img", "thumb")))
    small = 0
    for x in data:
        nums = re.findall(r"\d+", str(x.get("size", "")))
        if nums and max(map(int, nums)) < args.min_dim:
            small += 1
    report = {
        "file": str(p),
        "total": len(data),
        "duplicate_ids": dups,
        "missing_required_fields": missing_req,
        "below_min_dim": small,
        "min_dim": args.min_dim,
        "ok": (len(dups) == 0 and missing_req == 0),
    }
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


def cmd_audit_all(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve() if args.repo else Path(__file__).resolve().parent.parent
    rep = audit_all_collections(
        repo,
        strict_counts=args.strict_counts,
        check_files=args.check_files,
        use_git_tree=args.git_tree,
    )
    if args.json:
        Path(args.json).write_text(json.dumps(rep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(rep, indent=2, ensure_ascii=False))
    return 0 if rep["ok"] else 1


def cmd_reject(args: argparse.Namespace) -> int:
    p = Path(args.exclusions_json)
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    if isinstance(data, dict):
        items = data.setdefault("excluded", [])
    elif isinstance(data, list):
        items = data
    else:
        raise ValueError("Unsupported exclusions JSON format")
    existing = {
        str(x.get("id") or x.get("skycell") or x.get("target") or "") if isinstance(x, dict) else str(x)
        for x in items
    }
    if args.item_id in existing:
        print(f"Already excluded: {args.item_id}")
        return 0
    items.append({
        "id": args.item_id,
        "reason": args.reason,
        "date": dt.date.today().isoformat(),
        "gate": "iris_triage_sheet_v2",
    })
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Logged exclusion: {args.item_id} -> {p}")
    return 0


def _make_selftest_good(size: int = 1200) -> Image.Image:
    """Build deterministic synthetic galaxy image (numpy fast path or pure-PIL fallback)."""
    if HAS_NUMPY:
        rng = np.random.default_rng(42)
        yy, xx = np.mgrid[0:size, 0:size]
        r = np.sqrt((xx - size / 2) ** 2 + (yy - size / 2) ** 2)
        bg = rng.normal(18, 2.2, (size, size))
        spiral = 120 * np.exp(-r / 110.0) * (1.0 + 0.5 * np.sin(np.arctan2(yy - size / 2, xx - size / 2) * 2 + r / 35.0))
        stars = (rng.random((size, size)) > 0.997) * 180.0
        good = np.clip(bg + spiral + stars, 0, 250).astype(np.uint8)
        rgb = np.stack([good, np.clip(good * 0.96, 0, 250).astype(np.uint8), np.clip(good * 1.08, 0, 250).astype(np.uint8)], axis=2)
        return Image.fromarray(rgb)

    rng = random.Random(42)
    base = core._make_clean_galaxy(400, 400)
    # Add deterministic star speckles for sharpness/SNR
    draw = ImageDraw.Draw(base)
    for _ in range(320):
        sx, sy = rng.randrange(400), rng.randrange(400)
        draw.point((sx, sy), fill=(220, 215, 240))
    return base.resize((size, size), Image.Resampling.BILINEAR)


def cmd_selftest(_: argparse.Namespace) -> int:
    """Deterministic unit verification of every museum quality gate."""
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        good_im = _make_selftest_good(1200)
        good_im.save(d / "01_good.jpg", quality=92)
        good_im.save(d / "02_dup.jpg", quality=90)
        good_im.resize((600, 600)).save(d / "03_small.jpg", quality=90)

        bad_border = good_im.copy()
        ImageDraw.Draw(bad_border).rectangle([0, 0, 179, 1199], fill=(0, 0, 0))
        bad_border.save(d / "04_border.jpg", quality=90)

        blown = good_im.point(lambda v: min(255, v + 180))
        blown.save(d / "05_blown.jpg", quality=90)

        gline = good_im.copy()
        ImageDraw.Draw(gline).rectangle([0, 598, 1199, 603], fill=(10, 240, 10))
        gline.save(d / "06_greenline.jpg", quality=90)

        flat = Image.new("RGB", (1200, 1200), (25, 25, 25))
        flat.save(d / "07_flat.jpg", quality=90)

        metrics = [measure_image(p) for p in sorted(d.glob("*.jpg"))]
        flag_duplicates(metrics)
        by_name = {m["file"]: m for m in metrics}

        pair = [by_name["01_good.jpg"], by_name["02_dup.jpg"]]
        n_pass_pair = sum(1 for x in pair if x["pass"])
        n_dup_pair = sum(1 for x in pair if (not x["pass"]) and any("dup~" in r for r in x["reasons"]))
        checks = {
            "good_passes": n_pass_pair == 1,
            "dup_rejected": n_dup_pair == 1,
            "small_rejected": (not by_name["03_small.jpg"]["pass"]) and any("res<" in r for r in by_name["03_small.jpg"]["reasons"]),
            "border_rejected": (not by_name["04_border.jpg"]["pass"]) and any("valid=" in r for r in by_name["04_border.jpg"]["reasons"]),
            "blown_rejected": (not by_name["05_blown.jpg"]["pass"]) and any("clip=" in r for r in by_name["05_blown.jpg"]["reasons"]),
            "greenline_rejected": (not by_name["06_greenline.jpg"]["pass"]) and ("line_artifact" in by_name["06_greenline.jpg"]["reasons"]),
            "flat_rejected": (not by_name["07_flat.jpg"]["pass"]),
        }
        sheet_out = render_contact_sheet(metrics, d / "selftest_sheet.jpg", cols=4)
        checks["sheet_rendered"] = sheet_out.exists() and sheet_out.stat().st_size > 10_000

        passed = all(checks.values())
        print(json.dumps({"selftest_pass": passed, "mode": "numpy" if HAS_NUMPY else "pure-pil", "checks": checks}, indent=2))
        return 0 if passed else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="IRIS Museum-Quality Triage & Full-Archive Gate v2.0")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("selftest", help="Run deterministic gate self-tests")

    p_sh = sub.add_parser("sheet", help="Generate numbered triage contact sheet")
    p_sh.add_argument("input_dir")
    p_sh.add_argument("-o", "--output", default="triage_sheet.jpg")
    p_sh.add_argument("--cols", type=int, default=4)
    p_sh.add_argument("--min-dim", type=int, default=DEFAULTS["min_dim_hero"])
    p_sh.add_argument("--strict-artifacts", action="store_true", help="Fail candidates flagged for banding/gaps/fringing/spikes")
    p_sh.add_argument("--json", help="Optional JSON metrics output path")

    p_au = sub.add_parser("audit-json", help="Audit a catalog JSON for dupes and missing fields")
    p_au.add_argument("json_path")
    p_au.add_argument("--min-dim", type=int, default=DEFAULTS["min_dim_hero"])

    p_aa = sub.add_parser("audit-all", help="Audit all 10 catalogs, inline parity, counts, files & audit_report.json")
    p_aa.add_argument("--repo", help="Repo root (defaults to parent of scripts/)")
    p_aa.add_argument("--strict-counts", action="store_true", help="Fail on stale top-level counts or audit_report.json")
    p_aa.add_argument("--check-files", action="store_true", help="Verify every local img/thumb exists on disk")
    p_aa.add_argument("--git-tree", action="store_true", help="Verify every local img/thumb exists in git HEAD tree (for sparse worktrees)")
    p_aa.add_argument("--json", help="Optional JSON output path")

    p_rj = sub.add_parser("reject", help="Append a rejected target/skycell to an exclusions JSON")
    p_rj.add_argument("exclusions_json")
    p_rj.add_argument("item_id")
    p_rj.add_argument("--reason", required=True)

    args = ap.parse_args()
    if args.cmd == "selftest":
        return cmd_selftest(args)
    if args.cmd == "sheet":
        return cmd_sheet(args)
    if args.cmd == "audit-json":
        return cmd_audit_json(args)
    if args.cmd == "audit-all":
        return cmd_audit_all(args)
    if args.cmd == "reject":
        return cmd_reject(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
