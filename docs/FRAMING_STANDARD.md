# IRIS Framing & Cropping Standard (v1.0)

Companion to `docs/MUSEUM_QUALITY_STANDARD.md`. Applies to all **new** and **re-mastered** Hubble, JWST, Roman WFI, and Chandra plates in `mjsechrest2/iris-jwst-gallery`.

## Why This Exists

An audit of recent Hubble Archive waves (`H-181..H-193`) showed that several plates were cropped down to `260×260`–`590×590` native pixels and Lanczos-upscaled **2.0×–4.6×** to `1200×1200`, while metadata still reported `1200×1200`. Tight crops flatten spatial context, clip faint outer tidal tails and halos, magnify interpolation softness, and turn grand mergers into claustrophobic stamps.

Presentation-grade astronomical imaging (Rector, Levay, Frattare, English & Pu'uohau-Pummill, *AJ* 133:598–611, 2007) treats **orientation and framing** as a deliberate compositional stage after calibration, scaling, and defect cleaning—using visual grammar and breathing room to convey scale, motion, and context while preserving native data integrity.

## 1. Hard Numeric Framing Floors

Enforced programmatically by `scripts/framing_pipeline.py`:

| Metric | Hard Floor | Target / Preferred | Rationale |
| --- | --- | --- | --- |
| Native Crop Size | `>= 800 px` (long side) | `>= 900–1600 px` | Never upscale tiny postage-stamp cutouts |
| Upscale Ratio | `<= 1.50×` | `<= 1.00×` (1:1 or downsampled) | Preserves native PSF sharpness; avoids soft Lanczos bloat |
| Subject Fill Fraction | `20%–75%` linear span | `35%–60%` linear span | Keeps hero dominant while giving generous context |
| Edge Breathing Margin | `>= 8%` per side | `20%–32.5%` per side | Prevents clipping tidal plumes, bow shocks, and halos |
| Chip-Gap / Defect Overlap | `<= 2.0%` of frame (`0%` over hero) | `0.0%` | Prefer shifting or wider context over zooming in |
| Aspect Ratio | Match morphology | `1:1`, `4:3`, `3:2`, or `16:10` | Don't force sweeping bridges or jets into tight squares |

## 2. Compositional Guidelines

1. **Negative Space Is Context, Not Waste.** Aim for **35–60% linear subject fill** (roughly 20–32% obsidian sky margin on each side). For interacting galaxies and planetary nebulae, include adjacent background galaxies and faint outer shells so the viewer feels the true scale.
2. **Asymmetric Offset (Rule of Thirds / Leading Lines).** For symmetric planetary nebulae and face-on spirals, center the subject. For **asymmetric mergers, tidal tails, comets, or bipolar jets**, offset the bright core toward a thirds intersection opposite the plume direction so the faint outflow travels across the frame and breathes naturally.
3. **Shift Before Shrinking for Defects.** If a chip gap, detector edge, or foreground star bleed sits inside the frame, shift the crop window minimally (up to ~22% of frame width) while **keeping full native width/height**. Only reject a frame if a gap or bleed slices directly across the hero structure and cannot be healed or shifted away.
4. **Honest Resolution Metadata.** Output `size` alone is misleading when upscaled. New/re-mastered plates should record both display dimensions and source framing provenance when available:
   - `native_px`: e.g. `"960×960"` (pre-resize native detector cutout)
   - `upscale_factor`: e.g. `1.25` (rounded to 2 decimals)
   - `fov_arcsec`: e.g. `"48.0×48.0"` (computed from WCS pixel scale)
   - `aspect_ratio`: e.g. `"1:1"` or `"3:2"`
5. **Multi-Scale Pairing (Wide + Detail).** When a dramatic compact core (`< 400 px` native) sits inside a rich wider field (`>= 1200 px`), do **not** blow the tiny core up to `1200×1200` as the sole plate. Frame the wide context shot natively as the hero plate, and optionally pair a crisp 1:1 native-scale detail crop for inspection.

## 3. Standard Pipeline Usage

```python
from scripts.framing_pipeline import (
    measure_subject_bbox,
    compute_optimal_crop,
    auto_shift_for_defects,
    validate_framing_qc,
)

subject = measure_subject_bbox(luma_arr, sigma=3.5)
crop = compute_optimal_crop(
    luma_arr.shape,
    subject,
    out_long_side=1200,
    min_native_px=900,
    target_fill=0.45,
    max_upscale=1.50,
    aspect="auto",
)
crop = auto_shift_for_defects(crop, luma_arr.shape, avoid_mask=defect_mask)
qc = validate_framing_qc(crop, out_size=(1200, 1200), avoid_mask=defect_mask)
assert qc["verdict"] != "FAIL", qc
```

## 4. Verification Command

```bash
python3 scripts/framing_pipeline.py selftest
```
