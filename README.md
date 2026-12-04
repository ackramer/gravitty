<h1 align="center"><img src="docs/title.gif" alt="gravitty" width="800"></h1>

A pixel-art animation for a color terminal, in one Python script with no dependencies. The Moon circles a turning Earth, with clouds, city lights on the night side, and an eclipse of each kind on every orbit. At the press of a key, a hurricane turns off the US East Coast. The name is gravity plus tty.

![One orbit of the Moon around the Earth: its shadow crosses the Earth, it passes in front of the Earth, turns copper red in the Earth's shadow, and passes behind, while a hurricane turns off the US East Coast](docs/orbit.gif)

The pictures in this file are drawn by the script's own code at 160×78 pixels, the canvas of a 160-column, 40-line terminal, enlarged five times; the close-up of the hurricane is cut from a 320-column terminal's. The animation is one orbit of the Moon, 28 seconds at 10 frames a second, with the hurricane shown and the line the script keeps for status text under the canvas. A GIF holds 256 colors, so the animation's several thousand are fitted to a palette in which the commonest keep their exact value. `tools/make_docs.py` redraws all of them.

## Running it

```
./gravitty.py
```

It needs Python 3 and a Unix terminal, and uses only the standard library. It was tested with Python 3.15 on macOS, inside tmux 3.6a.

To see the hurricane off the US East Coast, press `h` while it runs, or start with it shown:

```
./gravitty.py --hurricane
```

Press `h` again to hide it. How it is modeled is under [The hurricane](#the-hurricane).

| Key | Action |
|---|---|
| `p` | pause |
| `+`, `-` | faster, slower: 0.25×, 0.5×, 1×, 2×, 4× |
| `h` | hurricane on or off |
| `Ctrl-L` | repaint the whole screen |
| `q` or `Esc` | quit |

| Option | Meaning |
|---|---|
| `--fps N` | frames per second, 5 to 60 (default 30) |
| `--colors auto\|true\|256` | 24-bit color or the 256-color palette; `auto` picks 24-bit when `COLORTERM` is `truecolor` or `24bit` |
| `--seed N` | seed for the stars, the nebula and the shooting stars (default 7) |
| `--hurricane` | start with the hurricane shown |
| `--aspect N` | how many times taller than wide one pixel is; by default the terminal is asked, and 1 is used when it does not say |

## How a terminal shows pixels

**Two pixels per cell.** A cell holds the character `▀` (upper half block). Its foreground color paints the top half of the cell and its background color shows through the bottom half, so each cell is two stacked pixels with independent colors. When both pixels have the same color, the cell is sent as a space with only its background set. The last line of the terminal is kept for status text, so a terminal of C columns and L lines gives a canvas of C × 2(L − 1) pixels: 80×24 becomes 80×46.

**Pixel shape.** A pixel is as wide as a cell and half as tall, so it is square only when the font's cells are exactly twice as tall as they are wide. With cells of 14×36 screen pixels, for example, a pixel is 14×18, and a disc that is as many pixels tall as it is wide comes out 29% too tall. Many terminals report their size in screen pixels next to their size in cells, and tmux passes that on. From the two the script works out how tall a pixel is for its width, and it draws the Earth and the Moon over that many fewer or more rows, so that they are round on screen. It asks again whenever the window changes size. A terminal that does not report its size in pixels is taken to have square pixels, and `--aspect` sets the shape by hand.

**One frame.** A frame is a flat list of colors, one packed `0xRRGGBB` integer per pixel. Each frame starts as a copy of the scene's fixed backdrop, and everything that moves is drawn over it from back to front.

**Only changes are sent.** `Screen` keeps the previous frame and compares. A row of cells that did not change is skipped whole. For the rest it moves the cursor to each changed cell and sends a color code only when the color differs from the one sent last. The update is wrapped in synchronized-update markers (`CSI ? 2026 h` and `l`), so a terminal that knows them paints the frame in one step. On a 120×40 terminal a full repaint is about 76 KB, and a typical later frame is about 3 KB.

**Color depth.** With 24-bit color every pixel is sent as its exact RGB value. Otherwise each color is mapped to the nearest entry of the xterm 256-color palette (the 6×6×6 color cube or the gray ramp), and the nebula is left out, because that palette has no dark tints to draw it with.

**Timing.** Each frame advances the scene by the real time since the previous frame, capped at 0.1 s and multiplied by the speed setting. The motion therefore runs at the same pace whatever the frame rate.

**Leaving the terminal as it was.** The script switches to the alternate screen, hides the cursor, turns off line wrap and reads keys one at a time. It puts all of that back on quit, on Ctrl-C, on a termination or hang-up signal, and around a Ctrl-Z suspend. When the window changes size, the scene is laid out again for the new canvas.

## How the shading gets its pixel-art look

Smooth shading reads as a blurry photograph at this resolution, so light is reduced to **six bands** of flat color. The light level at a point on a sphere is the cosine of the angle between the surface and the Sun: 1 facing the Sun, 0 edge-on, negative on the night side. Each band has a center level, and two neighboring bands meet halfway between their centers. Only the middle 40% of each step is dithered, with a 4×4 ordered (Bayer) pattern, so a boundary shows as a short checkered texture and the rest of each band stays flat.

A band changes the hue as well as the brightness. On the Earth the brightest band is warmed slightly, the band on the day side of the day-night line carries an orange sunset tint, the band on its night side a violet twilight tint, and night has its own palette.

## The scene

![Top view of the orbit: sunlight arrives from the lower left, the Earth's shadow points to the upper right, and the Moon is marked at orbit angles 0, 105, 180, 235 and 285 degrees](docs/orbit-geometry.svg)

### The stage

World coordinates have x toward screen right, y up, and z toward the viewer. The projection is orthographic: a point is drawn at its x and y, and z only decides what is in front. Nothing shrinks with distance. Distances are counted in pixel widths. Where a pixel is not square, a height is divided by the pixel's height-to-width ratio to give rows.

The Moon's orbit is a circle. The viewer sits 11° above the plane of that circle, so on screen it is an ellipse as wide as the circle and 19% as tall. Two unit vectors span the plane: `E1 = (1, 0, 0)` points to screen right, and `E2 = (0, −sin 11°, cos 11°)` points toward the viewer and slightly down. The plane's normal, `N = (0, cos 11°, sin 11°)`, is the scene's north.

A direction in the plane is given by an **orbit angle** θ, as `sin θ · E1 + cos θ · E2`. So 0° points at the viewer, 90° at screen right, 180° away from the viewer, and 270° at screen left.

| Size | Rule | On a 160×40 terminal |
|---|---|---|
| Earth's radius, R | the smaller of 30% of the canvas height and 17% of its width, both in pixel widths | 23 pixels |
| Moon's radius | 0.27 R | 6 pixels |
| Orbit radius, a | 2.9 R, or less when the canvas is too narrow for that | 66.7 pixels |

### The Moon's path

The orbit is not integrated from gravity. The Moon is placed on its circle at an angle that grows steadily with time:

```
θ(t)        = 235° + 360° · t / 28 s
position(t) = a · (sin θ · E1 + cos θ · E2)
```

The angle grows counterclockwise as seen from the north, the same sense as the real Moon and as the Earth's spin, so on the near side of the orbit the Moon moves from left to right. When its z is positive it is drawn after the Earth and passes in front of it. When its z is negative it is drawn first and the Earth covers it. Because of the 11° view, the Moon crosses in front 0.55 Earth radii below the Earth's center and passes behind 0.55 radii above it.

The Moon's screen position is rounded to whole pixels, so its disc keeps the same outline as it moves.

### The Sun

The Sun is a single direction, the same everywhere in the scene, as for a light infinitely far away:

```
SUN = cos 5° · (direction at orbit angle 285°) + sin 5° · N = (−0.962, 0.036, 0.270)
```

It stands at the left of the screen, 15° toward the viewer from straight left, and 5° above the orbit plane. A surface with unit normal `n` receives the light `n · SUN`. There is no falloff with distance, and the only shadows are the two eclipse shadows described below.

Two things follow from this direction.

- **Phase.** A sphere lit from a direction whose z part is 0.270 shows (1 + 0.270) / 2 = 63.5% of its disc lit. The Earth and the Moon therefore always appear lit from the left and a little more than half full.
- **Eclipses on every orbit.** The Sun is 5° out of the orbit plane and the Moon is 2.9 Earth radii away, so at its closest the Moon passes 2.9 × sin 5° = 0.25 Earth radii from the center line of the Earth's shadow, well inside it. The real Moon's orbit is tilted by about the same 5°, but the real Moon is 60 Earth radii away, which can put it more than 5 Earth radii from that line. That is why real eclipses are rare and these are not.

### The Earth

**Tilt.** The axis is tilted 23.4° from north toward orbit angle 65°, which makes it `(0.360, 0.869, 0.340)`. On screen the north pole leans 22.5° to the right and 20° toward the viewer, so the middle of the disc is at latitude 20° north. The Sun is overhead at latitude 13° south, which leaves the area around the north pole in darkness.

**Worked out once, then looked up.** When the scene is laid out, every pixel of the disc gets a surface normal `n = (x/R, y/R, √(1 − x² − y²))`, and from it a latitude, `asin(n · axis)`, and a longitude around the axis. Those give each pixel a fixed position in the map, along with its light band and how close it is to the limb. Spinning the Earth is then a shift of the map's columns:

```
spin(t) = 360° · t / 40 s
column  = (column at spin 0) − spin / 360° × 192       the map is 192 columns around
```

Each map row is stored twice over, so the shifted lookup never has to wrap. Coloring a frame is one table lookup per pixel, indexed by limb closeness, light band, cloud and surface value. The disc is recolored only when a shift, a twinkle step or the Moon's shadow changes.

**What the table holds.**

| Layer | How it is drawn |
|---|---|
| Surface | Nine classes: three depths of water, forest, grass, dry land, rock, sand and ice. Each has a day color and a night color. |
| Clouds | A second map, thin or thick, turning 10% faster than the ground so the weather drifts east. Thick cloud hides the surface. Thin cloud is mixed half and half with it. |
| City lights | Shown in the night band and the twilight band next to it. Each lit map cell has one of four twinkle phases, the lights step through four colors five times a second, and a town goes dark for one step in four. |
| Atmosphere | Near the limb the surface is tinted sky blue by day, orange at the day-night line and violet in twilight. Outside the limb, a glow about a tenth of the Earth's radius deep is added on the sunlit side. |
| Sun glint | Open, cloud-free water turns pale blue to white near the point that mirrors the Sun toward the viewer, where the surface normal is `h = normalize(SUN + (0, 0, 1))`. The strength is `(n · h)^140`, and its scattered pixels reshuffle five times a second. |

### The hurricane

The `h` key puts a hurricane off the northeast coast of the United States, with its eye at 38°N, 68°W. It is drawn for clarity rather than to scale: 28° of arc across, about twice the size of a large real storm, so that its parts show at this resolution.

![The hurricane at three moments 3 seconds apart: a clear eye in a solid white disc of cloud, inside a paler halo with rain bands, turning counterclockwise while the Earth carries it toward the night side](docs/hurricane.png)

Three moments of the storm, 3 seconds apart, each centered on its eye. The bands turn about a sixth of a turn counterclockwise from one to the next, and the Earth's turn carries the storm toward the night side, which dims it.

**Its pattern.** It is drawn the way a hurricane looks from orbit: round, a solid disc of cloud around the eye inside a halo of thinner cloud, with rain bands curling through the halo. A point's place in the storm is its distance r from the eye, as a share ρ of the storm's radius, and its bearing θ, counterclockwise from east. From the middle out:

| Part | Where | Cloud |
|---|---|---|
| Eye | out to 1° of arc, and never less than most of a pixel's height | clear: the ocean shows |
| Eyewall | the next 12% of the radius, and at least a pixel's height | thick |
| Dense overcast | out to about 0.42 of the radius, with a ragged edge | thick |
| Halo | out to about 0.9 of the radius, with a ragged edge | thin, and thick along the rain bands |
| Clear ring | out to 1.3 radii | the ordinary clouds are cleared, so the storm stands apart |

With `s = θ + 2.2 · ln ρ − 2π · t / 20 s`, the bands follow `cos(4s) + cos(s)`: four narrow bands, and the second term makes one of them stand out as the long band of a real storm does. Moving outward along a band, θ falls, so the bands trail clockwise; as time passes θ rises, so the whole pattern turns counterclockwise, once every 20 seconds, the way storms north of the equator turn seen from above. A smooth noise texture that turns with the storm roughens the bands and the edges of the overcast and the halo.

**On the globe.** When the scene is laid out, every pixel of the disc keeps its latitude and longitude. The storm moves with the ground one map column at a time, so it keeps to its patch of ocean. For the pixels within 1.3 radii of the eye, its cloud takes the place of the cloud map's in the color-table lookup, so the storm has the six light bands, darkens at night and under the Moon's shadow, and hides the city lights below it. Toward the edge of the disc a pixel spans more arc than the eye, so the pixel nearest the eye is always drawn clear. The storm turns into view over the top of the disc, left of the middle, and stays in sunlight until just past the middle, about a third of every turn.

### The Moon

The Moon is a sphere with 0.27 times the Earth's radius. It carries a 96×48 map with four brightness levels, from the dark seas to the bright crater rays. It is lit by the same Sun and shaded with the same six bands, and its night side is a faint blue-gray, for earthshine.

It keeps one face toward the Earth, as the real Moon does. In the frame of the orbit this is again a shift of map columns: the center of the map, which is the near side, is turned to face back along the line to the Earth, at orbit angle θ + 180°. Seen from outside, the far side is on show while the Moon crosses in front of the Earth, and the familiar near side while it is beyond the Earth.

### Eclipses

Both shadows are straight cylinders that point away from the Sun, each with a fully dark core and a soft edge. Real shadows taper; these do not.

**Solar eclipse.** For each sunlit pixel of the Earth, the script measures how far that point of the surface lies from the line through the Moon's center along the Sun's direction, provided the Moon is on the Sun's side of the point. Within 0.45 Moon radii of the line the sunlight is cut to night level, and the cut fades to nothing at 1.3 Moon radii. The pixel's light band is then chosen from the dimmed light, so the core of the shadow shows the night palette, city lights included.

![The Moon at the left and its dark shadow on the sunlit side of the Earth](docs/solar-eclipse.png)

**Lunar eclipse.** For each sunlit pixel of the Moon, the script measures how far that point lies from the line through the Earth's center along the Sun's direction. Inside 0.8 Earth radii the pixel is in full shadow, and the shadow fades out over the next 0.36 radii. A shadowed pixel is not black. It keeps its own brightness and takes a copper red, `(0.56, 0.17, 0.10)`, which stands for the sunlight that the Earth's air bends into the shadow during a real eclipse.

![The Moon at the right of the Earth, turned copper red](docs/lunar-eclipse.png)

**One orbit** on a 160×40 terminal at normal speed:

| Seconds into the orbit | Orbit angle | What happens |
|---|---|---|
| 0 | 235° | The Moon starts at the left, on the far side of its orbit. |
| 1.8 to 6.0 | 258° to 312° | The Moon's shadow crosses the Earth from left to right. The status line reads "solar eclipse". |
| 9.7 | 0° | The Moon crosses in front of the Earth. |
| 16.7 to 19.1 | 90° to 120° | The Moon is deep in the Earth's shadow and turns copper. The status line reads "lunar eclipse". |
| 23.7 | 180° | The Moon passes behind the Earth. |
| 28 | 235° | The orbit repeats. |

### The sky

- **Backdrop.** Near-black, crossed by a nebula band that slants up to the right. The band is fractal noise cut to three brightness levels with the same dither pattern, and a second noise colors it from indigo through violet and magenta to teal.
- **Stars.** One for every 64 pixels of canvas. Each has its own color, brightness and twinkle rate, and steps through six brightness levels on a sine wave.
- **Sparkles.** A few stars pulse every 3 to 7 seconds into a four-point sparkle with arms one and two pixels long.
- **Shooting stars.** One every 4 to 9 seconds: a bright head with a fading tail, gone in under a second.
- **Stardust.** The Moon sheds 26 sparks a second in pastel colors. Each drifts, flickers and fades within about two seconds, which leaves a short glittering wake.

### What is not to scale

| Quantity | In the animation | In reality |
|---|---|---|
| Moon's radius | 0.27 Earth radii | 0.273 Earth radii |
| Moon's distance | 2.9 Earth radii | about 60 Earth radii |
| One turn of the Earth | 40 seconds | 1 day |
| One orbit of the Moon | 28 seconds, so the Earth turns 0.7 times per orbit | 27.3 days, so the Earth turns 27 times per orbit |
| Tilt of the Earth's axis | 23.4° from the north of the Moon's orbit | 23.4° from the north of the Earth's own orbit |
| Sun's height above the Moon's orbit plane | fixed at 5° | swings between 5.1° above and 5.1° below |
| Eclipses | one solar and one lunar on every orbit | four to seven a year, both kinds together |
| Hurricane | 28° of arc across, about 3,100 km; it turns once every 20 seconds | a large storm's cloud spans about 1,000 to 1,500 km; the winds around the eye go round in about an hour, which the scene's clock would make 2 seconds |

### Settings

Every value above is a constant near the top of `gravitty.py`, chosen for how the scene looks.

| Constant | Value | What changing it does |
|---|---|---|
| `VIEW_TILT` | 11° | A larger angle opens the orbit's ellipse, and the Moon passes farther above and below the Earth. |
| `SUN` | orbit angle 285°, 5° above the plane | The orbit angle sets the phase and where in the orbit the eclipses fall. With the Sun more than about 16° above the plane, the Moon no longer goes fully into the Earth's shadow, and beyond about 30° both shadows miss. |
| `EARTH_AXIS` | 23.4° toward orbit angle 65° | Sets which way the globe leans and which latitudes face the viewer and the Sun. |
| `DAY_SECONDS` | 40 | Seconds for one turn of the Earth. |
| `MOON_SECONDS` | 28 | Seconds for one orbit of the Moon. |
| `MOON_START` | 235° | Where on its orbit the Moon begins. |
| `CLOUD_DRIFT` | 1.1 | How fast the cloud layer turns relative to the ground. |
| `HURRICANE_LAT`, `HURRICANE_LON` | 38°N, 68°W | Where the hurricane's eye sits. |
| `HURRICANE_RADIUS` | 14° | How far from the eye its cloud reaches. Much smaller and the eye and bands no longer show. |
| `HURRICANE_EYE` | 1° | The eye's radius, never less than most of a pixel's height. |
| `HURRICANE_TURN` | 20 | Seconds for one turn of the storm. |
| `PLANET_BANDS`, `BAND_EDGE` | six light levels, 2.5 | Where the light bands sit and how much of each step between them is dithered. |

## Sources

### Maps

The Earth and the Moon are drawn from three NASA maps. NASA media are generally not subject to copyright in the United States ([NASA's guidelines](https://www.nasa.gov/nasa-brand-center/images-and-media/)), and each page asks for the credit shown here.

| Used for | Source | Credit asked for |
|---|---|---|
| Earth's surface | [Blue Marble - A Seamless Image Mosaic of the Earth](https://svs.gsfc.nasa.gov/2915/), item 2915 of NASA's Scientific Visualization Studio. File: [`bluemarble-2048.png`](https://svs.gsfc.nasa.gov/vis/a000000/a002900/a002915/bluemarble-2048.png) | NASA/Goddard Space Flight Center Scientific Visualization Studio. The Blue Marble Next Generation data is courtesy of Reto Stockli (NASA/GSFC) and NASA's Earth Observatory. |
| City lights | NASA Earth Observatory image record 55167, a composite of city lights from Defense Meteorological Satellite Program data, also published by the Scientific Visualization Studio as [Earth At Night](https://svs.gsfc.nasa.gov/2916/), item 2916. File: [`earth_lights_lrg.jpg`](https://assets.science.nasa.gov/content/dam/science/esd/eo/images/imagerecords/55000/55167/earth_lights_lrg.jpg) | Data courtesy Marc Imhoff (NASA/GSFC) and Christopher Elvidge (NOAA/NGDC). Image by Craig Mayhew (NASA/GSFC) and Robert Simmon (NASA/GSFC). |
| Moon | [CGI Moon Kit](https://svs.gsfc.nasa.gov/4720/), item 4720 of NASA's Scientific Visualization Studio, made from Lunar Reconnaissance Orbiter camera and laser altimeter data. File: [`lroc_color_poles_1k.jpg`](https://svs.gsfc.nasa.gov/vis/a000000/a004700/a004720/lroc_color_poles_1k.jpg) | NASA's Scientific Visualization Studio |

The clouds are not from imagery. They are generated, as described below.

### From three images to 6,100 characters

`tools/build_maps.py` reduces the maps and writes them into `gravitty.py` as compressed text. Its header lists the `ffmpeg` commands that prepare its input. Run again on the same input, it reproduces the embedded maps byte for byte.

| Map | Size | How it is made |
|---|---|---|
| Earth's surface | 192×96 | Each pixel of a 768×384 copy is called water if it is navy or turquoise, and otherwise takes the nearest of seven reference colors for forest, grass, dry land, rock, sand and ice. Each 4×4 block then votes: it is land if at least 6 of its 16 pixels are, and takes their most common class. Water is split by its distance from land into coast, sea and deep ocean. |
| City lights | 192×96 | Each 4×4 block of the lights image is scored by the mean of its 4 brightest pixels. The brightest 1% of blocks become cities and the next 3.5% become towns. |
| Clouds | 192×96 | Fractal noise sampled on the surface of a sphere, so it joins up around the globe and does not pinch at the poles. The pattern is stretched to run east-west, and a bias adds cloud along the equator and near latitude 52° and removes it near latitude 24° and toward the poles. The top 10% of values become thick cloud and the next 10% thin. |
| Moon | 96×48 | The gray image is averaged down and cut into four brightness levels, so that the darkest 13% of cells form the lowest level and the brightest 14% the highest. |

Each map cell is one byte. The three maps are compressed with zlib and written as base-85 text: 3,645 characters for the surface and lights, 1,637 for the clouds and 818 for the Moon.

## Files

| Path | What it is |
|---|---|
| `gravitty.py` | The whole program. |
| `tools/build_maps.py` | Rebuilds the embedded maps from the NASA files. |
| `tools/make_docs.py` | Redraws the pictures in `docs/` from the program: the title art, the animation, the two eclipse frames, the hurricane close-up, the orbit diagram and the footer. Given settings files from `tools/animations/`, it renders only those animations. |
| `tools/animations/` | Settings for each animation of the orbit: its canvas, enlargement, pace, whether the hurricane shows, and the scene constants it changes. `readme.toml` is the animation above, with the hurricane on. `background.toml` is a terminal background at a quarter of the pace, without the status line or the hurricane, in a 112-second loop with no seam: the Earth turns once an orbit and the clouds turn with it. |
| `docs/` | The pictures in this file. |
| `backgrounds/` | The background animation. |
| `LICENSE` | The MIT License. |

| In `gravitty.py` | What it does |
|---|---|
| `Globe` | The Earth: per-pixel geometry worked out once, then recolored by table lookup. |
| `Hurricane` | The storm's cloud at a point, by its offset from the eye and the time. |
| `Moon` | The Moon's sphere, its map shift and the lunar eclipse. |
| `OrbitScene` | The scene: where things are at a given time, and the order they are drawn in. |
| `Starfield`, `Meteors`, `Sparks`, `space_backdrop` | The sky and everything that twinkles. |
| `Screen` | Turns a frame into terminal codes, sending only the cells that changed. |
| `Terminal`, `App` | Terminal setup and restore, the shape of a pixel, keys, timing, resizing. |

## License

The code is under the [MIT License](LICENSE). The maps embedded in `gravitty.py` are reduced from NASA images, which are not under copyright in the United States. The credits NASA asks for are in the table under Sources.

<p align="center"><img src="docs/footer.png" alt="Created with Fable 5.2 Max" width="800"></p>
