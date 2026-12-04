#!/usr/bin/env python3
"""Writes every app icon into popup/build; with `ios`, only the iPhone icons (needs Pillow).
Mac only: renders with headless Google Chrome and sips."""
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


def polar(r: float, a: float) -> str:
    return f"{r * math.cos(a):.1f} {r * math.sin(a):.1f}"


def arc(r: float, a0: float, a1: float, width: float, color: str, opacity: float = 1) -> str:
    """Part of a circle around 0, 0, from angle a0 to a1 clockwise."""
    return (f'<path d="M{polar(r, a0)} A{r:.1f} {r:.1f} 0 {int(a1 - a0 > math.pi)} 1 {polar(r, a1)}" fill="none" '
            f'stroke="{color}" stroke-width="{width:.1f}" stroke-opacity="{opacity}"/>')


def reactor(color: str, fine: bool = True) -> str:
    """The Reactor at rest in a 1000-unit box centred on 0, 0. Not `fine`: the menu bar's three strokes
    (the `mark` in ReactorParts.js), for the sizes where the fine lines would blur."""
    up, turn = -math.pi / 2, math.tau
    if not fine:
        rings = [arc(384, up + k * turn / 3 + 0.2, up + k * turn / 3 + 1.82, 92, color) for k in range(3)]
        return "\n    ".join(rings + [f'<circle r="246" fill="none" stroke="{color}" stroke-width="46"/>',
                                      f'<circle r="136" fill="{color}"/>'])
    out = []
    for i in range(72):
        a, major = up + i * turn / 72, i % 6 == 0
        out.append(f'<path d="M{polar(448 if major else 458, a)} L{polar(482, a)}" stroke="{color}" '
                   f'stroke-width="{7 if major else 5}" stroke-opacity="{0.75 if major else 0.4}"/>')
    for a0, length, width, opacity in ((-2.55, 2.05, 9, 0.6), (-0.2, 0.46, 30, 1), (0.55, 1.5, 9, 0.6), (2.5, 0.28, 30, 1)):
        out.append(arc(408, a0, a0 + length, width, color, opacity))
    out += [arc(300, up + (k + 0.5) * turn / 10 - 0.236, up + (k + 0.5) * turn / 10 + 0.236, 62, color) for k in range(10)]
    for k in range(30):
        a0, pts = k * turn / 30, []
        for step in range(9):
            f = step / 8
            pts.append(polar(248 - 88 * f, a0 + 0.95 * f * f))
        out.append(f'<path d="M{" L".join(pts)}" fill="none" stroke="{color}" stroke-width="5.5" stroke-opacity="0.5"/>')
    out += [f'<circle r="156" fill="none" stroke="{color}" stroke-width="9" stroke-opacity="0.9"/>', f'<circle r="98" fill="{color}"/>']
    return "\n    ".join(out)


def svg(tile: float = 1024, radius: float = 0.2237, back: bool = True,
        fine: bool = True) -> str:
    """A 1024 canvas: the rounded black glass tile, `tile` px across (`radius` of it at the
    corners, 0 for a full-bleed square), with the Reactor on it; or the Reactor alone when `back` is False."""
    off = (1024 - tile) / 2
    r = tile * radius
    glow = ('<filter id="glow" x="-30%" y="-30%" width="160%" height="160%"><feDropShadow dx="0" dy="0" '
            'stdDeviation="10" flood-color="#ffffff" flood-opacity="0.22"/></filter>') if back else ""
    plate = ""
    if back:
        rim = max(2.0, tile / 300)
        plate = f'''
  <g>
    <rect x="{off:.1f}" y="{off:.1f}" width="{tile:.1f}" height="{tile:.1f}" rx="{r:.1f}" fill="url(#ink)"/>
    <rect x="{off:.1f}" y="{off:.1f}" width="{tile:.1f}" height="{tile:.1f}" rx="{r:.1f}" fill="url(#sheen)"/>
    <rect x="{off + rim / 2:.1f}" y="{off + rim / 2:.1f}" width="{tile - rim:.1f}" height="{tile - rim:.1f}" rx="{max(0, r - rim / 2):.1f}"
          fill="none" stroke="url(#rim)" stroke-width="{rim:.1f}"/>
  </g>'''
    scale = tile / 1000 * (0.82 if fine else 0.74)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <defs>
    <linearGradient id="ink" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{TOP}"/><stop offset="1" stop-color="{BOTTOM}"/></linearGradient>
    <radialGradient id="sheen" cx="0.5" cy="0" r="0.75"><stop offset="0" stop-color="#ffffff" stop-opacity="0.22"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient>
    <linearGradient id="rim" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff" stop-opacity="0.45"/><stop offset="0.5" stop-color="#ffffff" stop-opacity="0.06"/><stop offset="1" stop-color="#ffffff" stop-opacity="0.18"/></linearGradient>
    <radialGradient id="halo"><stop offset="0" stop-color="#ffffff" stop-opacity="0.5"/><stop offset="0.45" stop-color="#ffffff" stop-opacity="0.14"/><stop offset="1" stop-color="#ffffff" stop-opacity="0"/></radialGradient>
    {glow}
  </defs>{plate}
  <g transform="translate(512 512) scale({scale:.4f})"{' filter="url(#glow)"' if back else ""}>
    <circle r="330" fill="url(#halo)"/>
    {reactor("#ffffff", fine)}
  </g>
</svg>
'''


def icon_composer(out: Path):
    """The macOS 26 icon: an Icon Composer document with a black fill and the white Reactor as one
    glass layer, which actool turns into the Dock's Liquid Glass icon in every appearance."""
    if out.exists():
        shutil.rmtree(out)
    (out / "Assets").mkdir(parents=True)
    layer = f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <g transform="translate(512 512) scale(0.8200)">
    {reactor("#ffffff")}
  </g>
</svg>
'''
    (out / "Assets" / "reactor.svg").write_text(layer)
    doc = {
        "fill": {"linear-gradient": ["srgb:0.22745,0.22745,0.23529,1.00000", "srgb:0.01961,0.01961,0.01961,1.00000"]},
        "groups": [{
            "layers": [{"glass": True, "image-name": "reactor.svg", "name": "reactor"}],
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
    """The iPhone app's icon: light (opaque black glass square, iOS rounds it), dark (the white Reactor
    alone) and tinted."""
    from PIL import Image

    out = HERE.parents[1] / "clients/ios/app/Assets.xcassets/AppIcon.appiconset"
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
    icon_composer(HERE / "icon.icon")

    # Windows draws an icon as it is: the tile nearly edge to edge, with gentler corners.
    sizes = []
    for size in (16, 24, 32, 48, 64, 128, 256):
        p = work / f"win-{size}.png"
        render(svg(1000, radius=0.18, fine=size > 48), p, size, work)
        sizes.append(p)
    ico(sizes, HERE / "icon.ico")
print("wrote", ", ".join(sorted(p.name for p in HERE.iterdir() if p.suffix in (".ico", ".icon"))))
