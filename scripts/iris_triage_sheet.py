#!/usr/bin/env python3
"""IRIS Museum-Quality Contact-Sheet Triage Previewer & Gate (v1.0).

Reject-first pre-mastering gate for JWST, Roman WFI, and Hubble candidate plates.
Computes hard quantitative metrics on preview/cutout images, renders a numbered
contact sheet (#01..#NN) with green PASS / red REJECT borders so weak fields can
be killed in a single visual pass BEFORE full HDR mastering, detects perceptual
duplicates, audits catalog JSON parity/schema, and logs rejections to exclusion lists.

Usage:
  python3 scripts/iris_triage_sheet.py selftest
  python3 scripts/iris_triage_sheet.py sheet <input_dir> -o triage.jpg [--cols 4] [--min-dim 1200]
  python3 scripts/iris_triage_sheet.py audit-json <plates.json> [--min-dim 1200]
  python3 scripts/iris_triage_sheet.py reject <exclusions.json> <id> --reason "soft / sparse"
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# Hard museum-grade defaults (aligned with docs/MUSEUM_QUALITY_STANDARD.md)
DEFAULTS = {
    "min_valid_pct": 98.0,      # >= 98% non-black/non-NaN sky coverage
    "max_clip_pct": 0.25,       # < 0.25% saturated/clipped pixels (255 across RGB)
    "max_black_crush_pct": 25.0,# <= 25% pure crushed black (luma <= 2) outside borders
    "min_snr": 12.0,            # rough signal-to-noise proxy (p99 - median) / (1.4826 * MAD)
    "min_sharpness": 18.0,      # Laplacian variance on normalized 512px grayscale
    "min_dim_hero": 1200,       # hero plates must be >= 1200px on long side
    "max_dup_hamming": 6,       # 64-bit dHash distance <= 6 flags probable duplicate
}


def compute_dhash(img: Image.Image, size: int = 8) -> int:
    """64-bit perceptual difference hash for fast duplicate/overlap flagging."""
    g = img.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    arr = np.asarray(g, dtype=np.int16)
    diff = arr[:, 1:] > arr[:, :-1]
    bits = 0
    for b in diff.flatten():
        bits = (bits << 1) | int(bool(b))
    return bits


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def measure_image(path: Path, cfg: Dict[str, Any] = DEFAULTS) -> Dict[str, Any]:
    """Compute museum-gate quality metrics on a candidate preview or mastered plate."""
    with Image.open(path) as im:
        im_rgb = im.convert("RGB")
        w, h = im_rgb.size
        dhash = compute_dhash(im_rgb)

        # Downsample for fast, consistent sharpness/SNR scoring
        scale_img = im_rgb.copy()
        scale_img.thumbnail((512, 512), Image.Resampling.LANCZOS)
        arr = np.asarray(scale_img, dtype=np.float32)

    luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]

    # Valid sky coverage: exclude dead-zero borders (all 3 channels == 0)
    valid_mask = np.any(arr > 1.0, axis=2)
    valid_pct = float(valid_mask.mean() * 100.0)

    # Saturated / clipped highlight fraction (whiteout / bloomed cores)
    clip_mask = np.all(arr >= 253.0, axis=2)
    clip_pct = float(clip_mask.mean() * 100.0)

    # Crushed black fraction inside valid pixels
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

    # Sharpness: Laplacian variance on valid interior
    gy = np.diff(luma, axis=0, prepend=luma[:1, :])
    gx = np.diff(luma, axis=1, prepend=luma[:, :1])
    lap = (
        np.roll(luma, 1, axis=0)
        + np.roll(luma, -1, axis=0)
        + np.roll(luma, 1, axis=1)
        + np.roll(luma, -1, axis=1)
        - 4.0 * luma
    )
    lap_int = lap[1:-1, 1:-1]
    sharpness = float(np.var(lap_int)) if lap_int.size else 0.0

    # Straight green/red alignment line detector (row/col chroma spike)
    chroma_g = arr[:, :, 1] - 0.5 * (arr[:, :, 0] + arr[:, :, 2])
    chroma_r = arr[:, :, 0] - 0.5 * (arr[:, :, 1] + arr[:, :, 2])
    line_artifact = bool(
        (np.mean(chroma_g > 60.0, axis=1).max() > 0.65)
        or (np.mean(chroma_g > 60.0, axis=0).max() > 0.65)
        or (np.mean(chroma_r > 70.0, axis=1).max() > 0.70)
        or (np.mean(chroma_r > 70.0, axis=0).max() > 0.70)
    )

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

    # Composite triage score (for ranking best picks first)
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

        # Index badge
        tag = f"#{idx+1:02d} {'PASS' if m['pass'] else 'KILL'}"
        draw.rectangle([x + 6, y + 6, x + 88, y + 26], fill=(2, 6, 23))
        draw.text((x + 12, y + 10), tag, fill=border, font=font)

        # Metric footer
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


def cmd_sheet(args: argparse.Namespace) -> int:
    in_dir = Path(args.input_dir)
    exts = {".jpg", ".jpeg", ".png", ".webp"}
    files = sorted(p for p in in_dir.iterdir() if p.is_file() and p.suffix.lower() in exts)
    if not files:
        print(f"No images found in {in_dir}", file=sys.stderr)
        return 1
    cfg = dict(DEFAULTS)
    cfg["min_dim_hero"] = args.min_dim
    metrics = [measure_image(p, cfg) for p in files]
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


def cmd_reject(args: argparse.Namespace) -> int:
    p = Path(args.exclusions_json)
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
    else:
        data = []
    if isinstance(data, dict):
        items = data.setdefault("excluded", [])
    elif isinstance(data, list):
        items = data
    else:
        raise ValueError("Unsupported exclusions JSON format")
    existing = {str(x.get("id") or x.get("skycell") or x.get("target") or "") if isinstance(x, dict) else str(x) for x in items}
    if args.item_id in existing:
        print(f"Already excluded: {args.item_id}")
        return 0
    items.append({
        "id": args.item_id,
        "reason": args.reason,
        "date": dt.date.today().isoformat(),
        "gate": "iris_triage_sheet_v1",
    })
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Logged exclusion: {args.item_id} -> {p}")
    return 0


def cmd_selftest(_: argparse.Namespace) -> int:
    """Deterministic unit verification of every museum quality gate."""
    rng = np.random.default_rng(42)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)

        # 1. Good synthetic galaxy plate (clean sky, crisp bright spiral/core, full coverage)
        yy, xx = np.mgrid[0:1200, 0:1200]
        r = np.sqrt((xx - 600) ** 2 + (yy - 600) ** 2)
        bg = rng.normal(18, 2.2, (1200, 1200))
        spiral = 120 * np.exp(-r / 110.0) * (1.0 + 0.5 * np.sin(np.arctan2(yy - 600, xx - 600) * 2 + r / 35.0))
        stars = (rng.random((1200, 1200)) > 0.997) * 180.0
        good = np.clip(bg + spiral + stars, 0, 250).astype(np.uint8)
        good_rgb = np.stack([good, np.clip(good * 0.96, 0, 250).astype(np.uint8), np.clip(good * 1.08, 0, 250).astype(np.uint8)], axis=2)
        Image.fromarray(good_rgb).save(d / "01_good.jpg", quality=92)

        # 2. Duplicate of good plate
        Image.fromarray(good_rgb).save(d / "02_dup.jpg", quality=90)

        # 3. Low-res crop (should fail min_dim_hero)
        Image.fromarray(good_rgb[::2, ::2]).save(d / "03_small.jpg", quality=90)

        # 4. Bad border / incomplete sky coverage
        bad_border = good_rgb.copy()
        bad_border[:, :180] = 0
        Image.fromarray(bad_border).save(d / "04_border.jpg", quality=90)

        # 5. Clipped whiteout blowout
        blown = np.clip(good_rgb.astype(np.int16) + 180, 0, 255).astype(np.uint8)
        Image.fromarray(blown).save(d / "05_blown.jpg", quality=90)

        # 6. Green alignment line artifact
        gline = good_rgb.copy()
        gline[598:603, :, 0] = 10
        gline[598:603, :, 1] = 240
        gline[598:603, :, 2] = 10
        Image.fromarray(gline).save(d / "06_greenline.jpg", quality=90)

        # 7. Flat/soft noisy sky (no subject)
        flat = np.clip(rng.normal(25, 0.8, (1200, 1200, 3)), 0, 255).astype(np.uint8)
        Image.fromarray(flat).save(d / "07_flat.jpg", quality=90)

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
        print(json.dumps({"selftest_pass": passed, "checks": checks}, indent=2))
        return 0 if passed else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="IRIS Museum-Quality Contact-Sheet Triage Previewer")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("selftest", help="Run deterministic gate self-tests")

    p_sh = sub.add_parser("sheet", help="Generate numbered triage contact sheet")
    p_sh.add_argument("input_dir")
    p_sh.add_argument("-o", "--output", default="triage_sheet.jpg")
    p_sh.add_argument("--cols", type=int, default=4)
    p_sh.add_argument("--min-dim", type=int, default=DEFAULTS["min_dim_hero"])
    p_sh.add_argument("--json", help="Optional JSON metrics output path")

    p_au = sub.add_parser("audit-json", help="Audit a catalog JSON for dupes and missing fields")
    p_au.add_argument("json_path")
    p_au.add_argument("--min-dim", type=int, default=DEFAULTS["min_dim_hero"])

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
    if args.cmd == "reject":
        return cmd_reject(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
