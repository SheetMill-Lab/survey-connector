# Survey Connector

A QGIS plugin by SheetMill Lab. It converts a NaviModel project (`.nmp`) into one GeoPackage and a GeoTIFF for each terrain grid, and puts them into QGIS in groups. The original project is only read.

Reads project files created with EIVA NaviModel. Not affiliated with or endorsed by EIVA a/s.

**Get it:** the newest version is always on https://sheetmill-lab.com/freebies.

**Install:** QGIS 3.44, Plugins > Manage and Install Plugins > Install from ZIP.

**Use:** Plugins > Survey Connector > Convert NaviModel Project. Files the project uses are ticked; others in its folder can be ticked too.

| File | Layers |
|---|---|
| `.rln`, `.rln.z` | `routes` (KP as M value), `route_points` |
| `.eff` version 6 | `pipe`, `pipe_points`, `seabed_flags` |
| `.5PT`, `.rem` | `five_point` |
| `.pip` | `pipe_tracker` |
| `.dig` | `digitized_lines` |
| `.etr` | `track`, `track_points` |
| `.cdf` | `chart_frames` |
| `.DB` | GeoTIFF: mean depth, shallowest, deepest, number of soundings |

Tables: `project_files` (what the project consists of), `conversion` (settings used), `project_settings` (only if wanted).

**To know**
- Depths are negative, for all files; Settings can keep them positive down. Burial, distances and diameters are never turned.
- `pipe_centre_z` and the Z of the pipe are the centre of the pipe. `burial_m` = centre - radius - cover, empty where the pipe was not measured.
- Times are stored in UTC. The files don't name their time zone, so it is set in Settings.
- Not read: `.ptr` (newer NaviModel, no example yet), chart pictures, single soundings, NaviEdit databases.

**Work on it**
- `survey_connector/core` has no QGIS code, only GDAL. `terrain_db.py` is the only file that knows how the terrain database is stored; `tools/make_zip.py --without-db` makes a ZIP without it.
- Tests: `tests/test_core.py`, with the Python of QGIS (`python-qgis-ltr.bat`). They use invented data only. Never add a real project.

License: GPL, version 2 or later.
