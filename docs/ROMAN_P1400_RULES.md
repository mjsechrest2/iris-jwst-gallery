# Roman Program 1400 (HLWAS) Processing & QC Standard (v1.0)

Companion to `docs/MUSEUM_QUALITY_STANDARD.md` and `docs/FRAMING_STANDARD.md`. Mandatory for all **new** and **re-mastered** plates built from NASA Roman Space Telescope Program `1400` (`CCS / HLWA`, High-Latitude Wide-Area Survey — XMM-LSS deep field) Level-3/4 skycells retrieved via MAST `/search/roman/api/v0.1`.

## Why This Standard Exists

A full raw-ASDF and live-JPEG audit of Wave 1 (`R-2005..R-2008`, skycell `035m06x35y66`, originally committed at `b177921e`) identified **seven concrete defects** that this standard eliminates:

1. **Severe chromatic sky-floor confetti**: `10.6%–15.0%` of dark sky pixels had `max(R,G,B) - min(R,G,B) > 25`, driven by uncleaned read-noise stretched near zero.
2. **Purple/magenta sky cast & 3× imbalanced channel noise**: live sky medians sat at `RGB = (5–6, 2, 6)` with noise `σ = (7.4–8.9, 3.0, 8.9)`.
3. **Isolated single-band CR / hot-pixel speckles**: `9,579–17,347` isolated R/G/B spike pixels per plate survived 3-band stacking.
4. **Cosmic-ray snowballs, `WEIGHT` collapse & `VAR_RNOISE` spikes**: individual `035m06x35y66` visits contained up to `14,059` weight-collapse pixels (`w < w_med / 5`), `2,332` `VAR_RNOISE` spikes (`> 10×` median, max `24.46` vs median `4.01e-5`), and `1,677` negative-core pixels (`< −5σ`).
5. **Saturated star/AGN core pinholes**: masking detector-saturated `weight`/`var_rnoise` pixels without bright-core classification punches black or red holes inside bright star and elliptical cores (seen on `R-2005..R-2008` during intermediate rebuilds).
6. **Under-stacked depth & missing broadband filters**: Wave 1 used only 3 filters (`F087/F129/F213`, 12 visits / `6,192 s`), omitting `F106` (8 visits) and ultra-deep `F146` (12 visits, `2×–5×` lower sky noise). Total per-plate depth on `035m06x35y66` is `16–48` overlapping visits (`9,143–18,814 s`).
7. **2× FOV & coordinate metadata errors**: `roman_plates.json` listed `110.0″ × 110.0″` (assuming native `0.11″/px` detector scale) instead of the true resampled skycell scale (`0.05497″/px`, **`55.0″ × 55.0″`** per `1000×1000` crop), used the generic skycell center instead of each crop's WCS center, and reported `6,192 s` uniformly across plates with different visit overlaps.

---

## Numbered Mandatory Rules

### Rule 1 — Full Multi-Filter, Multi-Visit Discovery (MAST API v0.1)
1. Query `POST https://mast.stsci.edu/search/roman/api/v0.1/search` with `{"program": "1400", "skycell_name": "<skycell>"}` and fetch **all** overlapping `_coadd.asdf` products (not just 3 bands).
2. Download via `GET .../get_product_dl_info?product_name=<fn>`, stripping `:443/` from presigned S3 URLs before `curl -sS --retry 3`.
3. Include **all 5 broadband filters** when available on the skycell (`F087`, `F106`, `F129`, `F146`, `F213`).
   - Recommended 5-band chromatic mapping:
     - **Blue**: `0.65 × F087 + 0.35 × F106`
     - **Green**: `0.55 × F129 + 0.45 × F146`
     - **Red**: `0.72 × F213 + 0.28 × F146`
   - Recommended SNR luminance detection plane (for sky-gating & color-gating only): sigma-normalized 5-band sum weighted toward deep `F146` (`0.16 F087 + 0.16 F106 + 0.18 F129 + 0.34 F146 + 0.16 F213`).
4. **Cleanup requirement**: delete raw `_coadd.asdf` files immediately after extracting each filter's compact crop `.npz` stack.

### Rule 2 — Cosmic-Ray Snowball, `WEIGHT` Collapse & `VAR_RNOISE` Masking
For **every** visit crop before stacking:
1. Compute robust sky median `sky_med` and MAD-sigma `sky_mad = 1.4826 × MAD`.
2. Flag bad core pixels:
   - **Weight collapse**: `weight < median(weight) / 5.0`
   - **Read-noise / jump spike**: `var_rnoise > 10.0 × median(var_rnoise)`
   - **Negative core**: `data < sky_med − 5.0 × sky_mad`
3. Dilate `weight_collapse | var_rnoise_spike` by **2 pixels** to remove hollow single-band CR snowball rings (the `R-2002` green-ring defect).
4. Set masked pixels to `NaN` / `weight = 0` during stacking so clean overlapping visits fill them directly.

### Rule 3 — Multi-Visit Sigma-Clipped Inverse-Variance Stacking
1. Subtract each visit's 3σ-clipped sky median prior to stacking.
2. When `>= 3` valid visits overlap at a pixel, compute per-pixel median and MAD across visits with noise floor `σ = max(per_pixel_MAD, 0.8 × median_MAD)`. Reject outliers exceeding **`±3.8σ`**.
3. Stack kept pixels by inverse-variance (`weight`-weighted) mean. Require valid sky coverage **`>= 98.0%`** per filter after stacking.

### Rule 4 — Bright-Core Pinhole Healing (Zero Black/Red Holes)
Masking saturated detector cores leaves holes in bright stars and AGN nuclei that simple `3×3` median filtering cannot close.
1. Label connected components of residual `NaN` pixels after stacking.
2. If the valid 2-px perimeter ring around a component has median flux `> 8 × sky_mad`, classify it as a **saturated astrophysical core** (not a sky snowball): fill smoothly via iterative harmonic relaxation (`boxFilter` × 18) floored at `1.05 × p90(ring)`.
3. For isolated sky holes (`ring_med <= 8 × sky_mad`), apply smooth harmonic relaxation to local sky.
4. Neutralize filled saturated star cores (`peak > 0.72` smoothstep roll-in, `96%` desaturation toward luminance) so stars render with silky neutral-white cores and authentic chromatic diffraction wings—never black pinholes or pink/red center dots.

### Rule 5 — Cross-Band Single-Band CR & Hot-Pixel Suppression
On each linear stacked band prior to color composition:
1. Flag candidate isolated spikes where `val > 5.0 × σ`, `(val − median_3x3) > 4.0 × σ`, and `val > 2.5 × max(median_3x3, σ)`.
2. Reject a candidate as a CR/hot pixel **only** if it is unconfirmed in all other available bands (`other_band < 2.8 × other_σ`).
3. Replace confirmed single-band CRs with their local `3×3` median. Real stars, diffraction spikes, and compact galaxies remain untouched.

### Rule 6 — Flux-Balanced White Point & Velvet Obsidian Sky Floor
1. **Never divide R/G/B by `sky_mad` for display color balance.** Because `F146` has `2×–5×` lower sky noise than `F213`/`F087`, `sky_mad` scaling amplifies green wings and turns stars neon green. Match R/G/B white points on the **92nd percentile of genuine source pixels (`SNR > 3.5σ`)**.
2. Stretch broadband luminance with a smooth `arcsinh` curve followed by soft `tanh` highlight roll-off so **`RGB >= 253` affects `<= 0.25%`** (target `< 0.05%`).
3. Gate saturation smoothly by 5-band SNR (`smoothstep` from `2.0σ` to `6.5σ`), keeping sky-floor noise neutral obsidian (`RGB ≈ (5, 5, 5)`) with **`crushed (luma <= 2) <= 25.0%`** (target `<= 5.0%`) and **`sky chroma > 25 <= 0.5%`** (target `0.00%`).

### Rule 7 — Framing, Resolution & Honest WCS Metadata (`docs/FRAMING_STANDARD.md`)
1. Record exact skycell plate scale from `meta.wcsinfo.pixel_scale` (**`0.05497″/px`** for `035m06x35y66` — NOT native `0.11″/px`).
2. `1000×1000` native cutout → `1200×1200` hero JPEG (`quality=94`, `1.20×` Lanczos, well within the `1.50×` cap) and `480×480` thumbnail JPEG (`quality=88`).
3. Compute `coords` directly from each plate's crop center pixel `(x_c, y_c)` via the skycell TAN WCS—never reuse a generic skycell center for offset crops.
4. Report exact **per-plate** visit counts, per-filter exposure sums, total exposure time, `native_px`, `upscale_factor`, and `fov` honestly in `roman_plates.json`.
5. **Zero-PR policy**: strictly raw MAST science data; no NASA/ESA/APOD press-release imagery.

---

## Mandatory Pre-Push Quantitative QC Gate

Every rebuilt or newly promoted Program 1400 plate must achieve **`PASS`** on all gates below **plus** full-size visual eye inspection (`view_file`):

| Gate | Threshold | Target |
| --- | --- | --- |
| Valid per-filter coverage | `>= 98.0%` | `>= 99.9%` |
| Highlight clipping (`any RGB >= 253`) | `<= 0.25%` | `< 0.05%` |
| Crushed obsidian (`luma <= 2`) | `<= 25.0%` | `< 5.0%` |
| Sky chromatic confetti (`max−min > 25` in dark 70% sky) | `<= 0.50%` | `0.00%` |
| Sky RGB median balance (`max−min` across R,G,B) | `<= 2.0` | `0.0` (neutral) |
| Isolated single-band spikes (60+ DN, >3× others) | `< 1,500` px | `< 1,000` px |
| Sharpness (Laplacian variance) | `>= 18.0` | `25–60` |
| Upscale ratio (`docs/FRAMING_STANDARD.md`) | `<= 1.50×` | `<= 1.25×` |
| Saturated core / snowball pinhole eye check | `0` black/red holes | Clean neutral core |
| Pre-push JS check | `node --check` exit `0` | Exit `0` |
---

## Rule 8 — Full-Skycell Master First

Every mastered Program 1400 skycell **MUST** be published as its own full-frame master plate **before** cropping hero sub-plates out of it:

1. **Native & Output Dimensions**: Trim `100 px` off each mosaic border (`5000×5000` → **`4800×4800` native**, `~263.9″ × 263.9″` / `4.4′ × 4.4′` at `0.05497″/px`), then linearly area-average `3×` (`INTER_AREA`) down to **`1600×1600` hero** and **`480×480` thumb** before stretching.
2. **Full 5-Band Stack & Cleanliness**: Use all 5 broadband filters (`F087/F106/F129/F146/F213`) with snowball/`WEIGHT`-collapse masking, cross-band CR suppression, enclosed star-core pinhole healing, neutral obsidian sky (`~[5,5,5]`–`[6,6,6]`), zero confetti (`chroma > 25 <= 0.50%`), zero tiling seams, and zero rainbow beacon cores.
3. **Honest Metadata & Language**: Report exact `native_px` (`4800×4800`), output `size` (`1600×1600`), exact `fov` (`263.9″ × 263.9″ (4.4′)`), exact skycell center WCS coordinates, and exact per-filter visit/exposure sums. Do **not** use `"unseen"` or `"discovery"` wording in titles or captions.
4. **Gallery Routing & Synced Counts**: Tag and route every Program 1400 (`035m06…`) plate into the dedicated **`XMM-LSS`** location card (never buried inside `Deep Fields` or `Other`). Keep `<title>`, meta descriptions, global audit badge, Roman tab/portal counters, and Roman intro plate range (`R-07–R-NNNN`) synced to the exact live plate sum.
