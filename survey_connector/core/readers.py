"""Readers of the text files. Depths come out as in the file: metres, positive down."""
import re
from dataclasses import dataclass

from .common import ReadError, lines_of, moment, needed, number


def route(path):
    """.rln: a name in quotes, then easting, northing, KP. The depths are in a .rln.z beside it."""
    lines = lines_of(path)
    name, start = path.stem, 0
    if lines and '"' in lines[0]:
        name, start = lines[0].strip().strip('"') or name, 1
    points = []
    for n, line in enumerate(lines[start:], start + 1):
        if not line.strip():
            continue
        v = line.split(',')
        if len(v) < 3:
            raise ReadError('%s, line %d: easting, northing and KP expected' % (path.name, n))
        points.append([needed(v[0], path, n), needed(v[1], path, n), None, needed(v[2], path, n)])
    note = None
    z_file = path.with_name(path.name + '.z')
    if z_file.is_file():
        depths = [number(x) for x in lines_of(z_file) if x.strip()]
        if len(depths) == len(points):
            for p, z in zip(points, depths):
                p[2] = z
        else:
            note = '%s has %d depths for %d points, so they were left out' % (z_file.name, len(depths), len(points))
    return name, points, note


def tracker(path, hours):
    """.pip: time, easting, northing, KP, depth, code."""
    rows = []
    for n, line in enumerate(lines_of(path), 1):
        if not line.strip() or line.startswith('#'):
            continue
        v = line.split('\t') if '\t' in line else line.split()
        if len(v) < 5:
            raise ReadError('%s, line %d: at least 5 values expected' % (path.name, n))
        code = number(v[5]) if len(v) > 5 else None
        rows.append((moment(v[0].strip(), '%Y:%m:%d:%H:%M:%S.%f', hours), needed(v[1], path, n), needed(v[2], path, n),
                     number(v[3]), number(v[4]), None if code is None else int(code)))
    return rows


def digitized(path):
    """.dig: #unit=m, then easting, northing, depth."""
    points, unit = [], 'm'
    for n, line in enumerate(lines_of(path), 1):
        m = re.match(r'#\s*unit\s*=\s*(\S+)', line, re.I)
        if m:
            unit = m.group(1).lower()
        if not line.strip() or line.startswith('#'):
            continue
        v = line.split()
        points.append([needed(v[0], path, n), needed(v[1], path, n), number(v[2]) if len(v) > 2 else None])
    if unit != 'm':
        raise ReadError('%s: the unit "%s" is not known' % (path.name, unit))
    return points


TRACK = {'EASTING': 'x', 'NORTHING': 'y', 'DEPTH': 'z', 'ROLL': 'roll', 'PITCH': 'pitch',
         'HEADING': 'heading', 'TIDE': 'tide'}


def track(path, hours):
    """.etr: a line of names, then day, time and one value for each name."""
    lines = lines_of(path)
    names = lines[0].lstrip('#').split() if lines and lines[0].startswith('#') else []
    if names[:1] != ['DAY-MONTH-YEAR'] or 'EASTING' not in names or 'NORTHING' not in names:
        raise ReadError('%s: the line of names is not as expected' % path.name)
    rows = []
    for n, line in enumerate(lines[1:], 2):
        v = line.split()
        if not v or v[0].startswith('#'):
            continue
        if len(v) != len(names):
            raise ReadError('%s, line %d: %d values for %d names' % (path.name, n, len(v), len(names)))
        row = {'time': moment(v[0] + ' ' + v[1], '%d-%m-%y %H:%M:%S.%f', hours)}
        for name, text in zip(names, v):
            if name in TRACK:
                row[TRACK[name]] = number(text)
        if row['x'] is not None and row['y'] is not None:
            rows.append(row)
    return rows


def charts(path):
    """.cdf: name, centre, angle against the clock, width, height."""
    out = []
    for n, line in enumerate(lines_of(path), 1):
        if not line.strip() or line.startswith('#'):
            continue
        v = line.rsplit(None, 5)
        if len(v) != 6:
            raise ReadError('%s, line %d: name and 5 numbers expected' % (path.name, n))
        out.append([v[0]] + [needed(t, path, n) for t in v[1:]])
    return out


@dataclass
class Pipe:
    names: list
    rows: list
    diameter: float = None
    flags: tuple = ()


def pipe(path):
    """.eff: the pipe and its seabed flags. The columns differ from file to file, their names are in the file."""
    names, rows, diameter, version = None, [], None, None
    for n, line in enumerate(lines_of(path), 1):
        if line.startswith('#'):
            m = re.search(r'Flag Format Version\s+(\d+)', line)
            if m:
                version = m.group(1)
            m = re.search(r'Diameter:\s*([\d.]+)', line)
            if m:
                diameter = number(m.group(1))
            if line.startswith('#KP(km)'):
                names = line[1:].split()
            continue
        v = line.split()
        if not v:
            continue
        if version != '6':
            raise ReadError('%s: version %s of this format is not known, only 6' % (path.name, version or '?'))
        if names is None or len(v) != len(names):
            raise ReadError('%s, line %d: %d values for %d names' % (path.name, n, len(v), len(names or [])))
        rows.append(dict(zip(names, v)))
    if names is None or not {'Pipe_X', 'Pipe_Y', 'Pipe_Z'} <= set(names):
        raise ReadError('%s: the line of names is not as expected' % path.name)
    flags = tuple(c[:-2] for c in names if c.endswith('_X') and c != 'Pipe_X'
                  and c[:-1] + 'Y' in names and c[:-1] + 'Z' in names)
    return Pipe(names, rows, diameter, flags)


FIVE_POINT = ['date', 'clock', 'easting', 'northing', 'kp', 'cover_z', 'status', 'left_inner_z', 'left_inner_dist',
              'right_inner_z', 'right_inner_dist', 'left_outer_z', 'left_outer_dist', 'right_outer_z',
              'right_outer_dist', 'burial_m', 'remark']
META = [('Pipe - Time (DD.MM.YYYY)', 'date'), ('Pipe - Time (HHMMSS.ss)', 'clock'), ('Pipe - Easting', 'easting'),
        ('Pipe - Northing', 'northing'), ('Pipe - KP', 'kp'), ('Cover - Depth of Pipe/Cover Statusflag', 'status'),
        ('Cover - Depth of Pipe/Cover', 'cover_z'), ('Cover - Delta Depth Positive (Na=0.00)', 'burial_m')]
for _a, _b in (('LeftSeabedInner', 'left_inner'), ('RightSeabedInner', 'right_inner'),
               ('LeftSeabedOuter', 'left_outer'), ('RightSeabedOuter', 'right_outer')):
    META += [(_a + ' - Depth', _b + '_z'), (_a + ' - Distance to Pipe', _b + '_dist')]
META = dict(META)


def five_point(path, hours):
    """.5PT: its columns are described in the .meta beside it; without that file the usual ones are taken."""
    columns = FIVE_POINT
    meta = path.with_name(path.stem + '.5PT.meta')
    if meta.is_file():
        told = [m.group(1).strip() for m in (re.match(r'\d+:\s*(.*)', x.strip()) for x in lines_of(meta)) if m]
        told = [META.get(t) for t in told]
        if told and told[-1] is None:
            told[-1] = 'remark'
        if None in told or not {'easting', 'northing', 'kp'} <= set(told):
            raise ReadError('%s has columns that are not known yet' % path.name)
        columns = told
    rows = []
    for n, line in enumerate(lines_of(path), 1):
        if not line.strip():
            continue
        v = line.split(';')
        if len(v) < len(columns):
            raise ReadError('%s, line %d: %d values, %d expected' % (path.name, n, len(v), len(columns)))
        r = {}
        for c, t in zip(columns, v):
            r[c] = t.strip() if c in ('date', 'clock', 'status', 'remark') else number(t)
        if r['easting'] is None or r['northing'] is None:
            raise ReadError('%s, line %d: no position' % (path.name, n))
        r['time'] = moment(r.pop('date', '') + ' ' + r.pop('clock', ''), '%d.%m.%Y %H%M%S.%f', hours)
        if r.get('status') == 'p':      # written as 0.00, but it was not measured
            r['burial_m'] = None
        rows.append(r)
    return [c for c in columns if c not in ('date', 'clock', 'easting', 'northing')], rows
