# OURANOS · IRIS Anti-Striping Standard (`jwst_destripe_qc.py`)

**Effective:** 2026-12-31  
**Calibration:** Plate 1079 (`SPT-CL J2325-4111`, **PASS** gold standard) vs. Plate 1080 (`MACS J2214.9-1359`, **BLOCK** — faint horizontal blue `1/f` + vertical red/luminance striping caught on visual review).

## Why Global Sky Spread Missed Plate 1080
Zero-mean alternating `1/f` readout bands cancel out in whole-frame medians (`bg_spread = 2.00`, `hf_chroma = 2.24`). Plate 1080 exhibited:
- **Horizontal blue striping:** `bg_row_hp_rms = 0.890` (vs. `0.277` on 1079, **3.2× worse**), `bg_row_p2p = 4.648`, `fft_b_horiz_ratio = 2.060`
- **Vertical red/luminance striping:** `rg_col_hp_rms = 0.450` (vs. `0.153`, **2.9× worse**), `lum_col_drms = 0.803` (vs. `0.381`, **2.1× worse**)
- **Elevated sky high-pass grain:** `dir_hp_b = 4.466` (vs. `2.021`, **2.2× worse**)

## Mandatory Two-Stage Enforcement
1. **Pre-export (`destripe_multi_angle`):** Run source-masked, sigma-clipped row + column + overlapping-block `1/f` destriping (plus automatic off-axis rotated residual check) on **every individual NIRCam/MIRI filter BEFORE** linked-luminance `arcsinh` stretch.
2. **Post-export hard gate (`audit_jpeg_striping`):** Measure strictly on the **FINAL saved JPEG bytes**. Any single violation **BLOCKS** staging/publishing:

| Gate Metric | Hard Max | Plate 1079 | Plate 1080 |
|---|---|---|---|
| `lum_row_hp_rms` / `lum_col_hp_rms` | `0.72` | `0.533 / 0.626` | `0.436 / 0.922` (FAIL) |
| `lum_row_drms` / `lum_col_drms` | `0.55` | `0.376 / 0.381` | `0.374 / 0.803` (FAIL) |
| `lum_row_p2p` / `lum_col_p2p` | `4.20` | `3.302 / 3.824` | `2.245 / 5.298` (FAIL) |
| `rg_row_hp_rms` / `rg_col_hp_rms` | `0.30` | `0.130 / 0.153` | `0.125 / 0.450` (FAIL) |
| `bg_row_hp_rms` / `bg_col_hp_rms` | `0.48` | `0.277 / 0.342` | `0.890 / 0.718` (FAIL) |
| `bg_row_p2p` / `bg_col_p2p` | `2.80` | `2.066 / 2.328` | `4.648 / 3.804` (FAIL) |
| `bg_row_drms` / `bg_col_drms` | `0.36` | `0.215 / 0.237` | `0.562 / 0.618` (FAIL) |
| `dir_hp_lum` / `dir_hp_b` | `2.50 / 3.00` | `1.680 / 2.021` | `3.350 / 4.466` (FAIL) |
| `fft_b_horiz_ratio` / `fft_b_vert_ratio` | `1.88` | `1.724 / 1.563` | `2.060 / 1.736` (FAIL) |
| `max_angle_hp_rms` (15° sweep) | `0.80` | `0.745` | `0.943` (FAIL) |
| `med_tile_hp_rms` (200×200 sky) | `0.45` | `0.427` | `1.147` (FAIL) |
| `med_sky` / `bg_spread` / `hf_chroma` / `clip_pct` | `26 / 3 / 8 / 1.0%` | `10.02 / 0 / 0 / 0.304%` | `10.87 / 2 / 2.24 / 0.861%` |

## CLI Usage
```bash
python3 scripts/jwst_destripe_qc.py check images/plate_XXXX.jpg
python3 -m unittest scripts/test_jwst_destripe_qc.py
```
