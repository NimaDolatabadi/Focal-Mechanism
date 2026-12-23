# Focal Mechanism — QGIS plugin

[![Tests](https://github.com/NimaDolatabadi/Focal-Mechanism/actions/workflows/tests.yml/badge.svg)](https://github.com/NimaDolatabadi/Focal-Mechanism/actions/workflows/tests.yml)

Plot earthquake **focal mechanisms (beachballs)** directly in a QGIS project.
Pick an area and a time range (`yyyy-mm-dd` to `yyyy-mm-dd`). The plugin takes the matching events from the Global CMT catalogue (1962 onwards), which it downloads automatically from this repository. Any dates the catalogue does not cover are fetched live from [EarthScope](https://data.earthscope.org/app/products/portal/moment_tensor/).
Each event is drawn as a lower-hemisphere beachball. Its size is either one custom size or scaled by magnitude, and it gets an index that appears in a numbered legend ready for print layouts and JPG export.

![icon](focal_mechanisms/icon.svg)

---

## Contents

1. [Features](#features)
2. [Requirements](#requirements)
3. [Installation](#installation)
4. [Quick start](#quick-start)
5. [The dialog, option by option](#the-dialog-option-by-option)
6. [Output layer and attributes](#output-layer-and-attributes)
7. [Legend, print layout and JPG export](#legend-print-layout-and-jpg-export)
8. [Changing the style afterwards](#changing-the-style-afterwards)
9. [Database](#database)
10. [How it works](#how-it-works)
11. [Troubleshooting](#troubleshooting)
12. [Repository layout](#repository-layout)
13. [Running the tests](#running-the-tests)
14. [Data credits and citation](#data-credits-and-citation)
15. [License](#license)
16. [Author](#author)

---

## Features

- **Database comes built in.** The GCMT catalogue (`data/world.1962.2026.csv`, about 70,000 events) is downloaded from this repository on first use and cached. You don't need to provide any file. You can still point the plugin at your own local CSV.
- **Dates outside the database come from EarthScope.** If your time range reaches past the database (for example, very recent events), those dates are downloaded from the EarthScope moment-tensor catalogue and merged in. Events that are already in the database are never duplicated.
- **The catalogue starts in 1962.** Dates before 1962-01-01 cannot be selected and are ignored.
- **Area:** a bounding box (type it, take it from the map canvas, a layer or a bookmark, or draw it), or a polygon layer (all features or only the selected ones). Boxes that cross the antimeridian are supported, e.g. west 170, east 190.
- **Filters:** magnitude (Mw) and depth ranges.
- **Size:** one custom size for every event, or scaled by magnitude. Units can be mm, points, pixels, map units or metres.
- **Colour:** one colour, or by faulting type (thrust, normal, strike-slip, oblique).
- **Principal axes (optional):** a separate point layer with the P, T and/or B axes as coloured points at their true position on each beachball, listed in the legend as *P axis*, *T axis* and *B axis*. Their trend and plunge are stored as attributes either way.
- **Beachballs outside an outline (optional):** give a polygon layer (a country, a study area, any shapefile) and every beachball is drawn just outside it, joined to its epicentre by a leader line. Nearby events no longer hide each other.
- **Numbered legend:** each event gets an index next to its beachball. The legend lists one entry per event, e.g. `12   2018-04-01   Mw 5.1`, and you can choose the format.
- **Results are saved to disk:** a GeoPackage plus SVG beachballs, so the layer stays in your project after you save and reopen it.
- **No extra Python packages:** no obspy and no matplotlib. Works on Windows, macOS and Linux, in QGIS 3 (Qt5) and QGIS 4 (Qt6).

## Requirements

- QGIS **3.16 – 3.x** (Qt5) or **QGIS 4.x** (Qt6). The plugin declares `supportsQt6=True`. The automated tests run on QGIS 3.40 and 3.44 (Qt5) and QGIS 4.4 (Qt6), see [Running the tests](#running-the-tests).
- Internet access the first time, to download the database (~25 MB). Also needed whenever EarthScope data is required. After that the cached database works offline.

## Installation

### From the release ZIP (recommended)

1. Download **`focal_mechanisms.zip`** from the [latest release](https://github.com/NimaDolatabadi/Focal-Mechanism/releases/latest). Don't unzip it.
2. In QGIS open **Plugins → Manage and Install Plugins… → Install from ZIP**.
3. Select the ZIP and click **Install Plugin**.
4. Open it from **Vector → Focal Mechanisms → Plot Focal Mechanisms…** or from the beachball button on the toolbar.

### From source (for development)

```bash
git clone https://github.com/NimaDolatabadi/Focal-Mechanism.git
```

Copy or symlink the `focal_mechanisms` folder into your QGIS plugins folder:

| OS | Plugins folder |
|---|---|
| Windows | `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\` |
| macOS | `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/` |
| Linux | `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/` |

Then restart QGIS and enable **Focal Mechanisms** in the plugin manager.

To build the ZIP yourself:

```bash
zip -r focal_mechanisms.zip focal_mechanisms -x "*/__pycache__/*" "*.DS_Store"
```

## Quick start

1. Open **Vector → Focal Mechanisms → Plot Focal Mechanisms…**.
2. Leave **Database** set to *Online database from GitHub*.
3. Set the **time range**, e.g. `2017-01-01` to `2019-12-31`.
4. Set the **area**: zoom the map to your region and click **Map Canvas Extent**, or type North/South/East/West.
5. Click **Plot**. The work runs in the background, and you can follow it in the task manager at the bottom of the QGIS window.
6. A new layer with the beachballs is added to the project.

The first run downloads the database (~25 MB). Later runs use the cached copy.

## The dialog, option by option

### Focal mechanism database

| Option | Meaning |
|---|---|
| **Database** | *Online database from GitHub* (default) downloads `data/world.1962.2026.csv` and `data/world.1962.2026.exponents.csv` from this repository, caches them, and checks for updates at most once a day. Only changed files are downloaded again. *Local CSV file* uses a CSV on your computer in the same format. |
| **Local CSV** | Only used with *Local CSV file*. If `<name>.exponents.csv` sits next to the CSV, magnitudes are true Mw computed from the scalar moment. Otherwise max(mb, Ms) is used and the dialog warns you. |
| **Source** | *Database; fetch dates it does not cover from EarthScope* (default): the database is used for every date it covers, and dates before or after it are downloaded from EarthScope. *Database only*: no internet needed after the first download. *EarthScope only*: everything comes from EarthScope. |

The dialog shows the database's coverage, e.g. `1962-03-07 → 2026-12-06`.

### Time range

`From` and `To` dates in `yyyy-mm-dd` format, UTC, both included. The earliest possible date is **1962-01-01**, the start of the catalogue. Anything earlier is ignored.

### Area

- **Bounding box** in degrees (EPSG:4326). You can:
  - type North / South / East / West;
  - use **Map Canvas Extent**, **Current Layer Extent**, *Calculate from* a layer, layout map or bookmark;
  - use **Draw on Canvas**: the dialog hides while you drag a rectangle on the map.
- To cross the antimeridian, use east values above 180, e.g. West 170 / East 190 for Fiji–Tonga.
- **Use polygon layer instead**: keep only events inside the polygons of a layer in any CRS. Optionally use **Selected features only**. With this option the bounding box is ignored.

### Filters

Minimum and maximum **magnitude (Mw)** and **depth (km)**.

### Beachball size

| Mode | Meaning |
|---|---|
| **Custom** | Every beachball has the same size. |
| **Scaled by magnitude** | Two anchor points, e.g. Mw 5.0 → 3 mm and Mw 8.0 → 12 mm. Sizes in between are interpolated linearly, and sizes outside are clamped. This uses the QGIS expression `scale_linear("mag", 5, 8, 3, 12)`. |
| **Units** | Millimeters, Points, Pixels (same size at every zoom level), Map units, or Meters at scale (grows and shrinks with zoom). |

Larger events are drawn first, so smaller ones stay visible on top.

### Colour of compressional quadrants

- **Single colour**: pick any colour (black by default).
- **By faulting type**, classified from the P, T and B axis plunges:
  - thrust: red, T plunge ≥ 50°
  - normal: blue, P plunge ≥ 60°
  - strike-slip: green, B plunge ≥ 60°
  - oblique: purple, everything else

### Principal axes as a point layer (P, T, B)

Tick this section to get a second layer, *<layer name> – principal axes*, drawn on top of the beachballs. It has one coloured point per event for each axis you tick:

| Option | Meaning |
|---|---|
| P axis (pressure) | Point where the P axis meets the lower hemisphere. It always lies in a white (dilatational) quadrant. |
| T axis (tension) | Point where the T axis meets the lower hemisphere. It always lies in a filled (compressional) quadrant. |
| B axis (null) | Point where the two nodal planes cross. |
| Colour buttons | Colour of each axis's points (defaults: P blue, T red, B green). |
| Point size | Diameter of the points, in mm. |

The legend lists one entry per axis (*P axis*, *T axis*, *B axis*), so readers can see what each colour means without any labels on the map.

The points sit at the event location, shifted by a data-defined offset in the beachball's units, so they stay at their correct place on the ball at any zoom. That includes beachballs sized by magnitude or in map units. If you change the beachball size afterwards, update the offset expression of the axes layer (*Symbology → Offset*, the ε button) to use the same size. The axes come from the best double couple: P = n − d, T = n + d, B = n × d, where n is the fault normal and d the slip vector. They agree with the GCMT catalogue's own (moment-tensor) axes to within about 1°.

### Beachballs outside an outline polygon, with leader lines

When many events are close together their beachballs overlap. Tick this section and choose an **outline layer**: any polygon layer in the project, such as a country border or a study-area shapefile (all its features, or only the selected ones). The beachballs are then drawn just outside the outline. A thin leader line joins each one to a black four-pointed star at its epicentre.

| Option | Meaning |
|---|---|
| Distance from outline | Free space between the outline and the largest beachball, in mm |
| Space between balls | Minimum free space between neighbouring beachballs, in mm |
| Line colour, line width | The leader lines |
| Epicentre star | Size of the black four-pointed star at the epicentre, in mm (*none* for no star) |

How the balls are placed:

1. The balls sit on a ring around the outline, at the chosen distance from it. Bays narrower than about two balls are bridged, so balls do not face each other across them.
2. Each ball starts at the place on the ring closest to its epicentre. Crowded balls are pushed apart along the ring until none overlap, with as little movement as possible.
3. Balls whose leader lines cross swap places, so the lines cross as little as possible.
4. If there are too many balls for the ring, the ring moves further out until they fit.

Positions are worked out in the map canvas's CRS and at its current scale, because the balls' size in mm only becomes a size on the map at a given scale. **Zoom the map to roughly the extent of your final figure before you click Plot.** If you print at a very different scale, run the plugin again at that scale or change the ball size.

To fine-tune one ball, select the layer, toggle editing and drag the ball with the **Move Feature** tool. Its leader line and star follow, because they are drawn from the epicentre stored in the `epi_x` / `epi_y` fields. Principal-axis points are written at the ball's position and do not follow a ball you move by hand: move them too, or run the plugin again.

### Number events for the legend

| Option | Meaning |
|---|---|
| *(checkbox in the title)* | Turns numbering on or off. When off, the legend has a single symbol (or one per faulting type). |
| **Index order** | *By time* (oldest = 1) or *by magnitude* (largest = 1). |
| **Legend text** | A template for each legend entry. Default: `{idx}   {date}   {mag_type} {mag:.1f}` → `12   2018-04-01   Mw 5.1`. |
| **Show index labels on the map, size** | Index number next to each beachball, with a white outline, and its font size. |

Fields you can use in **Legend text**:

| Field | Example | Field | Example |
|---|---|---|---|
| `{idx}` | `12` | `{depth}` | `14.3` |
| `{date}` | `2018-04-01` | `{lat}` / `{lon}` | `33.9` / `45.6` |
| `{time}` | `08:57:31` | `{region}` | `IRAN-IRAQ BORDER REGION` |
| `{mag}` | `5.1` | `{event_id}` | `C201804010857A` |
| `{mag_type}` | `Mw` | `{mech}` | `Thrust` |

Numbers can be formatted with Python format codes: `{mag:.1f}`, `{depth:.0f} km`, `{lat:.2f}`.
Examples:

```
{idx}  {date}  Mw {mag:.1f}
{idx}. {date} {time}  M{mag:.1f}  {depth:.0f} km  {region}
```

The per-event legend is limited to **1000 events**. Above that, the layer is still drawn but without a per-event legend, and you're asked to narrow the search.

### Output

| Option | Meaning |
|---|---|
| **Folder** | A GeoPackage and an `svg/` sub-folder with one beachball per event are written here. The default is `<project folder>/focal_mechanisms`. |
| **Layer name** | Name of the new layer. Defaults to `Focal mechanisms <from> to <to>`. |

All settings are remembered between sessions.

## Output layer and attributes

Each run creates a point layer in EPSG:4326 at the centroid location, stored in `<folder>/<layer name>.gpkg`.

| Field | Description |
|---|---|
| `idx` | Index shown on the map and in the legend |
| `event_id` | GCMT event name (e.g. `C201711121818A`) |
| `time_utc`, `date` | Origin time (UTC) and date |
| `lat`, `lon`, `depth_km` | Centroid position and depth |
| `mag`, `mag_type` | Magnitude (Mw from the scalar moment) |
| `mb`, `ms` | Body- and surface-wave magnitudes (database events only) |
| `strike1`, `dip1`, `rake1`, `strike2`, `dip2`, `rake2` | The two nodal planes of the best double couple |
| `mech_type` | Thrust / Normal / Strike-slip / Oblique |
| `p_trend`, `p_plunge`, `t_trend`, `t_plunge`, `b_trend`, `b_plunge` | Trend (azimuth from north) and plunge, in degrees, of the P, T and B axes, pointing into the lower hemisphere |
| `region` | Flinn–Engdahl region name |
| `source` | `local` (database) or `earthscope` |
| `svg_path` | The beachball SVG used for this event |

With leader lines turned on, each point is the position of the beachball, not of the epicentre. Two extra fields, `epi_x` and `epi_y`, hold the epicentre the leader line points to (in degrees; across the antimeridian `epi_x` can be above 180 to stay next to the ball). `lat` and `lon` always hold the epicentre.

With principal axes turned on, the same GeoPackage also holds a `principal_axes` layer with one point per event and axis: `idx`, `event_id`, `axis` (`P`, `T` or `B`), `trend`, `plunge`, `ball_x`, `ball_y` (position on the unit beachball, east and north), `mag`, `depth_km` and `date`.

Because the layer is an ordinary GeoPackage, you can filter it, open its attribute table, label it, export it, or use it in other tools.

## Legend, print layout and JPG export

The plugin doesn't create a finished map for you. You build your own layout, so you can add anything else you need (other layers, title, north arrow, inset maps, text, logos). The numbered entries come from the layer itself.

1. **Project → New Print Layout…** and give it a name.
2. **Add Item → Add Map**, then drag a rectangle. Adjust the extent with *Item Properties → Set Map Extent to Match Main Canvas*, or move the content with the *Move Item Content* tool.
3. **Add Item → Add Legend**, then drag a rectangle. The focal mechanism layer appears with one entry per event: its beachball, index, date and magnitude.
4. Customize the legend in *Item Properties*:
   - **Legend items**: untick *Auto update* to remove other layers, rename the layer heading, or hide it (right-click it → *Hidden*).
   - **Columns**: set the *Count* (e.g. 2–4) and tick *Split layers* so long lists break into several columns.
   - **Fonts**: change font and size for item labels.
   - **Symbol**: symbol width and height, and the maximum symbol size.
5. Add anything else you need: a coordinate grid (*Map Item → Grids*), a scale bar, a north arrow, a title, or text.
6. **Layout → Export as Image…**, choose **JPG** (or PNG/TIFF), then set the resolution (e.g. 300 dpi) and export. For PDF or SVG use *Export as PDF* or *Export as SVG*.

If several events sit on top of each other, you can move single index labels on the main canvas with the *Move Label* tool. You can also change placement under *Layer Properties → Labels → Placement*.

## Changing the style afterwards

Everything the plugin sets up is normal QGIS styling (**Layer Properties → Symbology**):

- **Legend text of a single entry:** double-click the label in the category list.
- **Size:** change the data-defined size expression (the ε button next to *Size*), e.g. `scale_exp("mag", 5, 8, 2, 14, 2)` for a stronger increase.
- **Colours:** compressional quadrants use the symbol's fill colour, and the outline uses its stroke colour. Both can be changed per category or for all categories at once (select them, right-click → *Change Color*).
- **Index labels:** *Layer Properties → Labels*.
- **Leader lines and epicentre stars:** the two *Geometry Generator* layers below the beachball in each symbol. The line colour is set by a data-defined expression (it is transparent in legend icons), so change the colour inside that expression.

To change the index order, switch numbering on or off, or add the principal axes layer, run the plugin again.

## Database

`data/world.1962.2026.csv` contains the **Global CMT** catalogue from 1962-03-07 to 2026-12-06 (70,146 events), converted from NDK format. It has one row per event. The main columns are:

| Column | Meaning |
|---|---|
| `date`, `time` | Reference (hypocentre) date `yyyy/mm/dd` and time |
| `Location` | Region name |
| `Event` | GCMT event name |
| `CENTROID_Latitude`, `CENTROID_Longitude`, `Depth` | Centroid position and depth (km) |
| `Mb`, `Ms` | Body- and surface-wave magnitudes |
| `Mrr` … `Mtp` | Moment tensor components (with errors) |
| `T`, `N`, `P` (+ plunge, azimuth) | Principal axes |
| `Scalar_moment` | Scalar moment (mantissa) |
| `Strike1`, `Dip1`, `Rake1`, `Strike2`, `Dip2`, `Rake2` | Nodal planes of the best double couple |

`data/world.1962.2026.exponents.csv` holds the power-of-ten exponent (dyne·cm) for each event. Together with `Scalar_moment` it gives M0 and Mw = ⅔·log10(M0) − 10.7.

**Mw differs slightly from GCMT's own value.** The plugin uses the original moment-magnitude formula of Hanks & Kanamori (1979), Mw = ⅔·log10(M0) − 10.7. The Global CMT project uses Mw = ⅔·(log10(M0) − 16.1), i.e. a constant of 10.733. So every Mw in the plugin is about **0.03 higher** than the one GCMT publishes. For example, for the 2017-11-12 Iran–Iraq border earthquake (C201711121818A, M0 = 1.596 × 10²⁷ dyne·cm) the plugin gives Mw 7.44 and GCMT 7.40. This is well below the uncertainty of the magnitude, but keep it in mind when you compare magnitudes with the GCMT website or filter at an exact threshold. Events fetched from EarthScope keep the magnitude EarthScope reports.

The CSV is sorted by date. A local CSV you use instead must have the same column names and also be sorted by date.

**Cache location** (database and EarthScope downloads): `<QGIS profile>/cache/focal_mechanisms/`. Delete this folder to force a fresh download.

## How it works

1. **Collect events.** The database is read (downloaded or updated if needed), and events within the time range are kept. Requested dates before the database's first event or after its last event are fetched from EarthScope's yearly catalogue (`…/catalog/moment_tensor/<year>/events.json`, cached for 6 hours for recent years and 30 days for older years). Events are merged by GCMT event name, and the database always wins.
2. **Filter** by area, magnitude and depth.
3. **Draw the beachballs.** For each event, nodal plane 1 is projected onto the lower hemisphere (equal-area). The compressional quadrants are computed as polygons and written as an SVG, and the chosen principal axes are written as points to a second layer. The SVG uses QGIS colour parameters, so its colours stay editable in QGIS.
4. **Write a GeoPackage** and add it to the project with the chosen style.

All of this runs as a background task, so QGIS stays responsive and you can cancel it.

## Troubleshooting

| Problem | Solution |
|---|---|
| Plugin not in the Vector menu after installing | In **Plugins → Manage and Install Plugins… → Installed**, make sure *Focal Mechanisms* is ticked, then restart QGIS. |
| "Could not download the focal-mechanism database from GitHub" | Check your internet connection or proxy (*Settings → Options → Network*). After one successful download the cached copy is used offline. Alternatively, download `data/world.1962.2026.csv` and `data/world.1962.2026.exponents.csv` yourself and use *Local CSV file*. |
| EarthScope download failed | The EarthScope service may be down. Try again later, or choose *Database only*. A previously cached copy is used if one exists. |
| "No focal mechanisms match…" | Widen the area or time range, or relax the magnitude and depth filters. Remember the catalogue starts in 1962. |
| Magnitudes look like mb/Ms instead of Mw | The `.exponents.csv` file is missing next to your local CSV. |
| Beachballs missing after moving the project to another computer | The layer refers to SVG files by absolute path. Copy the output folder along with the project, or run the plugin again on the new computer. |
| Labels overlap | Use larger spacing, a smaller label size, the *Move Label* tool, or turn off map labels and keep only the legend. |

Messages and errors are written to **View → Panels → Log Messages → Focal Mechanisms**.

## Repository layout

```
Focal-Mechanism/
├── focal_mechanisms/          QGIS plugin (this folder is what goes in the ZIP)
│   ├── __init__.py            plugin entry point
│   ├── plugin.py              menu/toolbar, runs the task, adds the layer
│   ├── dialog.py              user interface
│   ├── task.py                background task: collect, filter, SVGs, GeoPackage
│   ├── catalog.py             database download/reading, EarthScope client
│   ├── beachball.py           beachball geometry and SVG
│   ├── style.py               symbology, numbered legend, labels, leader lines
│   ├── callout.py             places beachballs outside an outline polygon
│   ├── compat.py              enum names for QGIS 3 (Qt5) and QGIS 4 (Qt6)
│   ├── metadata.txt
│   ├── icon.svg
│   └── LICENSE                GNU GPL v3
├── data/
│   ├── world.1962.2026.csv            GCMT catalogue (database)
│   └── world.1962.2026.exponents.csv  scalar-moment exponents
├── tests/                     automated tests (pytest, run inside QGIS's Python)
├── .github/workflows/tests.yml  runs the tests on QGIS 3.40, 3.44 and 4.4
└── README.md
```

## Running the tests

The tests cover the beachball geometry (including a check of the P and T axes against the whole GCMT catalogue), reading and updating the database, the EarthScope merge, the background task and the GeoPackage it writes, the layer styles, and the dialog. They need no internet connection.

They run with the Python that ships with QGIS, plus `pytest`:

```bash
# Linux, or inside the qgis/qgis Docker image
QT_QPA_PLATFORM=offscreen python3 -m pytest tests

# macOS (install pytest for QGIS's Python first: /Applications/QGIS.app/Contents/MacOS/python -m pip install pytest)
QT_QPA_PLATFORM=offscreen /Applications/QGIS.app/Contents/MacOS/python -m pytest tests
```

On GitHub the tests run automatically on every push and pull request, in the official QGIS Docker images for QGIS 3.40 and 3.44 (Qt5) and QGIS 4.4 (Qt6).

## Data credits and citation

The focal mechanisms come from the **Global Centroid-Moment-Tensor (GCMT) Project**. If you publish maps made with this plugin, please cite:

- Dziewonski, A. M., Chou, T.-A., & Woodhouse, J. H. (1981). Determination of earthquake source parameters from waveform data for studies of global and regional seismicity. *J. Geophys. Res.*, 86, 2825–2852. doi:10.1029/JB086iB04p02825
- Ekström, G., Nettles, M., & Dziewonski, A. M. (2012). The global CMT project 2004–2010: Centroid-moment tensors for 13,017 earthquakes. *Phys. Earth Planet. Inter.*, 200–201, 1–9. doi:10.1016/j.pepi.2012.04.002

The moment magnitude follows Hanks, T. C., & Kanamori, H. (1979). A moment magnitude scale. *J. Geophys. Res.*, 84(B5), 2348–2350. doi:10.1029/JB084iB05p02348

Live updates are retrieved from the [EarthScope moment-tensor data product](https://data.earthscope.org/app/products/portal/moment_tensor/).

## License

Plugin code: [GNU GPL v3](focal_mechanisms/LICENSE). The catalogue data remains subject to the terms of the GCMT project and EarthScope.

## Author

**Nima Dolatabadi**

Bug reports and feature requests: [GitHub issues](https://github.com/NimaDolatabadi/Focal-Mechanism/issues).
