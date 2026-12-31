"""Makes the ZIP that QGIS installs.  python tools/make_zip.py [--without-db]

--without-db leaves out the reader of the terrain databases; everything else works as before.
"""
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
without = '--without-db' in sys.argv
version = re.search(r'^version=(.+)$', (ROOT / 'survey_connector/metadata.txt').read_text(encoding='utf-8'), re.M).group(1).strip()
(ROOT / 'dist').mkdir(exist_ok=True)
target = ROOT / 'dist' / ('survey_connector-%s%s.zip' % (version, '-without-db' if without else ''))
with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as z:
    for f in sorted((ROOT / 'survey_connector').rglob('*')):
        if f.is_file() and '__pycache__' not in f.parts and not (without and f.name == 'terrain_db.py'):
            z.write(f, f.relative_to(ROOT).as_posix())
print(target)
