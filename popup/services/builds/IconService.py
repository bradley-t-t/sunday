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
# The Reactor cut down to three arcs and a core, on a 1024 canvas.
MID, RING, BAND, HALF, CORE = 512, 300, 104, 0.74, 136
# Each look's ground, arcs and core, top then bottom, then the arcs' opacity, the light on their edge, and
# the core's shadow.
LOOKS = {
    "light": (("#FFFFFF", "#E4E5EA"), ("#55565E", "#1B1B1F"), ("#FFC24A", "#FF6A2B"), (1, 1), 0.55, ("#D04A00", 0.25)),
    "dark": (("#34343A", "#0B0B0D"), ("#FFFFFF", "#A9ABB4"), ("#FFC24A", "#FF6A2B"), (0.92, 0.7), 0.9, ("#000000", 0.3)),
    "tinted": (("#000000", "#000000"), ("#B4B4B4", "#7A7A7A"), ("#FFFFFF", "#E6E6E6"), (1, 1), 0.4, ("#000000", 0.3)),
}


def arc(turn: int) -> str:
    """One arc with round ends, as a filled path."""
    at = -math.pi / 2 + turn * 2 * math.pi / 3
    outer, inner, cap = RING + BAND / 2, RING - BAND / 2, BAND / 2

    def point(r: float, angle: float) -> str:
        return f"{MID + r * math.cos(angle):.2f} {MID + r * math.sin(angle):.2f}"

    return (f"M{point(outer, at - HALF)}A{outer} {outer} 0 0 1 {point(outer, at + HALF)}"
            f"A{cap} {cap} 0 0 1 {point(inner, at + HALF)}A{inner} {inner} 0 0 0 {point(inner, at - HALF)}"
            f"A{cap} {cap} 0 0 1 {point(outer, at - HALF)}Z")


ARCS = [arc(k) for k in range(3)]
DISC = f"M{MID - CORE} {MID}A{CORE} {CORE} 0 1 1 {MID + CORE} {MID}A{CORE} {CORE} 0 1 1 {MID - CORE} {MID}Z"


def ramp(name: str, stops: tuple, y0: float, y1: float, clear: tuple = (1, 1)) -> str:
    return (f'<linearGradient id="{name}" gradientUnits="userSpaceOnUse" x1="0" y1="{y0}" x2="0" y2="{y1}">'
            f'<stop offset="0" stop-color="{stops[0]}" stop-opacity="{clear[0]}"/>'
            f'<stop offset="1" stop-color="{stops[1]}" stop-opacity="{clear[1]}"/></linearGradient>')


def glass(name: str, shape: str, fill: str, rim: float, shadow: tuple) -> str:
    """A shape with light along its edge and a shadow that never shows through it."""
    return f'''
    <clipPath id="{name}-in"><path d="{shape}"/></clipPath>
    <filter id="{name}-under" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur in="SourceAlpha" stdDeviation="16"/><feOffset dy="14" result="b"/><feFlood flood-color="{shadow[0]}" flood-opacity="{shadow[1]}"/><feComposite in2="b" operator="in" result="f"/><feComposite in="f" in2="SourceAlpha" operator="out"/></filter>
    <linearGradient id="{name}-rim" x1="0.2" y1="0" x2="0.8" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="{rim}"/><stop offset="0.45" stop-color="#fff" stop-opacity="{rim * 0.1:.3f}"/><stop offset="1" stop-color="#fff" stop-opacity="{rim * 0.55:.3f}"/></linearGradient>
    <path d="{shape}" filter="url(#{name}-under)"/>
    <path d="{shape}" fill="url(#{fill})"/>
    <path d="{shape}" fill="none" stroke="url(#{name}-rim)" stroke-width="9" clip-path="url(#{name}-in)"/>'''


def svg(look: str, tile: float = 1024, radius: float = 0) -> str:
    """The icon on a 1024 canvas, `tile` px across with `radius` of it at the corners."""
    ground, arcs, core, clear, rim, under = LOOKS[look]
    off = (1024 - tile) / 2
    shapes = "".join(glass(f"arc{k}", d, "arcs", rim, ("#000000", 0.2)) for k, d in enumerate(ARCS))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <defs>
    {ramp("ground", ground, 0, 1024)}
    {ramp("arcs", arcs, 140, 884, clear)}
    {ramp("core", core, 140, 884)}
    <clipPath id="tile"><rect x="{off}" y="{off}" width="{tile}" height="{tile}" rx="{tile * radius}"/></clipPath>
  </defs>
  <g clip-path="url(#tile)">
    <rect width="1024" height="1024" fill="url(#ground)"/>{shapes}{glass("sun", DISC, "core", 0.9, under)}
  </g>
</svg>
'''


def across(stops: tuple, top: float, bottom: float) -> tuple:
    """The colors `ramp` has at a shape's own top and bottom, for a tool that stretches a gradient to the shape."""
    def at(y: float) -> str:
        part = (y - 140) / 744
        pairs = zip(*([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in stops))
        return "#" + "".join(f"{round(a + (b - a) * part):02X}" for a, b in pairs)

    return at(top), at(bottom)


def tone(color: str) -> str:
    """#RRGGBB the way an Icon Composer document writes it."""
    return "srgb:" + ",".join(f"{int(color[i:i + 2], 16) / 255:.5f}" for i in (1, 3, 5)) + ",1.00000"


def icon_composer(out: Path):
    """The macOS icon: an Icon Composer document with the ground as its fill and the arcs and the core on
    it, which macOS lights as glass itself, in light and in dark."""
    if out.exists():
        shutil.rmtree(out)
    (out / "Assets").mkdir(parents=True)

    def layer(name: str, shape: str):
        (out / "Assets" / f"{name}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">{shape}</svg>\n')

    layer("arcs", "".join(f'<path d="{d}" fill="#fff"/>' for d in ARCS))
    layer("core", f'<path d="{DISC}" fill="#fff"/>')

    def by_look(key: str, part: int) -> dict:
        spans = {0: None, 1: (160, 848), 2: (MID - CORE, MID + CORE)}[part]
        light, dark = ({"linear-gradient": [tone(c) for c in (across(LOOKS[k][part], *spans) if spans else LOOKS[k][part])]}
                       for k in ("light", "dark"))
        return {f"{key}-specializations": [{"value": light}, {"appearance": "dark", "value": dark}]}

    doc = {
        **by_look("fill", 0),
        "groups": [
            {"layers": [{"glass": True, "image-name": f"{name}.svg", "name": name, **by_look("fill", part)}],
             "shadow": {"kind": "neutral", "opacity": 0.4},
             "translucency": {"enabled": False, "value": 0.5}}
            for name, part in (("core", 2), ("arcs", 1))
        ],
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
    """The iPhone app's icon: light, dark and tinted, each a full square that iOS rounds."""
    from PIL import Image

    out = HERE.parents[1] / "clients/ios/app/Assets.xcassets/AppIcon.appiconset"
    for look, name, mode in (("light", "icon.png", "RGB"), ("dark", "icon-dark.png", "RGB"), ("tinted", "icon-tinted.png", "L")):
        render(svg(look), work / name, 1024, work)
        Image.open(work / name).convert(mode).save(out / name)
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
        render(svg("light", tile=1000, radius=0.18), p, size, work)
        sizes.append(p)
    ico(sizes, HERE / "icon.ico")
print("wrote", ", ".join(sorted(p.name for p in HERE.iterdir() if p.suffix in (".ico", ".icon"))))
