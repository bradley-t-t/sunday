#!/usr/bin/env python3
"""Sunday's logo, drawn here and rendered into every icon the app and the phone use.

The mark is a plain sun: a round core and eight short rounded rays, white on Sunday's
accent (#5C7CFA at the top to #3B5BDB at the bottom), the calm look the phone app and the
desktop app share since the redesign of 2026-11-21. It replaced the sci-fi ring and glow.

    popup/build/icons.py

Writes, beside this file:
  logo.svg              the logo: the white sun on its rounded accent tile
  logo.png              that, 1024 px, transparent round the tile
  icon.icns, icon.png   the Mac app's icon, the tile sized to Apple's grid (824 px of a 1024
                        canvas) with Apple's soft drop shadow
  icon.ico              the Windows app's icon, the tile at 16 to 256 px

    popup/build/icons.py ios

Writes only the iPhone app's icon, into clients/ios/Sunday/Assets.xcassets/AppIcon.appiconset:
  icon.png              the white sun on the accent, 1024 px and opaque, as iOS wants it
  icon-dark.png         the sun in the dark-mode accent on nothing, for the dark Home Screen
  icon-tinted.png       the sun in white on nothing, which iOS tints
That needs Pillow as well (`python3 -m pip install pillow`).

Rendering uses Google Chrome headless, sips and iconutil, so it runs on a Mac.
"""
import math
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
TOP, BOTTOM, DARK_ACCENT = "#5C7CFA", "#3B5BDB", "#748FFC"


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
    """A 1024 canvas: the rounded accent tile, `tile` px across (`radius` of it at the corners,
    0 for a full-bleed square), with the sun on it; or the sun alone when `back` is False."""
    off = (1024 - tile) / 2
    r = tile * radius
    shade = ('<filter id="drop" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="10" '
             'stdDeviation="14" flood-color="#000" flood-opacity="0.28"/></filter>') if shadow else ""
    plate = (f'\n  <rect x="{off:.1f}" y="{off:.1f}" width="{tile:.1f}" height="{tile:.1f}" rx="{r:.1f}" '
             f'fill="url(#accent)"{" filter=\"url(#drop)\"" if shadow else ""}/>') if back else ""
    scale = tile / 1000 * 0.62
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <defs>
    <linearGradient id="accent" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{TOP}"/><stop offset="1" stop-color="{BOTTOM}"/></linearGradient>{shade}
  </defs>{plate}
  <g transform="translate(512 512) scale({scale:.4f})">
    {sun(sun_color)}
  </g>
</svg>
'''


def render(source: str, png: Path, size: int, work: Path):
    """source rendered at 1024 by Chrome, then brought to size by sips."""
    page = work / (png.stem + ".svg")
    page.write_text(source)
    shot = work / (png.stem + "-1024.png")
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={work / 'chrome'}",
                    "--default-background-color=00000000", "--window-size=1024,1024", f"--screenshot={shot}",
                    page.as_uri()], check=True, capture_output=True)
    if size == 1024:
        shot.replace(png)
    else:
        subprocess.run(["sips", "-z", str(size), str(size), str(shot), "--out", str(png)], check=True, capture_output=True)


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
    """The iPhone app's icon: light (opaque accent square, iOS rounds it), dark (the sun alone) and tinted."""
    from PIL import Image

    out = HERE.parents[1] / "clients/ios/Sunday/Assets.xcassets/AppIcon.appiconset"
    render(svg(1024, radius=0), work / "ios-light.png", 1024, work)
    Image.open(work / "ios-light.png").convert("RGB").save(out / "icon.png")
    render(svg(1024, back=False, sun_color=DARK_ACCENT), out / "icon-dark.png", 1024, work)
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

    # The Mac's grid: the tile fills the 824 px Apple's template gives it on a 1024 canvas.
    render(svg(824, shadow=True), HERE / "icon.png", 1024, work)
    iconset = work / "icon.iconset"
    iconset.mkdir()
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = size * scale
            subprocess.run(["sips", "-z", str(px), str(px), str(HERE / "icon.png"), "--out",
                            str(iconset / f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png")],
                           check=True, capture_output=True)
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(HERE / "icon.icns")], check=True)

    # Windows draws an icon as it is: the tile nearly edge to edge, with gentler corners.
    sizes = []
    for size in (16, 24, 32, 48, 64, 128, 256):
        p = work / f"win-{size}.png"
        render(svg(1000, radius=0.18), p, size, work)
        sizes.append(p)
    ico(sizes, HERE / "icon.ico")
print("wrote", ", ".join(sorted(p.name for p in HERE.iterdir() if p.suffix in (".svg", ".png", ".icns", ".ico"))))
