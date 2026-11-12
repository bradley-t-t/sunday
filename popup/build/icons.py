#!/usr/bin/env python3
"""Sunday's logo, drawn here and rendered into every icon the app and the phone use.

The mark is the deck's brand mark grown up: a bright core, the ring around it with its
quarter arc from the top round to the right, and twelve ticks round the outside, which read
as a sun's rays and a clock's dial, in the deck's cyan.

    popup/build/icons.py

Writes, beside this file:
  logo.svg              the logo: the mark alone, on nothing
  logo.png              that, 1024 px, transparent round the mark
  icon.icns, icon.png   the Mac app's icon, the mark on nothing, sized to Apple's grid (the 824 px
                        a tile would fill on a 1024 canvas)
  icon.ico              the Windows app's icon, the mark on nothing, 16 to 256 px, with the ticks
                        left out of the small sizes, where they only blur the ring

    popup/build/icons.py ios

Writes only the iPhone app's icon, into clients/ios/Sunday/Assets.xcassets/AppIcon.appiconset:
  icon.png              the mark on the deck's navy, 1024 px and opaque, as iOS wants it
  icon-dark.png         the mark on nothing, for the dark Home Screen
  icon-tinted.png       the mark in greys on nothing, which iOS tints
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
CYAN = "#35e0ff"


def mark(ticks: bool, bold: bool) -> str:
    """The mark in a 1000-unit box centred on 0, 0."""
    out = []
    if ticks:
        for i in range(12):
            a = math.radians(i * 30 - 90)
            major = i % 3 == 0
            r1, r2 = (318, 384) if major else (334, 368)
            out.append(f'<line x1="{r1 * math.cos(a):.1f}" y1="{r1 * math.sin(a):.1f}" '
                       f'x2="{r2 * math.cos(a):.1f}" y2="{r2 * math.sin(a):.1f}" stroke="{CYAN}" '
                       f'stroke-width="{18 if major else 12}" stroke-linecap="round" '
                       f'opacity="{0.95 if major else 0.45}"/>')
    ring = 262
    out.append(f'<circle r="{ring}" fill="none" stroke="{CYAN}" stroke-width="{30 if bold else 12}" '
               f'opacity="{0.6 if bold else 0.42}"/>')
    out.append(f'<path d="M0 {-ring} A{ring} {ring} 0 0 1 {ring} 0" fill="none" stroke="url(#arc)" '
               f'stroke-width="{64 if bold else 44}" stroke-linecap="round" filter="url(#soft)"/>')
    out.append(f'<circle r="{132 if bold else 104}" fill="url(#core)" filter="url(#glow)"/>')
    return "\n    ".join(out)


NAVY = ('<radialGradient id="navy" cx="50%" cy="42%" r="75%"><stop offset="0" stop-color="#0a2a3f"/>'
        '<stop offset="0.55" stop-color="#071e2e"/><stop offset="1" stop-color="#030e18"/></radialGradient>')


def svg(size: float = 1024, ticks: bool = True, bold: bool = False, navy: bool = False) -> str:
    """A 1024 canvas holding the mark, `size` px across, on nothing (or on the deck's navy)."""
    scale = size / 1000 * 0.94
    back = '<rect width="1024" height="1024" fill="url(#navy)"/>' if navy else ""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <defs>{NAVY if navy else ""}
    <radialGradient id="core" cx="42%" cy="38%" r="70%">
      <stop offset="0" stop-color="#ffffff"/><stop offset="0.45" stop-color="#b4f6ff"/><stop offset="1" stop-color="{CYAN}"/>
    </radialGradient>
    <linearGradient id="arc" x1="0" y1="-262" x2="262" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#bff8ff"/><stop offset="1" stop-color="{CYAN}"/>
    </linearGradient>
    <filter id="glow" x="-80%" y="-80%" width="260%" height="260%">
      <feGaussianBlur stdDeviation="26" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <filter id="soft" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="10" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
  </defs>{back}
  <g transform="translate(512 512) scale({scale:.4f})">
    {mark(ticks, bold)}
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
    """The iPhone app's icon: light (opaque, on navy), dark (on nothing) and tinted (greys)."""
    from PIL import Image

    out = HERE.parents[1] / "clients/ios/Sunday/Assets.xcassets/AppIcon.appiconset"
    render(svg(1000, navy=True), work / "ios-light.png", 1024, work)
    Image.open(work / "ios-light.png").convert("RGB").save(out / "icon.png")
    render(svg(1000), out / "icon-dark.png", 1024, work)
    dark = Image.open(out / "icon-dark.png").convert("RGBA")
    grey = dark.convert("L").point(lambda v: min(255, int(v * 1.25)))
    Image.merge("LA", (grey, dark.getchannel("A"))).save(out / "icon-tinted.png")
    print("wrote", ", ".join(sorted(p.name for p in out.glob("*.png"))))


if sys.argv[1:] == ["ios"]:
    with tempfile.TemporaryDirectory() as d:
        ios(Path(d))
    sys.exit(0)

with tempfile.TemporaryDirectory() as d:
    work = Path(d)
    logo = svg()
    (HERE / "logo.svg").write_text(logo)
    render(logo, HERE / "logo.png", 1024, work)

    # The Mac's grid: the mark fills the 824 px a tile would, on a 1024 canvas.
    render(svg(824), HERE / "icon.png", 1024, work)
    iconset = work / "icon.iconset"
    iconset.mkdir()
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = size * scale
            subprocess.run(["sips", "-z", str(px), str(px), str(HERE / "icon.png"), "--out",
                            str(iconset / f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png")],
                           check=True, capture_output=True)
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(HERE / "icon.icns")], check=True)

    # Windows draws an icon as it is, so the mark stands on nothing there.
    sizes = []
    for size in (16, 24, 32, 48, 64, 128, 256):
        small = size <= 32
        p = work / f"win-{size}.png"
        render(svg(ticks=not small, bold=small), p, size, work)
        sizes.append(p)
    ico(sizes, HERE / "icon.ico")
print("wrote", ", ".join(sorted(p.name for p in HERE.iterdir() if p.suffix in (".svg", ".png", ".icns", ".ico"))))
