#!/usr/bin/env python3
"""Writes every app icon into popup/build; with `ios`, only the iPhone icons (needs Pillow).
Mac only: renders with headless Google Chrome and sips."""
import json
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "build"   # popup/build, where the icons live
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
# Horizon: a sun behind frosted glass that starts a little under the middle of a 1024 canvas.
LINE, SUN, R = 560, 500, 236
# Each look's sky and sun, top then bottom, then what the glass shows (sky, sun) and how much white it adds.
LOOKS = {
    "light": (("#FFCF70", "#FF7B3D"), ("#FFFFFF", "#FFF1DC"), ("#FF9550", "#FFF6E8"), (0.42, 0.14), 0.85),
    "dark": (("#26263A", "#08080C"), ("#FFC24A", "#FF6A2B"), ("#101018", "#FF8A38"), (0.20, 0.05), 0.5),
    "tinted": (("#000000", "#000000"), ("#FFFFFF", "#E6E6E6"), ("#000000", "#C8C8C8"), (0.14, 0.05), 0.6),
}


def ramp(name: str, stops: tuple, y0: float, y1: float) -> str:
    return (f'<linearGradient id="{name}" gradientUnits="userSpaceOnUse" x1="0" y1="{y0}" x2="0" y2="{y1}">'
            f'<stop offset="0" stop-color="{stops[0]}"/><stop offset="1" stop-color="{stops[1]}"/></linearGradient>')


def svg(look: str, tile: float = 1024, radius: float = 0) -> str:
    """The icon on a 1024 canvas, `tile` px across with `radius` of it at the corners."""
    sky, sun, behind, white, edge = LOOKS[look]
    off, disc = (1024 - tile) / 2, f'<circle cx="512" cy="{SUN}" r="{R}"'
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <defs>
    {ramp("sky", sky, 0, 1024)}
    {ramp("sun", sun, SUN - R, SUN + R)}
    <linearGradient id="white" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="{white[0]}"/><stop offset="1" stop-color="#fff" stop-opacity="{white[1]}"/></linearGradient>
    <linearGradient id="rim" x1="0.2" y1="0" x2="0.8" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.7"/><stop offset="0.45" stop-color="#fff" stop-opacity="0.07"/><stop offset="1" stop-color="#fff" stop-opacity="0.38"/></linearGradient>
    <filter id="frost" color-interpolation-filters="sRGB" filterUnits="userSpaceOnUse" x="-200" y="-200" width="1424" height="1424"><feGaussianBlur stdDeviation="30"/></filter>
    <filter id="shade" x="-40%" y="-40%" width="180%" height="180%"><feDropShadow dx="0" dy="14" stdDeviation="16" flood-color="#7A2500" flood-opacity="0.18"/></filter>
    <clipPath id="tile"><rect x="{off}" y="{off}" width="{tile}" height="{tile}" rx="{tile * radius}"/></clipPath>
    <clipPath id="glass"><rect y="{LINE}" width="1024" height="{1024 - LINE}"/></clipPath>
    <clipPath id="disc">{disc}/></clipPath>
  </defs>
  <g clip-path="url(#tile)">
    <rect width="1024" height="1024" fill="url(#sky)"/>
    {disc} fill="url(#sun)" filter="url(#shade)"/>
    {disc} fill="none" stroke="url(#rim)" stroke-width="9" clip-path="url(#disc)"/>
    <g clip-path="url(#glass)">
      <g filter="url(#frost)"><rect x="-100" y="-100" width="1224" height="1224" fill="{behind[0]}"/>{disc} fill="{behind[1]}"/></g>
      <rect y="{LINE}" width="1024" height="{1024 - LINE}" fill="url(#white)"/>
      <rect y="{LINE}" width="1024" height="6" fill="#fff" opacity="{edge}"/>
    </g>
  </g>
</svg>
'''


def tone(color: str) -> str:
    """#RRGGBB the way an Icon Composer document writes it."""
    return "srgb:" + ",".join(f"{int(color[i:i + 2], 16) / 255:.5f}" for i in (1, 3, 5)) + ",1.00000"


def icon_composer(out: Path):
    """The macOS icon: an Icon Composer document with the sky as its fill, the sun, and a pane of glass in
    front that macOS frosts itself, in light and in dark."""
    if out.exists():
        shutil.rmtree(out)
    (out / "Assets").mkdir(parents=True)

    def layer(name: str, shape: str):
        (out / "Assets" / f"{name}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">{shape}</svg>\n')

    layer("sun", f'<circle cx="512" cy="{SUN}" r="{R}" fill="#fff"/>')
    layer("glass", f'<rect y="{LINE}" width="1024" height="{1024 - LINE}" fill="#fff"/>')

    def by_look(key: str, part: int) -> dict:
        light, dark = ({"linear-gradient": [tone(c) for c in LOOKS[k][part]]} for k in ("light", "dark"))
        return {f"{key}-specializations": [{"value": light}, {"appearance": "dark", "value": dark}]}

    doc = {
        **by_look("fill", 0),
        "groups": [
            {"blur-material": 0.6,
             "layers": [{"glass": True, "image-name": "glass.svg", "name": "glass",
                         "opacity-specializations": [{"value": 0.42}, {"appearance": "dark", "value": 0.2}]}],
             "shadow": {"kind": "none", "opacity": 0.5},
             "translucency": {"enabled": True, "value": 0.6}},
            {"layers": [{"glass": False, "image-name": "sun.svg", "name": "sun", **by_look("fill", 1)}],
             "shadow": {"kind": "neutral", "opacity": 0.3},
             "translucency": {"enabled": False, "value": 0.5}},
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
