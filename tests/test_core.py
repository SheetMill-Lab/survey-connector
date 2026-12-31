import hashlib
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / 'survey_connector'), str(HERE)]
from osgeo import gdal, ogr
import sample
from core import convert, project
from core.common import Cancelled, ReadError, read_xml

gdal.UseExceptions(), ogr.UseExceptions()       # as another plugin may have set it


def state(folder):
    return {str(p): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns) for p in Path(folder).rglob('*') if p.is_file()}


class Core(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix='sc_'))
        self.nmp = sample.make(self.dir / 'in')
        self.p = project.scan(self.nmp)

    def tearDown(self):
        shutil.rmtree(self.dir)

    def run_it(self, items=None, wkt='EPSG:32632', **o):
        self.out = self.dir / 'out'
        r = convert.run(self.p, items or [i for i in self.p.items if i.ticked], self.out, wkt, convert.Options(**o))
        return r

    def rows(self, layer):
        ds = ogr.Open(str(self.out / 'demo.gpkg'))
        lay = ds.GetLayerByName(layer)
        return [(dict(f.items()), f.GetGeometryRef().ExportToIsoWkt() if f.GetGeometryRef() else None) for f in lay]

    def test_scan(self):
        self.assertEqual((self.p.epsg, self.p.version), (32632, '3.2.0.61'))
        self.assertTrue(any('gone.rln' in m for m in self.p.messages))
        self.assertTrue(any('odd.map' in m for m in self.p.messages))
        grids = [(i.grid.surface, i.grid.kind, i.ticked) for i in self.p.items if i.kind == 'terrain']
        self.assertEqual(grids, [('', 'depth', True), ('', 'count', False), ('', 'min', False), ('', 'max', False), ('Trench', 'depth', True)])

    def test_original_untouched(self):
        before = state(self.dir / 'in')
        self.run_it(self.p.items, keep_settings=True)
        self.assertEqual(before, state(self.dir / 'in'))
        self.assertFalse([p for p in self.out.iterdir() if '.part' in p.name])

    def test_depths_negative_everywhere(self):
        self.run_it()
        self.assertEqual(self.rows('routes')[0][1], 'LINESTRING ZM (500000.5 5900000.25 -20.5 0,500010 5900000 0 0.01,500020 5900010 -21.5 0.025)')
        self.assertEqual([r[0]['depth'] for r in self.rows('route_points')], [-20.5, 0.0, -21.5])
        self.assertEqual(self.rows('routes')[0][0]['name'], 'Kabel Süd')
        self.assertEqual(self.rows('pipe_tracker')[0][1], 'POINT Z (500001.5 5900000.5 -20.75)')
        self.assertEqual(self.rows('digitized_lines')[0][1], 'LINESTRING Z (500000 5900001 -20.1,500001 5900002 -20.2)')
        self.assertEqual(self.rows('track_points')[0][0]['depth'], -20.0)
        five = self.rows('five_point')
        self.assertEqual([five[0][0][k] for k in ('cover_z', 'left_inner_z', 'right_inner_z', 'left_outer_z', 'right_outer_z')],
                         [-20.5, -20.6, -20.7, -20.4, -20.3])
        self.assertEqual((five[0][0]['left_outer_dist'], five[0][0]['right_outer_dist'], five[0][0]['burial_m']), (-4.0, 4.0, 0.5))
        pipe = self.rows('pipe_points')
        self.assertEqual((pipe[0][0]['pipe_centre_z'], pipe[0][0]['lout_z'], pipe[0][0]['cover_z']), (-21.1, -20.4, -20.5))
        for name in ('pipe', 'seabed_flags'):
            self.assertTrue(all(float(v.split()[2]) < 0 for _, g in self.rows(name) for v in g[g.index('(') + 1:-1].split(',')))

    def test_depths_positive(self):
        self.run_it(depths_negative=False)
        self.assertEqual([r[0]['depth'] for r in self.rows('route_points')], [20.5, 0.0, 21.5])
        self.assertEqual(self.rows('pipe_points')[0][0]['cover_z'], 20.5)
        self.assertEqual(self.rows('pipe_points')[0][0]['burial_m'], 0.5)
        self.assertAlmostEqual(self.cell(self.tif('_dtm_depth'), 12500130, 147500010), 20.5, 4)

    def test_burial_only_where_measured(self):
        self.run_it()
        self.assertEqual([r[0]['burial_m'] for r in self.rows('pipe_points')], [0.5, 0.5, None, 0.5, 0.5])
        self.assertEqual([r[0]['burial_m'] for r in self.rows('five_point')], [0.5, None])
        self.assertEqual(self.rows('five_point')[1][0]['remark'], 'look here')

    def test_unknown_point_breaks_flag(self):
        self.run_it()
        flags = [(r[0]['flag'], r[0]['kp_from'], r[0]['kp_to']) for r in self.rows('seabed_flags')]
        self.assertEqual(flags, [('left outer', 0.001, 0.002), ('left outer', 0.004, 0.005), ('cover', 0.001, 0.005)])

    def test_times(self):
        self.run_it(utc_offset=1.0)
        self.assertIn('2020/05/01 22:59:59.25', self.rows('pipe_tracker')[0][0]['time'])
        self.assertIn('2020/05/01 09:00:00.5', self.rows('track_points')[0][0]['time'])
        self.assertIn('2020/05/01 09:00:00.5', self.rows('five_point')[0][0]['time'])
        self.assertIsNone(self.rows('track_points')[0][0]['roll'])

    def test_chart_frame(self):
        self.run_it()
        values, g = self.rows('chart_frames')[0]
        self.assertEqual(values['name'], 'My Chart 1')
        g = ogr.CreateGeometryFromWkt(g)
        self.assertEqual([round(v, 6) for v in g.GetEnvelope()], [499990, 500010, 5899950, 5900050])     # turned by 90 degrees

    def tif(self, end):
        return next(p for p in self.out.iterdir() if p.name.endswith(end + '.tif'))

    def cell(self, path, c, r):
        ds = gdal.Open(str(path))
        x0, dx, _, y0, _, dy = ds.GetGeoTransform()
        col, row = int(((c + .5) * .25 - x0) / dx), int(((r + .5) * .25 - y0) / dy)
        return float(ds.ReadAsArray(col, row, 1, 1)[0][0])

    def test_terrain(self):
        self.run_it(self.p.items)
        for end, sign in (('_dtm_depth', -1), ('_dtm_shallowest', -1), ('_Trench_depth', -1)):
            for (c, r), v in sample.CELLS.items():
                self.assertAlmostEqual(self.cell(self.tif(end), c, r), sign * v / 100, 4)
            ds = gdal.Open(str(self.tif(end)))
            a = ds.ReadAsArray()
            self.assertEqual(a.shape, (91, 66))
            self.assertEqual(int((a != -9999).sum()), len(sample.CELLS))
            self.assertEqual(ds.GetRasterBand(1).GetNoDataValue(), -9999)
            self.assertIn('32632', ds.GetProjection())
        self.assertEqual(self.cell(self.tif('_soundings'), 12500140, 147500063), 7)

    def test_settings_only_when_wanted(self):
        self.run_it()
        self.assertNotIn(b'Invented Ship', (self.out / 'demo.gpkg').read_bytes())
        self.run_it(keep_settings=True)
        self.assertIn('Invented Ship', [r[0]['value'] for r in self.rows('project_settings')])

    def test_bad_file_is_left_out_whole(self):
        eff = self.dir / 'in/demo/Toppings/pipe.eff'
        eff.write_text(eff.read_text() + '0.006 broken row\n')
        pip = self.dir / 'in/demo/Toppings/p.pip'
        pip.write_text(pip.read_text() + '2020:05:02:00:00:01.00\tabc\t5\t0\t0\t0\n')
        r = self.run_it()
        self.assertEqual(len([m for m in r.messages if m.startswith('Left out')]), 2)
        layers = {m.layer for m in r.made}
        self.assertTrue({'routes', 'five_point', 'track'} <= layers)
        self.assertFalse({'pipe', 'pipe_points', 'pipe_tracker'} & layers)

    def test_other_versions_are_refused(self):
        eff = self.dir / 'in/demo/Toppings/pipe.eff'
        eff.write_text(eff.read_text().replace('Version 6', 'Version 7'))
        r = self.run_it()
        self.assertTrue(any('version 7' in m for m in r.messages))

    def test_stop_leaves_nothing(self):
        self.out = self.dir / 'out'
        n = [0]

        def cancelled():
            n[0] += 1
            return n[0] > 6
        with self.assertRaises(Cancelled):
            convert.run(self.p, self.p.items, self.out, 'EPSG:32632', convert.Options(), cancelled=cancelled)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_open_result_is_kept(self):
        self.run_it()
        old = (self.out / 'demo.gpkg').read_bytes()
        with open(self.out / 'demo.gpkg', 'rb'):
            with self.assertRaises(ReadError):
                self.run_it()
        self.assertEqual(old, (self.out / 'demo.gpkg').read_bytes())
        self.assertFalse([p for p in self.out.iterdir() if '.part' in p.name])

    def test_database_in_use(self):
        (self.dir / 'in/demo/Toppings/dtm.DB-wal').write_bytes(b'x')
        p = project.scan(self.nmp)
        self.assertFalse([i for i in p.items if i.kind == 'terrain'])
        self.assertTrue(any('open in NaviModel' in m for m in p.messages))

    def test_no_crs(self):
        p = project.scan(sample.make(self.dir / 'in2', epsg=False))
        self.assertIsNone(p.epsg)
        self.assertTrue(any('EPSG' in m for m in p.messages))

    def test_not_a_project(self):
        bad = self.dir / 'bad.nmp'
        for text in ('hello', '<OTHER/>'):
            bad.write_text(text)
            with self.assertRaises(ReadError):
                project.scan(bad)

    def test_xml_with_entities_is_refused(self):
        bad = self.dir / 'bad.nmp'
        for text in ('<!DOCTYPE a [<!ENTITY x "xxxxxxxx"><!ENTITY y "&x;&x;">]><PROJECT><File>&y;</File></PROJECT>',
                     '<!DOCTYPE a [<!ENTITY x SYSTEM "file:///c:/windows/win.ini">]><PROJECT><File>&x;</File></PROJECT>',
                     '<!DOCTYPE PROJECT SYSTEM "http://127.0.0.1/a.dtd"><PROJECT/>'):
            bad.write_text(text)
            with self.assertRaisesRegex(ReadError, 'not allowed'):
                project.scan(bad)

    def test_xml_as_written(self):
        text = ('<A V="1&amp;2"><!-- note --><B>one &lt; <!-- in --> two</B><C/><D>first<E>deep</E>after</D><F><![CDATA[<raw>]]></F>'
                '<G>\u017b\u00f3\u0142</G></A>')
        for data in (text, text.encode('utf-8'), text.encode('utf-16'), b'<?xml version="1.0" encoding="windows-1250"?>' + text.encode('cp1250')):
            root = read_xml(data)
            self.assertEqual(root.attrs, {'V': '1&2'})
            self.assertEqual([(n.tag, n.text) for n in root.everything()],
                             [('A', ''), ('B', 'one <  two'), ('C', ''), ('D', 'first'), ('E', 'deep'), ('F', '<raw>'),
                              ('G', '\u017b\u00f3\u0142')])
        for data in ('', 'hello', '<A><B></A>', '<A/><B/>'):
            with self.assertRaises(ReadError):
                read_xml(data)


if __name__ == '__main__':
    unittest.main()
