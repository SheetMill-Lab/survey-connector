"""Makes a small NaviModel-like project with invented values."""
import sqlite3
import struct
from pathlib import Path

NMP = '''<PROJECT VERSION="3.2.0.61"><ProjectSettings>Toppings\\Settings.xml</ProjectSettings><Geodesy>Toppings\\Geodesy.conf</Geodesy>
<CHILDREN><DBSurvey><DBFile>Toppings\\dtm.DB</DBFile></DBSurvey>
<RUNLINE><File>Toppings\\r.rln</File></RUNLINE><RUNLINE><File>Toppings\\gone.rln</File></RUNLINE>
<DigitizedLine><File>Toppings\\d.dig</File><Name>Edge</Name><Type>LeftSeabedOuter</Type><MinKP>0.1</MinKP><MaxKP>0.2</MaxKP></DigitizedLine>
<PipeTrackerManager><PipFile>Toppings\\p.pip</PipFile></PipeTrackerManager>
<Pipe><File>Toppings\\pipe.eff</File></Pipe><Track><File>Toppings\\t.etr</File></Track>
<CHARTSERIES><File>Toppings\\c.cdf</File></CHARTSERIES></CHILDREN></PROJECT>'''
EFF = '''#Eiva Flag Format Version 6
#FlagDist:[0m;-4m;0m] DealtKP:0.001 Diameter:0.2000
#KP(km)  BasedOn Status SSource Burial BSource Pipe_X Pipe_Y Pipe_Z Pipe_U LOut_X LOut_Y LOut_Z LOut_U Cover_X Cover_Y Cover_Z Cover_U
0.001 Pipe_tracker Ok Calc Covered Calc 500001 5900000 21.100 False 500001 5900004 20.4 False 500001 5900000 20.500 False
0.002 Pipe_tracker Ok Calc Covered Calc 500002 5900000 21.200 False 500002 5900004 20.4 False 500002 5900000 20.600 False
0.003 Pipe_tracker NA Calc Covered Calc 500003 5900000 21.300 False 500003 5900004 20.4 True 500003 5900000 20.700 False
0.004 Pipe_tracker Ok Calc Covered Calc 500004 5900000 21.400 False 500004 5900004 20.4 False 500004 5900000 20.800 False
0.005 Pipe_tracker Ok Calc Covered Calc 500005 5900000 21.500 False 500005 5900004 20.4 False 500005 5900000 20.900 False
'''

# cells of the terrain, counted from the origin: (column, row from the south) -> cm
CELLS = {(12500130, 147500010): 2050, (12500131, 147500010): 2060, (12500195, 147500100): 2199, (12500140, 147500063): 0}


def make(folder, name='demo', epsg=True):
    folder = Path(folder)
    top = folder / name / 'Toppings'
    top.mkdir(parents=True)
    (folder / name / 'Export').mkdir()
    nmp = folder / (name + '.nmp')
    nmp.write_text(NMP)
    w = lambda n, t: (top / n).write_text(t, encoding='cp1252')
    w('Geodesy.conf', '@EPSG Reference System 32632 (WGS 84 / UTM zone 32N)\n' if epsg else 'nothing\n')
    w('Settings.xml', '<GenerelSettings><Vessel>Invented Ship</Vessel><Client/></GenerelSettings>')
    w('r.rln', '"Kabel Süd"\n500000.5,5900000.25,0.00000\n500010,5900000,0.01000\n500020,5900010,0.02500\n')
    w('r.rln.z', '20.5\n0\n21.5\n')
    w('d.dig', '#unit=m\n500000 5900001 20.1\n500001 5900002 20.2\n')
    w('p.pip', '2020:05:01:23:59:59.25\t500001.5\t5900000.5\t0.00100\t20.75\t16\n2020:05:02:00:00:00.00\t500002\t5900000\t0.002\t20.8\t17\n')
    w('pipe.eff', EFF)
    w('t.etr', '#DAY-MONTH-YEAR HOUR:MIN:SEC.AAA EASTING NORTHING DEPTH ROLL PITCH HEADING TIDE\n'
               '01-05-20 10:00:00.500 500000 5900000 20.0 NaN 1.5 NaN 0.3\n01-05-20 10:00:01.500 500001 5900001 20.1 NaN NaN NaN NaN\n')
    w('c.cdf', '#name east north angle width height\nMy Chart 1 500000 5900000 90 100 20\n')
    (folder / name / 'Export' / 'x.5PT').write_text(
        '01.05.2020;100000.50;500001;5900000;0.00100;20.50;C;20.6;-0.1;20.7;0.1;20.4;-4.0;20.3;4.0;0.50; ;\n'
        '01.05.2020;100001.50;500002;5900000;0.00200;20.60;p;20.6;-0.1;20.7;0.1;20.4;-4.0;20.3;4.0;0.00;look here;\n')
    terrain(top / 'dtm.DB')
    return nmp


def terrain(path, size=64, rev='6', names=('depth.map', 'count.map', 'min.map', 'max.map', 'Trench depth.map', 'odd.map')):
    con = sqlite3.connect(path)
    con.execute('PRAGMA encoding="UTF-16"')
    con.executescript('CREATE TABLE filenames(id INTEGER PRIMARY KEY,name);CREATE TABLE data(x int,y int,z int,fileid int,data blob);'
                      'CREATE TABLE Settings(x int,y int,z int,key text,value text);')
    con.executemany('INSERT INTO Settings VALUES(0,0,-1,?,?)', [('cellSize', '25'), ('mapSize', str(size)), ('filerev', rev)])
    for i, n in enumerate(names, 1):
        con.execute('INSERT INTO filenames VALUES(?,?)', (i, n))
        count = n == 'count.map'
        tiles = {}
        for (c, r), v in CELLS.items():
            t = tiles.setdefault((c // size, r // size), [0 if count else -2147483648] * size * size)
            t[(r % size) * size + c % size] = 7 if count else v
        for (x, y), t in tiles.items():
            con.execute('INSERT INTO data VALUES(?,?,32,?,?)', (x, y, i, struct.pack('<i%di' % (size * size), size * size, *t)))
            con.execute('INSERT INTO data VALUES(?,?,31,?,?)', (x // 2, y // 2, i, b'coarser level, never read'))
    con.commit()
    con.close()
