"""Redraw the pictures in docs/ from the program itself.

Usage:
    python3 tools/make_docs.py

Writes four frames of the two scenes as PNG files and the top-view diagram of the orbit as an SVG.
The frames come from the scene code and the diagram's angles from the orbit's constants, so run
this again after changing how a scene looks, the Sun's direction, the Earth's axis or the Moon's
starting point.
"""

import math
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import gravitty as mb  # noqa: E402

DOCS = ROOT / "docs"
SEED = 7
# The canvas of a 160-column, 40-line terminal, enlarged so the pixels stay visible on a page.
WIDTH, HEIGHT, SCALE = 160, 78, 6
STEP = 1 / 30
# File name, scene and the moment to show, in seconds from the start.
FRAMES = (
    ("orbit.png", mb.OrbitScene, 30.0),
    ("solar-eclipse.png", mb.OrbitScene, 4.8),
    ("lunar-eclipse.png", mb.OrbitScene, 17.9),
    ("bounce.png", mb.BounceScene, 7.0),
)


def frame(scene_class, seconds):
    """The pixels a scene shows after running for a while at 30 steps a second."""
    scene = scene_class(SEED)
    scene.layout(WIDTH, HEIGHT)
    for _ in range(round(seconds / STEP)):
        scene.update(STEP)
    return scene.render()


def write_png(path, pixels):
    """Write a packed-color pixel buffer as a PNG, each pixel enlarged to a SCALE x SCALE square."""
    rows = bytearray()
    for y in range(HEIGHT):
        row = bytearray([0])  # PNG filter type 0: the row is stored as it is
        for color in pixels[y * WIDTH:(y + 1) * WIDTH]:
            row += bytes((color >> 16, (color >> 8) & 255, color & 255)) * SCALE
        rows += row * SCALE

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", WIDTH * SCALE, HEIGHT * SCALE, 8, 2, 0, 0, 0)  # 8-bit RGB
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
    path.write_bytes(png + chunk(b"IEND", b""))


# ---------------------------------------------------------------------------- orbit diagram
#
# The page is the plane of the Moon's orbit seen from the north, with the viewer at the bottom.

PAGE_W, PAGE_H = 780, 500
CX, CY = 392, 232
EARTH = 38.0
ORBIT = 2.9 * EARTH
MOON = 0.27 * EARTH
TEXT, MUTED, SUNLIGHT, POLE = "#d8dcf0", "#8a90b5", "#ffd97a", "#ffb38a"
FONT = "-apple-system, 'Helvetica Neue', Helvetica, Arial, sans-serif"


def orbit_angle(vector):
    """The orbit angle, in degrees, of a vector's part that lies in the orbit plane."""
    return math.degrees(math.atan2(mb.dot(vector, mb.E1), mb.dot(vector, mb.E2))) % 360


def direction(angle):
    """Unit vector on the page for an orbit angle: 0 points down the page, toward the viewer."""
    return (math.sin(math.radians(angle)), math.cos(math.radians(angle)))


def at(angle, distance):
    dx, dy = direction(angle)
    return (CX + dx * distance, CY + dy * distance)


def points(corners):
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in corners)


def arrow(tail, head, color, width=1.6, size=8.0):
    length = math.hypot(head[0] - tail[0], head[1] - tail[1])
    ux, uy = (head[0] - tail[0]) / length, (head[1] - tail[1]) / length
    base = (head[0] - ux * size, head[1] - uy * size)
    wing = size * 0.45
    tip = [head, (base[0] - uy * wing, base[1] + ux * wing), (base[0] + uy * wing, base[1] - ux * wing)]
    return (
        f'<line x1="{tail[0]:.1f}" y1="{tail[1]:.1f}" x2="{base[0]:.1f}" y2="{base[1]:.1f}" '
        f'stroke="{color}" stroke-width="{width}"/><polygon points="{points(tip)}" fill="{color}"/>'
    )


def label(x, y, text, anchor="start", size=12, color=TEXT, weight="normal", rotate=None):
    turn = f' transform="rotate({rotate:.1f} {x:.1f} {y:.1f})"' if rotate is not None else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-size="{size}" fill="{color}" '
        f'font-weight="{weight}"{turn}>{text}</text>'
    )


def shadow(start, along, length, half_width):
    """A shadow, drawn as a pale strip with dashed edges that runs from `start` along a unit vector."""
    nx, ny = -along[1], along[0]
    a = (start[0] + nx * half_width, start[1] + ny * half_width)
    d = (start[0] - nx * half_width, start[1] - ny * half_width)
    b = (a[0] + along[0] * length, a[1] + along[1] * length)
    c = (d[0] + along[0] * length, d[1] + along[1] * length)
    edges = "".join(
        f'<line x1="{p[0]:.1f}" y1="{p[1]:.1f}" x2="{q[0]:.1f}" y2="{q[1]:.1f}" stroke="#737aa3" '
        f'stroke-width="1" stroke-dasharray="5 4"/>' for p, q in ((a, b), (d, c))
    )
    return f'<polygon points="{points([a, b, c, d])}" fill="#8f96c2" fill-opacity="0.14"/>{edges}'


def moon(angle, fill, stroke, dash=""):
    x, y = at(angle, ORBIT)
    dashes = f' stroke-dasharray="{dash}"' if dash else ""
    circle = (
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{MOON:.1f}" fill="{fill}" stroke="{stroke}" '
        f'stroke-width="1.2"{dashes}/>'
    )
    return circle, x, y


def diagram():
    sun_angle = orbit_angle(mb.SUN)
    sun_lift = math.degrees(math.asin(mb.dot(mb.SUN, mb.ORBIT_NORMAL)))
    axis_angle = orbit_angle(mb.EARTH_AXIS)
    axis_tilt = math.acos(mb.dot(mb.EARTH_AXIS, mb.ORBIT_NORMAL))
    view_tilt = math.degrees(mb.VIEW_TILT)
    start = math.degrees(mb.MOON_START) % 360
    sun = direction(sun_angle)
    away = (-sun[0], -sun[1])
    side = (-away[1], away[0])

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {PAGE_W} {PAGE_H}" width="{PAGE_W}" '
        f'height="{PAGE_H}" font-family="{FONT}">',
        f'<rect width="{PAGE_W}" height="{PAGE_H}" rx="12" fill="#070914"/>',
        label(24, 36, "The Moon's orbit seen from the north", size=16, weight="600"),
        label(24, 57, "Orbit angles: 0° points at the viewer, and the Moon moves counterclockwise.", color=MUTED),
    ]

    # Shadows go down first, so the Earth and the Moon sit on top of them.
    out.append(shadow((CX, CY), away, 250, EARTH))
    out.append(shadow(at(sun_angle, ORBIT), away, ORBIT - EARTH * 0.55, MOON))

    for offset in (-96, -48, 0, 48, 96):
        tail = (CX + sun[0] * 300 + side[0] * offset, CY + sun[1] * 300 + side[1] * offset)
        head = (CX + sun[0] * 215 + side[0] * offset, CY + sun[1] * 215 + side[1] * offset)
        out.append(arrow(tail, head, SUNLIGHT))
    out.append(label(60, 168, "sunlight", size=13, color=SUNLIGHT, weight="600"))
    out.append(label(60, 185, f"from {sun_angle:.0f}°, and {sun_lift:.0f}° above the page", size=11.5, color=SUNLIGHT))

    out.append(
        f'<circle cx="{CX}" cy="{CY}" r="{ORBIT:.1f}" fill="none" stroke="{MUTED}" stroke-width="1.2" '
        f'stroke-dasharray="3 5"/>'
    )
    for angle in (45, 225):
        px, py = at(angle, ORBIT)
        tx, ty = math.cos(math.radians(angle)), -math.sin(math.radians(angle))  # the way the Moon is heading
        tip = [
            (px + tx * 8, py + ty * 8),
            (px - tx * 5 - ty * 5, py - ty * 5 + tx * 5),
            (px - tx * 5 + ty * 5, py - ty * 5 - tx * 5),
        ]
        out.append(f'<polygon points="{points(tip)}" fill="{TEXT}"/>')

    # The Earth: the night side, then the half that faces the Sun, then where the Moon's shadow lands.
    out.append(f'<circle cx="{CX}" cy="{CY}" r="{EARTH}" fill="#0c1436"/>')
    day = []
    for turn in range(-90, 91, 6):
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        day.append((CX + EARTH * (c * sun[0] + s * side[0]), CY + EARTH * (c * sun[1] + s * side[1])))
    out.append(f'<polygon points="{points(day)}" fill="#2f86d6"/>')
    spot = (CX + sun[0] * (EARTH - 7), CY + sun[1] * (EARTH - 7))
    out.append(f'<circle cx="{spot[0]:.1f}" cy="{spot[1]:.1f}" r="5.5" fill="#06122e" fill-opacity="0.85"/>')
    out.append(f'<circle cx="{CX}" cy="{CY}" r="{EARTH}" fill="none" stroke="#5d8fe8" stroke-width="1.5"/>')
    # Seen from above, the tilted north pole sits off-center by the sine of the tilt.
    pole = at(axis_angle, EARTH * math.sin(axis_tilt))
    out.append(f'<line x1="{CX}" y1="{CY}" x2="{pole[0]:.1f}" y2="{pole[1]:.1f}" stroke="{POLE}" stroke-width="1.5"/>')
    out.append(f'<circle cx="{pole[0]:.1f}" cy="{pole[1]:.1f}" r="2.6" fill="{POLE}"/>')
    out.append(label(pole[0] + 6, pole[1] + 4, "N", size=11, color=POLE, weight="600"))
    out.append(label(CX, CY + EARTH + 17, "Earth", anchor="middle", size=12.5))

    circle, x, y = moon(sun_angle, "#c9c6ba", "#ffffff")
    out += [circle, label(x - 2, y + 30, f"{sun_angle:.0f}°  solar eclipse", anchor="middle")]
    circle, x, y = moon(sun_angle - 180, "#8a3018", "#d0683f")
    out += [circle, label(x + 17, y - 13, f"{(sun_angle - 180) % 360:.0f}°  lunar eclipse")]
    circle, x, y = moon(start, "none", "#c9c6ba", "2.5 2.5")
    out += [circle, label(x - 16, y - 5, f"{start:.0f}°  start", anchor="end")]
    circle, x, y = moon(0, "none", "#c9c6ba", "2.5 2.5")
    out += [circle, label(x + 17, y + 5, "0°  in front of the Earth")]
    circle, x, y = moon(180, "none", "#c9c6ba", "2.5 2.5")
    out += [circle, label(x - 17, y + 4, "180°  behind the Earth", anchor="end")]

    slope = math.degrees(math.atan2(away[1], away[0]))
    out.append(
        label(
            CX + away[0] * 182 - side[0] * (EARTH + 9), CY + away[1] * 182 - side[1] * (EARTH + 9),
            "Earth's shadow", color=MUTED, rotate=slope,
        )
    )
    out.append(arrow((CX, PAGE_H - 60), (CX, CY + ORBIT + MOON + 12), TEXT, width=1.4))
    out.append(label(CX, PAGE_H - 38, f"viewer, raised {view_tilt:.0f}° above the page", anchor="middle"))
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main():
    DOCS.mkdir(exist_ok=True)
    for name, scene_class, seconds in FRAMES:
        write_png(DOCS / name, frame(scene_class, seconds))
        print(f"wrote docs/{name}")
    (DOCS / "orbit-geometry.svg").write_text(diagram(), encoding="utf-8")
    print("wrote docs/orbit-geometry.svg")


if __name__ == "__main__":
    main()
