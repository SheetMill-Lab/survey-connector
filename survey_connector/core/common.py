"""Small helpers used by all readers."""
import math
from datetime import datetime, timedelta
from xml.parsers import expat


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


class Node(list):
    """One element of an XML file; the list holds its children. `text` is what stands before the first child."""

    def __init__(self, tag, attrs):
        super().__init__()
        self.tag, self.attrs, self.text = tag, attrs, ''

    def everything(self):
        """This element and all below it, in the order of the file."""
        waiting = [self]
        while waiting:
            node = waiting.pop()
            yield node
            waiting.extend(reversed(node))


def read_xml(data):
    """The root of an XML file. A file that defines a document type or entities is refused: no survey file needs them, and a small
    manipulated file could use them to fill the memory or to name other files."""
    parser = expat.ParserCreate()
    root, open_ = [], []

    def start(tag, attrs):
        node = Node(tag, attrs)
        (open_[-1] if open_ else root).append(node)
        open_.append(node)

    def words(text):
        if not open_[-1]:
            open_[-1].text += text

    def refuse(*_):
        raise ReadError('it defines a document type or entities, which is not allowed')

    parser.buffer_text = True
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _: open_.pop()
    parser.CharacterDataHandler = words
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = parser.ExternalEntityRefHandler = refuse
    try:
        parser.Parse(data, True)
    except (expat.ExpatError, ValueError, LookupError) as ex:
        raise ReadError(str(ex))
    return root[0]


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
