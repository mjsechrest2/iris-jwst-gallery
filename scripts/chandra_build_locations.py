"""Assign canonical `location` and `location_key` fields to every plate in chandra_plates.json
so the Chandra gallery shows ONE unified Location Card per astronomical object (with all editions
switchable inside the Overlay Studio) instead of spreading repeated plates across the grid.

Usage:
    python scripts/chandra_build_locations.py
"""

from __future__ import annotations
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

REPO_DIR = Path(r"C:\Users\gayai\.gemini\antigravity\scratch\iris-jwst-gallery")
CHANDRA_JSON = REPO_DIR / "chandra_plates.json"

# Ordered canonical alias rules: (regex_on_combined_text, canonical_display_name)
# Tested against `target` first, then `name`, with carefully bounded regexes so
# distinct objects (e.g., NGC 602 vs NGC 604, 30 Dor B vs 30 Dor, Abell 1758 vs 1775) stay separate!
ALIAS_RULES: list[tuple[str, str]] = [
    # Iconic Supernova Remnants
    (r"\b(tycho|sn\s*1572|g120\.1\+0?1\.4)\b", "Tycho's SNR (SN 1572)"),
    (r"\b(cassiopeia\s*a|cas\s*a)\b", "Cassiopeia A (Cas A)"),
    (r"\b(kepler|sn\s*1604|g0?04\.5\+0?6\.8)\b", "Kepler's SNR (SN 1604)"),
    (r"\b(wr\s*124|m1[\-−]67)\b", "WR 124 (M1-67)"),
    (r"\b(snr\s*0540[\-−]?69\.3|snr\s*0540)\b", "SNR 0540−69.3 (LMC)"),
    (r"\b(crab\s*nebula|crab\s*pulsar|\bcrab\b(?!\s*twin)|messier\s*1\b|\bm1\b(?![\d\-−])|ngc\s*1952)\b", "Crab Nebula (M1)"),
    (r"\b(msh\s*15[\-−]?52|psr\s*b1509[\-−]?58|rcw\s*89|cosmic\s*hand)\b", "MSH 15−52 (PSR B1509−58)"),
    (r"\b(sn\s*1006|g327\.6\+14\.6)\b", "SN 1006"),
    (r"\b(sn\s*1987a|supernova\s*1987a|pwn\s*1987a)\b", "SN 1987A (LMC)"),
    (r"\b(sn\s*1979c)\b", "SN 1979C (M100)"),
    (r"\b(sn\s*2008d)\b", "SN 2008D"),
    (r"\b(sn\s*2010jl)\b", "SN 2010jl"),
    (r"\b(sn\s*2006gy)\b", "SN 2006gy"),
    (r"\b(g292\.0\+1\.8|\bg292\b)\b", "G292.0+1.8"),
    (r"\b(g299\.2[\-−]2\.9|\bg299\b)\b", "G299.2−2.9"),
    (r"\b(g11\.2[\-−]0\.3|sn\s*386)\b", "G11.2−0.3 (SN 386)"),
    (r"\b(g1\.9\+0\.3)\b", "G1.9+0.3"),
    (r"\b(g21\.5[\-−]0\.9)\b", "G21.5−0.9"),
    (r"\b(g54\.1\+0\.3)\b", "G54.1+0.3"),
    (r"\b(g327\.2[\-−]0\.1)\b", "G327.2−0.1"),
    (r"\b(g344\.7[\-−]0\.1)\b", "G344.7−0.1"),
    (r"\b(g350\.1[\-−]0\.3)\b", "G350.1−0.3"),
    (r"\b(g352\.7[\-−]0\.1)\b", "G352.7−0.1"),
    (r"\b(g306\.3[\-−]0\.9)\b", "G306.3−0.9"),
    (r"\b(rcw\s*86|sn\s*185)\b", "RCW 86 (SN 185)"),
    (r"\b(rcw\s*103)\b", "RCW 103"),
    (r"\b(rcw\s*36)\b", "RCW 36"),
    (r"\b(rcw\s*108)\b", "RCW 108"),
    (r"\b(3c\s*58|psr\s*j0205\+6449|sn\s*1181)\b", "3C 58 (SN 1181)"),
    (r"\b(snr\s*1181|pa\s*30)\b", "Pa 30 (SNR 1181)"),
    (r"\b(snr\s*0509[\-−]?67\.5|snr\s*0509)\b", "SNR 0509−67.5 (LMC)"),
    (r"\b(snr\s*0519[\-−]?69\.0|snr\s*0519)\b", "SNR 0519−69.0 (LMC)"),
    (r"\b(snr\s*0103[\-−]?72\.6)\b", "SNR 0103−72.6 (SMC)"),
    (r"\b(snr\s*0104[\-−]?72\.3)\b", "SNR 0104−72.3 (SMC)"),
    (r"\b(1e\s*0102\.2[\-−]7219|e0102)\b", "1E 0102.2−7219 (SMC)"),
    (r"\b(n132d)\b", "N132D (LMC)"),
    (r"\b(n49\b|lha\s*120[\-−]n49)\b", "N49 (LMC)"),
    (r"\b(n63a)\b", "N63A (LMC)"),
    (r"\b(n103b)\b", "N103B (LMC)"),
    (r"\b(dem\s*l71)\b", "DEM L71 (LMC)"),
    (r"\b(dem\s*l238)\b", "DEM L238 (LMC)"),
    (r"\b(dem\s*l241)\b", "DEM L241 (LMC)"),
    (r"\b(dem\s*l50)\b", "DEM L50 (LMC)"),
    (r"\b(puppis\s*a)\b", "Puppis A"),
    (r"\b(vela\s*(pulsar|supernova|snr|remnant)?)\b", "Vela Pulsar & Remnant"),
    (r"\b(ic\s*443|jellyfish\s*nebula)\b", "IC 443 (Jellyfish Nebula)"),
    (r"\b(w49b)\b", "W49B"),
    (r"\b(w44)\b", "W44"),
    (r"\b(w28)\b", "W28"),
    (r"\b(w50|ss\s*433|manatee)\b", "SS 433 / W50 (Manatee)"),
    (r"\b(kes\s*75|kesteven\s*75)\b", "Kes 75"),
    (r"\b(kes\s*73)\b", "Kes 73"),
    (r"\b(kes\s*79)\b", "Kes 79"),
    (r"\b(gk\s*persei|gk\s*per)\b", "GK Persei (Fireworks Nova)"),
    (r"\b(circinus\s*x[\-−]1|cir\s*x[\-−]1)\b", "Circinus X-1"),
    (r"\b(v404\s*cygni|v404\s*cyg)\b", "V404 Cygni"),
    (r"\b(cygnus\s*x[\-−]1|cyg\s*x[\-−]1)\b", "Cygnus X-1"),
    (r"\b(cygnus\s*x[\-−]3|cyg\s*x[\-−]3)\b", "Cygnus X-3"),
    (r"\b(grs\s*1915\+105)\b", "GRS 1915+105"),
    (r"\b(gx\s*339[\-−]4)\b", "GX 339−4"),
    (r"\b(cygnus\s*loop|veil\s*nebula)\b", "Cygnus Loop (Veil Nebula)"),
    (r"\b(sgr\s*a\s*east|sagittarius\s*a\s*east)\b", "Sagittarius A East"),
    (r"\b(sgr\s*c|sagittarius\s*c)\b", "Sagittarius C"),
    (r"\b(arches\s*cluster|\barches\b)\b", "Arches Cluster"),
    (r"\b(quintuplet\s*cluster|\bquintuplet\b)\b", "Quintuplet Cluster"),
    (r"\b(g359\.13|galactic\s*bone)\b", "G359.13−0.20 (Galactic Bone)"),
    (r"\b(db00[\-−]6)\b", "DB00-6"),
    (r"\b(trumpler\s*14)\b", "Trumpler 14"),
    (r"\b(sagittarius\s*a\*?|sgr\s*a\*?|galactic\s*center|milky\s*way\s*(center|core))\b", "Sagittarius A* & Galactic Center"),

    # Nebulae & Star-Forming Regions
    (r"\b(30\s*doradus\s*b|n157b)\b", "30 Doradus B (N157B)"),
    (r"\b(30\s*doradus|tarantula\s*nebula|ngc\s*2070)\b", "30 Doradus (Tarantula Nebula)"),
    (r"\b(eta\s*carinae)\b", "Eta Carinae"),
    (r"\b(ngc\s*3324|cosmic\s*cliffs)\b", "NGC 3324 (Cosmic Cliffs)"),
    (r"\b(carina\s*nebula|ngc\s*3372|\bcarina\b)\b", "Carina Nebula (NGC 3372)"),
    (r"\b(ngc\s*2264|christmas\s*tree\s*cluster)\b", "NGC 2264 (Christmas Tree Cluster)"),
    (r"\b(orion\s*nebula|messier\s*42|\bm42\b|orion\s*a\b|trapezium)\b", "Orion Nebula (M42)"),
    (r"\b(eagle\s*nebula|pillars\s*of\s*creation|messier\s*16|\bm16\b)\b", "Eagle Nebula (M16)"),
    (r"\b(lagoon\s*nebula|messier\s*8\b|\bm8\b(?!\d))\b", "Lagoon Nebula (M8)"),
    (r"\b(rosette\s*nebula|ngc\s*2237|ngc\s*2244)\b", "Rosette Nebula"),
    (r"\b(cat'?s\s*eye|ngc\s*6543)\b", "Cat's Eye Nebula (NGC 6543)"),
    (r"\b(bd\+30[°d]?\s*3639)\b", "BD+30°3639"),
    (r"\b(ngc\s*7027)\b", "NGC 7027"),
    (r"\b(ngc\s*40\b|bow[\- ]tie\s*nebula)\b", "NGC 40 (Bow-Tie Nebula)"),
    (r"\b(mz\s*3|ant\s*nebula)\b", "Ant Nebula (Mz 3)"),
    (r"\b(ngc\s*6302|butterfly\s*nebula)\b", "Butterfly Nebula (NGC 6302)"),
    (r"\b(ngc\s*2392|eskimo\s*nebula)\b", "NGC 2392 (Eskimo Nebula)"),
    (r"\b(ngc\s*3242|ghost\s*of\s*jupiter)\b", "NGC 3242 (Ghost of Jupiter)"),
    (r"\b(ic\s*418|spirograph)\b", "IC 418 (Spirograph Nebula)"),
    (r"\b(ic\s*4593)\b", "IC 4593"),
    (r"\b(ngc\s*6357|lobster\s*nebula)\b", "NGC 6357 (Lobster Nebula)"),
    (r"\b(ngc\s*281\b|pacman\s*nebula)\b", "NGC 281 (Pacman Nebula)"),
    (r"\b(ngc\s*3576)\b", "NGC 3576"),
    (r"\b(ngc\s*3603)\b", "NGC 3603"),
    (r"\b(ngc\s*602\b)\b", "NGC 602 (SMC)"),
    (r"\b(ngc\s*604\b)\b", "NGC 604 (M33)"),
    (r"\b(ngc\s*6231)\b", "NGC 6231"),
    (r"\b(westerlund\s*1|\bwd1\b)\b", "Westerlund 1"),
    (r"\b(westerlund\s*2|\bwd2\b)\b", "Westerlund 2"),
    (r"\b(cygnus\s*ob2|cyg\s*ob2)\b", "Cygnus OB2"),
    (r"\b(47\s*tucanae|47\s*tuc|ngc\s*104)\b", "47 Tucanae (NGC 104)"),
    (r"\b(omega\s*centauri|ngc\s*5139)\b", "Omega Centauri"),
    (r"\b(terzan\s*5)\b", "Terzan 5"),
    (r"\b(smc\s*n19|\bn19\b)\b", "SMC N19"),
    (r"\b(w3\b|w3\s*star)\b", "W3 Star Nursery"),
    (r"\b(flame\s*nebula|ngc\s*2024)\b", "Flame Nebula (NGC 2024)"),
    (r"\b(rho\s*ophiuchi|rho\s*oph)\b", "Rho Ophiuchi"),
    (r"\b(coronet\s*cluster)\b", "Coronet Cluster"),
    (r"\b(r\s*aquarii)\b", "R Aquarii"),
    (r"\b(sirius\s*a|sirius\s*b|\bsirius\b)\b", "Sirius A & B"),
    (r"\b(alpha\s*centauri|alpha\s*cen)\b", "Alpha Centauri"),
    (r"\b(jupiter)\b", "Jupiter"),
    (r"\b(saturn)\b", "Saturn"),
    (r"\b(uranus)\b", "Uranus"),
    (r"\b(pluto)\b", "Pluto"),
    (r"\b(comet\s*tempel|tempel\s*1)\b", "Comet Tempel 1"),

    # Iconic Galaxies & AGN
    (r"\b(messier\s*87|\bm87\b|virgo\s*a)\b", "M87 (Virgo A)"),
    (r"\b(messier\s*84|\bm84\b|ngc\s*4374)\b", "M84 (NGC 4374)"),
    (r"\b(messier\s*82|\bm82\b|cigar\s*galaxy|ngc\s*3034)\b", "M82 (Cigar Galaxy)"),
    (r"\b(messier\s*81|\bm81\b|bode'?s\s*galaxy|ngc\s*3031)\b", "M81 (Bode's Galaxy)"),
    (r"\b(messier\s*83|\bm83\b|southern\s*pinwheel|ngc\s*5236)\b", "M83 (Southern Pinwheel)"),
    (r"\b(messier\s*51|\bm51\b|whirlpool|ngc\s*5194)\b", "M51 (Whirlpool Galaxy)"),
    (r"\b(messier\s*101|\bm101\b|pinwheel\s*galaxy|ngc\s*5457)\b", "M101 (Pinwheel Galaxy)"),
    (r"\b(messier\s*106|\bm106\b|ngc\s*4258)\b", "M106 (NGC 4258)"),
    (r"\b(messier\s*31|\bm31\b|andromeda\s*galaxy|andromeda)\b", "M31 (Andromeda Galaxy)"),
    (r"\b(messier\s*60|\bm60\b|ngc\s*4649)\b", "M60 (NGC 4649)"),
    (r"\b(messier\s*74|\bm74\b|ngc\s*628)\b", "M74 (Phantom Galaxy)"),
    (r"\b(messier\s*77|\bm77\b|ngc\s*1068)\b", "M77 (NGC 1068)"),
    (r"\b(messier\s*33|\bm33\b|triangulum\s*galaxy)\b", "M33 (Triangulum Galaxy)"),
    (r"\b(centaurus\s*a|cen\s*a|ngc\s*5128)\b", "Centaurus A (NGC 5128)"),
    (r"\b(cygnus\s*a|3c\s*405)\b", "Cygnus A (3C 405)"),
    (r"\b(3c\s*273)\b", "3C 273"),
    (r"\b(3c\s*321)\b", "3C 321"),
    (r"\b(3c\s*438)\b", "3C 438"),
    (r"\b(3c\s*442a)\b", "3C 442A"),
    (r"\b(antennae\s*galaxies|\bantennae\b|ngc\s*4038)\b", "Antennae Galaxies (NGC 4038/39)"),
    (r"\b(ngc\s*6240)\b", "NGC 6240"),
    (r"\b(ngc\s*253\b|sculptor\s*galaxy)\b", "NGC 253 (Sculptor Galaxy)"),
    (r"\b(ngc\s*1399)\b", "NGC 1399"),
    (r"\b(ngc\s*1553)\b", "NGC 1553"),
    (r"\b(ngc\s*1569)\b", "NGC 1569"),
    (r"\b(ngc\s*2207)\b", "NGC 2207 & IC 2163"),
    (r"\b(ngc\s*2276)\b", "NGC 2276"),
    (r"\b(ngc\s*3079)\b", "NGC 3079"),
    (r"\b(ngc\s*3627|m66\b)\b", "M66 (NGC 3627)"),
    (r"\b(ngc\s*4151)\b", "NGC 4151"),
    (r"\b(ngc\s*4438)\b", "NGC 4438"),
    (r"\b(ngc\s*4636)\b", "NGC 4636"),
    (r"\b(ngc\s*4696)\b", "NGC 4696 (Centaurus Cluster)"),
    (r"\b(ngc\s*4697)\b", "NGC 4697"),
    (r"\b(ngc\s*4839)\b", "NGC 4839"),
    (r"\b(ngc\s*5813)\b", "NGC 5813"),
    (r"\b(ngc\s*6338)\b", "NGC 6338"),
    (r"\b(ngc\s*6872)\b", "NGC 6872 / IC 4970"),
    (r"\b(stephan'?s\s*quintet)\b", "Stephan's Quintet"),
    (r"\b(cartwheel\s*galaxy|\bcartwheel\b)\b", "Cartwheel Galaxy"),
    (r"\b(pictor\s*a)\b", "Pictor A"),
    (r"\b(mrk\s*462|markarian\s*462)\b", "Markarian 462"),
    (r"\b(mrk\s*1216|markarian\s*1216)\b", "Markarian 1216"),
    (r"\b(h1821\+643)\b", "H1821+643"),
    (r"\b(pj352[\-−]15)\b", "PJ352−15"),
    (r"\b(uhz1)\b", "UHZ1"),
    (r"\b(arp\s*220)\b", "Arp 220"),
    (r"\b(arp\s*270)\b", "Arp 270"),
    (r"\b(teacup\s*galaxy|\bteacup\b)\b", "Teacup Galaxy"),
    (r"\b(eso\s*137[\-−]?001)\b", "ESO 137−001"),
    (r"\b(gw170817)\b", "GW170817"),

    # Galaxy Clusters & Deep Fields
    (r"\b(perseus\s*cluster|abell\s*426|ngc\s*1275)\b", "Perseus Cluster (Abell 426)"),
    (r"\b(coma\s*cluster|abell\s*1656)\b", "Coma Cluster (Abell 1656)"),
    (r"\b(fornax\s*cluster|\bfornax\b)\b", "Fornax Cluster"),
    (r"\b(phoenix\s*cluster)\b", "Phoenix Cluster"),
    (r"\b(hydra\s*a)\b", "Hydra A"),
    (r"\b(ophiuchus\s*(galaxy|super)?cluster|\bophiuchus\b)\b", "Ophiuchus Cluster"),
    (r"\b(bullet\s*cluster|1e\s*0657[\-−]?56)\b", "Bullet Cluster (1E 0657−56)"),
    (r"\b(el\s*gordo|act[\- ]cl\s*j0102)\b", "El Gordo (ACT-CL J0102−4915)"),
    (r"\b(ms\s*0735\.?6?\+?7421|ms\s*0735)\b", "MS 0735.6+7421"),
    (r"\b(zwicky\s*8338|zw\s*8338)\b", "Zwicky 8338"),
    (r"\b(macs\s*j0416)\b", "MACS J0416.1−2403"),
    (r"\b(macs\s*j0717)\b", "MACS J0717.5+3745"),
    (r"\b(rx\s*j1532)\b", "RX J1532.9+3021"),
    (r"\b(chandra\s*deep\s*field[\- ]?south|cdf[\- ]?s)\b", "Chandra Deep Field-South"),
    (r"\b(chandra\s*deep\s*field[\- ]?north|cdf[\- ]?n)\b", "Chandra Deep Field-North"),
    (r"\b(centaurus\s*cluster|abell\s*3526)\b", "Centaurus Cluster (Abell 3526)"),
    (r"\b(sdss\s*j1531)\b", "SDSS J1531+3414"),
    (r"\b(spiderweb\s*protocluster|mrc\s*1138[\-−]262)\b", "Spiderweb Protocluster"),
    (r"\b(rbs\s*797)\b", "RBS 797"),
    (r"\b(plck\s*g287)\b", "PLCK G287.0+32.9"),
    (r"\b(psz2\s*g181)\b", "PSZ2 G181.06+48.47"),
    (r"\b(abell\s*(\d+))\b", "ABELL_DYNAMIC"),
    (r"\b(hcg\s*62)\b", "HCG 62"),
]

COMPILED = [(re.compile(pat, re.I), label) for pat, label in ALIAS_RULES]


def slugify(label: str) -> str:
    s = label.lower().replace("−", "-").replace("°", "deg").replace("′", "").replace("″", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "unknown"


def resolve_location(p: dict) -> str:
    # Match primarily against `target` so unrelated mentions in `name` don't misfile a plate
    tgt = (p.get("target") or "").strip()
    nm = (p.get("name") or "").strip()
    for text in (tgt, nm):
        if not text:
            continue
        for rx, label in COMPILED:
            m = rx.search(text)
            if m:
                if label == "ABELL_DYNAMIC":
                    return f"Abell {m.group(2)}"
                return label
    # Fallback: clean base target name
    base = re.sub(r"\s*\([^)]*\)\s*", " ", tgt or nm)
    base = re.sub(r"\s*—.*$", "", base)
    base = re.sub(r"\s*[-–]\s*(Pure|X-Ray|2-Band|3-Band|2-Layer|Inset|Wide|Core|Epoch|TIF|Survey).*$", "", base, flags=re.I)
    base = re.sub(r"\s+", " ", base).strip()
    return base or p.get("id", "Unknown")


def main():
    plates = json.loads(CHANDRA_JSON.read_text(encoding="utf-8"))
    for p in plates:
        loc = resolve_location(p)
        p["location"] = loc
        p["location_key"] = slugify(loc)

    CHANDRA_JSON.write_text(json.dumps(plates, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    cnt = Counter(p["location"] for p in plates)
    multi = sum(1 for v in cnt.values() if v > 1)
    print(f"Total plates: {len(plates)}")
    print(f"Unique locations: {len(cnt)} ({multi} multi-edition, {len(cnt) - multi} single-plate)")
    print("\nTop 35 grouped locations:")
    for loc, n in cnt.most_common(35):
        print(f"  {n:3d}  {loc}")


if __name__ == "__main__":
    main()
