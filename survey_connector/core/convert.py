"""Writes one GeoPackage, and a GeoTIFF for each terrain grid."""
import math
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr

from . import readers
from .common import Cancelled, ReadError, lines_of
from .project import KIND_NAMES, terrain_db

NODATA = -9999.0
S, R, I, T = ogr.OFTString, ogr.OFTReal, ogr.OFTInteger, ogr.OFTDateTime
TERRAIN_NAMES = {'depth': 'depth', 'min': 'shallowest', 'max': 'deepest', 'count': 'soundings'}
FLAGS = {'LOut': 'left outer', 'LIn': 'left inner', 'RIn': 'right inner', 'ROut': 'right outer', 'Cover': 'cover'}


@dataclass
class Options:
    depths_negative: bool = True        # usual in GIS; False keeps NaviModel's "positive down"
    utc_offset: float = 0.0             # hours the times in the files are ahead of UTC
    keep_settings: bool = False         # the project settings name client and vessel


@dataclass
class Made:
    path: Path
    layer: str                          # empty for a GeoTIFF
    title: str
    group: str
    style: str
    count: int = 0


@dataclass
class Result:
    made: list = field(default_factory=list)
    messages: list = field(default_factory=list)


def safe_name(text):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '_', text).strip(' ._') or 'project'


def targets(folder, project, items):
    """The files that will be written: the GeoPackage first, then item -> GeoTIFF."""
    folder, base = Path(folder), safe_name(project.name)
    tifs, taken = {}, set()
    for n, i in enumerate(items):
        if i.kind != 'terrain':
            continue
        parts = [base, safe_name(i.path.stem)] + ([safe_name(i.grid.surface)] if i.grid.surface else [])
        name = '_'.join(parts + [TERRAIN_NAMES[i.grid.kind]])
        unique, k = name, 2
        while unique.lower() in taken:
            unique, k = '%s_%d' % (name, k), k + 1
        taken.add(unique.lower())
        tifs[n] = folder / (unique + '.tif')
    return folder / (base + '.gpkg'), tifs


class _Package:
    def __init__(self, path, srs):
        self.srs = srs
        self.ds = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
        if self.ds is None:
            raise ReadError('The GeoPackage can\'t be written: %s' % gdal.GetLastErrorMsg())
        self.counts = {}

    def layer(self, name, kind, fields, title):
        lay = self.ds.GetLayerByName(name)
        if lay is None:
            srs = None if kind == ogr.wkbNone else self.srs
            lay = self.ds.CreateLayer(name, srs, kind, ['IDENTIFIER=' + title])
            if lay is None:
                raise ReadError('The layer %s can\'t be written: %s' % (name, gdal.GetLastErrorMsg()))
            self.counts[name] = 0
        have = {lay.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lay.GetLayerDefn().GetFieldCount())}
        for f, t in fields:             # files of one kind can have different columns
            if f not in have and lay.CreateField(ogr.FieldDefn(f, t)) != 0:
                raise ReadError('The column %s can\'t be written: %s' % (f, gdal.GetLastErrorMsg()))
        return lay

    def add(self, lay, values, geometry=None):
        f = ogr.Feature(lay.GetLayerDefn())
        for name, v in values.items():
            if v is None or v == '':
                continue
            if hasattr(v, 'year'):
                f.SetField(name, v.year, v.month, v.day, v.hour, v.minute, v.second + v.microsecond / 1e6, 100)
            else:
                f.SetField(name, v)
        if geometry is not None:
            f.SetGeometryDirectly(geometry)
        if lay.CreateFeature(f) != 0:
            raise ReadError('A row can\'t be written: %s' % gdal.GetLastErrorMsg())
        self.counts[lay.GetName()] += 1


def _point(x, y, z):
    g = ogr.Geometry(ogr.wkbPoint25D if z is not None else ogr.wkbPoint)
    g.AddPoint(x, y, z) if z is not None else g.AddPoint_2D(x, y)
    return g


def _line(points):
    """points: x, y, z, m. Only what all of them have gets into the line."""
    has_z = all(p[2] is not None for p in points)
    has_m = all(p[3] is not None for p in points)
    g = ogr.Geometry({(1, 1): ogr.wkbLineStringZM, (1, 0): ogr.wkbLineString25D, (0, 1): ogr.wkbLineStringM,
                      (0, 0): ogr.wkbLineString}[(int(has_z), int(has_m))])
    for x, y, z, m in points:
        if has_z and has_m:
            g.AddPointZM(x, y, z, m)
        elif has_z:
            g.AddPoint(x, y, z)
        elif has_m:
            g.AddPointM(x, y, m)
        else:
            g.AddPoint_2D(x, y)
    return g


class _Vectors:
    """One method for each kind of file."""

    def __init__(self, package, options, result):
        self.p, self.o, self.r = package, options, result

    def z(self, depth):
        if depth is None:
            return None
        return (-depth if depth else 0.0) if self.o.depths_negative else depth

    def route(self, item):
        name, points, note = readers.route(item.path)
        if note:
            self.r.messages.append(note)
        points = [(x, y, self.z(z), kp) for x, y, z, kp in points]
        if len(points) > 1:
            lay = self.p.layer('routes', ogr.wkbLineStringZM, [('name', S), ('kp_from', R), ('kp_to', R), ('source', S)], 'Routes')
            self.p.add(lay, {'name': name, 'kp_from': points[0][3], 'kp_to': points[-1][3], 'source': item.rel}, _line(points))
        lay = self.p.layer('route_points', ogr.wkbPoint25D, [('route', S), ('kp', R), ('depth', R), ('source', S)], 'Route points')
        for x, y, z, kp in points:
            self.p.add(lay, {'route': name, 'kp': kp, 'depth': z, 'source': item.rel}, _point(x, y, z))

    def tracker(self, item):
        lay = self.p.layer('pipe_tracker', ogr.wkbPoint25D, [('time', T), ('kp', R), ('depth', R), ('code', I), ('source', S)],
                           'Pipe tracker')
        for t, x, y, kp, z, code in readers.tracker(item.path, self.o.utc_offset):
            z = self.z(z)
            self.p.add(lay, {'time': t, 'kp': kp, 'depth': z, 'code': code, 'source': item.rel}, _point(x, y, z))

    def digitized(self, item):
        points = [(x, y, self.z(z), None) for x, y, z in readers.digitized(item.path)]
        if len(points) < 2:
            self.r.messages.append('%s has fewer than two points and was left out.' % item.rel)
            return
        lay = self.p.layer('digitized_lines', ogr.wkbLineString25D, [('name', S), ('type', S), ('kp_from', R), ('kp_to', R), ('source', S)],
                           'Digitized lines')
        kp = [readers.number(item.info.get(k, '')) for k in ('MinKP', 'MaxKP')]
        self.p.add(lay, {'name': item.info.get('Name') or item.path.stem, 'type': item.info.get('Type'), 'kp_from': kp[0],
                         'kp_to': kp[1], 'source': item.rel}, _line(points))

    def track(self, item):
        rows = readers.track(item.path, self.o.utc_offset)
        lay = self.p.layer('track_points', ogr.wkbPoint25D, [('time', T), ('depth', R), ('roll', R), ('pitch', R), ('heading', R),
                                                             ('tide', R), ('source', S)], 'Vehicle track, points')
        for r in rows:
            r['z'] = self.z(r.get('z'))
            values = {k: r.get(k) for k in ('time', 'roll', 'pitch', 'heading', 'tide')}
            self.p.add(lay, dict(values, depth=r['z'], source=item.rel), _point(r['x'], r['y'], r['z']))
        if len(rows) > 1:
            lay = self.p.layer('track', ogr.wkbLineString25D, [('time_from', T), ('time_to', T), ('source', S)], 'Vehicle track')
            self.p.add(lay, {'time_from': rows[0]['time'], 'time_to': rows[-1]['time'], 'source': item.rel},
                       _line([(r['x'], r['y'], r['z'], None) for r in rows]))

    def chart(self, item):
        lay = self.p.layer('chart_frames', ogr.wkbPolygon, [('name', S), ('angle', R), ('width', R), ('height', R), ('source', S)],
                           'Chart frames')
        for name, x, y, angle, w, h in readers.charts(item.path):
            c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            ring = ogr.Geometry(ogr.wkbLinearRing)
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1)):
                a, b = a * w / 2, b * h / 2
                ring.AddPoint_2D(x + a * c - b * s, y + a * s + b * c)
            g = ogr.Geometry(ogr.wkbPolygon)
            g.AddGeometryDirectly(ring)
            self.p.add(lay, {'name': name, 'angle': angle, 'width': w, 'height': h, 'source': item.rel}, g)

    def pipe(self, item):
        pipe = readers.pipe(item.path)
        num = readers.number
        fields, take = [('kp', R)], []
        for c in pipe.names:
            if c == 'KP(km)':
                continue
            name = {'Pipe_Z': 'pipe_centre_z'}.get(c, c.lower())
            number = c.endswith(('_X', '_Y', '_Z'))
            fields.append((name, R if number else S))
            take.append((c, name, number))
        fields += [('burial_m', R), ('diameter_m', R), ('source', S)]
        points = self.p.layer('pipe_points', ogr.wkbPoint25D, fields, 'Pipe, one point for each KP')
        lines = {k: [] for k in ('Pipe',) + pipe.flags}
        for r in pipe.rows:
            kp = num(r['KP(km)'])
            v = {'kp': kp, 'diameter_m': pipe.diameter, 'source': item.rel}
            for c, name, number in take:
                v[name] = (self.z(num(r[c])) if c.endswith('_Z') else num(r[c])) if number else r[c]
            # Pipe_Z is the centre of the pipe. Without a status Ok the burial was not measured.
            if r.get('Status') == 'Ok' and pipe.diameter and r.get('Cover_U') == 'False':
                centre, cover = num(r['Pipe_Z']), num(r['Cover_Z'])
                if centre is not None and cover is not None:
                    v['burial_m'] = round(centre - pipe.diameter / 2 - cover, 3)
            for k, points_of in lines.items():
                x, y, z = (num(r[k + e]) for e in ('_X', '_Y', '_Z'))
                known = x is not None and y is not None and r.get(k + '_U') != 'True'
                points_of.append((x, y, self.z(z), kp) if known else None)
            x, y = num(r['Pipe_X']), num(r['Pipe_Y'])
            if x is not None and y is not None:
                self.p.add(points, v, _point(x, y, self.z(num(r['Pipe_Z']))))
        for k, all_points in lines.items():
            if k == 'Pipe':
                lay = self.p.layer('pipe', ogr.wkbLineStringZM, [('kp_from', R), ('kp_to', R), ('diameter_m', R), ('source', S)], 'Pipe')
            else:
                lay = self.p.layer('seabed_flags', ogr.wkbLineStringZM, [('flag', S), ('kp_from', R), ('kp_to', R), ('source', S)],
                                   'Seabed flags')
            part = []
            for q in all_points + [None]:       # an unknown point breaks the line
                if q is not None:
                    part.append(q)
                    continue
                if len(part) > 1:
                    v = {'kp_from': part[0][3], 'kp_to': part[-1][3], 'source': item.rel}
                    v.update({'diameter_m': pipe.diameter} if k == 'Pipe' else {'flag': FLAGS.get(k, k)})
                    self.p.add(lay, v, _line(part))
                part = []

    def five_point(self, item):
        columns, rows = readers.five_point(item.path, self.o.utc_offset)
        fields = [('time', T)] + [(c, S if c in ('status', 'remark') else R) for c in columns] + [('source', S)]
        lay = self.p.layer('five_point', ogr.wkbPoint25D, fields, '5-point data')
        for r in rows:
            x, y = r.pop('easting'), r.pop('northing')
            for c in columns:
                if c.endswith('_z'):
                    r[c] = self.z(r[c])
            self.p.add(lay, dict(r, source=item.rel), _point(x, y, r.get('cover_z')))


def _terrain(item, path, srs, options, step, cancelled):
    grid = item.grid
    with terrain_db.Tiles(item.path, grid) as tiles:
        box = tiles.bounds()
        if box is None:
            return False
        west, east, south, north = box
        n, cell, is_count = grid.size, grid.cell_cm / 100.0, grid.kind == 'count'
        w, h = east - west + 1, north - south + 1
        if max(w, h) > 2000000:
            raise ReadError('%s: the grid is spread over %d x %d cells. A few points far away may be the reason.'
                            % (item.label, w, h))
        ds = gdal.GetDriverByName('GTiff').Create(
            str(path), w, h, 1, gdal.GDT_Int32 if is_count else gdal.GDT_Float32,
            ['TILED=YES', 'COMPRESS=DEFLATE', 'PREDICTOR=%d' % (2 if is_count else 3), 'BIGTIFF=IF_SAFER', 'SPARSE_OK=TRUE'])
        if ds is None:
            raise ReadError('%s can\'t be written: %s' % (path.name, gdal.GetLastErrorMsg()))
        if srs is not None:
            ds.SetProjection(srs.ExportToWkt())
        ds.SetGeoTransform((west * grid.cell_cm / 100.0, cell, 0, (north + 1) * grid.cell_cm / 100.0, 0, -cell))
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(0 if is_count else NODATA)
        band.SetDescription(TERRAIN_NAMES[grid.kind])
        if not is_count:
            band.SetUnitType('m')
        total = max(1, tiles.count())
        for k, (tx, ty, a) in enumerate(tiles):
            if cancelled():
                raise Cancelled()
            if k % 50 == 0:
                step(k / total)
            if a.count() == 0:
                continue
            x0, y0 = tx * n - west, north - (ty * n + n - 1)        # where the tile lies in the picture
            cx, cy = max(0, -x0), max(0, -y0)
            part = a[cy:min(n, h - y0), cx:min(n, w - x0)]
            if part.size == 0:
                continue
            if is_count:
                out = part.filled(0)
            else:
                sign = -0.01 if options.depths_negative else 0.01
                out = np.where(np.ma.getmaskarray(part), NODATA, part.data * sign + 0.0).astype('float32')
            if band.WriteArray(out, x0 + cx, y0 + cy) != 0:
                raise ReadError('%s can\'t be written: %s' % (path.name, gdal.GetLastErrorMsg()))
        ds.FlushCache()
        levels, f = [], 2
        while max(w, h) / f > 256:
            levels.append(f)
            f *= 2
        if levels:
            gdal.SetConfigOption('COMPRESS_OVERVIEW', 'DEFLATE')
            try:
                ds.BuildOverviews('NEAREST' if is_count else 'AVERAGE', levels)
            finally:
                gdal.SetConfigOption('COMPRESS_OVERVIEW', None)
        band = None
        ds = None
        error = gdal.GetLastErrorMsg()
        if gdal.GetLastErrorType() >= gdal.CE_Failure:
            raise ReadError('%s: %s' % (path.name, error))
    return True


def _files_table(package, project, items, options):
    lay = package.layer('project_files', ogr.wkbNone, [('file', S), ('type', S), ('used_in_project', S), ('converted', S)], 'Files of the project')
    seen = {}
    for i in project.items:
        old = seen.get(i.rel)
        chosen = any(i is c for c in items)
        seen[i.rel] = (KIND_NAMES[i.kind], i.used, chosen or (old is not None and old[2]))
    for rel, (kind, used, chosen) in seen.items():
        package.add(lay, {'file': rel, 'type': kind, 'used_in_project': 'yes' if used else 'no', 'converted': 'yes' if chosen else 'no'})
    lay = package.layer('conversion', ogr.wkbNone, [('name', S), ('value', S)], 'How it was converted')
    for k, v in (('NaviModel version', project.version), ('Coordinate system', package.srs.GetName() if package.srs else 'not known'),
                 ('Depths', 'negative below the surface' if options.depths_negative else 'positive down, as in NaviModel'),
                 ('Hours the times in the files are ahead of UTC', '%g' % options.utc_offset)):
        package.add(lay, {'name': k, 'value': v})
    if options.keep_settings and project.settings:
        lay = package.layer('project_settings', ogr.wkbNone, [('name', S), ('value', S)], 'Settings of the project')
        for e in ET.fromstring('\n'.join(lines_of(project.settings))):
            package.add(lay, {'name': e.tag, 'value': (e.text or '').strip()})


STYLES = [('routes', 'Route'), ('route_points', 'Route'), ('pipe', 'Pipe'), ('pipe_points', 'Pipe'), ('seabed_flags', 'Pipe'),
          ('five_point', 'Pipe'), ('digitized_lines', 'Pipe'), ('pipe_tracker', 'Pipe tracker'), ('track', 'Vehicle track'),
          ('track_points', 'Vehicle track'), ('chart_frames', 'Charts')]


def run(*args, **more):
    """Converts the chosen items, see _run. Errors are looked at here, whatever other plugins have set for GDAL."""
    with gdal.ExceptionMgr(useExceptions=False), ogr.ExceptionMgr(useExceptions=False), osr.ExceptionMgr(useExceptions=False):
        return _run(*args, **more)


def _run(project, items, folder, wkt, options, progress=lambda p, text: None, cancelled=lambda: False):
    """Finished files take their names only at the end, so nothing half done stays."""
    if not items:
        raise ReadError('Nothing is chosen.')
    srs = None
    if wkt:
        srs = osr.SpatialReference()
        if srs.SetFromUserInput(wkt) != 0:
            raise ReadError('The coordinate system is not known to GDAL.')
        srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    result = Result()
    gpkg, tifs = targets(folder, project, items)
    Path(folder).mkdir(parents=True, exist_ok=True)
    mark = '.%d.part' % os.getpid()
    parts = []                          # unfinished file, final file
    package = None
    gdal.PushErrorHandler('CPLQuietErrorHandler')
    gdal.ErrorReset()
    try:
        tmp = gpkg.with_name(gpkg.stem + mark + '.gpkg')
        parts.append((tmp, gpkg))
        package = _Package(tmp, srs)
        vectors = _Vectors(package, options, result)
        weight = [max(1, i.path.stat().st_size // (4 if i.kind == 'terrain' else 1)) for i in items]
        done, total = 0, sum(weight)
        for n, item in enumerate(items):
            if cancelled():
                raise Cancelled()
            progress(100.0 * done / total, item.label)
            try:
                if item.kind == 'terrain':
                    tif = tifs[n]
                    part = tif.with_name(tif.stem + mark + '.tif')
                    parts.append((part, tif))
                    if _terrain(item, part, srs, options,
                                lambda f, d=done, w=weight[n]: progress(100.0 * (d + f * w) / total, item.label), cancelled):
                        result.made.append(Made(tif, '', item.path.stem + ', ' + item.grid.title, 'Terrain', 'terrain_' + item.grid.kind))
                    else:
                        parts.pop()
                        result.messages.append('%s has no values and was left out.' % item.label)
                else:
                    package.ds.StartTransaction()
                    counts = dict(package.counts)
                    try:
                        getattr(vectors, item.kind)(item)
                        if package.ds.CommitTransaction() != 0:
                            raise ReadError('The GeoPackage can\'t be written: %s' % gdal.GetLastErrorMsg())
                    except BaseException:
                        package.ds.RollbackTransaction()
                        package.counts = {k: counts.get(k, 0) for k in package.counts}
                        raise
            except (ReadError, OSError) as ex:      # one bad file doesn't stop the others
                result.messages.append('Left out: %s' % ex)
                if parts[-1][0].suffix == '.tif' and item.kind == 'terrain' and parts[-1][1] == tifs[n]:
                    _remove(parts.pop()[0])
            done += weight[n]
        _files_table(package, project, items, options)
        titles = {}
        for name, group in STYLES:
            if package.counts.get(name):
                titles[name] = package.ds.GetLayerByName(name).GetMetadataItem('IDENTIFIER') or name
                result.made.append(Made(gpkg, name, titles[name], group, name, package.counts[name]))
        vectors.p = None
        package.ds = None
        package = None
        if not result.made:
            raise ReadError('Nothing could be converted.\n' + '\n'.join(result.messages))
        for part, final in parts:
            try:
                os.replace(part, final)
            except OSError as ex:
                raise ReadError('%s can\'t be replaced. If it is open in QGIS, remove its layers first.\n%s' % (final.name, ex))
        progress(100.0, '')
        return result
    finally:
        if package is not None:
            package.ds = None
        for part, _ in parts:
            _remove(part)
        gdal.PopErrorHandler()


def _remove(path):
    for p in (path, Path(str(path) + '.aux.xml'), Path(str(path) + '-wal'), Path(str(path) + '-shm'), Path(str(path) + '-journal')):
        try:
            p.unlink()
        except OSError:
            pass
