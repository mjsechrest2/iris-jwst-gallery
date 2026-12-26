"""
Injects the Chandra X-Ray Observatory hero portal card, navigation tab,
Interactive 60 FPS Multi-Band X-Ray Overlay Studio (with Swipe Curtain,
Living Pulse, Spectral Palette Remapper, Layer Blend/Opacity, Curated Presets,
and Archival Framed Museum Print PNG Export), and Filterable 24-Plate Museum
Gallery into iris-jwst-gallery/index.html.

Idempotent: safe to re-run without duplicating markup or scripts.
"""

from __future__ import annotations
import json
import re
from pathlib import Path

REPO_DIR = Path(r"C:\Users\gayai\.gemini\antigravity\scratch\iris-jwst-gallery")
INDEX_HTML = REPO_DIR / "index.html"
CHANDRA_JSON = REPO_DIR / "chandra_plates.json"

MARKER_CSS_START = "/* === CHANDRA X-RAY STUDIO CSS START === */"
MARKER_CSS_END = "/* === CHANDRA X-RAY STUDIO CSS END === */"
MARKER_HTML_START = "<!-- === CHANDRA X-RAY SECTION START === -->"
MARKER_HTML_END = "<!-- === CHANDRA X-RAY SECTION END === -->"
MARKER_JS_START = "/* === CHANDRA X-RAY STUDIO JS START === */"
MARKER_JS_END = "/* === CHANDRA X-RAY STUDIO JS END === */"

CHANDRA_CSS = f"""{MARKER_CSS_START}
/* 4-Portal Observatory Showcase (JWST · Roman · Hubble · Chandra) */
.portal-showcase {{
  grid-template-columns: repeat(4, minmax(0, 1fr)) !important;
  max-width: 1720px !important;
}}
@media (max-width: 1220px) {{
  .portal-showcase {{ grid-template-columns: repeat(2, minmax(0, 1fr)) !important; }}
}}
@media (max-width: 640px) {{
  .portal-showcase {{ grid-template-columns: 1fr !important; }}
}}
.portal-card[data-portal="chandra"].active-portal {{
  border-color: rgba(103, 232, 249, 0.88);
  box-shadow: 0 10px 32px rgba(103, 232, 249, 0.20), 0 0 0 1px rgba(192, 132, 252, 0.25);
}}
.portal-card[data-portal="chandra"] .portal-eyebrow {{ color: #67e8f9; }}

.obs-tab.active-chandra {{
  background: linear-gradient(135deg, rgba(103,232,249,0.16), rgba(167,139,250,0.18));
  color: #e0f2fe;
  border-color: rgba(103,232,249,0.65);
  box-shadow: 0 0 18px rgba(103,232,249,0.14);
}}

#chandraSection {{
  display: none;
  padding: 14px 28px 56px;
  max-width: 1720px;
  margin: 0 auto;
  scroll-margin-top: 86px;
  overflow-x: clip;
}}
#chandraSection.active {{ display: block; }}
@media (max-width: 960px) {{
  #chandraSection {{ padding-left: 14px; padding-right: 14px; }}
}}

/* Interactive X-Ray Overlay Studio */
.cx-studio {{
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  gap: 18px;
  margin: 0 0 24px 0;
  padding: 16px;
  max-width: 100%;
  min-width: 0;
  scroll-margin-top: 86px;
  border-radius: 18px;
  background:
    radial-gradient(ellipse at 20% 0%, rgba(103,232,249,0.065), transparent 55%),
    radial-gradient(ellipse at 90% 100%, rgba(167,139,250,0.075), transparent 55%),
    rgba(6, 9, 16, 0.96);
  border: 1px solid rgba(103,232,249,0.22);
  box-shadow: 0 24px 64px rgba(0,0,0,0.65);
  align-items: start;
}}
@media (max-width: 1120px) {{
  .cx-studio {{ grid-template-columns: minmax(0, 1fr); }}
}}
@media (max-width: 640px) {{
  .cx-studio {{ padding: 12px; gap: 14px; border-radius: 14px; }}
  .cx-canvas-wrap.framed {{ padding: 14px 14px 72px !important; }}
  .cx-frame-plaque {{ left: 14px; right: 14px; bottom: 10px; }}
  .cx-frame-plaque strong {{ font-size: 12px; }}
  .cx-frame-plaque span {{ font-size: 9.5px; }}
  .cx-swatches {{ grid-template-columns: repeat(2, minmax(0, 1fr)) !important; }}
  .cx-deck {{ padding: 12px; }}
  .cx-specs {{ font-size: 10.5px; }}
}}

.cx-stage-col {{ display: flex; flex-direction: column; gap: 12px; min-width: 0; }}
.cx-toolbar {{
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px;
}}
.cx-mode-group, .cx-action-group {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
.cx-pill {{
  appearance: none;
  background: rgba(14, 20, 32, 0.9);
  color: #e2e8f0;
  border: 1px solid rgba(148,163,184,0.28);
  padding: 6px 12px;
  border-radius: 999px;
  font-size: 12px; font-weight: 600;
  cursor: pointer;
  transition: all 0.16s ease;
  font-family: var(--sans);
  display: inline-flex; align-items: center; gap: 6px;
}}
.cx-pill:hover {{ color: #fff; border-color: rgba(103,232,249,0.5); }}
.cx-pill.active {{
  background: linear-gradient(135deg, rgba(103,232,249,0.20), rgba(167,139,250,0.22));
  color: #f0f9ff;
  border-color: rgba(103,232,249,0.72);
  box-shadow: 0 0 12px rgba(103,232,249,0.16);
}}
.cx-btn-primary {{
  background: linear-gradient(135deg, #0ea5e9, #8b5cf6);
  color: #fff;
  border: 1px solid rgba(186,230,253,0.45);
  box-shadow: 0 4px 16px rgba(56,189,248,0.25);
}}
.cx-btn-primary:hover {{ filter: brightness(1.12); color: #fff; }}
.cx-btn-dl {{
  background: rgba(16, 185, 129, 0.14);
  color: #a7f3d0;
  border: 1px solid rgba(52, 211, 153, 0.42);
}}
.cx-btn-dl:hover {{
  background: rgba(16, 185, 129, 0.24);
  color: #ecfdf5;
  border-color: rgba(110, 231, 183, 0.72);
}}
.cx-pill[disabled] {{ opacity: 0.48; cursor: not-allowed; }}

.cx-canvas-wrap {{
  position: relative;
  width: 100%;
  min-height: 360px;
  max-height: 76vh;
  background: #020306;
  border-radius: 14px;
  border: 1px solid rgba(148,163,184,0.18);
  display: flex; align-items: center; justify-content: center;
  overflow: hidden;
  padding: 0;
  transition: padding 0.25s ease, background 0.25s ease, border-color 0.25s ease;
  user-select: none;
  -webkit-user-select: none;
  touch-action: pan-y;
}}
.cx-canvas-wrap.framed {{
  background: #07090e;
  padding: 28px 28px 54px;
  border-color: rgba(234,198,118,0.34);
  box-shadow: inset 0 0 0 1px rgba(234,198,118,0.18), inset 0 0 40px rgba(0,0,0,0.85);
}}
.cx-canvas-wrap canvas {{
  display: block;
  max-width: 100%;
  max-height: 74vh;
  width: auto;
  height: auto;
  min-width: 0;
  border-radius: 6px;
  box-shadow: 0 16px 48px rgba(0,0,0,0.75);
  cursor: zoom-in;
}}
.cx-canvas-wrap.swipe-mode canvas {{ cursor: ew-resize; }}
.cx-canvas-wrap.framed canvas {{
  border: 1px solid rgba(234,198,118,0.42);
  border-radius: 2px;
  max-height: 62vh;
}}
.cx-frame-plaque {{
  display: none;
  position: absolute;
  left: 28px; right: 28px; bottom: 12px;
  text-align: center;
  pointer-events: none;
  font-family: Georgia, "Times New Roman", serif;
  color: #e8e1cf;
}}
.cx-canvas-wrap.framed .cx-frame-plaque {{ display: block; }}
.cx-frame-plaque strong {{
  font-size: 13px; letter-spacing: 0.08em; text-transform: uppercase; color: #f6e7c1;
}}
.cx-frame-plaque span {{
  display: block; font-family: var(--mono); font-size: 10px;
  letter-spacing: 0.1em; color: #94a3b8; margin-top: 2px;
}}

/* Swipe Curtain Handle */
.cx-swipe-line {{
  position: absolute;
  top: 0; bottom: 0;
  width: 2px;
  background: linear-gradient(180deg, rgba(103,232,249,0.2), #67e8f9 20%, #e0f2fe 50%, #c084fc 80%, rgba(192,132,252,0.2));
  box-shadow: 0 0 14px rgba(103,232,249,0.85);
  pointer-events: none;
  display: none;
  z-index: 6;
}}
.cx-swipe-line.visible {{ display: block; }}
.cx-swipe-knob {{
  position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
  width: 34px; height: 34px; border-radius: 50%;
  background: rgba(5,9,18,0.92);
  border: 1.5px solid #67e8f9;
  color: #e0f2fe;
  display: flex; align-items: center; justify-content: center;
  font-size: 13px; font-weight: 700;
  box-shadow: 0 0 18px rgba(103,232,249,0.45);
}}
.cx-swipe-badge {{
  position: absolute; top: 12px; z-index: 7;
  background: rgba(4,7,14,0.82); backdrop-filter: blur(8px);
  border: 1px solid rgba(148,163,184,0.26);
  color: #e2e8f0;
  padding: 4px 10px; border-radius: 999px;
  font-family: var(--mono); font-size: 10.5px; letter-spacing: 0.08em; text-transform: uppercase;
  pointer-events: none;
  display: none;
}}
.cx-swipe-badge.visible {{ display: block; }}
.cx-swipe-left {{ left: 12px; border-color: rgba(103,232,249,0.45); color: #a5f3fc; }}
.cx-swipe-right {{ right: 12px; border-color: rgba(251,191,36,0.42); color: #fde68a; }}

.cx-loading {{
  position: absolute; inset: 0;
  background: rgba(3,5,10,0.68);
  display: none; align-items: center; justify-content: center;
  font-family: var(--mono); font-size: 12px; color: #a5f3fc;
  letter-spacing: 0.12em; text-transform: uppercase; z-index: 10;
  backdrop-filter: blur(4px);
}}
.cx-loading.visible {{ display: flex; }}

/* Caption & provenance strip under canvas */
.cx-meta-bar {{
  background: rgba(10,14,22,0.82);
  border: 1px solid rgba(148,163,184,0.16);
  border-radius: 12px;
  padding: 12px 15px;
  display: flex; flex-direction: column; gap: 6px;
}}
.cx-meta-top {{
  display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 10px;
}}
.cx-title {{
  font-family: Georgia, "Times New Roman", serif;
  font-size: 18px; font-weight: 700; color: #f8fafc; line-height: 1.25;
}}
.cx-plate-tag {{
  font-family: var(--mono); font-size: 11px; color: #67e8f9;
  letter-spacing: 0.08em; margin-right: 8px; font-weight: 700;
  white-space: nowrap; flex-shrink: 0;
}}
.cx-nav-pair {{ display: flex; gap: 6px; flex-shrink: 0; }}
.cx-specs {{
  font-family: var(--mono); font-size: 11px; color: #94a3b8;
  display: flex; flex-wrap: wrap; gap: 4px 12px;
}}
.cx-note {{ font-size: 12.5px; color: #cbd5e1; line-height: 1.5; }}
.cx-credit-row {{
  font-size: 11px; color: #7f8ea6;
  display: flex; flex-wrap: wrap; justify-content: space-between; gap: 6px 14px;
  border-top: 1px solid rgba(255,255,255,0.06); padding-top: 6px; margin-top: 2px;
}}
.cx-credit-row a {{ color: #67e8f9; text-decoration: none; }}
.cx-credit-row a:hover {{ text-decoration: underline; }}

/* Right Control Deck */
.cx-deck {{
  display: flex; flex-direction: column; gap: 14px;
  min-width: 0; max-width: 100%;
  background: rgba(10,14,22,0.88);
  border: 1px solid rgba(148,163,184,0.16);
  border-radius: 14px;
  padding: 15px;
}}
.cx-group {{ display: flex; flex-direction: column; gap: 8px; }}
.cx-group + .cx-group {{ border-top: 1px solid rgba(255,255,255,0.07); padding-top: 12px; }}
.cx-g-lbl {{
  font-family: var(--mono); font-size: 10.5px; font-weight: 700;
  letter-spacing: 0.14em; text-transform: uppercase; color: #8ea4be;
  display: flex; align-items: center; justify-content: space-between;
}}
.cx-presets {{ display: flex; flex-wrap: wrap; gap: 6px; }}
.cx-chip {{
  appearance: none;
  background: rgba(15,23,36,0.9); color: #cbd5e1;
  border: 1px solid rgba(148,163,184,0.22);
  border-radius: 8px; padding: 5px 9px;
  font-size: 11.5px; font-weight: 600; cursor: pointer;
  transition: all 0.14s ease; font-family: var(--sans);
}}
.cx-chip:hover {{ color: #fff; border-color: rgba(103,232,249,0.55); }}
.cx-chip.active {{
  background: rgba(103,232,249,0.16); color: #e0f2fe; border-color: rgba(103,232,249,0.68);
}}

.cx-layer-row {{
  background: rgba(6,10,18,0.75);
  border: 1px solid rgba(148,163,184,0.14);
  border-radius: 10px;
  padding: 8px 10px;
  display: flex; flex-direction: column; gap: 6px;
}}
.cx-layer-head {{
  display: flex; align-items: center; justify-content: space-between; gap: 6px; min-width: 0;
}}
.cx-layer-meta-right {{
  display: flex; align-items: center; gap: 5px; flex-shrink: 0;
}}
.cx-layer-dl {{
  appearance: none;
  display: inline-flex; align-items: center; justify-content: center;
  width: 24px; height: 24px; padding: 0;
  border-radius: 6px;
  background: rgba(15, 23, 36, 0.92);
  border: 1px solid rgba(103, 232, 249, 0.28);
  color: #a5f3fc;
  font-size: 12px; font-weight: 700; line-height: 1;
  cursor: pointer; text-decoration: none;
  transition: all 0.14s ease;
}}
.cx-layer-dl:hover {{
  background: rgba(14, 165, 233, 0.24);
  border-color: rgba(103, 232, 249, 0.72);
  color: #fff;
}}
.cx-layer-toggle {{
  display: flex; align-items: center; gap: 8px; cursor: pointer;
  font-size: 12px; font-weight: 600; color: #e2e8f0; min-width: 0;
}}
.cx-layer-toggle > span:last-child {{
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}}
.cx-layer-dot {{ width: 9px; height: 9px; border-radius: 50%; flex-shrink: 0; box-shadow: 0 0 8px currentColor; }}
.cx-band-tag {{
  font-family: var(--mono); font-size: 10px; color: #94a3b8;
  background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.08);
  padding: 1px 6px; border-radius: 999px;
}}
.cx-slider-row {{
  display: flex; align-items: center; gap: 8px;
  font-family: var(--mono); font-size: 10.5px; color: #94a3b8;
}}
.cx-slider-row label {{ min-width: 82px; color: #a7b6ca; }}
.cx-slider-row input[type="range"] {{
  flex: 1; accent-color: #67e8f9; cursor: pointer; height: 4px;
}}
.cx-slider-val {{ width: 34px; text-align: right; color: #e2e8f0; font-variant-numeric: tabular-nums; }}

.cx-swatches {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }}
.cx-swatch {{
  appearance: none;
  background: rgba(15,23,36,0.92); color: #cbd5e1;
  border: 1px solid rgba(148,163,184,0.22);
  border-radius: 8px; padding: 6px 6px;
  font-size: 11px; font-weight: 600; cursor: pointer;
  display: flex; align-items: center; gap: 6px;
  transition: all 0.14s ease;
}}
.cx-swatch i {{ width: 12px; height: 12px; border-radius: 50%; flex-shrink: 0; display: inline-block; }}
.cx-swatch:hover {{ color: #fff; border-color: rgba(103,232,249,0.55); }}
.cx-swatch.active {{ border-color: #67e8f9; background: rgba(103,232,249,0.16); color: #fff; }}

.cx-pulse-note {{
  font-size: 10.5px; color: #8ea4be; line-height: 1.4;
  background: rgba(103,232,249,0.06); border: 1px solid rgba(103,232,249,0.16);
  border-radius: 8px; padding: 7px 9px;
}}

/* Active card highlight in gallery */
.roman-card.cx-active {{
  border-color: rgba(103,232,249,0.78) !important;
  box-shadow: 0 0 0 1px rgba(103,232,249,0.35), 0 12px 28px rgba(14,165,233,0.18);
}}
.chandra-badge {{
  position: absolute; top: 10px; left: 10px; z-index: 2;
  background: rgba(3,6,14,0.82); backdrop-filter: blur(8px);
  border: 1px solid rgba(103,232,249,0.48);
  color: #cffafe;
  padding: 3px 8px; border-radius: 6px;
  font-family: var(--mono); font-size: 10.5px; font-weight: 700; letter-spacing: 0.05em;
}}
.chandra-cat-bar {{
  display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;
  margin: 0 0 16px 0; padding: 10px 14px; border-radius: 12px;
  background: rgba(10,14,22,0.82); border: 1px solid rgba(103,232,249,0.22);
}}
.cx-cat-btn {{
  appearance: none;
  border: 1px solid rgba(148,163,184,0.25);
  background: rgba(8,14,24,0.85); color: #c8d8e8;
  padding: 6px 13px; border-radius: 999px;
  font-size: 12px; font-weight: 600; cursor: pointer;
  transition: all 0.15s ease;
}}
.cx-cat-btn:hover {{ border-color: rgba(103,232,249,0.65); color: #fff; }}
.cx-cat-btn.active {{
  background: linear-gradient(135deg, rgba(103,232,249,0.20), rgba(167,139,250,0.22));
  border-color: #67e8f9; color: #f0f9ff;
}}

/* Gallery card high-res quick action bar */
.cx-card-actions {{
  display: flex; align-items: center; gap: 6px;
  padding: 0 12px 12px; margin-top: auto;
}}
.cx-card-btn {{
  appearance: none;
  flex: 1; min-width: 0;
  display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  padding: 7px 9px; border-radius: 8px;
  font-family: var(--sans); font-size: 11.5px; font-weight: 600;
  cursor: pointer; text-decoration: none;
  border: 1px solid rgba(148,163,184,0.24);
  background: rgba(12, 18, 30, 0.92); color: #dbeafe;
  transition: all 0.14s ease;
  white-space: nowrap;
}}
.cx-card-btn:hover {{
  border-color: rgba(103,232,249,0.68); color: #fff;
  background: rgba(14,165,233,0.18);
}}
.cx-card-btn.dl {{
  border-color: rgba(52,211,153,0.38); color: #a7f3d0;
  background: rgba(16,185,129,0.10);
}}
.cx-card-btn.dl:hover {{
  border-color: rgba(110,231,183,0.75); color: #ecfdf5;
  background: rgba(16,185,129,0.22);
}}
.roman-card .rc-body {{ padding-bottom: 10px; }}
.cx-heirloom-link {{
  color: #fde68a !important; font-weight: 600;
  border: 1px solid rgba(251,191,36,0.35);
  background: rgba(251,191,36,0.08);
  padding: 2px 8px; border-radius: 999px;
  display: inline-flex; align-items: center; gap: 4px;
  text-decoration: none !important;
}}
.cx-heirloom-link:hover {{ background: rgba(251,191,36,0.18); border-color: rgba(251,191,36,0.65); }}

/* Non-blocking Toast Notification */
#cxToast {{
  position: fixed;
  left: 50%; bottom: 22px; transform: translateX(-50%) translateY(16px);
  z-index: 10050;
  max-width: min(92vw, 520px);
  padding: 10px 16px;
  border-radius: 999px;
  background: rgba(8, 13, 24, 0.94);
  border: 1px solid rgba(103, 232, 249, 0.45);
  color: #f0f9ff;
  font-size: 12.5px; font-weight: 600; font-family: var(--sans);
  box-shadow: 0 12px 34px rgba(0,0,0,0.65);
  backdrop-filter: blur(10px);
  opacity: 0; pointer-events: none;
  transition: opacity 0.2s ease, transform 0.2s ease;
  text-align: center;
}}
#cxToast.visible {{ opacity: 1; transform: translateX(-50%) translateY(0); }}
#cxToast.ok {{ border-color: rgba(52, 211, 153, 0.65); color: #d1fae5; }}
#cxToast.err {{ border-color: rgba(248, 113, 113, 0.72); color: #fee2e2; }}

/* High-Resolution Darkroom Lightbox Modal */
#cxLightbox {{
  display: none;
  position: fixed; inset: 0; z-index: 10000;
  background: rgba(2, 4, 9, 0.96);
  backdrop-filter: blur(10px);
  flex-direction: column;
  padding: 12px 16px 14px;
  box-sizing: border-box;
  overflow: hidden;
}}
#cxLightbox.open {{ display: flex; }}
.cx-lb-bar {{
  position: relative; z-index: 10;
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 8px 12px; padding-bottom: 10px;
  border-bottom: 1px solid rgba(148,163,184,0.16);
  flex-shrink: 0;
  background: rgba(2, 4, 9, 0.94);
}}
.cx-lb-title-wrap {{
  display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1 1 220px;
}}
.cx-lb-title {{
  font-family: Georgia, "Times New Roman", serif;
  font-size: 15px; font-weight: 700; color: #f8fafc;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}}
.cx-lb-res {{
  font-family: var(--mono); font-size: 10.5px; color: #67e8f9;
  background: rgba(14,165,233,0.12); border: 1px solid rgba(103,232,249,0.32);
  padding: 2px 7px; border-radius: 999px; flex-shrink: 0;
}}
.cx-lb-controls {{
  display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
}}
.cx-lb-stage {{
  position: relative; z-index: 1;
  flex: 1 1 auto; min-height: 0;
  display: flex; align-items: center; justify-content: center;
  overflow: hidden;
  background: radial-gradient(circle at center, rgba(15,23,42,0.35), rgba(2,4,9,0.98));
  border-radius: 10px; margin: 10px 0;
  border: 1px solid rgba(148,163,184,0.12);
  touch-action: none;
  cursor: grab;
}}
.cx-lb-stage.dragging {{ cursor: grabbing; }}
.cx-lb-img {{
  max-width: none; max-height: none;
  transform-origin: center center;
  user-select: none; -webkit-user-drag: none;
  box-shadow: 0 24px 64px rgba(0,0,0,0.85);
  border-radius: 2px;
  will-change: transform;
}}
.cx-lb-nav {{
  position: absolute; top: 50%; transform: translateY(-50%);
  width: 40px; height: 40px; border-radius: 50%;
  border: 1px solid rgba(148,163,184,0.32);
  background: rgba(5,9,18,0.78); color: #e2e8f0;
  font-size: 18px; cursor: pointer; z-index: 4;
  display: flex; align-items: center; justify-content: center;
  transition: all 0.14s ease;
}}
.cx-lb-nav:hover {{ border-color: #67e8f9; color: #fff; background: rgba(14,165,233,0.24); }}
.cx-lb-prev {{ left: 12px; }}
.cx-lb-next {{ right: 12px; }}
.cx-lb-foot {{
  position: relative; z-index: 10;
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 8px 14px; flex-shrink: 0;
  font-size: 11.5px; color: #94a3b8;
  background: rgba(2, 4, 9, 0.94);
}}
.cx-lb-foot a {{ color: #67e8f9; text-decoration: none; }}
.cx-lb-foot a:hover {{ text-decoration: underline; }}
.cx-lb-downloads {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}
@media (max-width: 640px) {{
  #cxLightbox {{ padding: 10px 10px 12px; }}
  .cx-lb-title {{ font-size: 13px; }}
  .cx-lb-nav {{ width: 34px; height: 34px; font-size: 15px; }}
  .cx-lb-prev {{ left: 6px; }}
  .cx-lb-next {{ right: 6px; }}
  .cx-pill {{ padding: 5px 9px; font-size: 11.5px; }}
}}
/* Location Grouping, Search & Multi-Edition Switcher */
.cx-filter-top {{
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 10px; width: 100%; margin-bottom: 10px;
}}
.cx-view-toggle {{
  display: inline-flex; align-items: center; gap: 4px;
  padding: 3px; border-radius: 999px;
  background: rgba(9, 14, 24, 0.92);
  border: 1px solid rgba(103, 232, 249, 0.28);
}}
.cx-view-btn {{
  appearance: none; border: 0; background: transparent;
  color: #94a3b8; font-size: 11.5px; font-weight: 700;
  padding: 5px 12px; border-radius: 999px; cursor: pointer;
  font-family: var(--sans); transition: all 0.16s ease; white-space: nowrap;
}}
.cx-view-btn:hover {{ color: #e2e8f0; }}
.cx-view-btn.active {{
  background: linear-gradient(135deg, rgba(103,232,249,0.22), rgba(167,139,250,0.24));
  color: #f0f9ff;
  box-shadow: 0 0 12px rgba(103,232,249,0.18);
}}
.cx-search {{
  flex: 1 1 240px; max-width: 360px; min-width: 180px;
  background: rgba(6, 10, 18, 0.94);
  color: #e2e8f0;
  border: 1px solid rgba(148, 163, 184, 0.28);
  border-radius: 999px;
  padding: 7px 14px; font-size: 12.5px;
  font-family: var(--sans); outline: none;
  transition: border-color 0.15s ease, box-shadow 0.15s ease;
}}
.cx-search::placeholder {{ color: #64748b; }}
.cx-search:focus {{
  border-color: rgba(103, 232, 249, 0.65);
  box-shadow: 0 0 0 2px rgba(103, 232, 249, 0.14);
}}
.cx-loc-badge {{
  position: absolute; top: 10px; right: 10px; z-index: 3;
  font-family: var(--mono); font-size: 10px; font-weight: 700;
  letter-spacing: 0.04em; text-transform: uppercase;
  color: #fef3c7;
  background: rgba(15, 23, 42, 0.86);
  border: 1px solid rgba(251, 191, 36, 0.58);
  padding: 3px 8px; border-radius: 999px;
  backdrop-filter: blur(6px);
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.55);
}}
.cx-editions-bar {{
  display: none; flex-direction: column; gap: 7px;
  margin-top: 10px; padding: 10px 12px;
  border-radius: 12px;
  background: rgba(14, 165, 233, 0.06);
  border: 1px solid rgba(103, 232, 249, 0.28);
}}
.cx-editions-bar.visible {{ display: flex; }}
.cx-ed-head {{
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 8px; font-size: 11px; font-weight: 700; letter-spacing: 0.06em;
  text-transform: uppercase; color: #67e8f9;
}}
.cx-ed-strip {{
  display: flex; flex-wrap: wrap; gap: 6px;
  max-height: 112px; overflow-y: auto;
  padding: 2px 2px 4px 0;
  scrollbar-width: thin;
  scrollbar-color: rgba(103, 232, 249, 0.35) rgba(10, 16, 28, 0.45);
}}
.cx-ed-strip::-webkit-scrollbar {{ width: 6px; height: 6px; }}
.cx-ed-strip::-webkit-scrollbar-track {{ background: rgba(10, 16, 28, 0.45); border-radius: 999px; }}
.cx-ed-strip::-webkit-scrollbar-thumb {{ background: rgba(103, 232, 249, 0.35); border-radius: 999px; }}
.cx-ed-strip::-webkit-scrollbar-thumb:hover {{ background: rgba(103, 232, 249, 0.58); }}
.cx-ed-chip {{
  appearance: none; flex-shrink: 0;
  background: rgba(10, 16, 28, 0.92);
  color: #cbd5e1;
  border: 1px solid rgba(148, 163, 184, 0.28);
  border-radius: 999px; padding: 4px 10px;
  font-size: 11px; font-weight: 600;
  cursor: pointer; font-family: var(--sans);
  transition: all 0.14s ease; white-space: nowrap;
}}
.cx-ed-chip:hover {{ color: #fff; border-color: rgba(103, 232, 249, 0.55); }}
.cx-ed-chip.active {{
  background: linear-gradient(135deg, rgba(103,232,249,0.22), rgba(167,139,250,0.25));
  color: #f0f9ff; border-color: rgba(103,232,249,0.82);
  box-shadow: 0 0 12px rgba(103,232,249,0.18);
}}
{MARKER_CSS_END}
"""

CHANDRA_SECTION_HTML = f"""{MARKER_HTML_START}
<section id="chandraSection" aria-label="Chandra X-Ray Observatory Interactive Overlay Studio &amp; Museum Plates">
  <div class="roman-banner" style="border-color:rgba(103,232,249,0.36);background:linear-gradient(135deg, rgba(14,165,233,0.12), rgba(139,92,246,0.10) 55%, rgba(10,14,22,0.86));">
    <div>
      <h2 style="color:#cffafe;">Chandra X-Ray Observatory &middot; Multi-Band Overlay Studio</h2>
      <p>Museum-grade Obsidian HDR plates pairing NASA&rsquo;s flagship Chandra X-ray data (0.5&ndash;10 keV) with JWST, Hubble, Spitzer, WISE, optical &amp; radio layers &mdash; anchored by our re-mastered Dec 16, 2026 <strong>NGC 2264 &ldquo;Blue Spruce&rdquo; Christmas Tree Cluster</strong>. Toggle wavelengths, remap X-ray photon palettes, peel layers with the swipe curtain, pulse flaring stars, and export framed archival PNG prints.</p>
    </div>
    <div class="roman-stats">
      <div class="roman-stat"><div class="rs-k">Plates</div><div class="rs-v" id="chandraStatCount">24 CXC</div></div>
      <div class="roman-stat"><div class="rs-k">Featured</div><div class="rs-v">Dec 16, 2026</div></div>
      <div class="roman-stat"><div class="rs-k">Energy Band</div><div class="rs-v">0.5&ndash;10 keV</div></div>
      <div class="roman-stat"><div class="rs-k">Compositor</div><div class="rs-v">Live Canvas</div></div>
    </div>
  </div>

  <!-- Interactive X-Ray Overlay Studio -->
  <div class="cx-studio" id="cxStudio" role="region" aria-label="Interactive X-Ray Overlay Studio">
    <div class="cx-stage-col">
      <div class="cx-toolbar">
        <div class="cx-mode-group" role="tablist" aria-label="Studio view mode">
          <button type="button" class="cx-pill active" id="cxModeOverlay" role="tab" aria-selected="true">&#10022; Overlay Studio</button>
          <button type="button" class="cx-pill" id="cxModeSwipe" role="tab" aria-selected="false">&#9703; Swipe Curtain</button>
          <button type="button" class="cx-pill" id="cxModePulse" role="tab" aria-selected="false">&#9673; Living Pulse</button>
        </div>
        <div class="cx-action-group">
          <button type="button" class="cx-pill" id="cxFrameToggle" aria-pressed="false">&#9635; Museum Mat</button>
          <button type="button" class="cx-pill" id="cxFullViewBtn" title="Inspect plate at full native resolution with zoom &amp; pan">&#9974; View Full-Res</button>
          <button type="button" class="cx-pill cx-btn-dl" id="cxDownloadMasterBtn" title="Download unframed full-resolution museum master JPEG">&#8681; Full-Res JPG</button>
          <button type="button" class="cx-pill cx-btn-primary" id="cxExportBtn" title="Export your custom overlay framed as an archival PNG at native resolution">&#8681; Framed PNG</button>
          <button type="button" class="cx-pill" id="cxResetBtn">&#8634; Reset</button>
        </div>
      </div>

      <div class="cx-canvas-wrap" id="cxCanvasWrap">
        <canvas id="cxCanvas" aria-label="Interactive multi-wavelength X-ray composite canvas"></canvas>
        <div class="cx-swipe-badge cx-swipe-left" id="cxBadgeLeft">X-Ray + Composite</div>
        <div class="cx-swipe-badge cx-swipe-right" id="cxBadgeRight">Base Layer</div>
        <div class="cx-swipe-line" id="cxSwipeLine"><div class="cx-swipe-knob">&#8596;</div></div>
        <div class="cx-loading" id="cxLoading">Loading multi-band layers&hellip;</div>
        <div class="cx-frame-plaque" id="cxFramePlaque">
          <strong id="cxPlaqueTitle">NGC 2264 &middot; Christmas Tree Cluster</strong>
          <span id="cxPlaqueSub">OURANOS &middot; IRIS ARCHIVAL PLATE</span>
        </div>
      </div>

      <div class="cx-meta-bar">
        <div class="cx-meta-top">
          <div>
            <div class="cx-title"><span class="cx-plate-tag" id="cxPlateId">CH-001</span><span id="cxTitle">Loading&hellip;</span></div>
          </div>
          <div class="cx-nav-pair">
            <button type="button" class="cx-pill" id="cxPrevPlate" aria-label="Previous Chandra plate">&larr; Prev</button>
            <button type="button" class="cx-pill" id="cxNextPlate" aria-label="Next Chandra plate">Next &rarr;</button>
          </div>
        </div>
        <div class="cx-specs" id="cxSpecs"></div>
        <div class="cx-note" id="cxNote"></div>
        <div class="cx-editions-bar" id="cxEditionsBar" aria-label="Other editions of this location">
          <div class="cx-ed-head">
            <span id="cxEdTitle">Location Editions</span>
            <span id="cxEdCount" style="color:#fde68a;font-family:var(--mono);"></span>
          </div>
          <div class="cx-ed-strip" id="cxEdStrip"></div>
        </div>
        <div class="cx-credit-row">
          <span id="cxCredit"></span>
          <span style="display:flex;flex-wrap:wrap;align-items:center;gap:10px;">
            <a id="cxHeirloomDl" class="cx-heirloom-link" href="#" style="display:none;">&#8681; Golden Heirloom JPG</a>
            <a id="cxRawLink" href="#" target="_blank" rel="noopener noreferrer">Open Full-Res JPG &nearr;</a>
            <a id="cxSourceLink" href="https://chandra.harvard.edu/photo/2026/winter/" target="_blank" rel="noopener noreferrer">Official NASA / CXC Release &nearr;</a>
          </span>
        </div>
      </div>
    </div>

    <aside class="cx-deck" aria-label="X-Ray Overlay Controls">
      <div class="cx-group">
        <div class="cx-g-lbl"><span>Curated Museum Presets</span></div>
        <div class="cx-presets" id="cxPresets"></div>
      </div>

      <div class="cx-group">
        <div class="cx-g-lbl"><span>Aligned Wavelength Layers</span><span id="cxLayerCount" style="color:#67e8f9;"></span></div>
        <div id="cxLayersList" style="display:flex;flex-direction:column;gap:8px;"></div>
      </div>

      <div class="cx-group">
        <div class="cx-g-lbl"><span>X-Ray Blend Mode</span></div>
        <div class="cx-presets" id="cxBlendModes">
          <button type="button" class="cx-chip active" data-blend="screen">Screen</button>
          <button type="button" class="cx-chip" data-blend="lighter">Add</button>
          <button type="button" class="cx-chip" data-blend="lighten">Lighten</button>
          <button type="button" class="cx-chip" data-blend="normal">Normal</button>
        </div>
      </div>

      <div class="cx-group">
        <div class="cx-g-lbl"><span>X-Ray Spectral Palette</span></div>
        <div class="cx-swatches" id="cxPalettes">
          <button type="button" class="cx-swatch active" data-pal="original"><i style="background:linear-gradient(135deg,#38bdf8,#c084fc,#f472b6)"></i>Original</button>
          <button type="button" class="cx-swatch" data-pal="diamond"><i style="background:linear-gradient(135deg,#e0f2fe,#67e8f9,#ffffff)"></i>Diamond</button>
          <button type="button" class="cx-swatch" data-pal="sapphire"><i style="background:linear-gradient(135deg,#1d4ed8,#38bdf8,#a5f3fc)"></i>Sapphire</button>
          <button type="button" class="cx-swatch" data-pal="gold"><i style="background:linear-gradient(135deg,#b45309,#fbbf24,#fef3c7)"></i>Gold</button>
          <button type="button" class="cx-swatch" data-pal="holiday"><i style="background:linear-gradient(135deg,#f43f5e,#fbbf24,#38bdf8)"></i>Holiday</button>
          <button type="button" class="cx-swatch" data-pal="violet"><i style="background:linear-gradient(135deg,#7c3aed,#e879f9,#f5d0fe)"></i>Amethyst</button>
        </div>
      </div>

      <div class="cx-group">
        <div class="cx-g-lbl"><span>Fine Optical Mastering</span></div>
        <div class="cx-slider-row">
          <label for="cxGlowSlider">X-Ray Glow</label>
          <input type="range" id="cxGlowSlider" min="0" max="100" value="25" />
          <span class="cx-slider-val" id="cxGlowVal">25%</span>
        </div>
        <div class="cx-slider-row">
          <label for="cxStretchSlider">X-Ray Boost</label>
          <input type="range" id="cxStretchSlider" min="40" max="200" value="100" />
          <span class="cx-slider-val" id="cxStretchVal">1.0&times;</span>
        </div>
        <div class="cx-slider-row">
          <label for="cxDimSlider">Base Velvet</label>
          <input type="range" id="cxDimSlider" min="0" max="80" value="0" />
          <span class="cx-slider-val" id="cxDimVal">0%</span>
        </div>
        <div class="cx-slider-row" id="cxPulseSpeedRow" style="display:none;">
          <label for="cxPulseSpeed">Pulse Speed</label>
          <input type="range" id="cxPulseSpeed" min="20" max="220" value="100" />
          <span class="cx-slider-val" id="cxPulseSpeedVal">1.0&times;</span>
        </div>
      </div>

      <div class="cx-pulse-note" id="cxHonestyNote">
        <strong>Scientific Honesty:</strong> Every point source and filament derives from real NASA/CXC/SAO, JWST, Hubble, or ground data. Palette remaps and Living Pulse gently emphasize X-ray locations visually rather than depicting real-time variability.
      </div>
    </aside>
  </div>

  <!-- Filterable Museum Gallery -->
  <div class="chandra-cat-bar" role="region" aria-label="Chandra plate category filter">
    <div class="cx-filter-top">
      <div class="cx-view-toggle" role="group" aria-label="Gallery grouping mode">
        <button type="button" class="cx-view-btn active" id="cxViewGrouped">Grouped by Location</button>
        <button type="button" class="cx-view-btn" id="cxViewAll">All Plates</button>
      </div>
      <input type="search" class="cx-search" id="cxSearch" placeholder="Search object, constellation, ObsID, or CH-#…" aria-label="Search Chandra locations and plates" />
    </div>
    <div class="roman-filter-btns" id="cxCatBar"></div>
    <div class="roman-filter-note" id="cxGalleryNote">Click any location to open its aligned multi-band layers and switch between all editions inside the X-Ray Overlay Studio above.</div>
  </div>
  <div class="roman-grid" id="chandraGrid"></div>
</section>

<!-- High-Resolution Darkroom Lightbox & Toast -->
<div id="cxLightbox" role="dialog" aria-modal="true" aria-label="High-resolution Chandra X-ray plate viewer" aria-hidden="true">
  <div class="cx-lb-bar">
    <div class="cx-lb-title-wrap">
      <span class="cx-plate-tag" id="cxLbPlateId">CH-001</span>
      <span class="cx-lb-title" id="cxLbTitle">Loading&hellip;</span>
      <span class="cx-lb-res" id="cxLbRes">&mdash;</span>
    </div>
    <div class="cx-lb-controls">
      <button type="button" class="cx-pill active" id="cxLbSrcMaster">Master JPG</button>
      <button type="button" class="cx-pill" id="cxLbSrcLive" title="Preview your current custom X-Ray Studio overlay at full native resolution">Live Overlay</button>
      <button type="button" class="cx-pill" id="cxLbZoomOut" aria-label="Zoom out">&minus;</button>
      <button type="button" class="cx-pill" id="cxLbZoomFit">Fit</button>
      <button type="button" class="cx-pill" id="cxLbZoom100">100%</button>
      <button type="button" class="cx-pill" id="cxLbZoomIn" aria-label="Zoom in">+</button>
      <span class="cx-lb-res" id="cxLbZoomPct" style="min-width:46px;text-align:center;">100%</span>
      <button type="button" class="cx-pill" id="cxLbClose" aria-label="Close high-resolution viewer">&times; Close</button>
    </div>
  </div>
  <div class="cx-lb-stage" id="cxLbStage">
    <button type="button" class="cx-lb-nav cx-lb-prev" id="cxLbPrev" aria-label="Previous plate">&larr;</button>
    <img class="cx-lb-img" id="cxLbImg" alt="High-resolution Chandra X-ray observatory plate" />
    <button type="button" class="cx-lb-nav cx-lb-next" id="cxLbNext" aria-label="Next plate">&rarr;</button>
  </div>
  <div class="cx-lb-foot">
    <div style="min-width:0;flex:1 1 260px;">
      <div id="cxLbMeta" style="color:#cbd5e1;"></div>
      <div style="margin-top:2px;font-size:10.5px;color:#7f8ea6;">Double-click or scroll to zoom &middot; Drag to pan &middot; &larr;/&rarr; step plates &middot; Esc close &middot; <a id="cxLbRawLink" href="#" target="_blank" rel="noopener noreferrer">Open Raw Image &nearr;</a></div>
    </div>
    <div class="cx-lb-downloads">
      <button type="button" class="cx-pill cx-btn-dl" id="cxLbDlMaster">&#8681; Full-Res JPG</button>
      <button type="button" class="cx-pill" id="cxLbDlLive">&#8681; Overlay PNG</button>
      <button type="button" class="cx-pill cx-btn-primary" id="cxLbDlFramed">&#8681; Framed Print PNG</button>
    </div>
  </div>
</div>
<div id="cxToast" role="status" aria-live="polite"></div>
{MARKER_HTML_END}
"""

def build_chandra_js(plates_json_str: str) -> str:
    return f"""{MARKER_JS_START}
const CHANDRA_PLATES = {plates_json_str};
const tabChandra = document.getElementById("tabChandra");
const portalChandra = document.getElementById("portalChandra");
const chandraSection = document.getElementById("chandraSection");
const chandraGrid = document.getElementById("chandraGrid");
const chc = document.getElementById("chandraTabCount");
const pchc = document.getElementById("portalChandraCount");
const csc = document.getElementById("chandraStatCount");
if (chc) chc.textContent = `${{CHANDRA_PLATES.length}} Plates`;
if (pchc) pchc.textContent = `${{CHANDRA_PLATES.length}} Plates`;
if (csc) csc.textContent = `${{CHANDRA_PLATES.length}} CXC`;

(function initChandraStudio() {{
  const canvas = document.getElementById("cxCanvas");
  if (!canvas || !CHANDRA_PLATES.length) return;
  const ctx = canvas.getContext("2d");
  const wrap = document.getElementById("cxCanvasWrap");
  const loadingEl = document.getElementById("cxLoading");
  const swipeLine = document.getElementById("cxSwipeLine");
  const badgeLeft = document.getElementById("cxBadgeLeft");
  const badgeRight = document.getElementById("cxBadgeRight");

  const imgCache = new Map();       // src -> Promise<HTMLImageElement>
  const paletteCanvas = document.createElement("canvas");
  const paletteCtx = paletteCanvas.getContext("2d", {{ willReadFrequently: true }});
  const baseCanvas = document.createElement("canvas");
  const baseCtx = baseCanvas.getContext("2d");
  const compCanvas = document.createElement("canvas");
  const compCtx = compCanvas.getContext("2d");
  const glowCanvas = document.createElement("canvas");
  const glowCtx = glowCanvas.getContext("2d");

  let activePlateIdx = 0;
  let loadedLayers = [];  // [{{meta, img}}]
  let layerState = {{}};    // id -> {{on, opacity}}
  let blendMode = "screen";
  let palette = "original";
  let glowAmt = 0.25;
  let stretchAmt = 1.0;
  let dimAmt = 0.0;
  let viewMode = "overlay"; // overlay | swipe | pulse
  let swipeFrac = 0.52;
  let framed = false;
  let pulseSpeed = 1.0;
  let pulseRaf = null;
  let pulseStart = performance.now();
  let activeCategory = "All";
  let viewGrouping = "grouped"; // grouped (1 card per location) | all (every edition)
  let searchQuery = "";
  let taintBlocked = false;
  let activePresetName = "";
  let cachedPalKey = "";

  // Group plates by canonical `location_key` (zero duplicates spread across grid!)
  const locMap = new Map();
  CHANDRA_PLATES.forEach((p, idx) => {{
    const key = p.location_key || (p.location || p.target || p.id || String(idx)).toLowerCase().replace(/[^a-z0-9]+/g, "-");
    const label = p.location || p.target || p.short_name || p.name;
    if (!locMap.has(key)) locMap.set(key, {{ key, label, items: [], indices: [], cats: new Set(), coverIdx: idx }});
    const g = locMap.get(key);
    g.items.push(p);
    g.indices.push(idx);
    if (p.category) g.cats.add(p.category);
    (p.tags || []).forEach((t) => g.cats.add(t));
  }});
  function pickCoverIdx(g) {{
    let best = g.indices[0], bestScore = -1;
    g.indices.forEach((idx) => {{
      const p = CHANDRA_PLATES[idx];
      const sc = (p.featured ? 1000 : 0) + ((p.layers || []).length * 100) + (p.release_date ? Number(String(p.release_date).slice(0,4)) || 0 : 0);
      if (sc > bestScore) {{ bestScore = sc; best = idx; }}
    }});
    return best;
  }}
  const LOCATION_GROUPS = Array.from(locMap.values()).map((g) => {{
    g.coverIdx = pickCoverIdx(g);
    g.cover = CHANDRA_PLATES[g.coverIdx];
    g.searchBlob = g.items.map((p) => `${{p.plate}} ${{p.name}} ${{p.short_name||""}} ${{p.target||""}} ${{p.location||""}} ${{p.constellation||""}} ${{p.obs_ids||""}} ${{p.category||""}} ${{p.note||""}}`).join(" ").toLowerCase();
    return g;
  }});
  let renderPending = false;
  let loadToken = 0;
  let layersReadyForIdx = -1;
  let toastTimer = null;

  const toastEl = document.getElementById("cxToast");
  function showToast(msg, kind = "", ms = 3200) {{
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.className = "visible" + (kind ? " " + kind : "");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {{ toastEl.classList.remove("visible"); }}, ms);
  }}

  function safeName(s) {{
    return String(s || "plate").replace(/[^a-zA-Z0-9._-]+/g, "_").replace(/^_+|_+$/g, "");
  }}

  function triggerBlobDownload(blob, filename) {{
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.rel = "noopener";
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {{
      a.remove();
      URL.revokeObjectURL(url);
    }}, 10000);
  }}

  async function downloadFileUrl(src, filename, btn) {{
    const cleanSrc = src.split("?")[0];
    const prevText = btn ? btn.innerHTML : null;
    if (btn && btn.tagName === "BUTTON") {{
      btn.disabled = true;
      btn.textContent = "Saving…";
    }}
    showToast(`Preparing ${{filename}}…`);
    try {{
      // Same-origin fetch -> Blob ensures clean filename & reliable Save across Chrome/Safari/Firefox
      const res = await fetch(bustUrl(src), {{ cache: "no-store" }});
      if (!res.ok) throw new Error(`HTTP ${{res.status}}`);
      const blob = await res.blob();
      triggerBlobDownload(blob, filename);
      const kb = Math.round(blob.size / 1024);
      showToast(`Downloaded ${{filename}} (${{kb >= 1024 ? (kb / 1024).toFixed(1) + " MB" : kb + " KB"}})`, "ok");
    }} catch (err) {{
      // Graceful fallback for file:// or restricted origins
      try {{
        const a = document.createElement("a");
        a.href = cleanSrc;
        a.download = filename;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.style.display = "none";
        document.body.appendChild(a);
        a.click();
        setTimeout(() => a.remove(), 1000);
        showToast(
          location.protocol === "file:"
            ? "Opened full-res image — serve over HTTP or right-click Save As"
            : `Triggered direct download: ${{filename}}`,
          "ok",
          4200
        );
      }} catch (e2) {{
        showToast(`Download failed (${{err.message || "blocked"}}) — use Open Full-Res JPG`, "err", 4800);
      }}
    }} finally {{
      if (btn && btn.tagName === "BUTTON") {{
        btn.disabled = false;
        btn.innerHTML = prevText;
      }}
    }}
  }}

  function canvasToPngBlob(cvs) {{
    return new Promise((resolve, reject) => {{
      if (typeof cvs.toBlob === "function") {{
        try {{
          cvs.toBlob((blob) => {{
            if (blob) resolve(blob);
            else reject(new Error("Canvas toBlob returned empty output"));
          }}, "image/png");
          return;
        }} catch (e) {{
          reject(e);
          return;
        }}
      }}
      try {{
        const dataUrl = cvs.toDataURL("image/png");
        const parts = dataUrl.split(",");
        const bstr = atob(parts[1]);
        const u8 = new Uint8Array(bstr.length);
        for (let i = 0; i < bstr.length; i++) u8[i] = bstr.charCodeAt(i);
        resolve(new Blob([u8], {{ type: "image/png" }}));
      }} catch (e) {{
        reject(e);
      }}
    }});
  }}

  const PALETTES = {{
    original: null,
    diamond: (l, r, g, b) => [
      Math.min(255, l * 215 + 45 * Math.pow(l, 2)),
      Math.min(255, l * 240 + 15 * Math.pow(l, 1.5)),
      Math.min(255, l * 255 + 30)
    ],
    sapphire: (l, r, g, b) => [
      Math.min(255, Math.pow(l, 1.7) * 195),
      Math.min(255, Math.pow(l, 1.05) * 215),
      Math.min(255, Math.pow(l, 0.72) * 255)
    ],
    gold: (l, r, g, b) => [
      Math.min(255, Math.pow(l, 0.72) * 255),
      Math.min(255, Math.pow(l, 1.15) * 215),
      Math.min(255, Math.pow(l, 2.2) * 155)
    ],
    holiday: (l, r, g, b) => {{
      // Preserve real photon-energy hues: push soft X-rays crimson-ruby, mid to champagne gold, hard to ice sapphire!
      const maxC = Math.max(r, g, b, 1);
      const rn = r / maxC, gn = g / maxC, bn = b / maxC;
      if (rn >= gn && rn >= bn) return [Math.min(255, l * 290), Math.min(255, l * 92), Math.min(255, l * 105)];
      if (gn >= bn) return [Math.min(255, l * 275), Math.min(255, l * 215), Math.min(255, l * 95)];
      return [Math.min(255, l * 115), Math.min(255, l * 225), Math.min(255, l * 295)];
    }},
    violet: (l, r, g, b) => [
      Math.min(255, Math.pow(l, 0.85) * 245),
      Math.min(255, Math.pow(l, 1.45) * 155),
      Math.min(255, Math.pow(l, 0.7) * 255)
    ],
  }};

  function loadImage(src) {{
    if (imgCache.has(src)) return imgCache.get(src);
    const p = new Promise((resolve, reject) => {{
      const im = new Image();
      im.decoding = "async";
      im.onload = () => resolve(im);
      im.onerror = reject;
      im.src = bustUrl(src);
    }});
    imgCache.set(src, p);
    return p;
  }}

  function prepareXraySource(xImg, w, h, plateId) {{
    const key = `${{plateId}}_${{w}}x${{h}}_${{palette}}_${{Math.round(stretchAmt * 100)}}`;
    if (cachedPalKey === key && paletteCanvas.width === w && paletteCanvas.height === h) {{
      return paletteCanvas;
    }}
    paletteCanvas.width = w;
    paletteCanvas.height = h;
    paletteCtx.clearRect(0, 0, w, h);
    paletteCtx.drawImage(xImg, 0, 0, w, h);
    if (taintBlocked || (palette === "original" && Math.abs(stretchAmt - 1.0) < 0.02)) {{
      cachedPalKey = key;
      return paletteCanvas;
    }}
    try {{
      const imgData = paletteCtx.getImageData(0, 0, w, h);
      const d = imgData.data;
      const fn = PALETTES[palette];
      const boost = stretchAmt;
      for (let i = 0; i < d.length; i += 4) {{
        const r = d[i], g = d[i + 1], b = d[i + 2];
        if (r < 6 && g < 6 && b < 6) continue;
        if (fn) {{
          const l = Math.min(1, ((0.2126 * r + 0.7152 * g + 0.0722 * b) / 255) * boost);
          const out = fn(l, r, g, b);
          d[i] = out[0]; d[i + 1] = out[1]; d[i + 2] = out[2];
        }} else {{
          d[i] = Math.min(255, r * boost);
          d[i + 1] = Math.min(255, g * boost);
          d[i + 2] = Math.min(255, b * boost);
        }}
      }}
      paletteCtx.putImageData(imgData, 0, 0);
      cachedPalKey = key;
    }} catch (err) {{
      taintBlocked = true;
      cachedPalKey = key;
    }}
    return paletteCanvas;
  }}

  function renderFrame(pulseFactor) {{
    if (!loadedLayers.length) return;
    const w = canvas.width, h = canvas.height;
    if (!w || !h) return;

    baseCtx.clearRect(0, 0, w, h);
    baseCtx.fillStyle = "#020306";
    baseCtx.fillRect(0, 0, w, h);

    // 1. Compose non-X-ray base stack onto baseCanvas
    let baseHasAny = false;
    loadedLayers.forEach((entry) => {{
      if (entry.meta.isXray) return;
      const st = layerState[entry.meta.id];
      if (!st || !st.on || st.opacity <= 0.005) return;
      baseCtx.save();
      baseCtx.globalAlpha = st.opacity;
      baseCtx.globalCompositeOperation = baseHasAny ? (entry.meta.blend === "normal" ? "source-over" : entry.meta.blend) : "source-over";
      baseCtx.drawImage(entry.img, 0, 0, w, h);
      baseCtx.restore();
      baseHasAny = true;
    }});
    if (dimAmt > 0.005) {{
      baseCtx.save();
      baseCtx.fillStyle = `rgba(2,4,9,${{dimAmt.toFixed(3)}})`;
      baseCtx.fillRect(0, 0, w, h);
      baseCtx.restore();
    }}

    // 2. Compose full stack (base + X-ray) onto compCanvas
    compCtx.clearRect(0, 0, w, h);
    compCtx.drawImage(baseCanvas, 0, 0);

    const xEntry = loadedLayers.find((e) => e.meta.isXray);
    if (xEntry) {{
      const st = layerState[xEntry.meta.id];
      if (st && st.on && st.opacity > 0.005) {{
        const pId = CHANDRA_PLATES[activePlateIdx].plate;
        const xSrc = prepareXraySource(xEntry.img, w, h, pId);
        const effOp = Math.min(1, st.opacity * (pulseFactor !== undefined ? pulseFactor : 1.0));
        const gOp = blendMode === "normal" ? "source-over" : blendMode;
        compCtx.save();
        compCtx.globalAlpha = effOp;
        compCtx.globalCompositeOperation = gOp;
        compCtx.drawImage(xSrc, 0, 0, w, h);
        // Optional second subtle pass for X-ray optical bloom / Airy glow
        if (glowAmt > 0.02 && typeof glowCtx.filter === "string") {{
          const gw = Math.max(120, Math.round(w * 0.25));
          const gh = Math.max(120, Math.round(h * 0.25));
          if (glowCanvas.width !== gw || glowCanvas.height !== gh) {{
            glowCanvas.width = gw; glowCanvas.height = gh;
          }}
          glowCtx.clearRect(0, 0, gw, gh);
          glowCtx.filter = "blur(6px)";
          glowCtx.drawImage(xSrc, 0, 0, gw, gh);
          glowCtx.filter = "none";
          compCtx.globalAlpha = Math.min(0.9, effOp * glowAmt * 0.92);
          compCtx.globalCompositeOperation = "screen";
          compCtx.drawImage(glowCanvas, 0, 0, w, h);
        }}
        compCtx.restore();
      }}
    }}

    // 3. Draw final output onto visible canvas (handling Swipe Curtain mode)
    ctx.clearRect(0, 0, w, h);
    if (viewMode === "swipe") {{
      const splitX = Math.round(w * swipeFrac);
      ctx.drawImage(baseCanvas, 0, 0);
      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, splitX, h);
      ctx.clip();
      ctx.drawImage(compCanvas, 0, 0);
      ctx.restore();
      updateSwipeHandlePosition();
    }} else {{
      ctx.drawImage(compCanvas, 0, 0);
    }}
  }}

  function scheduleRender() {{
    if (viewMode === "pulse") return; // animation loop drives frames
    if (renderPending) return;
    renderPending = true;
    requestAnimationFrame(() => {{
      renderPending = false;
      renderFrame(1.0);
    }});
  }}

  function updateSwipeHandlePosition() {{
    const rect = canvas.getBoundingClientRect();
    const wrapRect = wrap.getBoundingClientRect();
    if (!rect.width) return;
    const xPx = (rect.left - wrapRect.left) + rect.width * swipeFrac;
    swipeLine.style.left = `${{xPx}}px`;
  }}

  function stopPulse() {{
    if (pulseRaf) {{ cancelAnimationFrame(pulseRaf); pulseRaf = null; }}
  }}
  function startPulse() {{
    stopPulse();
    pulseStart = performance.now();
    function tick(now) {{
      if (viewMode !== "pulse") return;
      const t = ((now - pulseStart) / 1000) * pulseSpeed;
      // Smooth harmonic double-wave mimicking living flaring young stars
      const pf = 0.72 + 0.28 * (0.65 * Math.sin(t * 2.1) + 0.35 * Math.sin(t * 4.7 + 0.9) * 0.6 + 0.35);
      renderFrame(Math.max(0.28, Math.min(1.08, pf)));
      pulseRaf = requestAnimationFrame(tick);
    }}
    pulseRaf = requestAnimationFrame(tick);
  }}

  function setMode(m) {{
    viewMode = m;
    document.getElementById("cxModeOverlay").classList.toggle("active", m === "overlay");
    document.getElementById("cxModeOverlay").setAttribute("aria-selected", String(m === "overlay"));
    document.getElementById("cxModeSwipe").classList.toggle("active", m === "swipe");
    document.getElementById("cxModeSwipe").setAttribute("aria-selected", String(m === "swipe"));
    document.getElementById("cxModePulse").classList.toggle("active", m === "pulse");
    document.getElementById("cxModePulse").setAttribute("aria-selected", String(m === "pulse"));
    wrap.classList.toggle("swipe-mode", m === "swipe");
    swipeLine.classList.toggle("visible", m === "swipe");
    badgeLeft.classList.toggle("visible", m === "swipe");
    badgeRight.classList.toggle("visible", m === "swipe");
    document.getElementById("cxPulseSpeedRow").style.display = m === "pulse" ? "flex" : "none";
    if (m === "pulse") startPulse();
    else {{ stopPulse(); renderFrame(1.0); }}
  }}

  function syncSlidersUI() {{
    document.getElementById("cxGlowSlider").value = Math.round(glowAmt * 100);
    document.getElementById("cxGlowVal").textContent = `${{Math.round(glowAmt * 100)}}%`;
    document.getElementById("cxStretchSlider").value = Math.round(stretchAmt * 100);
    document.getElementById("cxStretchVal").textContent = `${{stretchAmt.toFixed(1)}}×`;
    document.getElementById("cxDimSlider").value = Math.round(dimAmt * 100);
    document.getElementById("cxDimVal").textContent = `${{Math.round(dimAmt * 100)}}%`;
    document.querySelectorAll("#cxBlendModes .cx-chip").forEach((b) => {{
      b.classList.toggle("active", b.dataset.blend === blendMode);
    }});
    document.querySelectorAll("#cxPalettes .cx-swatch").forEach((b) => {{
      b.classList.toggle("active", b.dataset.pal === palette);
    }});
    document.querySelectorAll("#cxPresets .cx-chip").forEach((b) => {{
      b.classList.toggle("active", b.dataset.preset === activePresetName);
    }});
  }}

  function buildLayerControls(plate) {{
    const listEl = document.getElementById("cxLayersList");
    document.getElementById("cxLayerCount").textContent = `${{plate.layers.length}} aligned`;
    listEl.innerHTML = "";
    plate.layers.forEach((lm) => {{
      const st = layerState[lm.id] || {{ on: lm.defaultOn, opacity: lm.defaultOpacity }};
      const row = document.createElement("div");
      row.className = "cx-layer-row";
      row.innerHTML =
        `<div class="cx-layer-head">` +
          `<label class="cx-layer-toggle">` +
            `<input type="checkbox" ${{st.on ? "checked" : ""}} data-lid="${{esc(lm.id)}}" />` +
            `<span class="cx-layer-dot" style="background:${{esc(lm.color || "#67e8f9")}};color:${{esc(lm.color || "#67e8f9")}}"></span>` +
            `<span title="${{esc(lm.label)}}">${{esc(lm.label)}}</span>` +
          `</label>` +
          `<div class="cx-layer-meta-right">` +
            `<span class="cx-band-tag">${{esc(lm.band)}}</span>` +
            `<button type="button" class="cx-layer-dl" title="Download full-resolution ${{esc(lm.label)}} layer JPG" aria-label="Download ${{esc(lm.label)}} layer">&#8681;</button>` +
          `</div>` +
        `</div>` +
        `<div class="cx-slider-row">` +
          `<label style="min-width:56px;">Opacity</label>` +
          `<input type="range" min="0" max="100" value="${{Math.round(st.opacity * 100)}}" data-opid="${{esc(lm.id)}}" />` +
          `<span class="cx-slider-val" data-opval="${{esc(lm.id)}}">${{Math.round(st.opacity * 100)}}%</span>` +
        `</div>`;
      const cb = row.querySelector("input[type=checkbox]");
      const rng = row.querySelector("input[type=range]");
      const val = row.querySelector(`[data-opval="${{lm.id}}"]`);
      const dlBtn = row.querySelector(".cx-layer-dl");
      dlBtn.onclick = (e) => {{
        e.stopPropagation();
        downloadFileUrl(lm.src, `IRIS_${{safeName(plate.plate)}}_${{safeName(plate.id)}}_layer_${{safeName(lm.id)}}.jpg`, null);
      }};
      cb.onchange = () => {{
        layerState[lm.id].on = cb.checked;
        activePresetName = ""; syncSlidersUI(); scheduleRender();
      }};
      rng.oninput = () => {{
        const v = Number(rng.value) / 100;
        layerState[lm.id].opacity = v;
        if (v > 0 && !cb.checked) {{ cb.checked = true; layerState[lm.id].on = true; }}
        val.textContent = `${{Math.round(v * 100)}}%`;
        activePresetName = ""; scheduleRender();
      }};
      listEl.appendChild(row);
    }});
  }}

  function buildPresetControls(plate) {{
    const el = document.getElementById("cxPresets");
    el.innerHTML = "";
    (plate.presets || []).forEach((pr, idx) => {{
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cx-chip" + (idx === 0 ? " active" : "");
      btn.dataset.preset = pr.name;
      btn.textContent = pr.name;
      btn.onclick = () => {{
        activePresetName = pr.name;
        Object.keys(pr.layers || {{}}).forEach((k) => {{
          if (!layerState[k]) layerState[k] = {{ on: false, opacity: 0 }};
          const op = Number(pr.layers[k]);
          layerState[k].opacity = op;
          layerState[k].on = op > 0.005;
        }});
        palette = pr.palette || "original";
        glowAmt = pr.glow !== undefined ? pr.glow : 0.22;
        stretchAmt = pr.stretch !== undefined ? pr.stretch : 1.0;
        dimAmt = pr.dim !== undefined ? pr.dim : 0.0;
        blendMode = pr.blend || "screen";
        cachedPalKey = "";
        buildLayerControls(plate);
        syncSlidersUI();
        scheduleRender();
      }};
      el.appendChild(btn);
    }});
  }}

  async function selectPlate(idx, scrollToStudio = false) {{
    const myToken = ++loadToken;
    activePlateIdx = (idx + CHANDRA_PLATES.length) % CHANDRA_PLATES.length;
    const plate = CHANDRA_PLATES[activePlateIdx];
    layersReadyForIdx = -1;
    loadingEl.classList.add("visible");

    // Highlight active gallery card (supports both grouped location cards & flat plate cards)
    const activeLocKey = plate.location_key || "";
    document.querySelectorAll("#chandraGrid .roman-card").forEach((c) => {{
      const match = viewGrouping === "grouped"
        ? (c.dataset.locKey && c.dataset.locKey === activeLocKey)
        : (c.dataset.plate === plate.plate);
      c.classList.toggle("cx-active", Boolean(match));
    }});

    // Render Location Editions Switcher when this location has >1 plate
    const edBar = document.getElementById("cxEditionsBar");
    const edTitle = document.getElementById("cxEdTitle");
    const edCount = document.getElementById("cxEdCount");
    const edStrip = document.getElementById("cxEdStrip");
    const grp = locMap.get(activeLocKey);
    if (edBar && grp && grp.indices.length > 1) {{
      edBar.classList.add("visible");
      edTitle.textContent = grp.label;
      const ordered = grp.indices.slice().reverse();
      const pos = ordered.indexOf(activePlateIdx);
      edCount.textContent = `Edition ${{pos + 1}} of ${{ordered.length}}`;
      edStrip.innerHTML = "";
      ordered.forEach((gIdx) => {{
        const ep = CHANDRA_PLATES[gIdx];
        const chip = document.createElement("button");
        chip.type = "button";
        const isOn = gIdx === activePlateIdx;
        chip.className = "cx-ed-chip" + (isOn ? " active" : "");
        chip.setAttribute("aria-pressed", isOn ? "true" : "false");
        chip.textContent = `${{ep.plate}} · ${{ep.short_name || ep.name}}`;
        chip.title = ep.name;
        chip.onclick = () => selectPlate(gIdx, false);
        edStrip.appendChild(chip);
      }});
      const actChip = edStrip.querySelector(".cx-ed-chip.active");
      if (actChip && typeof actChip.scrollIntoView === "function") {{
        actChip.scrollIntoView({{ block: "nearest", inline: "nearest" }});
      }}
    }} else if (edBar) {{
      edBar.classList.remove("visible");
    }}

    // Reset state to plate defaults
    layerState = {{}};
    plate.layers.forEach((lm) => {{
      layerState[lm.id] = {{ on: lm.defaultOn, opacity: lm.defaultOpacity }};
    }});
    const p0 = (plate.presets && plate.presets[0]) || {{}};
    palette = p0.palette || "original";
    glowAmt = p0.glow !== undefined ? p0.glow : 0.22;
    stretchAmt = p0.stretch !== undefined ? p0.stretch : 1.0;
    dimAmt = p0.dim !== undefined ? p0.dim : 0.0;
    blendMode = p0.blend || "screen";
    activePresetName = p0.name || "";
    cachedPalKey = "";

    // Update metadata UI
    document.getElementById("cxPlateId").textContent = plate.plate;
    document.getElementById("cxTitle").textContent = plate.name;
    document.getElementById("cxPlaqueTitle").textContent = plate.short_name || plate.name;
    document.getElementById("cxPlaqueSub").textContent = `${{plate.plate}} · ${{plate.coords}} · ${{plate.distance}} · OURANOS IRIS`;
    document.getElementById("cxSpecs").innerHTML =
      `<span><b>Constellation:</b> ${{esc(plate.constellation)}}</span>` +
      `<span><b>Distance:</b> ${{esc(plate.distance)}}</span>` +
      `<span><b>Coords:</b> ${{esc(plate.coords)}}</span>` +
      `<span><b>Exposure:</b> ${{esc(plate.exposure)}}</span>` +
      `<span><b>Released:</b> ${{esc(plate.release_date)}}</span>`;
    document.getElementById("cxNote").textContent = plate.note;
    document.getElementById("cxCredit").textContent = `Credit: ${{plate.credit}} · ${{plate.size}}`;
    const rawEl = document.getElementById("cxRawLink");
    if (rawEl) rawEl.href = plate.img;
    const heirloomEl = document.getElementById("cxHeirloomDl");
    if (heirloomEl) {{
      if (plate.plate === "CH-001") {{
        const hUrl = "chandra/img/ch001_ngc2264_hearth_museum.jpg";
        heirloomEl.style.display = "inline-flex";
        heirloomEl.href = hUrl;
        heirloomEl.onclick = (e) => {{
          e.preventDefault();
          downloadFileUrl(hUrl, "IRIS_CH-001_ngc2264_golden_heirloom_master.jpg", null);
        }};
      }} else {{
        heirloomEl.style.display = "none";
      }}
    }}
    const sl = document.getElementById("cxSourceLink");
    sl.href = /^https?:\\/\\//i.test(plate.source_url || "") ? plate.source_url : "#";

    buildPresetControls(plate);
    buildLayerControls(plate);
    syncSlidersUI();

    try {{
      const imgs = await Promise.all(plate.layers.map((lm) => loadImage(lm.src)));
      if (myToken !== loadToken) return;
      loadedLayers = plate.layers.map((lm, i) => ({{ meta: lm, img: imgs[i] }}));
      layersReadyForIdx = activePlateIdx;
      // Set preview canvas size capped smartly for crisp 60 FPS blending (exports always use native full res!)
      const ref = imgs[0];
      const maxDim = 1280;
      let cw = ref.naturalWidth, ch = ref.naturalHeight;
      if (Math.max(cw, ch) > maxDim) {{
        const sc = maxDim / Math.max(cw, ch);
        cw = Math.round(cw * sc); ch = Math.round(ch * sc);
      }}
      canvas.width = cw; canvas.height = ch;
      baseCanvas.width = cw; baseCanvas.height = ch;
      compCanvas.width = cw; compCanvas.height = ch;
      cachedPalKey = "";
      if (viewMode === "pulse") startPulse();
      else renderFrame(1.0);
    }} catch (err) {{
      if (myToken !== loadToken) return;
      console.error("Failed loading Chandra layers:", err);
      showToast("Could not load multi-band layers — Full-Res JPG download is still available", "err", 4200);
    }} finally {{
      if (myToken === loadToken) loadingEl.classList.remove("visible");
    }}
    if (scrollToStudio) {{
      document.getElementById("cxStudio").scrollIntoView({{ behavior: "smooth", block: "start" }});
    }}
  }}

  // Full-resolution offscreen composite renderer (uses original naturalWidth × naturalHeight!)
  function renderFullResCompositeCanvas() {{
    if (!loadedLayers.length || layersReadyForIdx !== activePlateIdx) return null;
    const ref = loadedLayers[0].img;
    const w = ref.naturalWidth, h = ref.naturalHeight;
    if (!w || !h) return null;

    const fullBase = document.createElement("canvas");
    fullBase.width = w; fullBase.height = h;
    const fbc = fullBase.getContext("2d");
    fbc.fillStyle = "#020306";
    fbc.fillRect(0, 0, w, h);

    let baseHasAny = false;
    loadedLayers.forEach((entry) => {{
      if (entry.meta.isXray) return;
      const st = layerState[entry.meta.id];
      if (!st || !st.on || st.opacity <= 0.005) return;
      fbc.save();
      fbc.globalAlpha = st.opacity;
      fbc.globalCompositeOperation = baseHasAny ? (entry.meta.blend === "normal" ? "source-over" : entry.meta.blend) : "source-over";
      fbc.drawImage(entry.img, 0, 0, w, h);
      fbc.restore();
      baseHasAny = true;
    }});
    if (dimAmt > 0.005) {{
      fbc.save();
      fbc.fillStyle = `rgba(2,4,9,${{dimAmt.toFixed(3)}})`;
      fbc.fillRect(0, 0, w, h);
      fbc.restore();
    }}

    const xEntry = loadedLayers.find((e) => e.meta.isXray);
    if (xEntry) {{
      const st = layerState[xEntry.meta.id];
      if (st && st.on && st.opacity > 0.005) {{
        const xCvs = document.createElement("canvas");
        xCvs.width = w; xCvs.height = h;
        const xc = xCvs.getContext("2d", {{ willReadFrequently: true }});
        xc.drawImage(xEntry.img, 0, 0, w, h);
        if (!taintBlocked && (palette !== "original" || Math.abs(stretchAmt - 1.0) >= 0.02)) {{
          try {{
            const imgData = xc.getImageData(0, 0, w, h);
            const d = imgData.data;
            const fn = PALETTES[palette];
            const boost = stretchAmt;
            for (let i = 0; i < d.length; i += 4) {{
              const r = d[i], g = d[i + 1], b = d[i + 2];
              if (r < 6 && g < 6 && b < 6) continue;
              if (fn) {{
                const l = Math.min(1, ((0.2126 * r + 0.7152 * g + 0.0722 * b) / 255) * boost);
                const out = fn(l, r, g, b);
                d[i] = out[0]; d[i + 1] = out[1]; d[i + 2] = out[2];
              }} else {{
                d[i] = Math.min(255, r * boost);
                d[i + 1] = Math.min(255, g * boost);
                d[i + 2] = Math.min(255, b * boost);
              }}
            }}
            xc.putImageData(imgData, 0, 0);
          }} catch (err) {{
            taintBlocked = true;
          }}
        }}
        const gOp = blendMode === "normal" ? "source-over" : blendMode;
        fbc.save();
        fbc.globalAlpha = Math.min(1, st.opacity);
        fbc.globalCompositeOperation = gOp;
        fbc.drawImage(xCvs, 0, 0, w, h);
        if (glowAmt > 0.02 && typeof fbc.filter === "string") {{
          const gw = Math.max(160, Math.round(w * 0.25));
          const gh = Math.max(160, Math.round(h * 0.25));
          const gCvs = document.createElement("canvas");
          gCvs.width = gw; gCvs.height = gh;
          const gc = gCvs.getContext("2d");
          gc.filter = "blur(6px)";
          gc.drawImage(xCvs, 0, 0, gw, gh);
          gc.filter = "none";
          fbc.globalAlpha = Math.min(0.9, st.opacity * glowAmt * 0.92);
          fbc.globalCompositeOperation = "screen";
          fbc.drawImage(gCvs, 0, 0, w, h);
        }}
        fbc.restore();
      }}
    }}
    return fullBase;
  }}

  async function exportLiveCompositePng(btn) {{
    if (!loadedLayers.length || layersReadyForIdx !== activePlateIdx) {{
      showToast("Layers are still loading — try again in a moment", "err");
      return;
    }}
    const plate = CHANDRA_PLATES[activePlateIdx];
    const prev = btn ? btn.innerHTML : null;
    if (btn) {{ btn.disabled = true; btn.textContent = "Rendering…"; }}
    try {{
      const fullCvs = renderFullResCompositeCanvas();
      if (!fullCvs) throw new Error("Full-res layers unavailable");
      const blob = await canvasToPngBlob(fullCvs);
      const fname = `IRIS_${{safeName(plate.plate)}}_${{safeName(plate.id)}}_${{safeName(palette)}}_overlay.png`;
      triggerBlobDownload(blob, fname);
      showToast(`Downloaded ${{fname}} (${{fullCvs.width}}×${{fullCvs.height}})`, "ok");
    }} catch (err) {{
      showToast(
        location.protocol === "file:"
          ? "PNG export requires HTTP — falling back to Full-Res JPG download"
          : `Overlay PNG failed (${{err.message}}) — falling back to Full-Res JPG`,
        "err",
        4500
      );
      downloadFileUrl(plate.img, `IRIS_${{safeName(plate.plate)}}_${{safeName(plate.id)}}_master.jpg`, null);
    }} finally {{
      if (btn) {{ btn.disabled = false; btn.innerHTML = prev; }}
    }}
  }}

  async function exportFramedMuseumPng(btn) {{
    if (!loadedLayers.length || layersReadyForIdx !== activePlateIdx) {{
      showToast("Layers are still loading — try again in a moment", "err");
      return;
    }}
    const plate = CHANDRA_PLATES[activePlateIdx];
    const prev = btn ? btn.innerHTML : null;
    if (btn) {{ btn.disabled = true; btn.textContent = "Rendering…"; }}
    showToast(`Rendering full-res archival plate for ${{plate.plate}}…`);
    try {{
      const fullCvs = renderFullResCompositeCanvas();
      if (!fullCvs) throw new Error("Full-res layers unavailable");
      const iw = fullCvs.width, ih = fullCvs.height;
      const padX = Math.round(iw * 0.08);
      const padTop = Math.round(iw * 0.075);
      const padBot = Math.round(Math.max(150, iw * 0.16));
      const out = document.createElement("canvas");
      out.width = iw + padX * 2;
      out.height = ih + padTop + padBot;
      const oc = out.getContext("2d");

      oc.fillStyle = "#06080d";
      oc.fillRect(0, 0, out.width, out.height);

      const m = Math.round(padX * 0.36);
      oc.strokeStyle = "rgba(234,198,118,0.28)";
      oc.lineWidth = 1.5;
      oc.strokeRect(m, m, out.width - m * 2, out.height - m * 2);

      oc.strokeStyle = "rgba(234,198,118,0.52)";
      oc.lineWidth = 1.5;
      oc.strokeRect(padX - 4, padTop - 4, iw + 8, ih + 8);
      oc.drawImage(fullCvs, padX, padTop, iw, ih);

      const cx = out.width / 2;
      const ty = padTop + ih + Math.round(padBot * 0.30);
      oc.textAlign = "center";
      oc.fillStyle = "#67e8f9";
      oc.font = `600 ${{Math.max(12, Math.round(iw * 0.013))}}px ui-monospace, SFMono-Regular, Menlo, monospace`;
      oc.fillText(`OURANOS · IRIS ARCHIVAL PLATE  ·  ${{plate.plate}}  ·  ${{plate.constellation.toUpperCase()}}`, cx, ty);

      oc.fillStyle = "#f8f4ea";
      oc.font = `700 ${{Math.max(22, Math.round(iw * 0.028))}}px Georgia, "Times New Roman", serif`;
      oc.fillText(plate.short_name || plate.name, cx, ty + Math.round(iw * 0.038));

      oc.fillStyle = "#b7c4d6";
      oc.font = `500 ${{Math.max(12, Math.round(iw * 0.013))}}px ui-monospace, SFMono-Regular, Menlo, monospace`;
      oc.fillText(`${{plate.coords}}  ·  ${{plate.distance}}  ·  ${{plate.exposure}}`, cx, ty + Math.round(iw * 0.068));

      oc.fillStyle = "#7c8ba1";
      oc.font = `400 ${{Math.max(10, Math.round(iw * 0.0105))}}px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`;
      oc.fillText(`Palette: ${{palette.toUpperCase()}}  ·  Blend: ${{blendMode.toUpperCase()}}  ·  ${{plate.credit}}`, cx, ty + Math.round(iw * 0.095));

      const blob = await canvasToPngBlob(out);
      const fname = `IRIS_${{safeName(plate.plate)}}_${{safeName(plate.id)}}_${{safeName(palette)}}_framed.png`;
      triggerBlobDownload(blob, fname);
      showToast(`Downloaded ${{fname}} (${{out.width}}×${{out.height}})`, "ok");
    }} catch (err) {{
      showToast(
        location.protocol === "file:"
          ? "Framed PNG export requires HTTP — saving Full-Res JPG instead"
          : `Framed PNG blocked (${{err.message}}) — saving Full-Res JPG instead`,
        "err",
        4500
      );
      downloadFileUrl(plate.img, `IRIS_${{safeName(plate.plate)}}_${{safeName(plate.id)}}_master.jpg`, null);
    }} finally {{
      if (btn) {{ btn.disabled = false; btn.innerHTML = prev; }}
    }}
  }}

  // Wire toolbar controls
  document.getElementById("cxModeOverlay").onclick = () => setMode("overlay");
  document.getElementById("cxModeSwipe").onclick = () => setMode("swipe");
  document.getElementById("cxModePulse").onclick = () => setMode("pulse");
  document.getElementById("cxPrevPlate").onclick = () => selectPlate(activePlateIdx - 1, false);
  document.getElementById("cxNextPlate").onclick = () => selectPlate(activePlateIdx + 1, false);
  document.getElementById("cxResetBtn").onclick = () => selectPlate(activePlateIdx, false);
  document.getElementById("cxFrameToggle").onclick = (e) => {{
    framed = !framed;
    wrap.classList.toggle("framed", framed);
    e.currentTarget.classList.toggle("active", framed);
    e.currentTarget.setAttribute("aria-pressed", String(framed));
    setTimeout(updateSwipeHandlePosition, 260);
  }};

  document.getElementById("cxGlowSlider").oninput = (e) => {{
    glowAmt = Number(e.target.value) / 100;
    document.getElementById("cxGlowVal").textContent = `${{e.target.value}}%`;
    activePresetName = ""; syncSlidersUI(); scheduleRender();
  }};
  document.getElementById("cxStretchSlider").oninput = (e) => {{
    stretchAmt = Number(e.target.value) / 100;
    document.getElementById("cxStretchVal").textContent = `${{stretchAmt.toFixed(1)}}×`;
    cachedPalKey = ""; activePresetName = ""; syncSlidersUI(); scheduleRender();
  }};
  document.getElementById("cxDimSlider").oninput = (e) => {{
    dimAmt = Number(e.target.value) / 100;
    document.getElementById("cxDimVal").textContent = `${{e.target.value}}%`;
    activePresetName = ""; syncSlidersUI(); scheduleRender();
  }};
  document.getElementById("cxPulseSpeed").oninput = (e) => {{
    pulseSpeed = Number(e.target.value) / 100;
    document.getElementById("cxPulseSpeedVal").textContent = `${{pulseSpeed.toFixed(1)}}×`;
  }};

  document.querySelectorAll("#cxBlendModes .cx-chip").forEach((b) => {{
    b.onclick = () => {{ blendMode = b.dataset.blend; activePresetName = ""; syncSlidersUI(); scheduleRender(); }};
  }});
  document.querySelectorAll("#cxPalettes .cx-swatch").forEach((b) => {{
    b.onclick = () => {{ palette = b.dataset.pal; cachedPalKey = ""; activePresetName = ""; syncSlidersUI(); scheduleRender(); }};
  }});

  // Swipe curtain pointer drag
  let dragging = false;
  function moveSwipe(clientX) {{
    const r = canvas.getBoundingClientRect();
    if (!r.width) return;
    swipeFrac = Math.max(0.02, Math.min(0.98, (clientX - r.left) / r.width));
    scheduleRender();
  }}
  wrap.addEventListener("pointerdown", (e) => {{
    if (viewMode !== "swipe") return;
    dragging = true;
    wrap.setPointerCapture(e.pointerId);
    moveSwipe(e.clientX);
  }});
  wrap.addEventListener("pointermove", (e) => {{ if (dragging) moveSwipe(e.clientX); }});
  wrap.addEventListener("pointerup", () => {{ dragging = false; }});
  wrap.addEventListener("pointercancel", () => {{ dragging = false; }});
  window.addEventListener("resize", () => {{ if (viewMode === "swipe") updateSwipeHandlePosition(); }});

  document.getElementById("cxDownloadMasterBtn").onclick = (e) => {{
    const p = CHANDRA_PLATES[activePlateIdx];
    downloadFileUrl(p.img, `IRIS_${{safeName(p.plate)}}_${{safeName(p.id)}}_master.jpg`, e.currentTarget);
  }};
  document.getElementById("cxExportBtn").onclick = (e) => exportFramedMuseumPng(e.currentTarget);
  document.getElementById("cxFullViewBtn").onclick = () => openLightbox(activePlateIdx, layersReadyForIdx === activePlateIdx ? "live" : "master");
  canvas.addEventListener("click", () => {{
    if (viewMode !== "swipe") openLightbox(activePlateIdx, layersReadyForIdx === activePlateIdx ? "live" : "master");
  }});

  // === High-Resolution Darkroom Lightbox ===
  const lb = document.getElementById("cxLightbox");
  const lbImg = document.getElementById("cxLbImg");
  const lbStage = document.getElementById("cxLbStage");
  const lbPlateId = document.getElementById("cxLbPlateId");
  const lbTitle = document.getElementById("cxLbTitle");
  const lbRes = document.getElementById("cxLbRes");
  const lbMeta = document.getElementById("cxLbMeta");
  const lbRawLink = document.getElementById("cxLbRawLink");
  const lbSrcMaster = document.getElementById("cxLbSrcMaster");
  const lbSrcLive = document.getElementById("cxLbSrcLive");
  const lbZoomPct = document.getElementById("cxLbZoomPct");
  const lbDlLive = document.getElementById("cxLbDlLive");
  const lbDlFramed = document.getElementById("cxLbDlFramed");

  let lbIdx = 0;
  let lbMode = "master"; // master | live
  let lbLiveUrl = "";
  let lbScale = 1;
  let lbFitScale = 1;
  let lbTx = 0, lbTy = 0;
  let lbPanning = false, lbStartX = 0, lbStartY = 0;

  function applyLbTransform() {{
    lbImg.style.transform = `translate(${{lbTx}}px, ${{lbTy}}px) scale(${{lbScale}})`;
    const isFit = Math.abs(lbScale - lbFitScale) < 0.015;
    lbZoomPct.textContent = `${{Math.round(lbScale * 100)}}%`;
  }}

  function fitLbImage() {{
    const nw = lbImg.naturalWidth, nh = lbImg.naturalHeight;
    if (!nw || !nh) return;
    const rect = lbStage.getBoundingClientRect();
    const availW = Math.max(120, rect.width - 28);
    const availH = Math.max(120, rect.height - 28);
    lbFitScale = Math.min(availW / nw, availH / nh, 1);
    lbScale = lbFitScale;
    lbTx = 0; lbTy = 0;
    lbRes.textContent = `${{nw}} × ${{nh}} px`;
    applyLbTransform();
  }}

  function setLbZoom(nextScale) {{
    const nw = lbImg.naturalWidth, nh = lbImg.naturalHeight;
    if (!nw || !nh) return;
    lbScale = Math.max(0.15, Math.min(5, nextScale));
    if (lbScale <= lbFitScale * 1.02) {{ lbTx = 0; lbTy = 0; }}
    applyLbTransform();
  }}

  function revokeLbLiveUrl() {{
    if (lbLiveUrl) {{ URL.revokeObjectURL(lbLiveUrl); lbLiveUrl = ""; }}
  }}

  async function renderLbPlate() {{
    const plate = CHANDRA_PLATES[lbIdx];
    const isStudioMatch = lbIdx === activePlateIdx && layersReadyForIdx === activePlateIdx && loadedLayers.length > 0;
    if (lbMode === "live" && !isStudioMatch) lbMode = "master";

    lbPlateId.textContent = plate.plate;
    lbTitle.textContent = plate.name;
    lbMeta.textContent = `${{plate.constellation}} · ${{plate.distance}} · ${{plate.coords}} · ${{plate.credit}}`;
    lbRawLink.href = plate.img;
    lbSrcMaster.classList.toggle("active", lbMode === "master");
    lbSrcLive.classList.toggle("active", lbMode === "live");
    lbSrcLive.disabled = !isStudioMatch;
    lbSrcLive.title = isStudioMatch
      ? "Preview your current custom X-Ray Studio overlay at full native resolution"
      : "Load this plate into the Overlay Studio to preview custom live overlays";
    lbDlLive.disabled = !isStudioMatch;
    lbDlFramed.disabled = !isStudioMatch;

    revokeLbLiveUrl();
    if (lbMode === "live" && isStudioMatch) {{
      try {{
        const fullCvs = renderFullResCompositeCanvas();
        if (fullCvs) {{
          const blob = await canvasToPngBlob(fullCvs);
          lbLiveUrl = URL.createObjectURL(blob);
          lbImg.src = lbLiveUrl;
          return;
        }}
      }} catch (err) {{
        lbMode = "master";
        lbSrcMaster.classList.add("active");
        lbSrcLive.classList.remove("active");
      }}
    }}
    lbImg.src = bustUrl(plate.img);
  }}

  function openLightbox(idx, preferredMode = "master") {{
    lbIdx = (idx + CHANDRA_PLATES.length) % CHANDRA_PLATES.length;
    lbMode = preferredMode;
    lb.classList.add("open");
    lb.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
    renderLbPlate();
  }}

  function closeLightbox() {{
    lb.classList.remove("open");
    lb.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
    revokeLbLiveUrl();
  }}

  lbImg.onload = () => fitLbImage();
  lbSrcMaster.onclick = () => {{ lbMode = "master"; renderLbPlate(); }};
  lbSrcLive.onclick = () => {{ if (!lbSrcLive.disabled) {{ lbMode = "live"; renderLbPlate(); }} }};
  document.getElementById("cxLbClose").onclick = closeLightbox;
  document.getElementById("cxLbPrev").onclick = (e) => {{ e.stopPropagation(); lbIdx = (lbIdx - 1 + CHANDRA_PLATES.length) % CHANDRA_PLATES.length; lbMode = "master"; renderLbPlate(); }};
  document.getElementById("cxLbNext").onclick = (e) => {{ e.stopPropagation(); lbIdx = (lbIdx + 1) % CHANDRA_PLATES.length; lbMode = "master"; renderLbPlate(); }};
  document.getElementById("cxLbZoomFit").onclick = () => fitLbImage();
  document.getElementById("cxLbZoom100").onclick = () => {{ lbTx = 0; lbTy = 0; setLbZoom(1); }};
  document.getElementById("cxLbZoomIn").onclick = () => setLbZoom(lbScale * 1.35);
  document.getElementById("cxLbZoomOut").onclick = () => setLbZoom(lbScale / 1.35);
  document.getElementById("cxLbDlMaster").onclick = (e) => {{
    const p = CHANDRA_PLATES[lbIdx];
    downloadFileUrl(p.img, `IRIS_${{safeName(p.plate)}}_${{safeName(p.id)}}_master.jpg`, e.currentTarget);
  }};
  lbDlLive.onclick = (e) => exportLiveCompositePng(e.currentTarget);
  lbDlFramed.onclick = (e) => exportFramedMuseumPng(e.currentTarget);

  lbImg.ondblclick = (e) => {{
    e.stopPropagation();
    if (Math.abs(lbScale - lbFitScale) < 0.03 && lbFitScale < 0.98) {{ lbTx = 0; lbTy = 0; setLbZoom(1); }}
    else fitLbImage();
  }};
  lbStage.addEventListener("wheel", (e) => {{
    if (!lb.classList.contains("open")) return;
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.18 : 1 / 1.18;
    setLbZoom(lbScale * factor);
  }}, {{ passive: false }});
  lbStage.addEventListener("pointerdown", (e) => {{
    if (e.target.closest("button")) return;
    lbPanning = true;
    lbStartX = e.clientX - lbTx;
    lbStartY = e.clientY - lbTy;
    lbStage.classList.add("dragging");
    lbStage.setPointerCapture(e.pointerId);
  }});
  lbStage.addEventListener("pointermove", (e) => {{
    if (!lbPanning) return;
    lbTx = e.clientX - lbStartX;
    lbTy = e.clientY - lbStartY;
    applyLbTransform();
  }});
  lbStage.addEventListener("pointerup", () => {{ lbPanning = false; lbStage.classList.remove("dragging"); }});
  lbStage.addEventListener("pointercancel", () => {{ lbPanning = false; lbStage.classList.remove("dragging"); }});
  lb.addEventListener("click", (e) => {{ if (e.target === lb) closeLightbox(); }});
  window.addEventListener("resize", () => {{ if (lb.classList.contains("open")) fitLbImage(); }});
  window.addEventListener("keydown", (e) => {{
    if (!lb.classList.contains("open")) return;
    if (e.key === "Escape") closeLightbox();
    else if (e.key === "ArrowLeft") {{ lbIdx = (lbIdx - 1 + CHANDRA_PLATES.length) % CHANDRA_PLATES.length; lbMode = "master"; renderLbPlate(); }}
    else if (e.key === "ArrowRight") {{ lbIdx = (lbIdx + 1) % CHANDRA_PLATES.length; lbMode = "master"; renderLbPlate(); }}
  }});

  // Build filter pills, view toggle, search & gallery grid (DEFAULT: 1 card per unique location!)
  const cats = ["All", "Winter Festival", "JWST + Chandra", "Nebulae", "Supernovae", "Galaxies", "Clusters", "Black Holes", "Stars", "Galactic Core", "Deep Fields", "Solar System"];
  const catBar = document.getElementById("cxCatBar");
  const btnGrouped = document.getElementById("cxViewGrouped");
  const btnAll = document.getElementById("cxViewAll");
  const searchInput = document.getElementById("cxSearch");
  if (btnGrouped) {{ btnGrouped.textContent = `By Location (${{LOCATION_GROUPS.length}})`; btnGrouped.setAttribute("aria-pressed", "true"); }}
  if (btnAll) {{ btnAll.textContent = `All Editions (${{CHANDRA_PLATES.length}})`; btnAll.setAttribute("aria-pressed", "false"); }}
  if (btnGrouped) btnGrouped.onclick = () => {{ viewGrouping = "grouped"; btnGrouped.classList.add("active"); btnGrouped.setAttribute("aria-pressed", "true"); if (btnAll) {{ btnAll.classList.remove("active"); btnAll.setAttribute("aria-pressed", "false"); }} renderChandraGallery(); }};
  if (btnAll) btnAll.onclick = () => {{ viewGrouping = "all"; btnAll.classList.add("active"); btnAll.setAttribute("aria-pressed", "true"); if (btnGrouped) {{ btnGrouped.classList.remove("active"); btnGrouped.setAttribute("aria-pressed", "false"); }} renderChandraGallery(); }};
  if (searchInput) searchInput.addEventListener("input", () => {{ searchQuery = searchInput.value.trim().toLowerCase(); renderChandraGallery(); }});

  function renderChandraGallery() {{
    const q = searchQuery;
    const isGrouped = viewGrouping === "grouped";
    const pool = isGrouped ? LOCATION_GROUPS : CHANDRA_PLATES;
    const matchCat = (entry, cat) => {{
      if (cat === "All") return true;
      return isGrouped ? entry.cats.has(cat) : (entry.category === cat || (entry.tags || []).includes(cat));
    }};
    const matchQ = (entry) => {{
      if (!q) return true;
      if (isGrouped) return entry.searchBlob.includes(q);
      return (`${{entry.plate}} ${{entry.name}} ${{entry.short_name||""}} ${{entry.target||""}} ${{entry.location||""}} ${{entry.constellation||""}} ${{entry.obs_ids||""}} ${{entry.note||""}}`).toLowerCase().includes(q);
    }};
    const list = pool.filter((e) => matchCat(e, activeCategory) && matchQ(e));

    catBar.innerHTML = "";
    cats.forEach((cat) => {{
      const cnt = pool.filter((e) => matchCat(e, cat) && matchQ(e)).length;
      const b = document.createElement("button");
      b.type = "button";
      b.className = "cx-cat-btn" + (cat === activeCategory ? " active" : "");
      b.textContent = `${{cat}} (${{cnt}})`;
      b.onclick = () => {{ activeCategory = cat; renderChandraGallery(); }};
      catBar.appendChild(b);
    }});

    chandraGrid.innerHTML = "";
    list.forEach((entry) => {{
      const item = isGrouped ? entry.cover : entry;
      const origIdx = isGrouped ? entry.coverIdx : CHANDRA_PLATES.indexOf(entry);
      const edCnt = isGrouped ? entry.indices.length : 1;
      const isAct = isGrouped
        ? (CHANDRA_PLATES[activePlateIdx] && CHANDRA_PLATES[activePlateIdx].location_key === entry.key)
        : (origIdx === activePlateIdx);
      const displayTitle = isGrouped ? entry.label : item.name;
      const card = document.createElement("article");
      card.className = "roman-card" + (isAct ? " cx-active" : "");
      card.dataset.plate = item.plate;
      if (isGrouped) card.dataset.locKey = entry.key;
      card.tabIndex = 0;
      card.setAttribute("role", "button");
      card.setAttribute("aria-label", isGrouped
        ? `Open ${{entry.label}} (${{edCnt}} ${{edCnt === 1 ? "edition" : "editions"}}) in X-Ray Overlay Studio`
        : `Load ${{item.plate}} — ${{item.name}} in X-Ray Overlay Studio`);
      const locBadge = (isGrouped && edCnt > 1)
        ? `<span class="cx-loc-badge">${{edCnt}} Editions</span>`
        : "";
      const metaSub = (isGrouped && edCnt > 1)
        ? `${{esc(item.constellation)}} · ${{esc(item.distance)}}<br>Cover: ${{esc(item.plate)}} · ${{edCnt}} stacked plates inside`
        : `${{esc(item.instrument)}} · ${{esc(item.distance)}}<br>${{esc(item.constellation)}} · ${{esc(item.release_date)}}`;
      card.innerHTML =
        `<div class="rc-img-wrap">` +
          `<span class="chandra-badge">${{esc(item.plate)}} · ${{item.layers.length}} LAYERS</span>` +
          locBadge +
          `<img loading="lazy" decoding="async" src="${{esc(bustUrl(item.thumb))}}" alt="${{esc(displayTitle)}}" />` +
        `</div>` +
        `<div class="rc-body">` +
          `<div class="rc-title">${{esc(displayTitle)}}</div>` +
          `<div class="rc-meta">${{metaSub}}</div>` +
          `<div class="rc-note">${{esc(item.note)}}</div>` +
        `</div>` +
        `<div class="cx-card-actions">` +
          `<button type="button" class="cx-card-btn cx-card-view" aria-label="View ${{esc(item.plate)}} full resolution">&#9974; Full-Res</button>` +
          `<button type="button" class="cx-card-btn dl cx-card-dl" aria-label="Download ${{esc(item.plate)}} high resolution JPG">&#8681; Download</button>` +
        `</div>`;
      const imgEl = card.querySelector("img");
      imgEl.onerror = () => {{ if (!imgEl.dataset.fb) {{ imgEl.dataset.fb = "1"; imgEl.src = bustUrl(item.img); }} }};
      card.querySelector(".cx-card-view").onclick = (e) => {{
        e.stopPropagation();
        openLightbox(origIdx, "master");
      }};
      card.querySelector(".cx-card-dl").onclick = (e) => {{
        e.stopPropagation();
        downloadFileUrl(item.img, `IRIS_${{safeName(item.plate)}}_${{safeName(item.id)}}_master.jpg`, e.currentTarget);
      }};
      card.onclick = () => selectPlate(origIdx, true);
      card.onkeydown = (e) => {{
        if (e.key === "Enter" || e.key === " ") {{ e.preventDefault(); selectPlate(origIdx, true); }}
      }};
      chandraGrid.appendChild(card);
    }});
    document.getElementById("cxGalleryNote").textContent = isGrouped
      ? `Showing ${{list.length}} unique locations (${{CHANDRA_PLATES.length}} total archival plates) — click any location to switch between all its epochs & bands inside the Studio.`
      : `Showing ${{list.length}} of ${{CHANDRA_PLATES.length}} individual Chandra editions.`;
  }}

  renderChandraGallery();
  // Lazy-load active plate when Chandra tab opens (so initial JWST load stays instantaneous!)
  let initialized = false;
  // Make sure the section also exposes clean direct access for external tests/links
  window.__openChandraLightbox = (idx, mode) => openLightbox(idx, mode || "master");
  window.__activateChandraStudio = () => {{
    if (!initialized) {{
      initialized = true;
      selectPlate(0, false);
    }}
  }};
  window.__pauseChandraPulse = () => stopPulse();
}})();
if (tabChandra) tabChandra.onclick = () => setObsView("chandra", true);
if (portalChandra) portalChandra.onclick = () => setObsView("chandra", true);
if (location.hash === "#chandra" || new URLSearchParams(location.search).get("obs") === "chandra") {{
  setObsView("chandra", false);
}}
{MARKER_JS_END}"""


def strip_between(text: str, start: str, end: str) -> str:
    pat = re.compile(re.escape(start) + r".*?" + re.escape(end) + r"\r?\n?", re.S)
    return pat.sub("", text)


def main():
    html = INDEX_HTML.read_text(encoding="utf-8")
    plates = json.loads(CHANDRA_JSON.read_text(encoding="utf-8"))
    plates_json_str = json.dumps(plates, ensure_ascii=False, separators=(",", ":"))

    # Remove previous injected blocks for idempotency
    html = strip_between(html, MARKER_CSS_START, MARKER_CSS_END)
    html = strip_between(html, MARKER_HTML_START, MARKER_HTML_END)
    html = strip_between(html, MARKER_JS_START, MARKER_JS_END)

    # 1. Inject CSS before </style>
    assert "</style>" in html, "Missing </style>"
    html = html.replace("</style>", CHANDRA_CSS + "\n</style>", 1)

    # 2. Add 4th hero portal card (#portalChandra) inside .portal-showcase
    if 'id="portalChandra"' not in html:
        chandra_card = (
            '  <button class="portal-card" id="portalChandra" data-portal="chandra" type="button" '
            'aria-label="Open Chandra X-Ray Observatory Archive &amp; Overlay Studio">\n'
            '    <img src="assets/portal_chandra.jpg?v=20261225c" alt="Chandra X-Ray Observatory Orion A, NGC 2264 Christmas Tree Cluster, and Cassiopeia A triptych" />\n'
            '    <div class="portal-overlay">\n'
            '      <div>\n'
            '        <div class="portal-eyebrow">X-Ray · ACIS 0.5–10 keV</div>\n'
            '        <div class="portal-title">Chandra X-Ray Observatory</div>\n'
            '        <div class="portal-sub">Live X-ray overlay studio &amp; museum plates</div>\n'
            '      </div>\n'
            f'      <div class="portal-count" id="portalChandraCount">{len(plates)} Plates</div>\n'
            '    </div>\n'
            '  </button>\n'
        )
        # Insert before closing </section> of portal-showcase
        m = re.search(r'(<section class="portal-showcase".*?)(</section>)', html, re.S)
        assert m, "Missing .portal-showcase"
        html = html[:m.end(1)] + chandra_card + html[m.start(2):]

    # 3. Add #tabChandra right after #tabHubble button in .obs-tabs
    if 'id="tabChandra"' not in html:
        tab_btn = (
            '  <button class="obs-tab" id="tabChandra" type="button" aria-pressed="false">\n'
            f'    Chandra X-Ray <span class="tab-pill" id="chandraTabCount">{len(plates)} Plates</span>\n'
            '  </button>\n'
        )
        m = re.search(r'(<button class="obs-tab" id="tabHubble".*?</button>\r?\n)', html, re.S)
        assert m, "Missing #tabHubble"
        html = html[:m.end(1)] + tab_btn + html[m.end(1):]

    # 4. Inject #chandraSection right before <div id="romanModal"
    anchor_modal = '<div id="romanModal"'
    assert anchor_modal in html, "Missing #romanModal"
    # Update static fallback count inside CHANDRA_SECTION_HTML cleanly
    section_html = CHANDRA_SECTION_HTML.replace(
        'id="chandraStatCount">24 CXC</div>',
        f'id="chandraStatCount">{len(plates)} CXC</div>',
    )
    html = html.replace(anchor_modal, section_html + "\n" + anchor_modal, 1)

    # 5. Wire Chandra into setObsView(...) and tab/portal click handlers
    if 'which === "chandra"' not in html:
        html = html.replace(
            'activeObs = (which === "roman" || which === "hubble" || which === "emerald" || which === "sapphire" || which === "amber" || which === "ruby") ? which : "jwst";',
            'activeObs = (which === "roman" || which === "hubble" || which === "chandra" || which === "emerald" || which === "sapphire" || which === "amber" || which === "ruby") ? which : "jwst";',
            1,
        )
        html = html.replace(
            'const isHubble = (activeObs === "hubble");',
            'const isHubble = (activeObs === "hubble");\n  const isChandra = (activeObs === "chandra");',
            1,
        )
        html = html.replace(
            'if (tabHubble) { tabHubble.classList.toggle("active-hubble", isHubble); tabHubble.setAttribute("aria-pressed", String(isHubble)); }',
            'if (tabHubble) { tabHubble.classList.toggle("active-hubble", isHubble); tabHubble.setAttribute("aria-pressed", String(isHubble)); }\n  if (typeof tabChandra !== "undefined" && tabChandra) { tabChandra.classList.toggle("active-chandra", isChandra); tabChandra.setAttribute("aria-pressed", String(isChandra)); }',
            1,
        )
        html = html.replace(
            'if (portalHubble) portalHubble.classList.toggle("active-portal", isHubble || isEmerald || isSapphire || isAmber || isRuby);',
            'if (portalHubble) portalHubble.classList.toggle("active-portal", isHubble || isEmerald || isSapphire || isAmber || isRuby);\n  if (typeof portalChandra !== "undefined" && portalChandra) portalChandra.classList.toggle("active-portal", isChandra);',
            1,
        )
        html = html.replace(
            'if (hubbleSection) hubbleSection.classList.toggle("active", isHubble);',
            'if (hubbleSection) hubbleSection.classList.toggle("active", isHubble);\n  if (typeof chandraSection !== "undefined" && chandraSection) chandraSection.classList.toggle("active", isChandra);\n  if (isChandra && typeof window.__activateChandraStudio === "function") window.__activateChandraStudio();\n  if (!isChandra && typeof window.__pauseChandraPulse === "function") window.__pauseChandraPulse();',
            1,
        )
        html = html.replace(
            'const target = isRoman ? romanSection : (isHubble ? hubbleSection :',
            'const target = isRoman ? romanSection : (isChandra ? chandraSection : (isHubble ? hubbleSection :',
            1,
        )
        # Close the extra parenthesis on that same line safely
        html = re.sub(
            r'(isChandra \? chandraSection : \(isHubble \? hubbleSection :.*?\)\)\)\)\));',
            r'\1);',
            html,
            count=1,
        )

    # 6. Inject Chandra JS block (including click wiring!) right before </script>
    chandra_js = build_chandra_js(plates_json_str)
    # Remove any legacy orphaned click_wiring from earlier runs
    html = re.sub(
        r'\n?if \(tabChandra\) tabChandra\.onclick = .*?setObsView\("chandra", false\);\s*\}\n?',
        '\n',
        html,
        flags=re.S,
    )
    end_script = html.rfind("</script>")
    assert end_script != -1, "Missing </script>"
    html = html[:end_script] + "\n" + chandra_js + "\n" + html[end_script:]

    INDEX_HTML.write_text(html, encoding="utf-8")
    print(f"OK! Integrated Chandra X-Ray tab & studio ({len(plates)} plates) into {INDEX_HTML}")
    print(f"Updated index.html size: {INDEX_HTML.stat().st_size / 1024:.1f} KB")


if __name__ == "__main__":
    main()
