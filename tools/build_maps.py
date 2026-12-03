"""Turn NASA's Earth and Moon maps into the small palette-indexed maps embedded in gravitty.py.

Usage:
    python3 -I build_maps.py WORK_DIR PREVIEW_DIR [SCRIPT_TO_UPDATE]

WORK_DIR holds three raw frames. Download the sources, each a NASA equirectangular map centered
on longitude 0, and shrink them with ffmpeg. The README lists the credit each one asks for.

    Blue Marble - A Seamless Image Mosaic of the Earth (Scientific Visualization Studio item 2915)
        https://svs.gsfc.nasa.gov/vis/a000000/a002900/a002915/bluemarble-2048.png
        ffmpeg -i bluemarble-2048.png -vf scale=768:384:flags=area -pix_fmt rgb24 -f rawvideo earth.rgb
    City lights composite (Earth Observatory image record 55167)
        https://assets.science.nasa.gov/content/dam/science/esd/eo/images/imagerecords/55000/55167/earth_lights_lrg.jpg
        ffmpeg -i earth_lights_lrg.jpg -vf scale=768:384:flags=area -pix_fmt rgb24 -f rawvideo lights.rgb
    CGI Moon Kit color map (Scientific Visualization Studio item 4720)
        https://svs.gsfc.nasa.gov/vis/a000000/a004700/a004720/lroc_color_poles_1k.jpg
        ffmpeg -i lroc_color_poles_1k.jpg -vf scale=384:192:flags=area,format=gray -f rawvideo moon.gray

Clouds are not from imagery: they are generated here from noise, shaped by a rough latitude
climatology.

Writes preview PPM files to PREVIEW_DIR and, when SCRIPT_TO_UPDATE is given, replaces the text
between its "generated maps: begin" and "generated maps: end" marker lines.
"""

import base64
import math
import random
import sys
import zlib
from collections import Counter

SRC_W, SRC_H = 768, 384
MAP_W, MAP_H = 192, 96
POOL = SRC_W // MAP_W
MOON_SRC_W, MOON_SRC_H = 384, 192
MOON_W, MOON_H = 96, 48
MOON_POOL = MOON_SRC_W // MOON_W

# Surface classes. Keep in step with gravitty.py.
DEEP, SEA, COAST, FOREST, GRASS, DRY, ROCK, SAND, ICE = range(9)

LAND_CENTERS = {
    FOREST: (44, 61, 19),
    GRASS: (72, 81, 35),
    DRY: (112, 104, 67),
    ROCK: (145, 134, 113),
    SAND: (219, 203, 176),
}
ICE_CENTERS = [(169, 166, 158), (248, 247, 233)]

PREVIEW_COLORS = {
    DEEP: (11, 31, 92),
    SEA: (21, 70, 160),
    COAST: (42, 127, 208),
    FOREST: (30, 110, 58),
    GRASS: (127, 178, 74),
    DRY: (185, 146, 90),
    ROCK: (140, 118, 92),
    SAND: (230, 194, 122),
    ICE: (244, 248, 255),
}


def read_raw(path, size):
    with open(path, "rb") as f:
        data = f.read()
    if len(data) != size:
        raise SystemExit(f"{path}: expected {size} bytes, got {len(data)}")
    return data


def is_water(r, g, b):
    navy = b > r + 12 and b > g + 8 and r < 70
    turquoise = b > r + 25 and g > r + 15 and b > 60
    return navy or turquoise


def classify_land(r, g, b, lat_deg):
    if lat_deg < -60:
        return ICE
    best, best_d = None, 1e18
    for cls, (cr, cg, cb) in LAND_CENTERS.items():
        d = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
        if d < best_d:
            best, best_d = cls, d
    # Pale desert sand is as bright as ice, so nearer the equator only true white counts as snow.
    if abs(lat_deg) < 45 and min(r, g, b) < 226:
        return best
    for cr, cg, cb in ICE_CENTERS:
        d = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
        if d < best_d:
            best, best_d = ICE, d
    return best


def build_terrain(earth):
    """Majority-vote each POOLxPOOL block of source pixels into one map texel."""
    terrain = [DEEP] * (MAP_W * MAP_H)
    for my in range(MAP_H):
        for mx in range(MAP_W):
            votes = Counter()
            water = 0
            for sy in range(my * POOL, my * POOL + POOL):
                lat = 90 - (sy + 0.5) * 180 / SRC_H
                row = sy * SRC_W
                for sx in range(mx * POOL, mx * POOL + POOL):
                    i = (row + sx) * 3
                    r, g, b = earth[i], earth[i + 1], earth[i + 2]
                    if lat > -79 and is_water(r, g, b):
                        water += 1
                    else:
                        votes[classify_land(r, g, b, lat)] += 1
            # A slight bias toward land keeps thin features such as Italy or Japan visible.
            if POOL * POOL - water >= 6:
                terrain[my * MAP_W + mx] = votes.most_common(1)[0][0]
    # Shade the ocean by distance from land: a light coastal rim, then mid sea, then deep.
    dist = [0 if t >= FOREST else 99 for t in terrain]
    for _ in range(3):
        nxt = dist[:]
        for my in range(MAP_H):
            for mx in range(MAP_W):
                i = my * MAP_W + mx
                if dist[i] == 0:
                    continue
                best = dist[i]
                for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                    ny = my + dy
                    if 0 <= ny < MAP_H:
                        best = min(best, dist[ny * MAP_W + (mx + dx) % MAP_W] + 1)
                nxt[i] = best
        dist = nxt
    for i, t in enumerate(terrain):
        if t < FOREST:
            terrain[i] = COAST if dist[i] == 1 else SEA if dist[i] <= 3 else DEEP
    return terrain


def build_lights(lights):
    """0 none, 1 town, 2 city, from the brightest source pixels in each block."""
    peaks = []
    for my in range(MAP_H):
        for mx in range(MAP_W):
            vals = []
            for sy in range(my * POOL, my * POOL + POOL):
                row = sy * SRC_W
                for sx in range(mx * POOL, mx * POOL + POOL):
                    i = (row + sx) * 3
                    vals.append((lights[i] * 3 + lights[i + 1] * 6 + lights[i + 2]) // 10)
            vals.sort(reverse=True)
            peaks.append(sum(vals[:4]) / 4)
    ranked = sorted(peaks)
    city_cut = ranked[int(len(ranked) * 0.990)]
    town_cut = ranked[int(len(ranked) * 0.955)]
    return [2 if p >= city_cut else 1 if p >= town_cut else 0 for p in peaks]


class Noise3:
    """Smooth 3D value noise on an integer lattice."""

    def __init__(self, seed):
        rng = random.Random(seed)
        self.perm = list(range(256))
        rng.shuffle(self.perm)
        self.perm += self.perm
        self.vals = [rng.random() for _ in range(256)]

    def at(self, x, y, z):
        xi, yi, zi = math.floor(x), math.floor(y), math.floor(z)
        fx, fy, fz = x - xi, y - yi, z - zi
        ux, uy, uz = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy), fz * fz * (3 - 2 * fz)
        p, v = self.perm, self.vals
        xi &= 255
        yi &= 255
        zi &= 255

        def corner(dx, dy, dz):
            return v[p[p[p[(xi + dx) & 255] + ((yi + dy) & 255)] + ((zi + dz) & 255)]]

        def lerp(a, b, t):
            return a + (b - a) * t

        x00 = lerp(corner(0, 0, 0), corner(1, 0, 0), ux)
        x10 = lerp(corner(0, 1, 0), corner(1, 1, 0), ux)
        x01 = lerp(corner(0, 0, 1), corner(1, 0, 1), ux)
        x11 = lerp(corner(0, 1, 1), corner(1, 1, 1), ux)
        return lerp(lerp(x00, x10, uy), lerp(x01, x11, uy), uz)

    def fbm(self, x, y, z, octaves):
        total, amp, norm = 0.0, 1.0, 0.0
        for _ in range(octaves):
            total += amp * self.at(x, y, z)
            norm += amp
            amp *= 0.5
            x, y, z = x * 2.03 + 11.3, y * 2.03 + 5.7, z * 2.03 + 3.1
        return total / norm


def build_clouds(seed=20):
    """0 clear, 1 thin, 2 thick. Noise on the sphere, so it wraps and has no pole pinch."""
    noise = Noise3(seed)
    field = []
    for my in range(MAP_H):
        lat = math.radians(90 - (my + 0.5) * 180 / MAP_H)
        lat_deg = math.degrees(lat)
        # More cloud along the equator and the mid-latitude storm tracks, less in the subtropics.
        bias = (
            0.07 * math.exp(-((lat_deg / 9) ** 2))
            + 0.09 * math.exp(-(((abs(lat_deg) - 52) / 13) ** 2))
            - 0.07 * math.exp(-(((abs(lat_deg) - 24) / 9) ** 2))
            - 0.10 * max(0.0, (abs(lat_deg) - 68) / 22)
        )
        for mx in range(MAP_W):
            lon = (mx + 0.5) * 2 * math.pi / MAP_W
            x, y, z = math.cos(lat) * math.cos(lon), math.sin(lat), math.cos(lat) * math.sin(lon)
            wx = noise.fbm(x * 1.6 + 40, y * 1.6, z * 1.6, 3) - 0.5
            wy = noise.fbm(x * 1.6, y * 1.6 + 40, z * 1.6, 3) - 0.5
            wz = noise.fbm(x * 1.6, y * 1.6, z * 1.6 + 40, 3) - 0.5
            # Stretching along the axis makes the features run east-west, like weather bands.
            px, py, pz = x * 4.2 + wx * 2.2, y * 8.0 + wy * 2.2, z * 4.2 + wz * 2.2
            field.append(noise.fbm(px, py, pz, 5) + bias)
    ranked = sorted(field)
    thick_cut = ranked[int(len(ranked) * 0.90)]
    thin_cut = ranked[int(len(ranked) * 0.80)]
    return [2 if f >= thick_cut else 1 if f >= thin_cut else 0 for f in field]


def build_moon(moon):
    """Four albedo levels, 0 darkest (the maria) to 3 brightest (fresh crater rays)."""
    vals = []
    for my in range(MOON_H):
        for mx in range(MOON_W):
            total = 0
            for sy in range(my * MOON_POOL, my * MOON_POOL + MOON_POOL):
                row = sy * MOON_SRC_W
                for sx in range(mx * MOON_POOL, mx * MOON_POOL + MOON_POOL):
                    total += moon[row + sx]
            vals.append(total / (MOON_POOL * MOON_POOL))
    ranked = sorted(vals)
    cuts = [ranked[int(len(ranked) * q)] for q in (0.13, 0.27, 0.86)]
    return [sum(v >= c for c in cuts) for v in vals]


def write_ppm(path, w, h, pixels, scale=4):
    with open(path, "wb") as f:
        f.write(b"P6 %d %d 255\n" % (w * scale, h * scale))
        for y in range(h):
            row = bytearray()
            for x in range(w):
                row += bytes(pixels[y * w + x]) * scale
            f.write(bytes(row) * scale)


def blob(name, values):
    text = base64.b85encode(zlib.compress(bytes(values), 9)).decode("ascii")
    lines = [f"{name} = ("]
    lines += [f'    "{text[i:i + 88]}"' for i in range(0, len(text), 88)]
    lines.append(")")
    return "\n".join(lines), len(text)


def main():
    work, preview = sys.argv[1], sys.argv[2]
    target = sys.argv[3] if len(sys.argv) > 3 else None

    terrain = build_terrain(read_raw(f"{work}/earth.rgb", SRC_W * SRC_H * 3))
    lights = build_lights(read_raw(f"{work}/lights.rgb", SRC_W * SRC_H * 3))
    clouds = build_clouds()
    moon = build_moon(read_raw(f"{work}/moon.gray", MOON_SRC_W * MOON_SRC_H))

    n = MAP_W * MAP_H
    print("terrain shares:", {k: f"{v / n:.1%}" for k, v in sorted(Counter(terrain).items())})
    print("lights shares:", {k: f"{v / n:.1%}" for k, v in sorted(Counter(lights).items())})
    print("cloud shares:", {k: f"{v / n:.1%}" for k, v in sorted(Counter(clouds).items())})
    print("moon shares:", {k: f"{v / len(moon):.1%}" for k, v in sorted(Counter(moon).items())})

    write_ppm(f"{preview}/map-terrain.ppm", MAP_W, MAP_H, [PREVIEW_COLORS[t] for t in terrain])
    night = []
    for t, light in zip(terrain, lights):
        base = (7, 10, 22) if t >= FOREST else (3, 5, 14)
        night.append((255, 226, 150) if light == 2 else (190, 130, 60) if light == 1 else base)
    write_ppm(f"{preview}/map-lights.ppm", MAP_W, MAP_H, night)
    cloudy = []
    for t, c in zip(terrain, clouds):
        r, g, b = PREVIEW_COLORS[t]
        if c == 2:
            cloudy.append((250, 250, 255))
        elif c == 1:
            cloudy.append(((r + 250) // 2, (g + 250) // 2, (b + 255) // 2))
        else:
            cloudy.append((r, g, b))
    write_ppm(f"{preview}/map-clouds.ppm", MAP_W, MAP_H, cloudy)
    greys = [(110, 112, 128), (150, 150, 160), (198, 194, 184), (240, 238, 228)]
    write_ppm(f"{preview}/map-moon.ppm", MOON_W, MOON_H, [greys[m] for m in moon], scale=8)

    surface = [t | (light << 4) for t, light in zip(terrain, lights)]
    parts, total = [], 0
    for name, values in (("_EARTH_SURFACE", surface), ("_EARTH_CLOUDS", clouds), ("_MOON_ALBEDO", moon)):
        text, size = blob(name, values)
        parts.append(text)
        total += size
        print(f"{name}: {size} characters")
    print(f"total {total} characters")

    if target:
        with open(target) as f:
            src = f.read().split("\n")
        begin = next(i for i, line in enumerate(src) if "generated maps: begin" in line)
        end = next(i for i, line in enumerate(src) if "generated maps: end" in line)
        src[begin + 1:end] = "\n".join(parts).split("\n")
        with open(target, "w") as f:
            f.write("\n".join(src))
        print(f"updated {target}")


if __name__ == "__main__":
    main()
