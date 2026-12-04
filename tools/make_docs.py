"""Redraw the pictures in docs/ from the program itself, or render an animation of the orbit.

Usage:
    python3 tools/make_docs.py
    python3 tools/make_docs.py tools/animations/<name>.toml ...

With no argument it writes the title art with its blinking cursor and the README's animation of
the orbit as animated GIFs, two frames of the scene, a close-up of the hurricane and the footer as
PNG files, and the top-view diagram of the orbit as an SVG. The frames come from the scene code and
the diagram's angles from the orbit's constants, so run this again after changing how the scene
looks, the Sun's direction, the Earth's axis or the Moon's starting point. Run twice on the same
code, it writes the same bytes.

Each animation of the orbit has its settings in a file of its own in tools/animations/: the
canvas, the enlargement, the pace, whether the hurricane shows, and the scene constants it uses in
place of the script's. Given such files, it renders only those animations.
"""

import collections
import contextlib
import math
import random
import struct
import sys
import tomllib
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import gravitty as mb  # noqa: E402

DOCS = ROOT / "docs"
ANIMATIONS = ROOT / "tools" / "animations"
SEED = 7
# The canvas of a 160-column, 40-line terminal. Every picture is enlarged SCALE times, which makes
# it 800 screen pixels wide: a README column shows that without rescaling, so the pixels stay crisp.
WIDTH, HEIGHT, SCALE = 160, 78, 5
STEP = 1 / 30
# File name and the moment to show, in seconds from the start.
FRAMES = (
    ("solar-eclipse.png", 4.8),
    ("lunar-eclipse.png", 17.9),
)


def frame(seconds):
    """The pixels the scene shows after running for a while at 30 steps a second."""
    scene = mb.OrbitScene(SEED)
    scene.layout(WIDTH, HEIGHT)
    for _ in range(round(seconds / STEP)):
        scene.update(STEP)
    return scene.render()


def write_png(path, pixels, width=WIDTH, height=HEIGHT):
    """Write a packed-color pixel buffer as a PNG, each pixel enlarged to a SCALE x SCALE square."""
    rows = bytearray()
    for y in range(height):
        row = bytearray([0])  # PNG filter type 0: the row is stored as it is
        for color in pixels[y * width:(y + 1) * width]:
            row += bytes((color >> 16, (color >> 8) & 255, color & 255)) * SCALE
        rows += row * SCALE

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width * SCALE, height * SCALE, 8, 2, 0, 0, 0)  # 8-bit RGB
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
    path.write_bytes(png + chunk(b"IEND", b""))


# ------------------------------------------------------------------------ hurricane close-up
#
# The storm at three moments, each panel centered on its eye. They are cut from the scene on a
# 320-column, 78-line terminal, which gives the storm more pixels than the other pictures have.

STORM_W, STORM_H = 320, 156          # the canvas the panels are cut from
STORM_TIMES = (2.0, 5.0, 8.0)        # seconds into the scene, while the storm is in daylight
PANEL_W, PANEL_H, PANEL_GAP = 52, 44, 2   # canvas pixels
PANELS_W = len(STORM_TIMES) * PANEL_W + (len(STORM_TIMES) - 1) * PANEL_GAP   # 160, so 800 screen pixels


def hurricane_closeup():
    """The close-up's pixels, PANELS_W x PANEL_H."""
    out = [mb.pack(mb.SPACE_RGB)] * (PANELS_W * PANEL_H)
    for n, seconds in enumerate(STORM_TIMES):
        scene = mb.OrbitScene(SEED, hurricane=True)
        scene.layout(STORM_W, STORM_H)
        for _ in range(round(seconds / STEP)):
            scene.update(STEP)
        pixels = scene.render()
        globe = scene.earth
        spin = mb.TAU * scene.time / mb.DAY_SECONDS
        eye, _, _ = min(globe.storm_points(spin, scene.hurricane), key=lambda p: p[1] * p[1] + p[2] * p[2])
        at = next(start + eye - first for start, first, count in globe.slices if first <= eye < first + count)
        left, top = at % STORM_W - PANEL_W // 2, at // STORM_W - PANEL_H // 2
        if not (0 <= left <= STORM_W - PANEL_W and 0 <= top <= STORM_H - PANEL_H):
            sys.exit(f"the storm's eye at {seconds:g} s is too near the canvas edge for a panel")
        x0 = n * (PANEL_W + PANEL_GAP)
        for y in range(PANEL_H):
            row = (top + y) * STORM_W + left
            out[y * PANELS_W + x0:y * PANELS_W + x0 + PANEL_W] = pixels[row:row + PANEL_W]
    return out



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


# ---------------------------------------------------------------------------- small letters
#
# The letters of the status texts under the animation and of the footer. Nine rows each: seven
# down to the line the text stands on, and two below it for tails.

LETTERS = {
    "a": (".....", ".....", ".###.", "....#", ".####", "#...#", ".####", ".....", "....."),
    "b": ("#....", "#....", "#.##.", "##..#", "#...#", "##..#", "#.##.", ".....", "....."),
    "c": (".....", ".....", ".###.", "#...#", "#....", "#...#", ".###.", ".....", "....."),
    "d": ("....#", "....#", ".##.#", "#..##", "#...#", "#..##", ".##.#", ".....", "....."),
    "e": (".....", ".....", ".###.", "#...#", "#####", "#....", ".###.", ".....", "....."),
    "h": ("#....", "#....", "#.##.", "##..#", "#...#", "#...#", "#...#", ".....", "....."),
    "i": (".#.", "...", "##.", ".#.", ".#.", ".#.", "###", "...", "..."),
    "l": ("##.", ".#.", ".#.", ".#.", ".#.", ".#.", "###", "...", "..."),
    "n": (".....", ".....", "#.##.", "##..#", "#...#", "#...#", "#...#", ".....", "....."),
    "o": (".....", ".....", ".###.", "#...#", "#...#", "#...#", ".###.", ".....", "....."),
    "p": (".....", ".....", "#.##.", "##..#", "#...#", "##..#", "#.##.", "#....", "#...."),
    "r": (".....", ".....", "#.##.", "##..#", "#....", "#....", "#....", ".....", "....."),
    "s": (".....", ".....", ".####", "#....", ".###.", "....#", "####.", ".....", "....."),
    "t": (".#..", ".#..", "####", ".#..", ".#..", ".#..", "..##", "....", "...."),
    "u": (".....", ".....", "#...#", "#...#", "#...#", "#..##", ".##.#", ".....", "....."),
    "w": (".....", ".....", "#...#", "#...#", "#.#.#", "#.#.#", ".#.#.", ".....", "....."),
    "x": (".....", ".....", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", ".....", "....."),
    "C": (".###.", "#...#", "#....", "#....", "#....", "#...#", ".###.", ".....", "....."),
    "F": ("#####", "#....", "#....", "####.", "#....", "#....", "#....", ".....", "....."),
    "M": ("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#", ".....", "....."),
    "2": (".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####", ".....", "....."),
    "5": ("#####", "#....", "####.", "....#", "....#", "#...#", ".###.", ".....", "....."),
    ".": ("..", "..", "..", "..", "..", "##", "##", "..", ".."),
}

# -------------------------------------------------------------------------------- title art
#
# The name over the Earth's limb at dusk. Its letters are tubes, lit and shaded in six dithered
# bands the way the scene shades the Earth and the Moon, and the Moon is the dot on the i.

TITLE_W, TITLE_H = 160, 52
STROKE = 3.1     # half the thickness of a letter's strokes
BOWL = 5.0       # radius of a round letter's center line, so a short letter is 2 * (BOWL + STROKE) tall
ARM = 5.0        # half the distance between the tops of a v's arms
LETTER_GAP = 2.6
BASELINE = 33.5  # row the letters stand on
CURSOR_W = 2
# The title art moves in a loop of LOOP_FRAMES frames, TITLE_FPS a second.
TITLE_FPS, LOOP_FRAMES = 10, 20
# The cursor's blink over one loop: for how many frames it shows each step of the letters' color
# ramp. None is off.
BLINK = ((4, 11), (2, 1), (None, 7), (2, 1))
# The Moon's wake: sparks leave it at this rate and stream away to the left along a shallow arc.
WAKE_RATE = 26        # sparks a second, as in the scene
WAKE_DRIFT = 10.0     # pixels a second: about the Moon's average speed across the canvas in the scene
WAKE_FLICKERS = 5     # whole flickers of a spark in one loop, so that the loop closes
TOP = 2 * BOWL + STROKE     # height of the center line where a short stem ends
FAR = STROKE + 2 * BOWL     # x of the stem on the right of a round letter
TAIL = -4.6                 # how far below the line the center line of the y's tail ends


def line(x1, y1, x2, y2):
    return ("line", x1, y1, x2, y2)


def arc(cx, cy, radius, start, end):
    """Part of a circle, counterclockwise from `start` to `end` degrees."""
    return ("arc", cx, cy, radius, math.radians(start), math.radians(end))


# A letter is its width and the center lines of its strokes, with x from its left edge and y up
# from the line it stands on.
STROKES = {
    "g": (2 * (BOWL + STROKE), (
        arc(STROKE + BOWL, STROKE + BOWL, BOWL, 0, 360), line(FAR, TOP, FAR, -1.2), arc(FAR - 3.9, -1.2, 3.9, 210, 360),
    )),
    "r": (2 * STROKE + 8.8, (line(STROKE, TOP, STROKE, STROKE), arc(STROKE + 4.6, TOP - 4.6, 4.6, 25, 180))),
    "a": (2 * (BOWL + STROKE), (arc(STROKE + BOWL, STROKE + BOWL, BOWL, 0, 360), line(FAR, TOP, FAR, STROKE))),
    "v": (2 * (STROKE + ARM), (
        line(STROKE, TOP, STROKE + ARM, STROKE), line(STROKE + 2 * ARM, TOP, STROKE + ARM, STROKE),
    )),
    "i": (2 * STROKE, (line(STROKE, TOP, STROKE, STROKE),)),
    "t": (2 * STROKE + 7.8, (
        line(STROKE + 2.4, TOP + 6.3, STROKE + 2.4, STROKE + 4.0),
        arc(STROKE + 6.4, STROKE + 4.0, 4.0, 180, 290),
        line(STROKE, TOP, STROKE + 7.8, TOP),
    )),
    "y": (2 * (STROKE + ARM), (
        line(STROKE, TOP, STROKE + ARM, STROKE),
        # the right arm runs on through the foot of the left one and below the line
        line(STROKE + 2 * ARM, TOP, STROKE + 2 * ARM - ARM * (TOP - TAIL) / (2 * BOWL), TAIL),
    )),
}
TITLE_LIGHT = mb.normalize((-0.60, 0.65, 0.47))  # from the upper left, in front
TITLE_BANDS = (-0.35, -0.10, 0.15, 0.40, 0.62, 0.82)
# What the limb shows: the globe's size and how much of it rises into the picture, the Sun low
# enough that night falls right of the middle, and North America turned to the dusk line.
LIMB_RADIUS, LIMB_HEIGHT = 130, 19
LIMB_SUN = mb.normalize((-0.94, -0.10, 0.33))
LIMB_TILT = math.radians(42)   # the north pole leans this far back, away from the viewer
LIMB_TURN = 0.28               # turns of the Earth


def letter_ramp(base, shade):
    """Six colors for a letter, from shadow to highlight, tinted the way the Earth's light bands are."""
    steps = (
        shade,
        mb.mix(mb.scaled(base, 0.36), (52, 30, 96), 0.34),
        mb.mix(mb.scaled(base, 0.60), (226, 104, 76), 0.22),
        mb.scaled(base, 0.84),
        base,
        mb.mix(base, (255, 255, 255), 0.62),
    )
    return [mb.pack(rgb) for rgb in steps]


GOLD = letter_ramp((255, 214, 130), (46, 24, 84))     # "gravi", in sunlight
PHOSPHOR = letter_ramp((96, 255, 140), (8, 40, 44))   # "tty" and its cursor, in terminal green


def nearest_on(stroke, x, y):
    """The point of a stroke's center line that is nearest to (x, y)."""
    if stroke[0] == "line":
        _, x1, y1, x2, y2 = stroke
        dx, dy = x2 - x1, y2 - y1
        along = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
        return x1 + dx * along, y1 + dy * along
    _, cx, cy, radius, start, end = stroke
    angle = math.atan2(y - cy, x - cx) % math.tau
    if end - start >= math.tau or (angle - start) % math.tau <= end - start:
        return cx + radius * math.cos(angle), cy + radius * math.sin(angle)
    ends = [(cx + radius * math.cos(a), cy + radius * math.sin(a)) for a in (start, end)]
    return min(ends, key=lambda point: (point[0] - x) ** 2 + (point[1] - y) ** 2)


def draw_limb(buf):
    """The Earth's limb along the bottom: a globe far larger than the picture, most of it below."""
    axis = (0.0, math.cos(LIMB_TILT), -math.sin(LIMB_TILT))
    earth = mb.Globe(LIMB_RADIUS, axis, LIMB_SUN)
    earth.place(TITLE_W, TITLE_H, TITLE_W // 2, TITLE_H + LIMB_RADIUS - LIMB_HEIGHT)
    spin = LIMB_TURN * mb.TAU
    earth.render(spin, 2)
    # At this size one cell of the city-light map covers a dozen pixels, and a lit cell would be a
    # slab of light. Keep the light on a scattering of its pixels and show the dark ground on the rest.
    surface, clouds = mb.earth_maps()
    surface_shift = mb.MAP_W - int(spin / mb.TAU * mb.MAP_W) % mb.MAP_W
    cloud_shift = mb.MAP_W - int(spin * mb.CLOUD_DRIFT / mb.TAU * mb.MAP_W) % mb.MAP_W
    for start, first, count in earth.slices:
        for k in range(count):
            i = first + k
            code = surface[earth.map_index[i] + surface_shift]
            level = (code >> 4) & 3
            band = earth.table_index[i] // mb.BAND_STRIDE % mb.BAND_COUNT
            if level and band < 2:
                x, y = (start + k) % TITLE_W, (start + k) // TITLE_W
                if (x * 7 + y * 13 + (x * y) % 5) % 11 >= (2 if level == 1 else 4):
                    cloud = clouds[earth.map_index[i] + cloud_shift] // mb.CLOUD_STRIDE
                    earth.colors[i] = mb.earth_color(earth.rim[i], band, cloud, code & 15, 0, 0)
    earth.draw(buf)


def draw_word(buf, word, left):
    """Draw the word as tubes; returns where it ends and the middle of the top of its i."""
    lit = {}  # (x, y) -> color
    top_of_i = None
    for n, char in enumerate(word):
        width, strokes = STROKES[char]
        colors = GOLD if n < len(word) - 3 else PHOSPHOR
        for py in range(TITLE_H):
            for px in range(max(0, int(left) - 1), min(TITLE_W, int(left + width) + 2)):
                x, y = px + 0.5 - left, BASELINE - (py + 0.5)
                distance, qx, qy = min(
                    (math.hypot(x - qx, y - qy), qx, qy) for qx, qy in (nearest_on(stroke, x, y) for stroke in strokes)
                )
                if distance > STROKE:
                    continue
                # A tube's surface faces straight out at its center line and sideways at its edge.
                k = distance / STROKE
                out = ((x - qx) / distance, (y - qy) / distance) if distance else (0.0, 0.0)
                normal = (out[0] * k, out[1] * k, math.sqrt(1 - k * k))
                band = mb.band_of(mb.dot(normal, TITLE_LIGHT), mb.BAYER[(py & 3) * 4 + (px & 3)], TITLE_BANDS)
                lit[(px, py)] = colors[band]
        if char == "i":
            top_of_i = (left + STROKE, BASELINE - TOP - STROKE)
        left += width + LETTER_GAP
    # A dark rim keeps the letters apart from the bright Earth behind them.
    rim = {
        (qx, qy)
        for px, py in lit
        for qx, qy in ((px - 1, py), (px + 1, py), (px, py - 1), (px, py + 1))
        if (qx, qy) not in lit and 0 <= qx < TITLE_W and 0 <= qy < TITLE_H
    }
    for px, py in rim:
        buf[py * TITLE_W + px] = mb.pack(mb.mix(mb.unpack(buf[py * TITLE_W + px]), mb.SPACE_RGB, 0.72))
    for (px, py), color in lit.items():
        buf[py * TITLE_W + px] = color
    return left, top_of_i


def title():
    """The title art: the pictures of one loop, each with how long it shows in hundredths of a second."""
    backdrop = mb.space_backdrop(TITLE_W, TITLE_H, SEED + 4, True)
    still = backdrop[:]
    mb.Starfield(TITLE_W, TITLE_H, random.Random(SEED + 2), backdrop).draw(still, 3.1)
    draw_limb(still)
    word = "gravitty"
    width = sum(STROKES[char][0] for char in word) + LETTER_GAP * (len(word) - 1)
    end, top_of_i = draw_word(still, word, (TITLE_W - width - LETTER_GAP - CURSOR_W) / 2)

    # The Moon is the dot on the i. Stardust leaves it the way it does in the scene, seen from the
    # Moon: every spark starts somewhere on the disc, streams away to the left, flickers and fades.
    # Each one is born again once a loop, so the last frame leads back into the first.
    moon = mb.Moon(5, TITLE_LIGHT)
    mx, my = round(top_of_i[0]), round(top_of_i[1] - 3 - moon.radius)
    seconds = LOOP_FRAMES / TITLE_FPS
    rng = random.Random(SEED)
    wake = []  # per spark: when in the loop it is born, how long it lives, where, its own drift, color, size, phase
    for _ in range(round(WAKE_RATE * seconds)):
        angle, spread = rng.uniform(0, mb.TAU), moon.radius * math.sqrt(rng.random())
        wake.append((
            rng.uniform(0, seconds), rng.uniform(0.9, seconds),
            mx + math.cos(angle) * spread, my + math.sin(angle) * spread, rng.uniform(-2, 2), rng.uniform(-2, 2),
            rng.choice(mb.STARDUST_RGB), rng.random() < 0.16, rng.uniform(0, mb.TAU),
        ))
    cursor = [step for step, frames in BLINK for _ in range(frames)]
    left = round(end)
    rows = range(round(BASELINE - TOP - 6.3 - STROKE), round(BASELINE))
    pictures = []
    for frame in range(LOOP_FRAMES):
        picture = still[:]
        sparks = mb.Sparks()
        for born, life, x, y, vx, vy, rgb, big, phase in wake:
            age = (frame / TITLE_FPS - born) % seconds
            if age < life:
                spark = mb.Spark()
                spark.x, spark.y = x + (vx - WAKE_DRIFT) * age, y + vy * age + 1.5 * age * (age - 1)
                spark.age, spark.life, spark.rgb, spark.front, spark.big, spark.phase = age, life, rgb, True, big, phase
                sparks.items.append(spark)
        # Sparks flicker with sin(16 t): this clock runs WAKE_FLICKERS whole flickers per loop.
        sparks.draw(picture, TITLE_W, TITLE_H, frame / LOOP_FRAMES * WAKE_FLICKERS * mb.TAU / 16, front=True)
        # The Moon's place relative to the Earth is far up the light, where nothing shades it.
        moon.draw(picture, TITLE_W, TITLE_H, mx, my, math.pi, mb.scaled(TITLE_LIGHT, 1000.0), 10)
        # A terminal's cursor after the last letter: a thin bar as tall as the t.
        if cursor[frame] is not None:
            for py in rows:
                picture[py * TITLE_W + left:py * TITLE_W + left + CURSOR_W] = [PHOSPHOR[cursor[frame]]] * CURSOR_W
        pictures.append((picture, round(100 / TITLE_FPS)))
    return pictures


# ----------------------------------------------------------------------------------- footer
#
# A line of credit in the small letters, on the same sky as the title.

FOOTER_W, FOOTER_H = 160, 19
SILVER = letter_ramp((176, 182, 214), (30, 28, 64))
FOOTER_TEXT = (("Created with", SILVER), ("Fable 5.2 Max", GOLD))


def footer():
    """The pixels of the footer."""
    backdrop = mb.space_backdrop(FOOTER_W, FOOTER_H, SEED + 9, True)
    buf = backdrop[:]
    mb.Starfield(FOOTER_W, FOOTER_H, random.Random(SEED + 6), backdrop).draw(buf, 3.1)
    parts = [(text_cells(text), ramp) for text, ramp in FOOTER_TEXT]
    left = (FOOTER_W - sum(width for (_, width), _ in parts) - 4 * (len(parts) - 1)) // 2
    top = (FOOTER_H - 7) // 2
    lit = {}  # (x, y) -> color
    for (cells, width), ramp in parts:
        for column, row in cells:
            x, y = left + column, top + row
            # lightest at the top of a letter, a step darker toward its foot, dithered where steps meet
            depth = (row + mb.BAYER[(y & 3) * 4 + (x & 3)]) / 7
            lit[(x, y)] = ramp[5 if depth < 0.34 else 4 if depth < 0.72 else 3]
        left += width + 4
    rim = {
        (qx, qy)
        for px, py in lit
        for qx, qy in ((px - 1, py), (px + 1, py), (px, py - 1), (px, py + 1))
        if (qx, qy) not in lit and 0 <= qx < FOOTER_W and 0 <= qy < FOOTER_H
    }
    for px, py in rim:
        buf[py * FOOTER_W + px] = mb.pack(mb.mix(mb.unpack(buf[py * FOOTER_W + px]), mb.SPACE_RGB, 0.72))
    for (px, py), color in lit.items():
        buf[py * FOOTER_W + px] = color
    return buf


# -------------------------------------------------------------------------------- animation
#
# The Moon's orbit as an animated GIF, set by a settings file in tools/animations/. Under the
# canvas may run the line the script keeps for status text, which names the eclipse under way.

SETTINGS = {
    "output": str,        # the GIF's path from the repository's root
    "width": int,         # the canvas, in the scene's pixels
    "height": int,
    "scale": int,         # screen pixels per pixel of the canvas, across and down
    "fps": int,           # frames a second; a GIF counts frame time in hundredths of a second
    "speed": float,       # seconds of the scene per second shown
    "orbits": int,        # orbits of the Moon in one loop
    "status_line": bool,  # the line the script keeps for status text, under the canvas
    "hurricane": bool,    # whether the hurricane off the US East Coast shows
}
STATUS_H = 20       # screen pixels under the canvas for the status line
LETTER_SCALE = 2    # screen pixels per pixel of its letters
EXACT = 160         # how many of the commonest colors keep their exact value in the palette
CLEAR = 255         # the palette index that leaves a pixel as the frame before painted it



def text_cells(text):
    """A line of text in the small letters: the (column, row) of every lit cell, and the line's width."""
    cells, x = [], 0
    for char in text:
        if char == " ":
            x += 3
            continue
        glyph = LETTERS[char]
        cells += [
            (x + column, row) for row, line in enumerate(glyph) for column, mark in enumerate(line) if mark == "#"
        ]
        x += len(glyph[0]) + 1
    return cells, x - 1


def read_settings(path):
    """An animation's settings from its file, checked: every one present and of its type."""
    with open(path, "rb") as f:
        settings = tomllib.load(f)
    scene = settings.pop("scene", {})
    problems = [f"{key} is missing" for key in SETTINGS if key not in settings]
    problems += [f"{key} is not a setting" for key in settings if key not in SETTINGS]
    for key, value in settings.items():
        kind = SETTINGS.get(key)
        if kind and not (type(value) is kind or kind is float and type(value) is int):
            problems.append(f"{key} should be a {kind.__name__}")
    for name, value in scene.items():
        if type(getattr(mb, name, None)) is not float or type(value) not in (int, float):
            problems.append(f"scene.{name}: gravitty.py has no number of that name")
    if problems:
        sys.exit(f"{path}: " + "; ".join(problems))
    settings["scene"] = scene
    return settings


@contextlib.contextmanager
def scene_constants(values):
    """Run the scene with these values for constants of gravitty.py, then put its own back."""
    own = {name: getattr(mb, name) for name in values}
    try:
        for name, value in values.items():
            setattr(mb, name, float(value))
        yield
    finally:
        for name, value in own.items():
            setattr(mb, name, value)


def frame_count(settings):
    """How many frames one loop takes. The settings must make it a whole number."""
    frames = settings["orbits"] * mb.MOON_SECONDS * settings["fps"] / settings["speed"]
    if abs(frames - round(frames)) > 1e-6 or 100 % settings["fps"]:
        sys.exit(f"{settings['output']}: a loop must be whole frames, each a whole number of hundredths of a second")
    return round(frames)


def orbit_shots(settings):
    """The pixels and the status text of every frame of a loop.

    A first orbit is run and thrown away, so the Moon already trails its wake of stardust.
    """
    speed, fps = settings["speed"], settings["fps"]
    steps = max(1, round(speed / (fps * STEP)))  # the scene moves on in steps of about STEP
    step = speed / (fps * steps)
    scene = mb.OrbitScene(SEED, hurricane=settings["hurricane"])
    scene.layout(settings["width"], settings["height"])
    for _ in range(round(mb.MOON_SECONDS / step)):
        scene.update(step)
    shots = []
    for _ in range(frame_count(settings)):
        for _ in range(steps):
            scene.update(step)
        shots.append((scene.render(), scene.event))
    return shots


def median_cut(colors, counts, wanted):
    """Sort colors into at most `wanted` groups of similar ones, splitting where the pixels are."""
    boxes = [colors]
    while len(boxes) < wanted:
        widest = None
        for i, box in enumerate(boxes):
            if len(box) > 1:
                spans = [max(c >> s & 255 for c in box) - min(c >> s & 255 for c in box) for s in (16, 8, 0)]
                spread = max(spans) * sum(counts[c] for c in box)
                if widest is None or spread > widest[0]:
                    widest = (spread, i, (16, 8, 0)[spans.index(max(spans))])
        if widest is None:
            break
        _, i, shift = widest
        box = sorted(boxes[i], key=lambda c: (c >> shift & 255, c))
        half, seen, cut = sum(counts[c] for c in box) / 2, 0, 1
        for cut, color in enumerate(box[:-1], 1):  # cut where half the pixels lie on each side
            seen += counts[color]
            if seen >= half:
                break
        boxes[i:i + 1] = [box[:cut], box[cut:]]
    return boxes


def build_palette(pictures, also=()):
    """A palette of at most 255 colors for pictures that use more, as a GIF needs.

    Returns the palette and the palette index of every color. The colors in `also` and the
    commonest colors of the pictures, which make up the sky, the Earth and the Moon, keep their
    exact value. The rest, mostly blends in star twinkles, sparks and the glow at the Earth's limb,
    are grouped by median cut, and each of them takes the palette entry nearest to it.
    """
    counts = collections.Counter()
    for pixels in pictures:
        counts.update(pixels)
    ranked = [color for color, _ in counts.most_common() if color not in also]
    for color in also:
        counts[color] += 1
    exact, rest = [*also, *ranked[:EXACT - len(also)]], ranked[EXACT - len(also):]
    palette = [mb.unpack(color) for color in exact]
    for box in median_cut(rest, counts, CLEAR - len(exact)) if rest else []:
        weight = sum(counts[c] for c in box)
        palette.append(tuple(round(sum((c >> s & 255) * counts[c] for c in box) / weight) for s in (16, 8, 0)))
    index_of = {color: i for i, color in enumerate(exact)}
    for color in rest:
        r, g, b = mb.unpack(color)
        index_of[color] = min(
            range(len(palette)),
            key=lambda i: (palette[i][0] - r) ** 2 + (palette[i][1] - g) ** 2 + (palette[i][2] - b) ** 2,
        )
    return palette + [(0, 0, 0)] * (256 - len(palette)), index_of


def status_strip(text, ink, paper, width, scale):
    """The status line as palette indexes, under a canvas `width` pixels wide grown `scale` times."""
    rows = [bytearray([paper]) * (width * scale) for _ in range(STATUS_H)]
    top = (STATUS_H - 9 * LETTER_SCALE) // 2
    for column, row in text_cells(text)[0]:
        start = scale + column * LETTER_SCALE  # the script indents its status text by one cell
        for y in range(top + row * LETTER_SCALE, top + (row + 1) * LETTER_SCALE):
            rows[y][start:start + LETTER_SCALE] = bytes([ink]) * LETTER_SCALE
    return b"".join(rows)


def orbit_pictures(settings):
    """One loop as palette pictures.

    Returns the palette and, for each frame, the canvas as one palette index per pixel, the status
    strip that goes under it (empty without a status line), and how long the frame shows, in
    hundredths of a second.
    """
    shots = orbit_shots(settings)
    hundredths = 100 // settings["fps"]
    if not settings["status_line"]:
        palette, index_of = build_palette([pixels for pixels, _ in shots])
        return palette, [(bytes(index_of[color] for color in pixels), b"", hundredths) for pixels, _ in shots]
    palette, index_of = build_palette([pixels for pixels, _ in shots], also=(mb.pack(mb.NOTE_RGB),))
    ink, paper = index_of[mb.pack(mb.NOTE_RGB)], index_of[mb.pack(mb.SPACE_RGB)]
    strips = {}
    pictures = []
    for pixels, event in shots:
        if event not in strips:
            strips[event] = status_strip(event, ink, paper, settings["width"], settings["scale"])
        pictures.append((bytes(index_of[color] for color in pixels), strips[event], hundredths))
    return palette, pictures


def enlarged(indexes, width, scale):
    """Rows of palette indexes with every pixel grown to a `scale` x `scale` square."""
    out = bytearray()
    for start in range(0, len(indexes), width):
        row = bytearray(width * scale)
        for k in range(scale):
            row[k::scale] = indexes[start:start + width]
        out += row * scale
    return bytes(out)


def title_pictures():
    """The title art as palette pictures, in the form orbit_pictures gives: it has no status strip."""
    shots = title()
    palette, index_of = build_palette([pixels for pixels, _ in shots])
    return palette, [(bytes(index_of[color] for color in pixels), b"", hundredths) for pixels, hundredths in shots]


def as_seen(pictures, width, scale):
    """Palette pictures as a viewer of the GIF sees them: one palette index per screen pixel of each frame."""
    return [enlarged(canvas, width, scale) + strip for canvas, strip, _ in pictures]


def changes(before, now, width, scale):
    """What a frame has to repaint: a box in screen pixels (left, top, width, height) and its pixels.

    Inside the box, a pixel that did not change is CLEAR. `width` is the canvas's.
    """
    (old_canvas, old_strip, _), (canvas, strip, _) = before, now
    height = len(canvas) // width
    same = bytes([CLEAR])
    masked = bytes(CLEAR if new == old else new for new, old in zip(canvas, old_canvas))
    rows = [masked[y * width:(y + 1) * width] for y in range(height)]
    changed = [y for y, row in enumerate(rows) if row.strip(same)]
    if strip != old_strip:
        # The text changed: repaint the full width from the first changed row down through the strip.
        top = changed[0] if changed else height
        body = enlarged(masked[top * width:], width, scale) + strip
        return 0, top * scale, width * scale, len(body) // (width * scale), body
    if not changed:
        return 0, 0, 1, 1, same
    top, bottom = changed[0], changed[-1]
    left = min(width - len(rows[y].lstrip(same)) for y in changed)
    right = max(len(rows[y].rstrip(same)) for y in changed)
    body = enlarged(b"".join(rows[y][left:right] for y in range(top, bottom + 1)), right - left, scale)
    return left * scale, top * scale, (right - left) * scale, (bottom + 1 - top) * scale, body


def lzw_blocks(indexes):
    """Palette indexes packed by GIF's LZW coder, in the length-prefixed blocks the format asks for."""
    packed = bytearray()
    held = bits = 0       # codes are written low bit first, 9 to 12 bits each
    codes = {}            # (code of a string of pixels, the pixel after it) -> code of the longer string
    next_code, size = 258, 9
    held |= 256 << bits   # 256 tells the reader to forget its strings, 257 ends the picture
    bits += size
    string = indexes[0]
    for pixel in memoryview(indexes)[1:]:
        longer = codes.get((string << 8) | pixel)
        if longer is not None:
            string = longer
            continue
        held |= string << bits
        bits += size
        while bits >= 8:
            packed.append(held & 255)
            held >>= 8
            bits -= 8
        codes[(string << 8) | pixel] = next_code
        if next_code == 1 << size and size < 12:
            size += 1
        next_code += 1
        if next_code == 4096:
            held |= 256 << bits
            bits += size
            codes = {}
            next_code, size = 258, 9
        string = pixel
    held |= string << bits
    bits += size
    held |= 257 << bits
    bits += size
    while bits > 0:
        packed.append(held & 255)
        held >>= 8
        bits -= 8
    return b"".join(bytes([len(packed[i:i + 255])]) + packed[i:i + 255] for i in range(0, len(packed), 255)) + b"\x00"


def write_gif(path, width, scale, palette, pictures):
    """Write palette pictures of a canvas `width` pixels wide, grown `scale` times, as a GIF that loops for ever.

    The first frame is whole. Each later one repaints only the box around what changed.
    """
    first = enlarged(pictures[0][0], width, scale) + pictures[0][1]
    across = width * scale
    # 0xF7 announces a table of 256 colors shared by every frame.
    out = bytearray(b"GIF89a" + struct.pack("<HHBBB", across, len(first) // across, 0xF7, 0, 0))
    for rgb in palette:
        out += bytes(rgb)
    out += b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00"
    before = None
    for picture in pictures:
        if before is None:
            left, top, wide, high, body = 0, 0, across, len(first) // across, first
        else:
            left, top, wide, high, body = changes(before, picture, width, scale)
        # Before each frame: keep what is on screen, treat CLEAR as see-through, and how long to show it.
        out += b"\x21\xf9\x04" + struct.pack("<BHB", 0x05, picture[2], CLEAR) + b"\x00"
        out += b"\x2c" + struct.pack("<HHHHB", left, top, wide, high, 0) + b"\x08" + lzw_blocks(body)
        before = picture
    path.write_bytes(out + b"\x3b")


def render_animation(path):
    """Render the animation a settings file describes, and say what it costs a viewer."""
    settings = read_settings(path)
    out = ROOT / settings["output"]
    with scene_constants(settings["scene"]):
        palette, pictures = orbit_pictures(settings)
        turns = settings["orbits"] * mb.MOON_SECONDS / mb.DAY_SECONDS
        clouds = turns * mb.CLOUD_DRIFT
    out.parent.mkdir(parents=True, exist_ok=True)
    write_gif(out, settings["width"], settings["scale"], palette, pictures)
    width, height = settings["width"] * settings["scale"], settings["height"] * settings["scale"]
    height += STATUS_H if settings["status_line"] else 0
    # A viewer such as WezTerm holds every frame decoded, at 4 bytes a pixel.
    decoded = len(pictures) * width * height * 4
    def times(n):
        return f"{n:g} time" + ("" if n == 1 else "s")

    print(
        f"wrote {settings['output']}: {width}x{height}, {len(pictures)} frames, {out.stat().st_size / 1e6:.1f} MB, "
        f"{decoded / 1e6:.0f} MB decoded; a loop turns the Earth {times(turns)} and the clouds {times(clouds)}"
    )


def main():
    if sys.argv[1:]:
        for name in sys.argv[1:]:
            render_animation(Path(name))
        return
    DOCS.mkdir(exist_ok=True)
    write_gif(DOCS / "title.gif", TITLE_W, SCALE, *title_pictures())
    print("wrote docs/title.gif")
    for name, seconds in FRAMES:
        write_png(DOCS / name, frame(seconds))
        print(f"wrote docs/{name}")
    write_png(DOCS / "hurricane.png", hurricane_closeup(), PANELS_W, PANEL_H)
    print("wrote docs/hurricane.png")
    (DOCS / "orbit-geometry.svg").write_text(diagram(), encoding="utf-8")
    print("wrote docs/orbit-geometry.svg")
    render_animation(ANIMATIONS / "readme.toml")
    write_png(DOCS / "footer.png", footer(), FOOTER_W, FOOTER_H)
    print("wrote docs/footer.png")


if __name__ == "__main__":
    main()
