# IRIS Museum-Quality Plate Standard (v1.0)

Applies to all **new** JWST, Roman WFI, and Hubble plates promoted to `mjsechrest2/iris-jwst-gallery`. Existing published plates remain visible unchanged.

## 1. Reject-First Workflow (Contact-Sheet Triage)

Before running full HDR mastering on any batch:

1. **Generate cheap previews** (`512–800 px` quicklooks or fast cutouts).
2. **Build a numbered contact sheet** via `scripts/iris_triage_sheet.py`:
   ```bash
   python3 scripts/iris_triage_sheet.py sheet <preview_dir> -o /tmp/triage.jpg --cols 4 --json /tmp/triage.json
   ```
3. **Kill 70–80% in one visual pass.** Only unmistakable showpieces advance to full-resolution calibration, LRGB/DoG mastering, and final `1200–1600 px` visual inspection.
4. **Log every rejection** immediately so the same field is never re-scouted:
   ```bash
   python3 scripts/iris_triage_sheet.py reject scripts/roman_exclusions.json <id> --reason "soft / sparse / border"
   python3 scripts/iris_triage_sheet.py reject scripts/hubble_exclusions.json <id> --reason "WCS shift / CR band"
   ```

## 2. Hard Numeric Floors (Auto-Reject Gates)

Enforced by `scripts/iris_triage_sheet.py`:

| Metric | Museum Floor | Reason |
| --- | --- | --- |
| Hero Resolution | `>= 1200 px` long side | Retire `600 px` filler crops from new promotions |
| Valid Sky Coverage | `>= 98.0%` | Zero clipped borders, wedges, or chip-gap crosses |
| Highlight Clipping | `<= 0.25%` (`RGB >= 253`) | Zero blown-white cores or bloomed columns |
| Crushed Black | `<= 25.0%` (`luma <= 2`) | Preserve faint outer dust, tidal tails, and arcs |
| Dynamic Range (SNR proxy) | `>= 12.0` | Reject flat, washed-out, or shallow noise frames |
| Sharpness (Laplacian var.) | `>= 18.0` | Reject soft, smeared, or defocused fields |
| Alignment Lines | `False` | Auto-reject green/red chroma-spike straight lines |
| Perceptual Duplicates | dHash Hamming `> 6` | Auto-reject duplicate or near-identical rotated crops |

## 3. Telescope-Specific Rules

### JWST
- Prefer `>= 3` pure explicit filters with balanced SW + LW coverage.
- Master from public MAST Level-2b `_cal.fits` with native-axis `1/f` destriping before drizzle (`scripts/jwst_l2_destripe_drizzle.py`), adaptive SNR-calibrated `arcsinh` stretch, and the 28-metric post-export anti-striping hard gate (`scripts/jwst_destripe_qc.py`).
- Require `1600 px+` native framing when available; clean unlabeled hero frame with brief top location title only.

### Roman WFI
- Screen S3 quicklooks on a contact sheet before full mastering.
- Prefer rich 5–7 band coadds over 2-band fields; avoid near-duplicate adjacent skycells unless a hero crop truly stands out.
- Enforce core desaturation, pinhole healing, and `>= 1200 px` hero resolution.

### Hubble (Zero-PR Unseen Gems)
- **Strict zero press-release rule:** no NASA, ESA, Hubble, or APOD press-release shots.
- Verify WCS co-registration across epochs/filters before rendering (reject shifts like `Mrk 273`'s `F550M` mismatch).
- Prioritize deep `WFC3/UVIS` narrowband (`[O III]`, `Hα`, `[S II]`), `WFC3/IR` `Pa-β`, and `ACS/WFC` mergers and strong-lensing fields.

## 4. Composition & Visual Bar (Human/Agent Eye Gate)

Passing numeric floors is necessary, not sufficient. A plate only ships if it has:
- **One unmistakable focal subject** (tidal bridge, dust pillar, grand-design spiral, lensing arc, emission shell, or striking 12-spike field) — never sparse dots or empty sky with one corner star.
- **Balanced obsidian background** — flat noise floor, no blotchy stretched gradients or ringing halos around bright stars.
- **Honest scientific color** — no neon clipping, no magenta/green cast across the sky.

## 5. Verification Before Every Push

- `python3 scripts/iris_triage_sheet.py selftest` (after any gate change)
- `python3 scripts/iris_triage_sheet.py audit-json <plates.json>` (`0` duplicates, `0` missing required fields)
- Atomic `gh api` Git Data API push (`blobs -> trees -> commits -> PATCH refs/heads/main`)
