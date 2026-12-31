"""Reads the depth grids of a NaviModel terrain database.

This is the only file that knows how they are stored. Survey Connector works without it: a build made with
tools/make_zip.py --without-db leaves it out.
"""
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .common import ReadError

EMPTY = -2147483648
TITLES = {'depth': 'mean depth', 'min': 'shallowest', 'max': 'deepest', 'count': 'number of soundings'}


@dataclass
class Grid:
    file_id: int
    surface: str
    kind: str
    cell_cm: int                        # size of a cell
    size: int                           # cells along a tile
    level: int

    @property
    def title(self):
        return (self.surface + ', ' if self.surface else '') + TITLES[self.kind]


def _open(path):
    path = Path(path)
    wal = path.with_name(path.name + '-wal')
    if wal.is_file() and wal.stat().st_size:
        raise ReadError('%s is open in NaviModel or was not closed properly. Close the project there first.' % path.name)
    # immutable: SQLite creates no files beside the original and never writes
    con = sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)
    return con


def grids_of(path):
    notes, grids = [], []
    try:
        with closing(_open(path)) as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {'filenames', 'data', 'Settings'} <= tables:
                raise ReadError('%s is not a NaviModel terrain database.' % Path(path).name)
            s = dict(con.execute("SELECT key, value FROM Settings WHERE z=-1 AND key IN ('cellSize','mapSize','filerev')"))
            try:
                cell, size = int(s['cellSize']), int(s['mapSize'])
            except (KeyError, ValueError, TypeError):
                raise ReadError('%s: the cell size was not found.' % Path(path).name)
            if cell <= 0 or not 1 <= size <= 4096:
                raise ReadError('%s: the cell size is not as expected.' % Path(path).name)
            if str(s.get('filerev')) != '6':
                notes.append('%s has format revision %s, only 6 was tested. Check the result.'
                             % (Path(path).name, s.get('filerev')))
            for file_id, name in con.execute('SELECT id, name FROM filenames ORDER BY id').fetchall():
                m = re.fullmatch(r'(.*?)[\s._\\/-]*(depth|count|min|max)\.map', name or '', re.I)
                if not m:
                    if (name or '').lower().endswith('.map'):
                        notes.append('%s: the grid "%s" is not known and was left out.' % (Path(path).name, name))
                    continue
                level = con.execute('SELECT MAX(z) FROM data WHERE fileid=?', (file_id,)).fetchone()[0]
                if level is None:
                    continue
                if not 0 <= level <= 32:
                    raise ReadError('%s: the zoom levels are not as expected.' % Path(path).name)
                grids.append(Grid(file_id, m.group(1), m.group(2).lower(), cell << (32 - level), size, level))
    except sqlite3.Error as ex:
        raise ReadError('%s can\'t be read: %s' % (Path(path).name, ex))
    return grids, notes


class Tiles:
    """The tiles of one grid, as arrays with north at the top. Empty cells are masked."""

    def __init__(self, path, grid):
        self.path, self.grid = Path(path), grid
        self.con = _open(path)

    def close(self):
        self.con.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _array(self, blob):
        n = self.grid.size
        if len(blob) != 4 + 4 * n * n or int.from_bytes(blob[:4], 'little') != n * n:
            raise ReadError('%s: a tile is not stored as expected.' % self.path.name)
        a = np.frombuffer(blob, '<i4', n * n, 4).reshape(n, n)[::-1]
        return np.ma.masked_equal(a, 0 if self.grid.kind == 'count' else EMPTY)

    def _ask(self, query, *more):
        return self.con.execute(query, (self.grid.file_id, self.grid.level) + more)

    def count(self):
        return self._ask('SELECT COUNT(*) FROM data WHERE fileid=? AND z=?').fetchone()[0]

    def bounds(self):
        """First and last column and row with a value, counted from the south-west; None if there is none."""
        n = self.grid.size
        out = []
        for places, tiles, other in (
                ('SELECT DISTINCT x FROM data WHERE fileid=? AND z=?', 'SELECT data FROM data WHERE fileid=? AND z=? AND x=?', 0),
                ('SELECT DISTINCT y FROM data WHERE fileid=? AND z=?', 'SELECT data FROM data WHERE fileid=? AND z=? AND y=?', 1)):
            values = [r[0] for r in self._ask(places)]
            for order in (sorted(values), sorted(values, reverse=True)):
                hit = None
                for v in order:
                    for (blob,) in self._ask(tiles, v):
                        used = np.flatnonzero((~np.ma.getmaskarray(self._array(blob))[::-1]).any(axis=other))
                        if used.size:
                            i = int(used[0] if len(out) % 2 == 0 else used[-1]) + v * n
                            hit = i if hit is None else (min if len(out) % 2 == 0 else max)(hit, i)
                    if hit is not None:
                        break
                if hit is None:
                    return None
                out.append(hit)
        return out                      # west, east, south, north

    def __iter__(self):
        # first only the places, so that a large grid is never sorted with its data
        for row, x, y in self._ask('SELECT rowid, x, y FROM data WHERE fileid=? AND z=? ORDER BY y DESC, x').fetchall():
            yield x, y, self._array(self.con.execute('SELECT data FROM data WHERE rowid=?', (row,)).fetchone()[0])
