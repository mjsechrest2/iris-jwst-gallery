"""
OURANOS · IRIS — Chandra X-Ray Observatory Museum Mastering Pipeline
===================================================================
Processes real NASA/CXC/SAO multi-wavelength layers into:
  1. Obsidian HDR museum-grade composite plates (chandra/img/*_museum.jpg)
  2. Web-optimized co-registered interactive layers (chandra/layers/*_<role>.jpg)
  3. Gallery thumbnails (chandra/thumbs/*_thumb.jpg)
  4. Hero portal triptych (assets/portal_chandra.jpg, 1200x600)
  5. Verified provenance catalog (chandra_plates.json)

Zero synthetic astronomy: every photon and filament originates from public
NASA/CXC/SAO, ESA/Webb, NASA/ESA/STScI, XMM-Newton, Spitzer, WISE, VLA,
MeerKAT, Pan-STARRS, and attributed astrophotography layers.
"""

from __future__ import annotations
import json
import math
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

Image.MAX_IMAGE_PIXELS = None

RAW_DIR = Path(r"C:\Users\gayai\.gemini\antigravity\brain\15b7a8e8-8c75-4557-b69b-4a59d0d23692\scratch\chandra_raw")
REPO_DIR = Path(r"C:\Users\gayai\.gemini\antigravity\scratch\iris-jwst-gallery")
OUT_IMG = REPO_DIR / "chandra" / "img"
OUT_LAYERS = REPO_DIR / "chandra" / "layers"
OUT_THUMBS = REPO_DIR / "chandra" / "thumbs"
for d in (OUT_IMG, OUT_LAYERS, OUT_THUMBS):
    d.mkdir(parents=True, exist_ok=True)


def pick_best(tdir: Path, stem: str) -> Path | None:
    """Prefer full-res .tif over .jpg if present."""
    for ext in (".tif", ".tiff", ".png", ".jpg", ".jpeg"):
        p = tdir / f"{stem}{ext}"
        if p.exists() and p.stat().st_size > 1000:
            return p
    return None


def load_rgb(path: Path, max_dim: int = 1600) -> np.ndarray:
    im = Image.open(path).convert("RGB")
    w, h = im.size
    if max(w, h) > max_dim:
        scale = max_dim / max(w, h)
        im = im.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), Image.Resampling.LANCZOS)
    return np.asarray(im, dtype=np.float32) / 255.0


def match_size(arr: np.ndarray, h: int, w: int) -> np.ndarray:
    if arr.shape[0] == h and arr.shape[1] == w:
        return arr
    im = Image.fromarray(np.clip(arr * 255.0, 0, 255).astype(np.uint8))
    im = im.resize((w, h), Image.Resampling.LANCZOS)
    return np.asarray(im, dtype=np.float32) / 255.0


def save_jpg(arr: np.ndarray, path: Path, quality: int = 91) -> tuple[int, int]:
    u8 = np.clip(arr * 255.0 + 0.5, 0, 255).astype(np.uint8)
    im = Image.fromarray(u8, mode="RGB")
    im.save(path, format="JPEG", quality=quality, optimize=True, progressive=True)
    return im.size


def make_thumb(arr: np.ndarray, path: Path, max_dim: int = 720) -> None:
    u8 = np.clip(arr * 255.0 + 0.5, 0, 255).astype(np.uint8)
    im = Image.fromarray(u8, mode="RGB")
    im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    im.save(path, format="JPEG", quality=86, optimize=True, progressive=True)


def srgb_luma(rgb: np.ndarray) -> np.ndarray:
    return 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]


def soft_scurve(x: np.ndarray, strength: float = 0.25) -> np.ndarray:
    """Subtle museum S-curve keeping blacks velvety and highlights unclipped."""
    x = np.clip(x, 0.0, 1.0)
    s = x * x * (3.0 - 2.0 * x)
    return np.clip(x * (1.0 - strength) + s * strength, 0.0, 1.0)


def neutralize_obsidian_sky(rgb: np.ndarray, bg_pct: float = 8.0, pull: float = 0.88, floor: float = 0.012) -> np.ndarray:
    """Remove muddy color cast from low-luminance sky background while protecting nebula."""
    h, w, _ = rgb.shape
    lum = srgb_luma(rgb)
    # Robust dark sky baseline per channel from the darkest sky pixels
    thresh = np.percentile(lum, min(25.0, bg_pct * 2.2))
    mask = lum <= max(thresh, 0.08)
    if mask.sum() < 100:
        return rgb
    sky = np.median(rgb[mask], axis=0)
    sky_target = np.array([floor * 0.75, floor * 0.90, floor * 1.35], dtype=np.float32)  # rich obsidian-indigo
    # Smoothly weight sky subtraction toward dark areas
    w_bg = np.clip(1.0 - (lum / max(thresh * 2.4, 0.14)), 0.0, 1.0) ** 1.6
    out = rgb - (sky - sky_target)[None, None, :] * (w_bg[..., None] * pull)
    return np.clip(out, 0.0, 1.0)


def enhance_microstructure(rgb: np.ndarray, fine_amt: float = 0.42, mid_amt: float = 0.22,
                           fine_sigma: float = 1.4, mid_sigma: float = 6.5) -> np.ndarray:
    """Luminance-only multi-scale local contrast sharpening (zero color fringing)."""
    lum = srgb_luma(rgb)
    b1 = ndimage.gaussian_filter(lum, sigma=fine_sigma)
    b2 = ndimage.gaussian_filter(lum, sigma=mid_sigma)
    # Suppress sharpening in pure noise floor
    gate = np.clip((lum - 0.03) / 0.18, 0.0, 1.0)
    detail = fine_amt * (lum - b1) + mid_amt * (b1 - b2)
    lum_new = np.clip(lum + detail * gate, 0.0, 1.0)
    ratio = np.where(lum > 1e-4, lum_new / np.maximum(lum, 1e-4), 1.0)
    ratio = np.clip(ratio, 0.55, 1.65)
    return np.clip(rgb * ratio[..., None], 0.0, 1.0)


def apply_vignette(rgb: np.ndarray, strength: float = 0.22, power: float = 2.4) -> np.ndarray:
    h, w, _ = rgb.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    ny = (yy - h * 0.5) / (h * 0.5)
    nx = (xx - w * 0.5) / (w * 0.5)
    r = np.sqrt(nx * nx + ny * ny) / 1.42
    v = 1.0 - strength * (np.clip(r, 0.0, 1.0) ** power)
    return np.clip(rgb * v[..., None], 0.0, 1.0)


def boost_saturation(rgb: np.ndarray, factor: float = 1.18) -> np.ndarray:
    lum = srgb_luma(rgb)[..., None]
    return np.clip(lum + (rgb - lum) * factor, 0.0, 1.0)


def grade_ngc2264_blue_spruce(opt: np.ndarray) -> np.ndarray:
    """
    Transform the raw Dec 2026 NGC 2264 optical image (which has a muddy brown-red
    upper-left cast and garish chartreuse greens) into a museum-grade velvet
    blue-spruce & emerald-pine heirloom with delicate champagne ionization rims.
    """
    h, w, _ = opt.shape
    # Step 1: Neutralize regional muddy brown-red gradient at top & heavy blue wash bottom-left
    blur_bg = ndimage.gaussian_filter(opt, sigma=(h * 0.09, w * 0.09, 0.0))
    lum = srgb_luma(opt)
    # Estimate smooth background cast in darkest regions
    neb_mask = np.clip((lum - 0.14) / 0.28, 0.0, 1.0)
    # Smoothly subtract low-frequency red-brown cast stronger in upper third
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    top_weight = np.clip(1.0 - yy * 1.45, 0.0, 1.0) ** 1.1
    red_excess = np.maximum(0.0, blur_bg[..., 0] - np.minimum(blur_bg[..., 1], blur_bg[..., 2]) * 1.05)
    clean = opt.copy()
    clean[..., 0] -= red_excess * (0.72 * (1.0 - neb_mask * 0.65) + 0.22 * top_weight)
    clean = np.clip(clean, 0.0, 1.0)

    # Global obsidian sky lift/neutralize
    clean = neutralize_obsidian_sky(clean, bg_pct=10.0, pull=0.90, floor=0.014)

    # Step 2: Shift neon yellow-green toward aristocratic royal spruce & frosted cyan-teal
    r, g, b = clean[..., 0], clean[..., 1], clean[..., 2]
    # Preserve warm rim highlights where luminance is bright on sharp ionization edges
    lum_c = srgb_luma(clean)
    b_fine = ndimage.gaussian_filter(lum_c, sigma=2.5)
    edge = np.clip((lum_c - b_fine) * 4.2 + (lum_c - 0.50) * 0.85, 0.0, 1.0)

    # Rich color matrix: deepen forest emerald, lift frosted blue-silver pine needles,
    # add subtle champagne-gold glint strictly on sharp glowing ionization ridges (Cone/Fox Fur)
    nr = r * 0.44 + g * 0.16 + b * 0.06 + edge * g * 0.46
    ng = g * 0.86 + b * 0.18 + r * 0.05
    nb = b * 1.18 + g * 0.29 + np.clip(lum_c - 0.18, 0.0, 1.0) * 0.10
    graded = np.stack([nr, ng, nb], axis=-1)
    graded = np.clip(graded, 0.0, 1.0)

    # Step 3: Multi-scale filament engraving (Cone Nebula + Fox Fur feathers!)
    graded = enhance_microstructure(graded, fine_amt=0.58, mid_amt=0.34, fine_sigma=1.25, mid_sigma=7.5)

    # Step 4: Velvety tone curve keeping dark space genuinely black (#03060c)
    graded = np.power(np.clip(graded, 0.0, 1.0), 1.08)
    graded = soft_scurve(graded, strength=0.34)
    graded = boost_saturation(graded, 1.14)
    graded = apply_vignette(graded, strength=0.28, power=2.2)
    return graded


def sculpt_xray_jewels(xray: np.ndarray, boost: float = 1.35, halo_amt: float = 0.55,
                       wide_bloom: float = 0.24, spikes: int = 20, spike_len: int = 34,
                       spike_amt: float = 0.52) -> np.ndarray:
    """
    Transform Chandra X-ray point-source renders from flat neon dots into
    luminous gemstone ornaments with crisp white-hot cores, chromatic Airy halos,
    and ultra-delicate museum 4-point diffraction sparkles on the brightest sources.
    """
    x = np.clip(xray, 0.0, 1.0)
    # Remove any faint JPEG black compression haze
    x = np.clip((x - 0.022) / 0.978, 0.0, 1.0)
    lum = srgb_luma(x)

    # Keep true photon-energy chromaticity intact while lifting jewel richness
    x_sat = boost_saturation(x, 1.28)
    core = np.clip(x_sat * boost, 0.0, 1.0)

    # Hot diamond-white centers strictly on real peak X-ray pixels
    hot = np.clip((lum - 0.52) / 0.42, 0.0, 1.0) ** 1.4
    core = np.clip(core + hot[..., None] * 0.58, 0.0, 1.0)

    # Dual-scale physical glow matching each star's own Chandra energy color
    tight_glow = ndimage.gaussian_filter(x_sat, sigma=(3.2, 3.2, 0.0))
    mid_glow = ndimage.gaussian_filter(x_sat, sigma=(10.5, 10.5, 0.0))
    wide_glow = ndimage.gaussian_filter(x_sat, sigma=(26.0, 26.0, 0.0))

    jewel = 1.0 - (1.0 - core) * (1.0 - np.clip(tight_glow * halo_amt * 1.4, 0.0, 1.0))
    jewel = np.clip(jewel + mid_glow * halo_amt * 0.85 + wide_glow * wide_bloom, 0.0, 1.0)

    # Delicate 4-point diffraction sparkles ONLY on the brightest real X-ray point sources
    if spikes > 0 and spike_amt > 0:
        h, w, _ = x.shape
        # Local maxima detection on slightly smoothed luma
        ls = ndimage.gaussian_filter(lum, sigma=1.1)
        loc_max = (ls == ndimage.maximum_filter(ls, size=25)) & (ls > 0.34)
        ys, xs = np.where(loc_max)
        if len(ys) > 0:
            vals = ls[ys, xs]
            order = np.argsort(vals)[::-1][:spikes]
            spike_layer = np.zeros_like(jewel)
            for idx in order:
                cy, cx = int(ys[idx]), int(xs[idx])
                v = float(vals[idx])
                # Sample star's real hue from a 3x3 window
                y0, y1 = max(0, cy - 2), min(h, cy + 3)
                x0, x1 = max(0, cx - 2), min(w, cx + 3)
                col = np.max(x_sat[y0:y1, x0:x1], axis=(0, 1))
                col = col * 0.68 + np.array([1.0, 1.0, 1.0], dtype=np.float32) * 0.32
                L = max(12, int(spike_len * (0.55 + 0.85 * v)))
                strength = spike_amt * (0.45 + 0.75 * v)
                # Diagonal subtle cross (45°) or axial (0°/90°) — axial looks clean & classical
                for d in range(-L, L + 1):
                    t = abs(d) / max(1, L)
                    falloff = ((1.0 - t) ** 2.6) * strength
                    # Horizontal ray
                    px = cx + d
                    if 0 <= px < w:
                        spike_layer[cy, px] = np.maximum(spike_layer[cy, px], col * falloff)
                        if cy > 0: spike_layer[cy - 1, px] = np.maximum(spike_layer[cy - 1, px], col * falloff * 0.35)
                        if cy + 1 < h: spike_layer[cy + 1, px] = np.maximum(spike_layer[cy + 1, px], col * falloff * 0.35)
                    # Vertical ray
                    py = cy + d
                    if 0 <= py < h:
                        spike_layer[py, cx] = np.maximum(spike_layer[py, cx], col * falloff)
                        if cx > 0: spike_layer[py, cx - 1] = np.maximum(spike_layer[py, cx - 1], col * falloff * 0.35)
                        if cx + 1 < w: spike_layer[py, cx + 1] = np.maximum(spike_layer[py, cx + 1], col * falloff * 0.35)
            spike_layer = ndimage.gaussian_filter(spike_layer, sigma=(0.75, 0.75, 0.0))
            jewel = 1.0 - (1.0 - jewel) * (1.0 - np.clip(spike_layer, 0.0, 1.0))

    return np.clip(jewel, 0.0, 1.0)


def screen_blend(base: np.ndarray, top: np.ndarray, opacity: float = 1.0) -> np.ndarray:
    t = np.clip(top * opacity, 0.0, 1.0)
    return 1.0 - (1.0 - np.clip(base, 0.0, 1.0)) * (1.0 - t)


def add_blend(base: np.ndarray, top: np.ndarray, opacity: float = 1.0) -> np.ndarray:
    return np.clip(base + top * opacity, 0.0, 1.0)


def master_generic_base(rgb: np.ndarray, sat: float = 1.12, micro: float = 0.36, bg_pull: float = 0.85, vignette: float = 0.22) -> np.ndarray:
    out = neutralize_obsidian_sky(rgb, bg_pct=8.0, pull=bg_pull, floor=0.011)
    out = enhance_microstructure(out, fine_amt=micro, mid_amt=micro * 0.52)
    out = soft_scurve(out, strength=0.28)
    out = boost_saturation(out, sat)
    if vignette > 0:
        out = apply_vignette(out, strength=vignette, power=2.3)
    return np.clip(out, 0.0, 1.0)


def build_ngc2264_flagship() -> dict:
    """
    Master our crown-jewel museum edition of NGC 2264 ('Christmas Tree Cluster'):
    - Uses full-res Dec 16, 2026 3000x4450 optical + Chandra X-ray TIFs
    - Crafts a velvet obsidian blue-spruce master with gemstone-sculpted X-ray ornaments
    - Also exports clean co-registered optical, X-ray, and aligned warm-gold 2025 optical
      layers so visitors can sculpt their own museum plate live in the browser!
    """
    tdir = RAW_DIR / "ngc2264"
    opt_raw = load_rgb(tdir / "optical_2026.tif", max_dim=1800)
    xray_raw = load_rgb(tdir / "xray_2026.tif", max_dim=1800)
    h, w, _ = opt_raw.shape
    xray_raw = match_size(xray_raw, h, w)

    # Frame tightly around the tree spire -> base (keeping the Cone Nebula crown breathing room)
    # Trim very sparse bottom margin slightly for majestic portrait composition (~2:3.1)
    y_top, y_bot = 0, int(h * 0.94)
    opt_c = opt_raw[y_top:y_bot]
    xray_c = xray_raw[y_top:y_bot]
    hc, wc, _ = opt_c.shape

    # Mastered Blue Spruce optical layer
    opt_spruce = grade_ngc2264_blue_spruce(opt_c)

    # Also build a rich Warm Evergreen & Gold Dust variant from the 2026 optical itself
    # (100% pixel-aligned with zero resampling offset!)
    opt_gold_base = neutralize_obsidian_sky(opt_c, bg_pct=10.0, pull=0.88, floor=0.012)
    r, g, b = opt_gold_base[..., 0], opt_gold_base[..., 1], opt_gold_base[..., 2]
    lum_g = srgb_luma(opt_gold_base)
    opt_hearth = np.stack([
        np.clip(g * 0.92 + r * 0.52, 0, 1),
        np.clip(g * 0.72 + r * 0.22 + b * 0.14, 0, 1),
        np.clip(b * 0.62 + lum_g * 0.12, 0, 1),
    ], axis=-1)
    opt_hearth = enhance_microstructure(opt_hearth, fine_amt=0.48, mid_amt=0.28)
    opt_hearth = apply_vignette(soft_scurve(boost_saturation(opt_hearth, 1.12), 0.30), 0.28, 2.2)

    # Clean true X-ray layer (for live browser palette remapping / blending)
    xray_clean = np.clip((xray_c - 0.02) / 0.98, 0.0, 1.0)
    xray_clean = boost_saturation(xray_clean, 1.24)
    xray_jewel = sculpt_xray_jewels(xray_c, boost=1.26, halo_amt=0.48, wide_bloom=0.14,
                                      spikes=18, spike_len=34, spike_amt=0.48)

    # Slightly velvet-dim the optical directly behind the dense X-ray star core so ornaments pop in 3D
    xlum = srgb_luma(xray_jewel)
    opt_velvet = opt_spruce * (1.0 - np.clip(ndimage.gaussian_filter(xlum, sigma=5.0) * 0.22, 0.0, 0.22))[..., None]

    # Museum Crown Composite: Blue Spruce + subtle golden ionization warmth + Jewel X-ray stars
    museum = screen_blend(opt_velvet, xray_jewel, 1.0)
    museum = soft_scurve(museum, strength=0.14)

    # Save master plate + thumbnail + aligned interactive layers
    save_jpg(museum, OUT_IMG / "ch001_ngc2264_crown_museum.jpg", quality=92)
    make_thumb(museum, OUT_THUMBS / "ch001_ngc2264_crown_thumb.jpg", max_dim=720)
    save_jpg(opt_spruce, OUT_LAYERS / "ch001_ngc2264_optical.jpg", quality=90)
    save_jpg(opt_hearth, OUT_LAYERS / "ch001_ngc2264_gold.jpg", quality=88)
    save_jpg(xray_clean, OUT_LAYERS / "ch001_ngc2264_xray.jpg", quality=92)
    save_jpg(xray_jewel, OUT_LAYERS / "ch001_ngc2264_xray_jewel.jpg", quality=92)

    # Also build official NASA 2026 side-by-side comparison preview in scratch for QA
    comp_raw = load_rgb(tdir / "composite_2026.tif", max_dim=1800)[y_top:y_bot]
    save_jpg(comp_raw, RAW_DIR / "ngc2264" / "_compare_nasa_2026.jpg", quality=88)
    save_jpg(museum, RAW_DIR / "ngc2264" / "_compare_iris_2026.jpg", quality=90)

    # Save secondary heirloom edition (Golden Hearth + X-ray!)
    hearth_museum = screen_blend(opt_hearth * 0.96, xray_jewel, 1.0)
    hearth_museum = soft_scurve(hearth_museum, strength=0.14)
    save_jpg(hearth_museum, OUT_IMG / "ch001_ngc2264_hearth_museum.jpg", quality=91)

    return {
        "plate": "CH-001",
        "id": "ngc2264-crown",
        "name": "NGC 2264 — Christmas Tree Cluster (Museum Blue Spruce Super-Composite)",
        "short_name": "NGC 2264 · Christmas Tree",
        "target": "NGC 2264 (Cone & Fox Fur Nebulae)",
        "category": "Winter Festival",
        "tags": ["Winter Festival", "Nebulae"],
        "featured": True,
        "instrument": "Chandra ACIS + Ground Optical (B. Meincke)",
        "obs_ids": "2540, 2550, 9768, 9769, 13610, 13611, 14368, 14369",
        "exposure": "137 h 26 m Chandra ACIS (8 pointings)",
        "constellation": "Monoceros",
        "coords": "RA 06h 40m 52s · Dec +09° 52′ 37″",
        "distance": "≈2,500 ly",
        "scale": "≈77 arcmin (56 ly across)",
        "wavelengths": "X-ray (0.5–7 keV, blue/cyan/violet/ruby) · Optical (Hα / [O III] / S II)",
        "release_date": "2026-12-16",
        "size": f"{wc}×{hc} px (Obsidian HDR Master)",
        "note": "Re-mastered from NASA/CXC/SAO's uncompressed 3000×4450 Dec 16, 2026 Blue Spruce TIF layers. Neutralizes the red-brown upper-left sky cast into deep obsidian indigo, engraves the Cone Nebula spire & Fox Fur filaments with multi-scale luminance contrast, and sculpts every real 1–5 Myr Chandra X-ray young star into a jewel-core Airy glow with subtle optical sparkle — plus a co-registered Golden Hearth optical layer for live blending.",
        "credit": "X-ray: NASA/CXC/SAO; Optical: Bob Meincke · Re-mastered by OURANOS IRIS",
        "source_url": "https://chandra.harvard.edu/photo/2026/winter/",
        "img": "chandra/img/ch001_ngc2264_crown_museum.jpg",
        "thumb": "chandra/thumbs/ch001_ngc2264_crown_thumb.jpg",
        "aspect": f"{wc} / {hc}",
        "layers": [
            {"id": "opt", "label": "Blue Spruce Optical", "band": "Optical", "src": "chandra/layers/ch001_ngc2264_optical.jpg", "defaultOpacity": 1.0, "defaultOn": True, "blend": "normal", "color": "#38bdf8"},
            {"id": "gold", "label": "Golden Hearth Dust (Alt)", "band": "Optical-Warm", "src": "chandra/layers/ch001_ngc2264_gold.jpg", "defaultOpacity": 0.0, "defaultOn": False, "blend": "screen", "color": "#fbbf24"},
            {"id": "xray", "label": "Chandra X-Ray Young Stars", "band": "X-Ray", "src": "chandra/layers/ch001_ngc2264_xray_jewel.jpg", "defaultOpacity": 1.0, "defaultOn": True, "blend": "screen", "isXray": True, "color": "#c084fc"},
        ],
        "presets": [
            {"name": "Museum Crown", "layers": {"opt": 1.0, "gold": 0.0, "xray": 1.0}, "palette": "original", "glow": 0.25, "stretch": 1.0, "dim": 0.0, "blend": "screen"},
            {"name": "Golden Heirloom", "layers": {"opt": 0.18, "gold": 1.0, "xray": 1.0}, "palette": "gold", "glow": 0.35, "stretch": 1.1, "dim": 0.05, "blend": "screen"},
            {"name": "Emerald & Ruby", "layers": {"opt": 0.95, "gold": 0.0, "xray": 1.0}, "palette": "holiday", "glow": 0.40, "stretch": 1.15, "dim": 0.08, "blend": "lighter"},
            {"name": "Obsidian X-Ray Jewels", "layers": {"opt": 0.22, "gold": 0.0, "xray": 1.0}, "palette": "diamond", "glow": 0.50, "stretch": 1.25, "dim": 0.35, "blend": "screen"},
            {"name": "Velvet Spruce Only", "layers": {"opt": 1.0, "gold": 0.0, "xray": 0.0}, "palette": "original", "glow": 0.0, "stretch": 1.0, "dim": 0.0, "blend": "normal"},
        ],
    }


def build_generic_plate(cfg: dict) -> dict | None:
    tdir = RAW_DIR / cfg["raw_dir"]
    # Load primary base layer first (sets resolution)
    base_spec = cfg["layer_specs"][0]
    base_path = pick_best(tdir, base_spec["stem"])
    if not base_path:
        print(f"MISSING base {cfg['plate']} -> {tdir}/{base_spec['stem']}")
        return None
    max_dim = cfg.get("max_dim", 1500)
    base_raw = load_rgb(base_path, max_dim=max_dim)
    h, w, _ = base_raw.shape

    processed = {}
    layers_meta = []
    museum = None
    for spec in cfg["layer_specs"]:
        p = pick_best(tdir, spec["stem"])
        if not p:
            continue
        arr = match_size(load_rgb(p, max_dim=max_dim), h, w)
        if spec.get("isXray"):
            clean = np.clip((arr - 0.022) / 0.978, 0.0, 1.0)
            clean = boost_saturation(clean, 1.22)
            jewel = sculpt_xray_jewels(
                arr,
                boost=spec.get("boost", 1.32),
                halo_amt=spec.get("halo", 0.45),
                wide_bloom=spec.get("bloom", 0.18),
                spikes=spec.get("spikes", 8),
                spike_len=spec.get("spike_len", 22),
                spike_amt=spec.get("spike_amt", 0.32),
            )
            out_path = OUT_LAYERS / f"{cfg['slug']}_{spec['id']}.jpg"
            save_jpg(jewel, out_path, quality=90)
            processed[spec["id"]] = jewel
        else:
            graded = master_generic_base(
                arr,
                sat=spec.get("sat", 1.12),
                micro=spec.get("micro", 0.34),
                bg_pull=spec.get("bg_pull", 0.85),
                vignette=spec.get("vignette", 0.18),
            )
            out_path = OUT_LAYERS / f"{cfg['slug']}_{spec['id']}.jpg"
            save_jpg(graded, out_path, quality=89)
            processed[spec["id"]] = graded

        layers_meta.append({
            "id": spec["id"],
            "label": spec["label"],
            "band": spec["band"],
            "src": f"chandra/layers/{cfg['slug']}_{spec['id']}.jpg",
            "defaultOpacity": spec.get("defaultOpacity", 1.0),
            "defaultOn": spec.get("defaultOn", True),
            "blend": spec.get("blend", "screen" if spec.get("isXray") else "normal"),
            "isXray": bool(spec.get("isXray", False)),
            "color": spec.get("color", "#67e8f9"),
        })

    if not layers_meta:
        return None

    # Build museum composite from default-on layers
    museum = np.zeros((h, w, 3), dtype=np.float32)
    for lm in layers_meta:
        if not lm["defaultOn"]:
            continue
        lay = processed[lm["id"]]
        op = lm["defaultOpacity"]
        if lm["blend"] == "normal" and np.max(museum) < 1e-4:
            museum = np.clip(lay * op, 0.0, 1.0)
        elif lm["blend"] == "add":
            museum = add_blend(museum, lay, op)
        else:
            museum = screen_blend(museum, lay, op)

    museum = soft_scurve(museum, strength=0.14)
    img_rel = f"chandra/img/{cfg['slug']}_museum.jpg"
    thumb_rel = f"chandra/thumbs/{cfg['slug']}_thumb.jpg"
    save_jpg(museum, REPO_DIR / img_rel, quality=90)
    make_thumb(museum, REPO_DIR / thumb_rel, max_dim=700)

    # Auto-build sensible presets
    ids = [l["id"] for l in layers_meta]
    xid = next((l["id"] for l in layers_meta if l["isXray"]), None)
    non_x = [l["id"] for l in layers_meta if not l["isXray"]]
    presets = [
        {"name": "Museum Composite", "layers": {l["id"]: (l["defaultOpacity"] if l["defaultOn"] else 0.0) for l in layers_meta}, "palette": "original", "glow": 0.18, "stretch": 1.0, "dim": 0.0, "blend": "screen"},
    ]
    if xid and non_x:
        presets.append({"name": "Pure X-Ray", "layers": {k: (1.0 if k == xid else 0.10) for k in ids}, "palette": "original", "glow": 0.30, "stretch": 1.15, "dim": 0.25, "blend": "screen"})
        presets.append({"name": "Deep Violet Surge", "layers": {k: (1.0 if k == xid else 0.85) for k in ids}, "palette": "violet", "glow": 0.42, "stretch": 1.2, "dim": 0.18, "blend": "screen"})
        presets.append({"name": "Electric Diamond", "layers": {k: (1.0 if k == xid else 0.90) for k in ids}, "palette": "diamond", "glow": 0.38, "stretch": 1.2, "dim": 0.12, "blend": "lighter"})
        presets.append({"name": f"{layers_meta[0]['band']} Only", "layers": {k: (1.0 if k == non_x[0] else 0.0) for k in ids}, "palette": "original", "glow": 0.0, "stretch": 1.0, "dim": 0.0, "blend": "normal"})

    return {
        "plate": cfg["plate"],
        "id": cfg["slug"],
        "name": cfg["name"],
        "short_name": cfg["short_name"],
        "target": cfg["target"],
        "category": cfg["category"],
        "tags": cfg["tags"],
        "featured": cfg.get("featured", False),
        "instrument": cfg["instrument"],
        "obs_ids": cfg.get("obs_ids", "Archival Chandra ACIS"),
        "exposure": cfg["exposure"],
        "constellation": cfg["constellation"],
        "coords": cfg["coords"],
        "distance": cfg["distance"],
        "scale": cfg["scale"],
        "wavelengths": cfg["wavelengths"],
        "release_date": cfg["release_date"],
        "size": f"{w}×{h} px (Obsidian HDR Master)",
        "note": cfg["note"],
        "credit": cfg["credit"],
        "source_url": cfg["source_url"],
        "img": img_rel,
        "thumb": thumb_rel,
        "aspect": f"{w} / {h}",
        "layers": layers_meta,
        "presets": presets,
    }


def build_portal_hero() -> None:
    """
    Build assets/portal_chandra.jpg (1200x600) matching IRIS's signature
    diagonal hairline triptych motif:
      Left   : Orion A 'Icicles' (JWST + Chandra/XMM)
      Center : NGC 2264 'Christmas Tree Cluster' (Museum Blue Spruce Super-Composite)
      Right  : Tarantula Nebula (or Cas A / Sh2-106 Snow Angel)
    """
    W, H = 1200, 600
    left_im = Image.open(OUT_IMG / "ch003_oriona_museum.jpg").convert("RGB")
    mid_im = Image.open(OUT_IMG / "ch001_ngc2264_crown_museum.jpg").convert("RGB")
    right_im = Image.open(OUT_IMG / "ch007_casa_museum.jpg").convert("RGB") if (OUT_IMG / "ch007_casa_museum.jpg").exists() else Image.open(OUT_IMG / "ch005_sh2106_museum.jpg").convert("RGB")

    def cover_crop(im: Image.Image, tw: int, th: int, fy: float = 0.5, fx: float = 0.5) -> Image.Image:
        sw, sh = im.size
        s = max(tw / sw, th / sh)
        nw, nh = int(round(sw * s)), int(round(sh * s))
        r = im.resize((nw, nh), Image.Resampling.LANCZOS)
        x0 = int(round((nw - tw) * fx))
        y0 = int(round((nh - th) * fy))
        return r.crop((x0, y0, x0 + tw, y0 + th))

    p_left = cover_crop(left_im, 520, H, fy=0.48, fx=0.52)
    p_mid = cover_crop(mid_im, 520, H, fy=0.28, fx=0.50)   # Show Cone crown + glittering upper tree!
    p_right = cover_crop(right_im, 520, H, fy=0.50, fx=0.50)

    canvas = Image.new("RGB", (W, H), (4, 6, 10))
    # Slanted polygon masks matching portal_jwst/roman/hubble
    s = 26
    x1, x2 = 408, 796

    m_mid = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m_mid).polygon([(x1 + s, 0), (x2 + s, 0), (x2 - s, H), (x1 - s, H)], fill=255)
    m_right = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m_right).polygon([(x2 + s, 0), (W, 0), (W, H), (x2 - s, H)], fill=255)

    canvas.paste(p_left, (0, 0))
    canvas.paste(p_mid, (345, 0), m_mid.crop((345, 0, 345 + 520, H)))
    canvas.paste(p_right, (680, 0), m_right.crop((680, 0, 680 + 520, H)))

    # Crisp spectral X-ray cyan/violet hairline dividers matching sibling portals
    draw = ImageDraw.Draw(canvas)
    draw.line([(x1 + s, 0), (x1 - s, H)], fill=(103, 232, 249), width=2)
    draw.line([(x2 + s, 0), (x2 - s, H)], fill=(196, 181, 253), width=2)

    out = REPO_DIR / "assets" / "portal_chandra.jpg"
    canvas.save(out, format="JPEG", quality=92, optimize=True, progressive=True)
    print(f"OK portal hero: {out} ({canvas.size[0]}x{canvas.size[1]})")


CATALOG_SPECS = [
    {
        "plate": "CH-002", "slug": "ch002_ngc2264_heritage", "raw_dir": "ngc2264", "max_dim": 1200,
        "name": "NGC 2264 — Christmas Tree Cluster (2023 Emerald + Spitzer IR Heritage)",
        "short_name": "NGC 2264 · 2023 Heritage",
        "target": "NGC 2264", "category": "Winter Festival", "tags": ["Winter Festival", "Nebulae"],
        "instrument": "Chandra ACIS · KPNO Optical · 2MASS/Spitzer IR",
        "obs_ids": "2540, 2550, 9768, 9769, 13610, 13611, 14368, 14369",
        "exposure": "137 h 26 m Chandra ACIS",
        "constellation": "Monoceros", "coords": "RA 06h 40m 52s · Dec +09° 52′ 37″",
        "distance": "≈2,500 ly", "scale": "≈77 arcmin (56 ly across)",
        "wavelengths": "X-ray (blue/violet/white) · Optical Hα (green) · Near-IR (white/gold)",
        "release_date": "2023-12-19",
        "note": "The beloved 2023 three-observatory release uniquely featuring the wide-field Near-Infrared stellar halo alongside emerald optical gas and Chandra X-ray young stars — split into three live interactive layers.",
        "credit": "X-ray: NASA/CXC/SAO; Optical: T.A. Rector/B.A. Wolpa (NOIRLab); IR: NASA/NSF/IPAC/Caltech/UMass",
        "source_url": "https://chandra.harvard.edu/photo/2023/ngc2264/",
        "layer_specs": [
            {"id": "opt", "stem": "optical_2023", "label": "KPNO Emerald Optical", "band": "Optical", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#34d399", "sat": 1.15, "micro": 0.36},
            {"id": "ir", "stem": "ir_2023", "label": "2MASS / Spitzer Infrared", "band": "Infrared", "blend": "screen", "defaultOpacity": 0.52, "defaultOn": True, "color": "#fbbf24", "sat": 1.05, "micro": 0.25},
            {"id": "xray", "stem": "xray_2023", "label": "Chandra X-Ray Stars", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#67e8f9", "spikes": 12, "spike_len": 20, "halo": 0.48},
        ],
    },
    {
        "plate": "CH-003", "slug": "ch003_oriona", "raw_dir": "oriona", "max_dim": 1600,
        "name": "Orion A — \"Icicles\" (Chandra + XMM-Newton + JWST NIRCam)",
        "short_name": "Orion A · Icicles",
        "target": "Orion A Molecular Cloud", "category": "Winter Festival", "tags": ["Winter Festival", "JWST + Chandra", "Nebulae"],
        "featured": True,
        "instrument": "Chandra ACIS · ESA XMM-Newton · JWST NIRCam",
        "obs_ids": "634", "exposure": "24 h 27 m Chandra ACIS (Jan 2000)",
        "constellation": "Orion", "coords": "RA 05h 35m 26s · Dec −05° 06′ 38″",
        "distance": "≈1,280 ly", "scale": "≈6.7 arcmin (2.5 ly across)",
        "wavelengths": "X-ray (pink/purple) · JWST Infrared (gold/cyan/emerald/blue)",
        "release_date": "2026-12-16",
        "note": "Part of Chandra's Dec 16, 2026 Space Winter Festival: razor-sharp JWST infrared hydrogen pillars sculpted like glowing icicles, pierced by rose-violet X-ray flares from newborn stars.",
        "credit": "X-ray: NASA/CXC/SAO, ESA/XMM-Newton; IR: ESA/Webb/NASA/CSA/T. Megeath, M. Zamani",
        "source_url": "https://chandra.harvard.edu/photo/2026/winter/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "JWST Infrared Icicles", "band": "JWST IR", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#38bdf8", "sat": 1.15, "micro": 0.42},
            {"id": "xray", "stem": "xray", "label": "Chandra + XMM X-Ray", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 0.82, "defaultOn": True, "color": "#f472b6", "boost": 1.04, "spikes": 12, "spike_len": 26, "halo": 0.22, "bloom": 0.07},
        ],
    },
    {
        "plate": "CH-004", "slug": "ch004_ic1805", "raw_dir": "ic1805", "max_dim": 1500,
        "name": "IC 1805 (Heart Nebula) — \"Reindeer\" (Chandra + XMM + WISE + Optical)",
        "short_name": "IC 1805 · Heart / Reindeer",
        "target": "IC 1805 / Sh2-190", "category": "Winter Festival", "tags": ["Winter Festival", "Nebulae"],
        "instrument": "Chandra ACIS · XMM-Newton · WISE · Pan-STARRS · Optical",
        "obs_ids": "Winter Festival 2026 Mosaic", "exposure": "Multi-observatory deep mosaic",
        "constellation": "Cassiopeia", "coords": "RA 02h 32m 42s · Dec +61° 27′ 00″",
        "distance": "≈7,500 ly", "scale": "≈150 arcmin wide field",
        "wavelengths": "X-ray (RGB) · WISE Infrared (amber/gold) · Optical (blue/gold)",
        "release_date": "2026-12-16",
        "note": "A rare 3-layer wide field of the Heart Nebula's northern antler-like dust towers, pairing molten-gold WISE infrared emission, crisp optical star clouds, and Chandra/XMM-Newton high-energy young stars.",
        "credit": "X-ray: NASA/CXC/SAO, ESA/XMM-Newton; IR: NASA/WISE; Optical: I. Éder & Pan-STARRS",
        "source_url": "https://chandra.harvard.edu/photo/2026/winter/",
        "layer_specs": [
            {"id": "opt", "stem": "optical", "label": "Optical Nebula & Stars", "band": "Optical", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#60a5fa", "sat": 1.12, "micro": 0.36},
            {"id": "ir", "stem": "ir", "label": "WISE Infrared Dust", "band": "Infrared", "blend": "screen", "defaultOpacity": 0.65, "defaultOn": True, "color": "#f59e0b", "sat": 1.18, "micro": 0.30},
            {"id": "xray", "stem": "xray", "label": "Chandra + XMM X-Ray", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#c084fc", "spikes": 12, "spike_len": 24, "halo": 0.45},
        ],
    },
    {
        "plate": "CH-005", "slug": "ch005_sh2106", "raw_dir": "sh2106", "max_dim": 1500,
        "name": "Sharpless 2-106 — \"Snow Angel\" (Chandra + Hubble + Subaru)",
        "short_name": "Sh2-106 · Snow Angel",
        "target": "Sh2-106", "category": "Winter Festival", "tags": ["Winter Festival", "Nebulae"],
        "instrument": "Chandra ACIS · Hubble Space Telescope · Subaru",
        "obs_ids": "Winter Festival 2026", "exposure": "Multi-observatory bipolar mosaic",
        "constellation": "Cygnus", "coords": "RA 20h 27m 27s · Dec +37° 22′ 48″",
        "distance": "≈2,000 ly", "scale": "≈3.2 arcmin (2 ly across)",
        "wavelengths": "X-ray (violet core) · Optical/IR (icy sapphire wings & rust dust)",
        "release_date": "2026-12-16",
        "note": "Twin luminous sapphire wings of ionized hydrogen blown outward from a newborn massive star buried in the dark central waist, pierced by Chandra's violet X-ray glow.",
        "credit": "X-ray: NASA/CXC/SAO; Optical/IR: NASA/ESA/STScI & NAOJ/Subaru",
        "source_url": "https://chandra.harvard.edu/photo/2026/winter/",
        "layer_specs": [
            {"id": "opt", "stem": "opt_ir", "label": "Hubble + Subaru Wings", "band": "Opt / IR", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#38bdf8", "sat": 1.18, "micro": 0.44},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Core", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 0.95, "defaultOn": True, "color": "#d8b4fe", "spikes": 10, "spike_len": 26, "halo": 0.55},
        ],
    },
    {
        "plate": "CH-006", "slug": "ch006_rho_oph", "raw_dir": "rho_oph", "max_dim": 1500,
        "name": "Rho Ophiuchi — Nearest Star-Forming Cloud (Chandra + JWST)",
        "short_name": "Rho Ophiuchi · JWST",
        "target": "Rho Ophiuchi Cloud Complex", "category": "JWST + Chandra", "tags": ["JWST + Chandra", "Nebulae"],
        "featured": True,
        "instrument": "Chandra ACIS · JWST NIRCam",
        "obs_ids": "Sonification Collection 12 (2026)", "exposure": "Deep Chandra + JWST mosaic",
        "constellation": "Ophiuchus", "coords": "RA 16h 26m 24s · Dec −24° 23′ 30″",
        "distance": "≈390 ly", "scale": "Closest star-forming nursery to Earth",
        "wavelengths": "X-ray (violet/blue) · JWST NIRCam (red/amber/ivory)",
        "release_date": "2026-11-17",
        "note": "Mastered from Chandra's massive 5400×5765 uncompressed archive layers — combining billowing JWST protostellar outflows with crisp Chandra X-ray flaring young stars.",
        "credit": "X-ray: NASA/CXC/SAO; IR: NASA/ESA/CSA/STScI/Webb",
        "source_url": "https://chandra.harvard.edu/photo/2026/sonify12/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "JWST NIRCam Outflows", "band": "JWST IR", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#fb923c", "sat": 1.15, "micro": 0.38},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Protostars", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#a78bfa", "spikes": 18, "spike_len": 30, "halo": 0.55},
        ],
    },
    {
        "plate": "CH-007", "slug": "ch007_casa", "raw_dir": "casa", "max_dim": 1400,
        "name": "Cassiopeia A — Supernova Blast Wave (Chandra + JWST)",
        "short_name": "Cassiopeia A · JWST",
        "target": "Cassiopeia A (Cas A)", "category": "JWST + Chandra", "tags": ["JWST + Chandra", "Supernovae"],
        "featured": True,
        "instrument": "Chandra ACIS · JWST NIRCam / MIRI",
        "obs_ids": "4634–4639, 5196, 5319–5320", "exposure": "277 h 58 m Chandra ACIS",
        "constellation": "Cassiopeia", "coords": "RA 23h 23m 26.7s · Dec +58° 49′ 03″",
        "distance": "≈11,000 ly", "scale": "≈8 arcmin (25.5 ly across)",
        "wavelengths": "X-ray (sapphire/violet blast wave) · JWST IR (crimson/white dust)",
        "release_date": "2026-06-30",
        "note": "America's 250th anniversary Red, White & Blue edition uniting Chandra's 278-hour iron/calcium/oxygen blast-wave shell with JWST's intricate warm dust filaments.",
        "credit": "X-ray: NASA/CXC/SAO; IR: NASA/ESA/CSA/STScI (L. Frattare & K. Arcand)",
        "source_url": "https://chandra.harvard.edu/photo/2026/250th/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "JWST Infrared Dust Shell", "band": "JWST IR", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#f87171", "sat": 1.15, "micro": 0.42},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Blast Wave", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 0.84, "defaultOn": True, "color": "#38bdf8", "boost": 1.00, "spikes": 0, "halo": 0.12, "bloom": 0.05},
        ],
    },
    {
        "plate": "CH-008", "slug": "ch008_30dor", "raw_dir": "30dor", "max_dim": 1400,
        "name": "Tarantula Nebula (30 Doradus) — 571-Hour Deep Composite",
        "short_name": "Tarantula · 30 Doradus",
        "target": "30 Doradus (LMC)", "category": "JWST + Chandra", "tags": ["JWST + Chandra", "Nebulae"],
        "instrument": "Chandra ACIS · JWST NIRCam · Hubble WFC3",
        "obs_ids": "54 observations (2006–2016)", "exposure": "571 h Chandra ACIS (23.8 days!)",
        "constellation": "Dorado (LMC)", "coords": "RA 05h 38m 38s · Dec −69° 05′ 42″",
        "distance": "≈163,000 ly", "scale": "≈10 arcmin (470 ly across)",
        "wavelengths": "X-ray (electric cyan) · JWST IR (amber/gold) · Hubble Optical (ruby/blue)",
        "release_date": "2026-08-11",
        "note": "One of the deepest Chandra observations ever assembled (571 hours across 54 pointings): blazing million-degree shock cavities layered directly over JWST infrared and Hubble optical gas.",
        "credit": "X-ray: NASA/CXC/OSU/J. Rodriguez et al.; IR: NASA/ESA/CSA/STScI; Optical: NASA/ESA/STScI",
        "source_url": "https://chandra.harvard.edu/photo/2026/30dor/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "JWST Infrared", "band": "JWST IR", "blend": "normal", "defaultOpacity": 0.90, "defaultOn": True, "color": "#fbbf24", "sat": 1.15, "micro": 0.36},
            {"id": "opt", "stem": "optical", "label": "Hubble Optical", "band": "Optical", "blend": "screen", "defaultOpacity": 0.55, "defaultOn": True, "color": "#f472b6", "sat": 1.12, "micro": 0.32},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray (571 h)", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 0.95, "defaultOn": True, "color": "#38bdf8", "spikes": 0, "halo": 0.28},
        ],
    },
    {
        "plate": "CH-009", "slug": "ch009_wr124", "raw_dir": "wr124", "max_dim": 1400,
        "name": "WR 124 — Wolf-Rayet Cosmic Blossom (Chandra + JWST)",
        "short_name": "WR 124 · JWST",
        "target": "WR 124 / M1-67", "category": "JWST + Chandra", "tags": ["JWST + Chandra", "Nebulae"],
        "instrument": "Chandra ACIS · JWST NIRCam & MIRI",
        "obs_ids": "Sonification Collection 10 (2025)", "exposure": "Chandra + JWST deep imaging",
        "constellation": "Sagitta", "coords": "RA 19h 11m 30.9s · Dec +16° 51′ 38″",
        "distance": "≈15,000 ly", "scale": "10 ly wide dust shell",
        "wavelengths": "X-ray (cool sapphire) · JWST IR (amber/rose/lavender dust)",
        "release_date": "2025-05-08",
        "note": "A rare 30-solar-mass Wolf-Rayet star shedding its outer layers in a symmetrical bloom of JWST-resolved dust, set against high-energy Chandra X-ray stars.",
        "credit": "X-ray: NASA/CXC/SAO; IR: NASA/ESA/CSA/STScI/Webb ERO",
        "source_url": "https://chandra.harvard.edu/photo/2025/sonify10/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "JWST Dust Blossom", "band": "JWST IR", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#fb7185", "sat": 1.18, "micro": 0.42},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 0.95, "defaultOn": True, "color": "#67e8f9", "spikes": 12, "spike_len": 24, "halo": 0.42},
        ],
    },
    {
        "plate": "CH-010", "slug": "ch010_catspaw", "raw_dir": "catspaw", "max_dim": 1400,
        "name": "Cat's Paw Nebula (NGC 6334) — Chandra + JWST",
        "short_name": "Cat's Paw · JWST",
        "target": "NGC 6334", "category": "JWST + Chandra", "tags": ["JWST + Chandra", "Nebulae"],
        "instrument": "Chandra ACIS · JWST NIRCam",
        "obs_ids": "Spring Collection (2026)", "exposure": "Multi-observatory deep frame",
        "constellation": "Scorpius", "coords": "RA 17h 20m 53s · Dec −35° 47′ 00″",
        "distance": "≈4,000 ly", "scale": "Massive star-forming complex",
        "wavelengths": "X-ray (rose/magenta) · JWST IR (amber/cyan/cobalt)",
        "release_date": "2026-03-19",
        "note": "Million-year-old infant stars caught flaring in Chandra rose-pink X-rays right inside JWST's sculpted amber and electric-blue dust cavities.",
        "credit": "X-ray: NASA/CXC/SAO; IR: NASA/ESA/CSA/STScI/Webb",
        "source_url": "https://chandra.harvard.edu/photo/2026/spring/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "JWST Infrared Cavities", "band": "JWST IR", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#f59e0b", "sat": 1.15, "micro": 0.38},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Stars", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#f472b6", "spikes": 12, "spike_len": 22, "halo": 0.48},
        ],
    },
    {
        "plate": "CH-011", "slug": "ch011_flame", "raw_dir": "flame", "max_dim": 1400,
        "name": "Flame Nebula (NGC 2024) — Embedded Cluster in X-Ray & IR",
        "short_name": "Flame Nebula · NGC 2024",
        "target": "NGC 2024", "category": "Nebulae", "tags": ["Nebulae"],
        "instrument": "Chandra ACIS · Spitzer IRAC",
        "obs_ids": "Spring Collection (2026)", "exposure": "Deep Chandra + IR survey",
        "constellation": "Orion", "coords": "RA 05h 41m 43s · Dec −01° 50′ 30″",
        "distance": "≈1,400 ly", "scale": "Star-forming region beside Alnitak",
        "wavelengths": "X-ray (cyan/violet) · Infrared dust (crimson/gold)",
        "release_date": "2026-03-19",
        "note": "Peering straight through dense obscuring dust lanes to reveal hundreds of young X-ray-bright stars clustered at the center of the Flame Nebula.",
        "credit": "X-ray: NASA/CXC/SAO; IR: NASA/JPL-Caltech/Spitzer",
        "source_url": "https://chandra.harvard.edu/photo/2026/spring/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "Infrared Dust Veil", "band": "Infrared", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#f97316", "sat": 1.15, "micro": 0.36},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Cluster", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#67e8f9", "spikes": 12, "spike_len": 22, "halo": 0.48},
        ],
    },
    {
        "plate": "CH-012", "slug": "ch012_carina", "raw_dir": "carina", "max_dim": 1400,
        "name": "Carina Nebula (Cosmic Cliffs) — Chandra + JWST",
        "short_name": "Carina Cliffs · JWST",
        "target": "NGC 3324 / Carina", "category": "JWST + Chandra", "tags": ["JWST + Chandra", "Nebulae"],
        "instrument": "Chandra ACIS · JWST NIRCam",
        "obs_ids": "Sonification Collection 12 (2026)", "exposure": "Chandra + JWST mosaic",
        "constellation": "Carina", "coords": "RA 10h 37m 19s · Dec −58° 38′ 00″",
        "distance": "≈7,600 ly", "scale": "≈7 ly-tall glowing ridge",
        "wavelengths": "X-ray (violet/rose) · JWST IR (copper/sienna/cerulean)",
        "release_date": "2026-11-17",
        "note": "Chandra's penetrating X-ray vision lights up hidden baby stars embedded directly inside and above JWST's celebrated Cosmic Cliffs of NGC 3324.",
        "credit": "X-ray: NASA/CXC/SAO; IR: NASA/ESA/CSA/STScI/Webb",
        "source_url": "https://chandra.harvard.edu/photo/2026/sonify12/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "JWST Cosmic Cliffs", "band": "JWST IR", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#fb923c", "sat": 1.15, "micro": 0.40},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Stars", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#e879f9", "spikes": 12, "spike_len": 24, "halo": 0.48},
        ],
    },
    {
        "plate": "CH-013", "slug": "ch013_helix", "raw_dir": "helix", "max_dim": 1400,
        "name": "Helix Nebula (NGC 7293) — White Dwarf & Destroyed Planet",
        "short_name": "Helix Nebula · WD 2226",
        "target": "NGC 7293 / WD 2226-210", "category": "Nebulae", "tags": ["Nebulae"],
        "instrument": "Chandra ACIS · Hubble · ESO/VISTA · GALEX",
        "obs_ids": "631, 1480", "exposure": "13 h 15 m Chandra ACIS",
        "constellation": "Aquarius", "coords": "RA 22h 29m 38.6s · Dec −20° 50′ 13.6″",
        "distance": "≈655 ly", "scale": "≈25 arcmin (4.7 ly across)",
        "wavelengths": "X-ray (magenta core) · Optical (sapphire/gold) · VISTA IR (crimson/rust)",
        "release_date": "2025-03-04",
        "note": "A mysterious magenta X-ray beacon at the heart of the Helix Nebula — interpreted in 2025 as debris from a tidally shredded planet raining onto white dwarf WD 2226-210.",
        "credit": "X-ray: NASA/CXC/SAO/UNAM/S. Estrada-Dorado; Optical: HST/NOIRLab; IR: ESO/VISTA",
        "source_url": "https://chandra.harvard.edu/photo/2025/helix/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "VISTA Infrared Ring", "band": "Infrared", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#f97316", "sat": 1.12, "micro": 0.34},
            {"id": "opt", "stem": "optical", "label": "Hubble Optical Core", "band": "Optical", "blend": "screen", "defaultOpacity": 0.72, "defaultOn": True, "color": "#38bdf8", "sat": 1.15, "micro": 0.32},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray WD Beacon", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#f472b6", "spikes": 6, "spike_len": 28, "halo": 0.60},
        ],
    },
    {
        "plate": "CH-014", "slug": "ch014_ngc6357", "raw_dir": "ngc6357", "max_dim": 1400,
        "name": "NGC 6357 (Pismis 24 / Lobster Nebula) — Massive Star Nursery",
        "short_name": "NGC 6357 · Lobster",
        "target": "NGC 6357 / Pismis 24", "category": "Nebulae", "tags": ["Nebulae", "Winter Festival"],
        "instrument": "Chandra ACIS · Spitzer IRAC",
        "obs_ids": "Holiday Collection (2025)", "exposure": "Deep Chandra + Spitzer mosaic",
        "constellation": "Scorpius", "coords": "RA 17h 24m 43s · Dec −34° 12′ 00″",
        "distance": "≈5,500 ly", "scale": "Massive OB star-forming complex",
        "wavelengths": "X-ray (violet/gold/blue) · Spitzer IR (crimson/teal/ivory)",
        "release_date": "2025-12-22",
        "note": "Home to some of the heaviest young stars in the Milky Way — Chandra lights up intense shock-heated bubbles & flaring protostars nested inside glowing infrared filaments.",
        "credit": "X-ray: NASA/CXC/SAO; IR: NASA/JPL-Caltech/Spitzer",
        "source_url": "https://chandra.harvard.edu/photo/2025/holidays/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "Spitzer Infrared", "band": "Infrared", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#fb7185", "sat": 1.15, "micro": 0.36},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Field", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 0.95, "defaultOn": True, "color": "#a78bfa", "spikes": 10, "spike_len": 22, "halo": 0.42},
        ],
    },
    {
        "plate": "CH-015", "slug": "ch015_m78", "raw_dir": "m78", "max_dim": 1200,
        "name": "Messier 78 (M78) — Reflection Nebula & X-Ray Stars",
        "short_name": "Messier 78 · Orion",
        "target": "M78 / NGC 2068", "category": "Nebulae", "tags": ["Nebulae"],
        "instrument": "Chandra ACIS · Infrared",
        "obs_ids": "Holiday Collection (2025)", "exposure": "Deep Chandra + IR frame",
        "constellation": "Orion", "coords": "RA 05h 46m 46s · Dec +00° 03′ 00″",
        "distance": "≈1,350 ly", "scale": "Orion B molecular cloud",
        "wavelengths": "X-ray (electric cyan/blue) · Infrared dust (bronze/umber)",
        "release_date": "2025-12-22",
        "note": "Ghostly dust lanes lit from within by newborn stars whose magnetic flares blaze bright in Chandra X-rays.",
        "credit": "X-ray: NASA/CXC/SAO; IR: NASA/ESA/CSA/ESO",
        "source_url": "https://chandra.harvard.edu/photo/2025/holidays/",
        "layer_specs": [
            {"id": "ir", "stem": "ir", "label": "Infrared Dust Cloud", "band": "Infrared", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#d97706", "sat": 1.12, "micro": 0.34},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 0.95, "defaultOn": True, "color": "#67e8f9", "spikes": 10, "spike_len": 22, "halo": 0.44},
        ],
    },
    {
        "plate": "CH-016", "slug": "ch016_tycho", "raw_dir": "tycho", "max_dim": 1400,
        "name": "Tycho's Supernova Remnant (SN 1572) — 297-Hour Blast Shell",
        "short_name": "Tycho SNR · SN 1572",
        "target": "G120.1+01.4", "category": "Supernovae", "tags": ["Supernovae"],
        "instrument": "Chandra ACIS · WIYN Hα · VLA Radio",
        "obs_ids": "115, 3837, 7639, 8551, 10093–10097, 10902–10906",
        "exposure": "297 h 26 m Chandra ACIS (12.4 days)",
        "constellation": "Cassiopeia", "coords": "RA 00h 25m 17s · Dec +64° 08′ 37″",
        "distance": "≈8,000–13,000 ly", "scale": "≈9.5 arcmin (25 ly across)",
        "wavelengths": "X-ray (emerald/amber/blue debris) · Hα Optical · VLA Radio rim",
        "release_date": "2026-11-30",
        "note": "Type Ia supernova witnessed by Tycho Brahe in 1572 — nearly 300 hours of Chandra data overlaid onto optical Hα filaments and VLA radio synchrotron shock rings.",
        "credit": "X-ray: NASA/CXC/SAO; Optical: NSF/NOIRLab/WIYN; Radio: NSF/NRAO/VLA",
        "source_url": "https://chandra.harvard.edu/photo/2026/tycho/",
        "layer_specs": [
            {"id": "opt", "stem": "optical", "label": "WIYN Hα Optical", "band": "Optical", "blend": "normal", "defaultOpacity": 0.90, "defaultOn": True, "color": "#f87171", "sat": 1.10, "micro": 0.30},
            {"id": "radio", "stem": "radio", "label": "VLA Radio Shock Rim", "band": "Radio", "blend": "screen", "defaultOpacity": 0.65, "defaultOn": True, "color": "#f59e0b", "sat": 1.15, "micro": 0.25},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray (297 h)", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#38bdf8", "spikes": 0, "halo": 0.22, "bloom": 0.14},
        ],
    },
    {
        "plate": "CH-017", "slug": "ch017_kepler", "raw_dir": "kepler", "max_dim": 1400,
        "name": "Kepler's Supernova Remnant (SN 1604) — 25-Year Expansion",
        "short_name": "Kepler SNR · SN 1604",
        "target": "SN 1604 / G004.5+06.8", "category": "Supernovae", "tags": ["Supernovae"],
        "instrument": "Chandra ACIS · Pan-STARRS Optical",
        "obs_ids": "18 pointings (2000–2025)", "exposure": "298 h 22 m Chandra ACIS",
        "constellation": "Ophiuchus", "coords": "RA 17h 30m 40.8s · Dec −21° 29′ 11″",
        "distance": "≈17,000–20,000 ly", "scale": "≈7.2 arcmin (36 ly across)",
        "wavelengths": "X-ray (electric sapphire/cyan) · Optical (Pan-STARRS starfield)",
        "release_date": "2026-01-06",
        "note": "Spanning 25 full years of Chandra monitoring (2000–2025), capturing the fastest knots of SN 1604 plowing outward at millions of miles per hour.",
        "credit": "X-ray: NASA/CXC/SAO; Optical: Pan-STARRS",
        "source_url": "https://chandra.harvard.edu/photo/2026/kepler/",
        "layer_specs": [
            {"id": "opt", "stem": "optical", "label": "Pan-STARRS Optical", "band": "Optical", "blend": "normal", "defaultOpacity": 0.90, "defaultOn": True, "color": "#cbd5e1", "sat": 1.05, "micro": 0.25},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray (298 h)", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#60a5fa", "spikes": 0, "halo": 0.28},
        ],
    },
    {
        "plate": "CH-018", "slug": "ch018_sgrc", "raw_dir": "sgrc", "max_dim": 1200,
        "name": "Sagittarius C — Galactic Center Supernova Candidate",
        "short_name": "Sagittarius C · MW Center",
        "target": "Sgr C", "category": "Supernovae", "tags": ["Supernovae"],
        "instrument": "Chandra ACIS · XMM · Pan-STARRS · MeerKAT Radio",
        "obs_ids": "2272, 5892, 16174, 16642, 16643", "exposure": "56 h 58 m Chandra ACIS",
        "constellation": "Sagittarius", "coords": "RA 17h 44m 40.8s · Dec −29° 26′ 51.6″",
        "distance": "≈26,000 ly", "scale": "≈19.2 arcmin (145 ly across)",
        "wavelengths": "X-ray (electric blue) · MeerKAT Radio (crimson filaments) · Optical",
        "release_date": "2026-06-11",
        "note": "Three-layer portrait near the Milky Way's heart pairing MeerKAT's mysterious magnetized radio threads with Chandra's newly recognized expanding X-ray shell.",
        "credit": "X-ray: NASA/CXC/UCLA/Z. Zhu et al., XMM; Radio: MeerKAT; Optical: Pan-STARRS",
        "source_url": "https://chandra.harvard.edu/photo/2026/sgrc/",
        "layer_specs": [
            {"id": "opt", "stem": "optical", "label": "Pan-STARRS Optical", "band": "Optical", "blend": "normal", "defaultOpacity": 0.72, "defaultOn": True, "color": "#94a3b8", "sat": 1.05, "micro": 0.22},
            {"id": "radio", "stem": "radio", "label": "MeerKAT Radio Threads", "band": "Radio", "blend": "screen", "defaultOpacity": 0.88, "defaultOn": True, "color": "#ef4444", "sat": 1.18, "micro": 0.34},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Shell", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#38bdf8", "spikes": 0, "halo": 0.32},
        ],
    },
    {
        "plate": "CH-019", "slug": "ch019_m82", "raw_dir": "m82", "max_dim": 1400,
        "name": "Messier 82 (Cigar Galaxy) — Galactic X-Ray Superwind",
        "short_name": "M82 · Superwind",
        "target": "M82 / NGC 3034", "category": "Galaxies", "tags": ["Galaxies"],
        "instrument": "Chandra ACIS · Hubble ACS · Spitzer IRAC",
        "obs_ids": "22 pointings (1999–2014)", "exposure": "272 h 26 m Chandra ACIS",
        "constellation": "Ursa Major", "coords": "RA 09h 55m 50.7s · Dec +69° 40′ 37″",
        "distance": "≈12 Mly", "scale": "≈10 arcmin (35,000 ly across)",
        "wavelengths": "X-ray (sapphire plume) · Hubble Optical (disk) · Spitzer IR (crimson wind)",
        "release_date": "2026-11-17",
        "note": "Explosive starburst galaxy launching bipolar fountains of scorching million-degree X-ray plasma perpendicular to its dusty optical disk.",
        "credit": "X-ray: NASA/CXC/SAO; Optical: NASA/ESA/STScI; IR: NASA/JPL-Caltech",
        "source_url": "https://chandra.harvard.edu/photo/2026/sonify12/",
        "layer_specs": [
            {"id": "opt", "stem": "optical", "label": "Hubble Optical Disk", "band": "Optical", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#94a3b8", "sat": 1.12, "micro": 0.34},
            {"id": "ir", "stem": "ir", "label": "Spitzer Infrared Wind", "band": "Infrared", "blend": "screen", "defaultOpacity": 0.58, "defaultOn": True, "color": "#f87171", "sat": 1.18, "micro": 0.30},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Fountain", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 0.84, "defaultOn": True, "color": "#38bdf8", "boost": 1.05, "spikes": 0, "halo": 0.16, "bloom": 0.06},
        ],
    },
    {
        "plate": "CH-020", "slug": "ch020_m87", "raw_dir": "m87", "max_dim": 1200,
        "name": "Messier 87 — Relativistic Black Hole Jet",
        "short_name": "M87 · Black Hole Jet",
        "target": "M87 / Virgo A", "category": "Galaxies", "tags": ["Galaxies"],
        "instrument": "Chandra ACIS · Hubble · VLA Radio",
        "obs_ids": "14 observations (2012–2025)", "exposure": "80 h 06 m Chandra ACIS",
        "constellation": "Virgo", "coords": "RA 12h 30m 49s · Dec +12° 23′ 28″",
        "distance": "≈53.5 Mly", "scale": "≈45 arcsec (12,000 ly jet)",
        "wavelengths": "X-ray (electric cyan) · Optical (gold knots) · VLA Radio (magenta)",
        "release_date": "2026-06-15",
        "note": "A relativistic plasma beam launched from M87*'s 6.5-billion-solar-mass supermassive black hole, traced simultaneously in Chandra X-rays, Hubble optical light, and VLA radio waves.",
        "credit": "X-ray: NASA/CXC/U. Laval/C. Poitras et al.; Optical: HST; Radio: VLA",
        "source_url": "https://chandra.harvard.edu/photo/2026/m87/",
        "layer_specs": [
            {"id": "opt", "stem": "optical", "label": "Hubble Optical Jet", "band": "Optical", "blend": "normal", "defaultOpacity": 0.90, "defaultOn": True, "color": "#fbbf24", "sat": 1.15, "micro": 0.30},
            {"id": "radio", "stem": "radio", "label": "VLA Radio Beam", "band": "Radio", "blend": "screen", "defaultOpacity": 0.72, "defaultOn": True, "color": "#f472b6", "sat": 1.18, "micro": 0.25},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Knots", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#38bdf8", "spikes": 0, "halo": 0.38},
        ],
    },
    {
        "plate": "CH-021", "slug": "ch021_m101", "raw_dir": "m101", "max_dim": 1400,
        "name": "Messier 101 (Pinwheel Galaxy) — Hypersoft X-Ray Sources",
        "short_name": "M101 · Pinwheel",
        "target": "M101 / NGC 5457", "category": "Galaxies", "tags": ["Galaxies"],
        "instrument": "Chandra ACIS · Hubble ACS",
        "obs_ids": "25 observations (2000–2005)", "exposure": "274 h Chandra ACIS (11.4 days)",
        "constellation": "Ursa Major", "coords": "RA 14h 03m 12.5s · Dec +54° 20′ 56.2″",
        "distance": "≈21 Mly", "scale": "≈14 arcmin (86,000 ly across)",
        "wavelengths": "X-ray (sapphire/violet) · Optical (Hubble spiral arms)",
        "release_date": "2026-09-09",
        "note": "274 hours of Chandra exposure pinpointing ultra-rare hypersoft X-ray binaries scattered like violet lanterns along M101's grand-design spiral arms.",
        "credit": "X-ray: NASA/CXC/U. Alabama/M. Muhibullah et al.; Optical: NASA/ESA/STScI",
        "source_url": "https://chandra.harvard.edu/photo/2026/m101/",
        "layer_specs": [
            {"id": "opt", "stem": "optical", "label": "Hubble Optical Spiral", "band": "Optical", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#f59e0b", "sat": 1.12, "micro": 0.36},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray (274 h)", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#60a5fa", "spikes": 6, "spike_len": 16, "halo": 0.34},
        ],
    },
    {
        "plate": "CH-022", "slug": "ch022_m31", "raw_dir": "m31", "max_dim": 1400,
        "name": "Messier 31 (Andromeda Galaxy) — 4-Band Multi-Observatory Portrait",
        "short_name": "M31 · Andromeda",
        "target": "M31 / NGC 224", "category": "Galaxies", "tags": ["Galaxies"],
        "instrument": "Chandra · XMM · WISE/Spitzer/Herschel · Optical · Radio",
        "obs_ids": "152 pointings (1999–2012)", "exposure": "55 h 30 m Chandra ACIS",
        "constellation": "Andromeda", "coords": "RA 00h 42m 44s · Dec +41° 16′ 09″",
        "distance": "≈2.5 Mly", "scale": "≈192 arcmin (150,000 ly across)",
        "wavelengths": "X-ray · Infrared · Radio · Optical",
        "release_date": "2025-06-25",
        "note": "A rare 4-layer interactive portrait of our nearest major spiral neighbor — peel between radio gas, infrared dust rings, optical starlight, and Chandra's X-ray nuclear binaries.",
        "credit": "X-ray: NASA/CXC/UMass & XMM; IR: WISE/Spitzer/Herschel; Radio: GBT/WSRT; Optical: Drechsler et al.",
        "source_url": "https://chandra.harvard.edu/photo/2025/m31/",
        "layer_specs": [
            {"id": "opt", "stem": "optical", "label": "Optical Starlight", "band": "Optical", "blend": "normal", "defaultOpacity": 0.85, "defaultOn": True, "color": "#e2e8f0", "sat": 1.08, "micro": 0.30},
            {"id": "ir", "stem": "ir", "label": "Infrared Dust Rings", "band": "Infrared", "blend": "screen", "defaultOpacity": 0.65, "defaultOn": True, "color": "#fb923c", "sat": 1.15, "micro": 0.28},
            {"id": "radio", "stem": "radio", "label": "Radio Continuum", "band": "Radio", "blend": "screen", "defaultOpacity": 0.45, "defaultOn": True, "color": "#f472b6", "sat": 1.15, "micro": 0.22},
            {"id": "xray", "stem": "xray", "label": "Chandra + XMM X-Ray", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 1.0, "defaultOn": True, "color": "#38bdf8", "spikes": 0, "halo": 0.32},
        ],
    },
    {
        "plate": "CH-023", "slug": "ch023_a2029", "raw_dir": "a2029", "max_dim": 1200,
        "name": "Abell 2029 — 7.2-Million-Light-Year Sloshing Cluster",
        "short_name": "Abell 2029 · Cluster",
        "target": "Abell 2029", "category": "Clusters", "tags": ["Clusters"],
        "instrument": "Chandra ACIS · Pan-STARRS Optical",
        "obs_ids": "24 observations (2000–2023)", "exposure": "143 h 03 m Chandra ACIS",
        "constellation": "Virgo", "coords": "RA 15h 10m 56.1s · Dec +05° 44′ 40″",
        "distance": "≈1.0 Gly", "scale": "≈25 arcmin (7.2 Mly across)",
        "wavelengths": "X-ray (superheated intracluster gas) · Optical galaxies",
        "release_date": "2026-05-12",
        "note": "Colossal galaxy-cluster collision revealing a giant spiral cold front of million-degree X-ray plasma sloshing across 7.2 million light-years.",
        "credit": "X-ray: NASA/CXC/CfA/C. Watson et al.; Optical: Pan-STARRS",
        "source_url": "https://chandra.harvard.edu/photo/2026/a2029/",
        "layer_specs": [
            {"id": "opt", "stem": "optical", "label": "Pan-STARRS Galaxies", "band": "Optical", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#fde68a", "sat": 1.10, "micro": 0.25},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray Plasma", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 0.92, "defaultOn": True, "color": "#38bdf8", "spikes": 0, "halo": 0.30},
        ],
    },
    {
        "plate": "CH-024", "slug": "ch024_perseus", "raw_dir": "perseus", "max_dim": 1200,
        "name": "Perseus Cluster — Black Hole Feedback Filaments",
        "short_name": "Perseus Cluster",
        "target": "Abell 426 / NGC 1275", "category": "Clusters", "tags": ["Clusters"],
        "instrument": "Chandra ACIS · CFHT SITELLE Hα · DSS Optical",
        "obs_ids": "29 observations (1999–2016)", "exposure": "416 h 45 m Chandra ACIS (17.4 days)",
        "constellation": "Perseus", "coords": "RA 03h 19m 47.7s · Dec +41° 31′ 15.8″",
        "distance": "≈240 Mly", "scale": "≈6.4 arcmin (450,000 ly across)",
        "wavelengths": "X-ray (sapphire cavities) · Hα Optical (crimson filaments)",
        "release_date": "2025-01-27",
        "note": "Over 416 hours of Chandra data reveal buoyant X-ray cavities and glowing cooling filaments sculpted by NGC 1275's central supermassive black hole.",
        "credit": "X-ray: NASA/CXC/SAO/V. Olivares et al.; Hα: CFHT/SITELLE; Optical: DSS",
        "source_url": "https://chandra.harvard.edu/photo/2025/filaments/",
        "layer_specs": [
            {"id": "opt", "stem": "optical", "label": "Optical + Hα Filaments", "band": "Opt / Hα", "blend": "normal", "defaultOpacity": 1.0, "defaultOn": True, "color": "#f472b6", "sat": 1.15, "micro": 0.32},
            {"id": "xray", "stem": "xray", "label": "Chandra X-Ray (417 h)", "band": "X-Ray", "isXray": True, "blend": "screen", "defaultOpacity": 0.96, "defaultOn": True, "color": "#60a5fa", "spikes": 0, "halo": 0.30},
        ],
    },
]


def main():
    plates = []
    # Flagship NGC 2264 Museum Crown Super-Composite
    p1 = build_ngc2264_flagship()
    plates.append(p1)
    print(f"OK {p1['plate']} {p1['short_name']} ({p1['size']})")

    for spec in CATALOG_SPECS:
        p = build_generic_plate(spec)
        if p:
            plates.append(p)
            print(f"OK {p['plate']} {p['short_name']} ({p['size']}, {len(p['layers'])} layers)")

    build_portal_hero()

    out_json = REPO_DIR / "chandra_plates.json"
    out_json.write_text(json.dumps(plates, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nDONE! {len(plates)} Chandra museum plates written to {out_json}")

    # Compute total asset footprint
    total_bytes = sum(f.stat().st_size for f in (REPO_DIR / "chandra").rglob("*") if f.is_file())
    print(f"Total chandra/ asset footprint: {total_bytes / 1048576:.1f} MB")


if __name__ == "__main__":
    main()
