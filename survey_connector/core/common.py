"""Small helpers used by all readers."""
import math
from datetime import datetime, timedelta


class ReadError(Exception):
    """A file that can't be read; the text is shown to the user."""


class Cancelled(Exception):
    pass


def lines_of(path):
    with open(path, 'rb') as f:
        raw = f.read()
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
        text = raw.decode('utf-16')
    else:
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = raw.decode('cp1252', 'replace')
    return text.splitlines()


def number(text):
    """A number, or None where the file has no value."""
    text = text.strip()
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def needed(text, path, line_no):
    value = number(text)
    if value is None:
        raise ReadError('%s, line %d: "%s" is not a number' % (path.name, line_no, text.strip()[:30]))
    return value


def moment(text, form, hours):
    """A time of the file, turned into UTC. `hours` is how far the times are ahead of UTC."""
    try:
        return datetime.strptime(text, form) - timedelta(hours=hours)
    except ValueError:
        return None
