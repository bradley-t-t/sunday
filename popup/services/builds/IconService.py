#!/usr/bin/env python3
"""Sunday's logo, drawn here and rendered into every icon the app and the phone use.

The mark is a plain sun: a round core and eight short rounded rays, white on a black glass
tile (black at the bottom to a soft graphite at the top, with a sheen across its upper half and a
thin light rim).

    popup/services/builds/IconService.py

Writes, beside this file:
  logo.svg              the logo: the white sun on its black glass tile
  logo.png              that, 1024 px, transparent round the tile
  icon.icon/            the Mac app's icon for macOS 26, an Icon Composer document: a black fill
                        and the white sun as one layer of Liquid Glass. electron-builder compiles
                        it with Xcode's actool, so the Dock and Finder draw it as real glass, in
                        light, dark, clear and tinted
  icon.icns, icon.png   the same icon the old way, the tile sized to Apple's grid (824 px of a
                        1024 canvas) with Apple's soft drop shadow, for anything that reads .icns
  icon.ico              the Windows app's icon, the tile at 16 to 256 px

    popup/services/builds/IconService.py ios

Writes only the iPhone app's icon, into clients/ios/Sunday/Assets.xcassets/AppIcon.appiconset:
  icon.png              the white sun on the black glass, 1024 px and opaque, as iOS wants it
  icon-dark.png         the white sun on nothing, for the dark Home Screen
  icon-tinted.png       the sun in white on nothing, which iOS tints
That needs Pillow as well (`python3 -m pip install pillow`).

Rendering uses Google Chrome headless, sips and iconutil, so it runs on a Mac.
"""
import json
import math
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "build"   # popup/build, where the icons live
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
TOP, BOTTOM = "#3A3A3C", "#050505"


def sun(color: str) -> str:
    """The sun in a 1000-unit box centred on 0, 0."""
    out = [f'<circle r="190" fill="{color}"/>']
    for i in range(8):
        a = math.radians(i * 45 - 90)
        out.append(f'<line x1="{290 * math.cos(a):.1f}" y1="{290 * math.sin(a):.1f}" x2="{390 * math.cos(a):.1f}" '
                   f'y2="{390 * math.sin(a):.1f}" stroke="{color}" stroke-width="74" stroke-linecap="round"/>')
    return "\n    ".join(out)


def svg(tile: float = 1024, radius: float = 0.2237, shadow: bool = False, sun_color: str = "#ffffff",
        back: bool = True) -> str:
    """A 1024 canvas: the rounded black glass tile, `tile` px across (`radius` of it at the
    corners, 0 for a full-bleed square), with the sun on it; or the sun alone when `back` is False."""
    off = (1024 - tile) / 2
    r = tile * radius
    shade = ('<filter id="drop" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="10" '
             'stdDeviation="14" flood-color="#000" flood-opacity="0.32"/></filter>') if shadow else ""
    glow = ('<filter id="glow" x="-30%" y="-30%" width="160%" height="160%"><feDropShadow dx="0" dy="0" '
            'stdDeviation="18" flood-color="#ffffff" flood-opacity="0.28"/></filter>') if back else ""
    plate = ""
    if back:
        rim = max(2.0, tile / 300)
        plate = f'''
  <g{' filter="url(#drop)"' if shadow else ""}>
    <rect x="{off:.1f}" y="{off:.1f}" width="{tile:.1f}" height="{tile:.1f}" rx="{r:.1f}" fill="url(#ink)"/>
    <rect x="{off:.1f}" y="{off:.1f}" width="{tile:.1f}" height="{tile:.1f}" rx="{r:.1f}" fill="url(#sheen)"/>
    <rect x="{off + rim / 2:.1f}" y="{off + rim / 2:.1f}" width="{tile - rim:.1f}" height="{tile - rim:.1f}" rx="{max(0, r - rim / 2):.1f}"
          fill="none" stroke="url(#rim)" stroke-width="{rim:.1f}"/>
  </g>'''
    scale = tile / 1000 * 0.62
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <defs>
    <linearGradient id="ink" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{TOP}"/><stop offset="1" stop-color="{BOTTOM}"/></linearGradient>
    <radialGradient id="sheen" cx="0.5" cy="0" r="0.75"><stop offset="0" stop-color="#ffffff" stop-opacity="0.22"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient>
    <linearGradient id="rim" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff" stop-opacity="0.45"/><stop offset="0.5" stop-color="#ffffff" stop-opacity="0.06"/><stop offset="1" stop-color="#ffffff" stop-opacity="0.18"/></linearGradient>
    {shade}{glow}
  </defs>{plate}
  <g transform="translate(512 512) scale({scale:.4f})"{' filter="url(#glow)"' if back else ""}>
    {sun(sun_color)}
  </g>
</svg>
'''


def icon_composer(out: Path):
    """The macOS 26 icon: an Icon Composer document with a black fill and the white sun as one
    glass layer, which actool turns into the Dock's Liquid Glass icon in every appearance."""
    if out.exists():
        shutil.rmtree(out)
    (out / "Assets").mkdir(parents=True)
    layer = f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <g transform="translate(512 512) scale(0.6200)">
    {sun("#ffffff")}
  </g>
</svg>
'''
    (out / "Assets" / "sun.svg").write_text(layer)
    doc = {
        "fill": {"linear-gradient": ["srgb:0.22745,0.22745,0.23529,1.00000", "srgb:0.01961,0.01961,0.01961,1.00000"]},
        "groups": [{
            "layers": [{"glass": True, "image-name": "sun.svg", "name": "sun"}],
            "shadow": {"kind": "neutral", "opacity": 0.5},
            "translucency": {"enabled": True, "value": 0.4},
        }],
        "supported-platforms": {"squares": "shared"},
    }
    (out / "icon.json").write_text(json.dumps(doc, indent=2) + "\n")


def run(cmd: list):
    """The command run quietly, with what it said on stderr shown when it fails."""
    try:
        subprocess.run(cmd, check=True, capture_output=True)
    except subprocess.CalledProcessError as e:
        sys.stderr.write(e.stderr.decode(errors="replace"))
        raise


def render(source: str, png: Path, size: int, work: Path):
    """source rendered at 1024 by Chrome, then brought to size by sips."""
    page = work / (png.stem + ".svg")
    page.write_text(source)
    shot = work / (png.stem + "-1024.png")
    run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={work / 'chrome'}",
         "--default-background-color=00000000", "--window-size=1024,1024", f"--screenshot={shot}",
         page.as_uri()])
    if size == 1024:
        shot.replace(png)
    else:
        run(["sips", "-z", str(size), str(size), str(shot), "--out", str(png)])


def ico(pngs: list[Path], out: Path):
    """An ICO that holds each size as PNG data, which Windows reads at every size."""
    data = [p.read_bytes() for p in pngs]
    head = struct.pack("<HHH", 0, 1, len(data))
    offset = 6 + 16 * len(data)
    entries = b""
    for p, d in zip(pngs, data):
        w = int(p.stem.rsplit("-", 1)[1])
        entries += struct.pack("<BBBBHHII", w % 256, w % 256, 0, 0, 1, 32, len(d), offset)
        offset += len(d)
    out.write_bytes(head + entries + b"".join(data))


def ios(work: Path):
    """The iPhone app's icon: light (opaque black glass square, iOS rounds it), dark (the white sun
    alone) and tinted."""
    from PIL import Image

    out = HERE.parents[1] / "clients/ios/Sunday/Assets.xcassets/AppIcon.appiconset"
    render(svg(1024, radius=0), work / "ios-light.png", 1024, work)
    Image.open(work / "ios-light.png").convert("RGB").save(out / "icon.png")
    render(svg(1024, back=False), out / "icon-dark.png", 1024, work)
    render(svg(1024, back=False), work / "ios-tinted.png", 1024, work)
    white = Image.open(work / "ios-tinted.png").convert("RGBA")
    Image.merge("LA", (white.convert("L"), white.getchannel("A"))).save(out / "icon-tinted.png")
    print("wrote", ", ".join(sorted(p.name for p in out.glob("*.png"))))


if sys.argv[1:] == ["ios"]:
    with tempfile.TemporaryDirectory() as d:
        ios(Path(d))
    sys.exit(0)

with tempfile.TemporaryDirectory() as d:
    work = Path(d)
    logo = svg(1000)
    (HERE / "logo.svg").write_text(logo)
    render(logo, HERE / "logo.png", 1024, work)
    icon_composer(HERE / "icon.icon")

    # The Mac's grid: the tile fills the 824 px Apple's template gives it on a 1024 canvas.
    render(svg(824, shadow=True), HERE / "icon.png", 1024, work)
    iconset = work / "icon.iconset"
    iconset.mkdir()
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = size * scale
            run(["sips", "-z", str(px), str(px), str(HERE / "icon.png"), "--out",
                 str(iconset / f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png")])
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(HERE / "icon.icns")], check=True)

    # Windows draws an icon as it is: the tile nearly edge to edge, with gentler corners.
    sizes = []
    for size in (16, 24, 32, 48, 64, 128, 256):
        p = work / f"win-{size}.png"
        render(svg(1000, radius=0.18), p, size, work)
        sizes.append(p)
    ico(sizes, HERE / "icon.ico")
print("wrote", ", ".join(sorted(p.name for p in HERE.iterdir() if p.suffix in (".svg", ".png", ".icns", ".ico", ".icon"))))
