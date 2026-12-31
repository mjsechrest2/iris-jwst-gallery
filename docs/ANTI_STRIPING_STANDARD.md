# OURANOS · IRIS Anti-Striping & Museum Reduction Standard

**Effective:** 2026-12-31  
**Pipeline Modules:** `scripts/jwst_l2_destripe_drizzle.py` (upstream L2) · `scripts/jwst_destripe_qc.py` (28-metric post-export hard gate)

## Mandatory Museum Gold Standard: Upstream Level-2 (`_cal.fits`) Native-Axis `1/f` Destriping Before Drizzle
Post-drizzle Level-3 (`_i2d.fits`) mosaics have already rotated the detector readout axes relative to sky North, smearing `1/f` banding across oblique angles where simple row/column subtraction cannot remove it cleanly. For all museum showcase JWST plates:

1. **Fetch public MAST Level-2b `_cal.fits` exposures** (complete native unrotated 2048×2048 `SCI` + `DQ` detector frames; filter overlapping footprints via WCS headers first).
2. **Destripe in the NATIVE unrotated detector readout frame** (`destripe_native_nircam_cal`) **before any WCS rotation or drizzle**:
   - Mask bad/saturated/dead/hot pixels via the `DQ` extension (`DO_NOT_USE | SATURATED | DEAD | HOT`) and exclude 4-px NIRCam reference borders.
   - Equalize per-amplifier bias pedestals (4×512 px native readout amplifiers) using source-masked, sigma-clipped sky medians.
   - Subtract iterative source-masked full-row (fast-readout `1/f`) and full-column (slow-readout drift) medians.
   - Retain `DQ_JUMP_DET` pixels for multi-exposure sigma-clipping (prevents green/magenta BCG-halo snowball dropouts), and smoothly inpaint any zero-coverage bad-pixel holes.
3. **Custom drizzle / resample onto a common north-up tangent WCS grid** with per-pixel sigma-clipped outlier/cosmic-ray rejection across dithered exposures.
4. **Master cleanly:** self-calibrated warm-gold elliptical white balance, linked-luminance `arcsinh` stretch with soft highlight rolloff (`clip_pct <= 1.0%`), neutral velvet-obsidian sky, zero color cast.
5. **Enforce the 28-metric post-export JPEG hard gate** (`audit_jpeg_striping`) on the **FINAL saved JPEG bytes**, stage to Google Drive (`IRIS_JWST_Staging`), and **individually inspect every final JPEG at full `1200×1200` resolution** before pushing.
6. **Clean up immediately:** delete all temporary `/tmp` FITS/staging files after export.

## Hard Post-Export Gate Thresholds (Calibrated on Plate 1079 PASS vs. Purged MACS J2214.9-1359 BLOCK)

| Gate Metric | Hard Max | Old L3 Plate 1079 | Purged L3 1080 (`MACS J2214`) | L2 `A521` (80 `_cal.fits`) |
|---|---|---|---|---|
| `lum_row_hp_rms` / `lum_col_hp_rms` | `0.72` | `0.533 / 0.626` | `0.436 / 0.922` (FAIL) | **`0.395 / 0.340`** |
| `lum_row_drms` / `lum_col_drms` | `0.55` | `0.376 / 0.381` | `0.374 / 0.803` (FAIL) | **`0.356 / 0.349`** |
| `lum_row_p2p` / `lum_col_p2p` | `4.20` | `3.302 / 3.824` | `2.245 / 5.298` (FAIL) | **`2.089 / 1.771`** |
| `rg_row_hp_rms` / `rg_col_hp_rms` | `0.30` | `0.130 / 0.153` | `0.125 / 0.450` (FAIL) | **`0.000 / 0.000`** |
| `bg_row_hp_rms` / `bg_col_hp_rms` | `0.48` | `0.277 / 0.342` | `0.890 / 0.718` (FAIL) | **`0.000 / 0.000`** |
| `bg_row_p2p` / `bg_col_p2p` | `2.80` | `2.066 / 2.328` | `4.648 / 3.804` (FAIL) | **`0.000 / 0.000`** |
| `bg_row_drms` / `bg_col_drms` | `0.36` | `0.215 / 0.237` | `0.562 / 0.618` (FAIL) | **`0.000 / 0.000`** |
| `dir_hp_lum` / `dir_hp_b` | `2.50 / 3.00` | `1.680 / 2.021` | `3.350 / 4.466` (FAIL) | **`1.995 / 2.553`** |
| `fft_lum_horiz_ratio` / `fft_b_horiz_ratio` | `1.85 / 1.88` | `1.578 / 1.724` | `1.625 / 2.060` (FAIL) | **`1.067 / 1.025`** |
| `max_angle_hp_rms` (15° sweep) | `0.80` | `0.745` | `0.943` (FAIL) | **`0.405`** |
| `med_tile_hp_rms` (200×200 sky) | `0.45` | `0.427` | `1.147` (FAIL) | **`0.000`** |
| `med_sky` / `bg_spread` / `hf_chroma` / `clip_pct` | `26 / 3 / 8 / 1.0%` | `10.02 / 0 / 0 / 0.304%` | `10.87 / 2 / 2.24 / 0.861%` | **`11.0 / 0 / 0 / 0.630%`** |

## CLI Usage
```bash
# Run upstream L2 _cal.fits native-axis 1/f destriping + custom drizzle
python3 scripts/jwst_l2_destripe_drizzle.py \
    --manifest hero_l2_manifest.json --target A521 \
    --out-jpg out/a521_l2.jpg --out-thumb out/a521_l2_thumb.jpg

# Run 28-metric post-export JPEG anti-striping hard gate
python3 scripts/jwst_destripe_qc.py check images/plate_XXXX.jpg
python3 -m unittest scripts/test_jwst_destripe_qc.py
```
