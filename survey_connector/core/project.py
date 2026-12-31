"""Finds out what a NaviModel project (.nmp) consists of."""
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .common import ReadError, lines_of

try:                                    # a build without the terrain database works too
    from . import terrain_db
except ImportError:
    terrain_db = None

KINDS = {
    '.rln': 'route', '.pip': 'tracker', '.dig': 'digitized', '.etr': 'track',
    '.eff': 'pipe', '.5pt': 'five_point', '.rem': 'five_point', '.cdf': 'chart',
    '.db': 'terrain',
}
KIND_NAMES = {
    'route': 'Routes', 'pipe': 'Pipe and seabed flags', 'five_point': '5-point data',
    'tracker': 'Pipe tracker', 'digitized': 'Digitized lines', 'track': 'Vehicle track',
    'chart': 'Chart frames', 'terrain': 'Terrain models',
}
NOT_YET = {'.ptr': 'pipe tracker of newer NaviModel versions'}


@dataclass
class Item:
    kind: str
    path: Path
    rel: str
    used: bool
    ticked: bool
    grid: object = None                 # a terrain model: which grid of the file
    label: str = ''
    info: dict = field(default_factory=dict)


@dataclass
class Project:
    nmp: Path
    name: str
    version: str
    folder: Path
    epsg: int = None
    crs_name: str = ''
    settings: Path = None
    items: list = field(default_factory=list)
    messages: list = field(default_factory=list)


def _find(bases, text):
    parts = [p for p in re.split(r'[\\/]+', text.strip()) if p]
    if not parts:
        return None
    tries = [Path(text.strip())] if re.match(r'^([A-Za-z]:|[\\/]{2})', text.strip()) else []
    tries += [b.joinpath(*parts) for b in bases]
    tries += [b / 'Toppings' / parts[-1] for b in bases]
    for t in tries:
        try:
            if t.is_file():
                return t.resolve()
        except OSError:
            pass
    return None


def read_crs(path):
    for line in lines_of(path):
        m = re.match(r'\s*@EPSG Reference System\s+(\d+)\s*(?:\((.*)\))?', line, re.I)
        if m:
            return int(m.group(1)), (m.group(2) or '').strip()
    return None, ''


def scan(nmp):
    nmp = Path(nmp).resolve()
    try:
        root = ET.parse(nmp).getroot()
    except (ET.ParseError, OSError) as ex:
        raise ReadError('%s can\'t be read as a NaviModel project: %s' % (nmp.name, ex))
    if root.tag.upper() != 'PROJECT':
        raise ReadError('%s is not a NaviModel project.' % nmp.name)
    own = nmp.parent / nmp.stem
    bases = ([own] if own.is_dir() else []) + [nmp.parent]
    p = Project(nmp, nmp.stem, root.get('VERSION', ''), bases[0])

    used = {}                           # file -> details from the .nmp
    for parent in root.iter():
        for e in parent:
            text = (e.text or '').strip()
            if not text or e.tag not in ('File', 'PipFile', 'DBFile', 'Geodesy', 'ProjectSettings'):
                continue
            found = _find(bases, text)
            if found is None:
                p.messages.append('Named in the project, but not found: %s' % text)
            elif e.tag == 'Geodesy':
                p.epsg, p.crs_name = read_crs(found)
            elif e.tag == 'ProjectSettings':
                p.settings = found
            else:
                used[found] = {c.tag: (c.text or '').strip() for c in parent if len(c) == 0}
    if p.epsg is None:
        p.messages.append('The project names no EPSG number. Please choose the coordinate system.')

    files = dict.fromkeys(used)
    for folder, dirs, names in os.walk(p.folder):
        dirs.sort()
        for n in sorted(names):
            files.setdefault(Path(folder, n).resolve())
    for f in files:
        ext = f.suffix.lower()
        try:
            rel = str(f.relative_to(p.folder.resolve()))
        except ValueError:
            rel = f.name
        if ext in NOT_YET:
            p.messages.append('Not read yet (%s): %s' % (NOT_YET[ext], rel))
        kind = KINDS.get(ext)
        if kind is None or (f in used and kind is None):
            if f in used:
                p.messages.append('Used by the project, but of an unknown type: %s' % rel)
            continue
        is_used = f in used
        # Exports are never named in the project; those straight in the export folder are the current ones.
        ticked = is_used or (ext == '.5pt' and len(Path(rel).parts) <= 2)
        if kind != 'terrain':
            p.items.append(Item(kind, f, rel, is_used, ticked, label=rel, info=used.get(f) or {}))
            continue
        if terrain_db is None:
            p.messages.append('This version doesn\'t read terrain databases: %s' % rel)
            continue
        try:
            grids, notes = terrain_db.grids_of(f)
        except ReadError as ex:
            p.messages.append(str(ex))
            continue
        p.messages += notes
        for g in grids:
            p.items.append(Item(kind, f, rel, is_used, is_used and g.kind == 'depth', g,
                                '%s: %s' % (f.name, g.title), used.get(f) or {}))
    order = list(KIND_NAMES)
    p.items.sort(key=lambda i: (order.index(i.kind), not i.used))
    return p
