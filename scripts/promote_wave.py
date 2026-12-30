#!/usr/bin/env python3
"""
Single-command Roman WFI wave promoter, verifier, and atomic GitHub Data API pusher.

Usage:
  1) Verify + push already-staged changes (e.g., Wave 20):
       python3 scripts/promote_wave.py --verify-and-push --message "Wave 20: promote +16 Roman WFI plates (R-264..R-279; 279 Roman / 961 total)"

  2) Promote from a JSON manifest, verify, and push atomically in one shot:
       python3 scripts/promote_wave.py --manifest /tmp/wave21_manifest.json --message "Wave 21: ..."

  3) Verify only (no push):
       python3 scripts/promote_wave.py --dry-run

Manifest schema (JSON list of objects, or {"plates": [...], "exclusions_add": {"1084": [...]}, "mirrors_add": {"1084": [...]}}):
  Each plate item requires:
    src, slug, name, category, instrument, fov, coords, distance,
    wavelengths, release_date, exposure, note, credit, source_url
"""
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

from PIL import Image

REPO_SLUG = "mjsechrest2/iris-jwst-gallery"
BRANCH = "main"
STSCI_CUTOUT_COUNT = 6  # R-01..R-06 are official STScI cutouts


def get_repo_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_collection_counts(repo: str) -> dict[str, int]:
    """Read live plate counts across all 10 IRIS JSON catalogs (lazy, never import-time)."""
    files = {
        "JWST": "plates.json",
        "ROMAN": "roman_plates.json",
        "CHANDRA": "chandra_plates.json",
        "HUBBLE": "hubble_plates.json",
        "EMERALD": "hubble_emerald_plates.json",
        "SAPPHIRE": "hubble_sapphire_plates.json",
        "AMBER": "hubble_amber_plates.json",
        "RUBY": "hubble_ruby_plates.json",
        "VIOLET": "hubble_violet_plates.json",
        "ANOMALY": "anomalies_plates.json",
    }
    out = {}
    for k, fn in files.items():
        p = os.path.join(repo, fn)
        out[k] = len(json.load(open(p, "r", encoding="utf-8"))) if os.path.exists(p) else 0
    return out


def sync_html_all_counts(html: str, counts: dict[str, int], audit_date: str) -> str:
    """Idempotently sync <title>, meta tags, badges, Roman/Hubble/Chandra pills & footer counts."""
    tot = sum(counts.values())
    tot_s = f"{tot:,}"
    rm = counts["ROMAN"]
    rm_s = f"{rm:,}"
    rm_mast = max(0, rm - STSCI_CUTOUT_COUNT)
    jw = counts["JWST"]
    ch = counts["CHANDRA"]
    hb = counts["HUBBLE"]
    h6 = hb + counts["EMERALD"] + counts["SAPPHIRE"] + counts["AMBER"] + counts["RUBY"] + counts["VIOLET"]
    an = counts["ANOMALY"]

    subs = [
        (r"(<title>OURANOS · IRIS — Multi-Observatory Archive \()[\d,]+( Plates\)</title>)", rf"\g<1>{tot_s}\g<2>"),
        (r'(meta property="(?:og|twitter):title" content="[^"]*\()[\d,]+( Plates\)" />)', rf"\g<1>{tot_s}\g<2>"),
        (r'(meta name="description" content="Independent visual archive of )[\d,]+( calibrated astronomy plates across 10 collections: )[^"]+',
         rf"\g<1>{tot_s}\g<2>JWST ({jw:,}), Roman WFI ({rm_s}), Chandra ({ch:,}), Hubble Archive ({hb:,}), Emerald ({counts['EMERALD']}), Sapphire ({counts['SAPPHIRE']}), Amber ({counts['AMBER']}), Ruby ({counts['RUBY']}), Violet ({counts['VIOLET']}), and Anomalies ({an:,})."),
        (r'(meta property="(?:og|twitter):description" content=")[\d,]+( calibrated plates across )[^"]+',
         rf"\g<1>{tot_s}\g<2>JWST ({jw:,}), Roman WFI ({rm_s}), Chandra X-Ray ({ch:,}), 6 Hubble archives ({h6:,}), and Anomalies ({an:,})."),
        (r'(id="globalAuditBadge">v[\d.]+ · )[\d,]+( Total · Audited )[\d-]+', rf"\g<1>{tot_s}\g<2>{audit_date}"),
        (r'(id="portalRomanCount">)[\d,]+(?: Plates)?(</div>)', rf"\g<1>{rm_s}\g<2>"),
        (r'(id="romanTabCount">)[\d,]+(</span>)', rf"\g<1>{rm_s}\g<2>"),
        (r'(id="romanMasteredCount">)[\d,]+(</span>)', rf"\g<1>{rm_mast:,}\g<2>"),
        (r'(composites \(R-07–R-)\d+(\)\.)', rf"\g<1>{rm}\g<2>"),
        (r'(<div class="rs-v" id="romanStatCount">)[\d,]+(?: WFI)?(</div>)', rf"\g<1>{rm_s} WFI\g<2>"),
        (r"(Schema <code>v[\d.]+</code> \(synced &amp; audited )[\d-]+(, )[\d,]+( live plates across 10 collections\)\.)",
         rf"\g<1>{audit_date}\g<2>{tot_s}\g<3>"),
        (r"(Machine-readable catalogs \()[\d,]+( live · )[\d,]+( in JSON)", rf"\g<1>{tot_s}\g<2>{tot_s}\g<3>"),
        (r"(roman_plates\.json</a> \(Roman WFI, )[\d,]+(?: entries)?(\))", rf"\g<1>{rm_s}\g<2>"),
        (r"(hubble_plates\.json</a> \(Hubble Archive, )[\d,]+(\))", rf"\g<1>{hb:,}\g<2>"),
    ]
    for pat, repl in subs:
        html = re.sub(pat, repl, html)
    return html


def promote_from_manifest(repo: str, manifest_path: str) -> tuple[int, int, int]:
    with open(manifest_path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    if isinstance(raw, list):
        plates = raw
        exclusions_add = {}
        mirrors_add = {}
    else:
        plates = raw.get("plates", [])
        exclusions_add = raw.get("exclusions_add", {})
        mirrors_add = raw.get("mirrors_add", {})

    if not plates:
        raise ValueError("Manifest contains no plates to promote.")

    img_dir = os.path.join(repo, "images", "roman")
    thumb_dir = os.path.join(repo, "thumbs", "roman")
    os.makedirs(img_dir, exist_ok=True)
    os.makedirs(thumb_dir, exist_ok=True)

    rp_path = os.path.join(repo, "roman_plates.json")
    with open(rp_path, "r", encoding="utf-8") as f:
        rp = json.load(f)

    start_num = len(rp) + 1
    existing_slugs = {e["slug"] for e in rp}

    for i, k in enumerate(plates):
        if k["slug"] in existing_slugs:
            raise ValueError(f"Duplicate slug already in roman_plates.json: {k['slug']}")
        plate_num = start_num + i
        plate_id = f"R-{plate_num:02d}"
        fname = k["slug"] + ".jpg"
        dst_img = os.path.join(img_dir, fname)
        dst_thumb = os.path.join(thumb_dir, fname)

        shutil.copy2(k["src"], dst_img)
        with Image.open(dst_img) as im:
            w, h = im.size
            tw = min(520, w)
            th = max(1, int(round(h * tw / w)))
            im.convert("RGB").resize((tw, th), Image.Resampling.LANCZOS).save(
                dst_thumb, "JPEG", quality=88, optimize=True
            )

        rp.append({
            "plate": plate_id,
            "slug": k["slug"],
            "name": k["name"],
            "category": k["category"],
            "instrument": k["instrument"],
            "fov": k["fov"],
            "coords": k["coords"],
            "distance": k["distance"],
            "wavelengths": k["wavelengths"],
            "release_date": k["release_date"],
            "exposure": k["exposure"],
            "note": k["note"],
            "credit": k["credit"],
            "source_url": k["source_url"],
            "size": f"{w}×{h}",
            "img": f"images/roman/{fname}",
            "thumb": f"thumbs/roman/{fname}",
        })

    counts = get_collection_counts(repo)
    new_total = len(rp)
    counts["ROMAN"] = new_total
    new_iris = new_total - STSCI_CUTOUT_COUNT
    new_combined = sum(counts.values())
    audit_date = plates[0].get("release_date") or "2026-12-29"

    with open(rp_path, "w", encoding="utf-8") as f:
        json.dump(rp, f, indent=2, ensure_ascii=False)
        f.write("\n")

    ar_path = os.path.join(repo, "audit_report.json")
    with open(ar_path, "r", encoding="utf-8") as f:
        ar = json.load(f)
    ar["audit_date"] = audit_date
    ar["total_plates"] = counts["JWST"]
    ar["roman_total_plates"] = new_total
    ar["combined_observatory_plates"] = new_combined
    ar["collections"] = {k: v for k, v in counts.items()}
    with open(ar_path, "w", encoding="utf-8") as f:
        json.dump(ar, f, indent=2, ensure_ascii=False)
        f.write("\n")

    idx_path = os.path.join(repo, "index.html")
    with open(idx_path, "r", encoding="utf-8") as f:
        html = f.read()

    html = sync_html_all_counts(html, counts, audit_date)

    m = re.search(r"const ROMAN_PLATES = (\[.*?\]);", html, re.S)
    assert m, "ROMAN_PLATES inline array not found in index.html"
    html = html[: m.start(1)] + json.dumps(rp, ensure_ascii=False) + html[m.end(1) :]

    with open(idx_path, "w", encoding="utf-8") as f:
        f.write(html)

    # Update scripts/roman_exclusions.json if requested
    ex_path = os.path.join(repo, "scripts", "roman_exclusions.json")
    if os.path.exists(ex_path) and (exclusions_add or mirrors_add):
        with open(ex_path, "r", encoding="utf-8") as f:
            ex = json.load(f)
        for pid, scs in exclusions_add.items():
            cur = set(ex.setdefault("promoted_skycells", {}).get(pid, []))
            cur.update(scs)
            ex["promoted_skycells"][pid] = sorted(cur)
        for pid, scs in mirrors_add.items():
            cur = set(ex.setdefault("known_fliplr_mirrors", {}).get(pid, []))
            cur.update(scs)
            ex["known_fliplr_mirrors"][pid] = sorted(cur)
        ex["updated_at"] = plates[0].get("release_date", ex.get("updated_at"))
        with open(ex_path, "w", encoding="utf-8") as f:
            json.dump(ex, f, indent=2, ensure_ascii=False)
            f.write("\n")

    print(f"PROMOTED: +{len(plates)} plates (R-{start_num:02d}..R-{new_total:02d})")
    return new_total, new_iris, new_combined


def verify_repo(repo: str) -> int:
    rp_path = os.path.join(repo, "roman_plates.json")
    with open(rp_path, "r", encoding="utf-8") as f:
        rp = json.load(f)
    total = len(rp)

    missing_imgs = [e["img"] for e in rp if not os.path.exists(os.path.join(repo, e["img"]))]
    missing_thumbs = [e["thumb"] for e in rp if not os.path.exists(os.path.join(repo, e["thumb"]))]
    assert not missing_imgs, f"Missing images: {missing_imgs}"
    assert not missing_thumbs, f"Missing thumbs: {missing_thumbs}"

    idx_path = os.path.join(repo, "index.html")
    with open(idx_path, "r", encoding="utf-8") as f:
        html = f.read()

    scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
    assert scripts, "No <script> blocks found in index.html"

    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as sf:
        sf.write("\n;\n".join(scripts))
        js_path = sf.name

    dom_test_code = f"""
const fs = require('fs');
const vm = require('vm');
const makeEl = () => ({{
  style: {{}},
  classList: {{ add(){{}}, remove(){{}}, toggle(){{}}, contains(){{ return false; }} }},
  dataset: {{}},
  children: [],
  appendChild(){{}},
  removeChild(){{}},
  replaceChildren(){{}},
  addEventListener(){{}},
  removeEventListener(){{}},
  setAttribute(){{}},
  getAttribute(){{ return null; }},
  querySelector(){{ return makeEl(); }},
  querySelectorAll(){{ return []; }},
  focus(){{}},
  click(){{}},
  scrollIntoView(){{}},
  getBoundingClientRect(){{ return {{top:0,left:0,width:0,height:0}}; }},
  textContent: '',
  innerHTML: '',
  value: '',
}});
const sandbox = {{
  console,
  document: {{
    getElementById(){{ return makeEl(); }},
    querySelector(){{ return makeEl(); }},
    querySelectorAll(){{ return []; }},
    createElement(){{ return makeEl(); }},
    createDocumentFragment(){{ return makeEl(); }},
    addEventListener(){{}},
    body: makeEl(),
    documentElement: makeEl(),
  }},
  window: null,
  location: {{ href: 'https://mjsechrest2.github.io/iris-jwst-gallery/', search: '', hash: '', pathname: '/iris-jwst-gallery/' }},
  addEventListener(){{}},
  removeEventListener(){{}},
  history: {{ replaceState(){{}}, pushState(){{}} }},
  localStorage: {{ getItem(){{ return null; }}, setItem(){{}} }},
  IntersectionObserver: class {{ observe(){{}} disconnect(){{}} }},
  ResizeObserver: class {{ observe(){{}} disconnect(){{}} }},
  fetch: async () => ({{ ok: true, json: async () => ([]) }}),
  setTimeout: () => 0,
  clearTimeout: () => {{}},
  requestAnimationFrame: () => 0,
  URLSearchParams,
  Math, Date, JSON, Array, Object, String, Number, RegExp, Set, Map, Promise, Error,
}};
sandbox.window = sandbox;
const code = fs.readFileSync({json.dumps(js_path)}, 'utf8');
vm.runInNewContext(code, sandbox, {{ filename: 'index.html' }});
const len = vm.runInNewContext('typeof ROMAN_PLATES !== "undefined" ? ROMAN_PLATES.length : -1', sandbox);
if (len !== {total}) {{
  throw new Error('ROMAN_PLATES length mismatch: inline=' + len + ' json={total}');
}}
console.log('DOM_STUB_OK ROMAN_PLATES=' + len);
"""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
        tf.write(dom_test_code)
        test_path = tf.name

    try:
        r1 = subprocess.run(["node", "--check", js_path], capture_output=True, text=True)
        if r1.returncode != 0:
            raise RuntimeError(f"node --check failed:\n{r1.stderr}")
        r2 = subprocess.run(["node", test_path], capture_output=True, text=True)
        if r2.returncode != 0:
            raise RuntimeError(f"DOM-stub test failed:\n{r2.stderr}")
        print(f"VERIFY_OK: {total}/{total} parity | node --check RC 0 | {r2.stdout.strip()}")
    finally:
        for p in (js_path, test_path):
            if os.path.exists(p):
                os.unlink(p)

    return total


def gh_api(method: str, endpoint: str, payload=None):
    cmd = ["gh", "api", "-X", method, endpoint]
    if payload is not None:
        cmd += ["--input", "-"]
        p = subprocess.run(cmd, input=json.dumps(payload), text=True, capture_output=True)
    else:
        p = subprocess.run(cmd, text=True, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(f"gh api {method} {endpoint} failed: {p.stderr}")
    return json.loads(p.stdout)


def atomic_push(repo: str, commit_message: str) -> str:
    st = subprocess.check_output(
        ["git", "status", "--porcelain", "-uall"], cwd=repo, text=True
    ).splitlines()
    files = []
    for line in st:
        if not line:
            continue
        path = line[3:].strip()
        if path.startswith("scripts/__pycache__") or path.endswith(".pyc"):
            continue
        full = os.path.join(repo, path)
        if os.path.isdir(full) or not os.path.exists(full):
            continue
        files.append(path)

    if not files:
        print("NOTHING_TO_PUSH: working tree is clean.")
        return ""

    print(f"PUSHING {len(files)} files atomically via GitHub Git Data API...")
    ref = gh_api("GET", f"repos/{REPO_SLUG}/git/ref/heads/{BRANCH}")
    parent_sha = ref["object"]["sha"]
    parent_commit = gh_api("GET", f"repos/{REPO_SLUG}/git/commits/{parent_sha}")
    base_tree_sha = parent_commit["tree"]["sha"]

    tree_entries = []
    for path in sorted(files):
        with open(os.path.join(repo, path), "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        blob = gh_api("POST", f"repos/{REPO_SLUG}/git/blobs", {"content": b64, "encoding": "base64"})
        tree_entries.append({
            "path": path,
            "mode": "100644",
            "type": "blob",
            "sha": blob["sha"],
        })

    new_tree = gh_api("POST", f"repos/{REPO_SLUG}/git/trees", {
        "base_tree": base_tree_sha,
        "tree": tree_entries,
    })
    new_commit = gh_api("POST", f"repos/{REPO_SLUG}/git/commits", {
        "message": commit_message,
        "tree": new_tree["sha"],
        "parents": [parent_sha],
    })
    new_sha = new_commit["sha"]
    gh_api("PATCH", f"repos/{REPO_SLUG}/git/refs/heads/{BRANCH}", {"sha": new_sha, "force": False})

    subprocess.run(["git", "fetch", "origin", BRANCH], cwd=repo, check=True)
    subprocess.run(["git", "reset", "--hard", f"origin/{BRANCH}"], cwd=repo, check=True)
    print(f"PUSHED_SHA={new_sha}")
    print(f"LIVE_URL=https://mjsechrest2.github.io/iris-jwst-gallery/?v={new_sha[:7]}")
    return new_sha


def main():
    ap = argparse.ArgumentParser(description="Atomic Roman WFI promote + verify + push")
    ap.add_argument("--manifest", help="Path to JSON wave manifest")
    ap.add_argument("--verify-and-push", action="store_true", help="Verify staged repo and push via Git Data API")
    ap.add_argument("--dry-run", action="store_true", help="Run verification only without pushing")
    ap.add_argument("--message", "-m", help="Commit message for atomic push")
    args = ap.parse_args()

    repo = get_repo_root()

    if args.manifest:
        promote_from_manifest(repo, args.manifest)

    total = verify_repo(repo)

    if args.dry_run:
        return

    if args.verify_and_push or args.manifest:
        counts = get_collection_counts(repo)
        msg = args.message or f"Roman WFI update: {total:,} Roman plates / {sum(counts.values()):,} total"
        atomic_push(repo, msg)


if __name__ == "__main__":
    main()
