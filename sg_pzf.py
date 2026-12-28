"""Lab Prism template (V10.3): the lab's own Prism file, with Tomadi's values put in its data tables.

The lab file (templates/lab_prism_template.pzfx, a copy of "11.09.26 Heat Shock.pzfx") already holds the two
data tables, the lab analyses (mixed-effects + Dunnett) and the two graphs. Prism links them to the data tables,
so once the values are replaced, Prism redraws the graphs and recomputes the analyses from the new values.

Prism 8 binary format (read from the lab file, nothing guessed beyond what it shows):
  * "PCFFGRA4" then nested chunks: tag (uint16) + length (uint32) + payload. A tag with bit 0x8000 opens a
    container (its payload is a fixed header), closed later by the 2-byte tag (tag & 0x3fff) | 0x4000;
  * no file-wide offsets: a chunk can grow or shrink, only its own length changes;
  * data table = container 0x8008 with a name chunk 0x0009 and one container 0x800f per column;
  * column: header (15 int32, the last two = number of values), name 0x0009, values 0x0010
    (2 bytes + count + 12 bytes per value: 1, format, float32), rows 0x00f3 (4 uint32 + 16 bytes per row),
    name again in 0x00d5 and its length in 0x008f.
Only the values (and the column names) are changed: every analysis and graph chunk is copied byte for byte.
"""
import struct
from pathlib import Path

MAGIC = b'PCFFGRA4'
TEMPLATE = Path(__file__).resolve().parent / 'templates' / 'lab_prism_template.pzfx'
ROW = bytes.fromhex('00000000010000000000000000000000')      # every row of the lab file


class Chunk:
    __slots__ = ('tag', 'payload', 'children', 'closed')

    def __init__(self, tag, payload, children=None, closed=False):
        self.tag, self.payload, self.children, self.closed = tag, payload, children, closed

    def find(self, tag):
        return [c for c in self.children or () if c.tag == tag]


def parse(data):
    """bytes -> root Chunk (lossless: serialize(parse(b)) == b)."""
    if data[:8] != MAGIC:
        raise ValueError('Not a Prism binary file (PCFFGRA4).')
    root = Chunk(None, b'', [], False)
    stack, o = [root], 8
    while o < len(data):
        tag = struct.unpack_from('<H', data, o)[0]
        if tag & 0x4000 and not tag & 0x8000:                  # end of a container
            want = (tag & 0x3fff) | 0x8000
            while stack[-1].tag != want:                        # containers never closed are plain chunks
                if len(stack) == 1:
                    raise ValueError(f'Unexpected end tag {tag:#x} at byte {o}.')
                lone = stack.pop()
                stack[-1].children.extend(lone.children)
                lone.children = []
            stack.pop().closed = True
            o += 2
            continue
        ln = struct.unpack_from('<I', data, o + 2)[0]
        if o + 6 + ln > len(data):
            raise ValueError(f'Chunk {tag:#x} at byte {o} runs past the end of the file.')
        c = Chunk(tag, data[o + 6:o + 6 + ln], [] if tag & 0x8000 else None)
        stack[-1].children.append(c)
        if tag & 0x8000:
            stack.append(c)
        o += 6 + ln
    while len(stack) > 1:                                       # e.g. the last chunk of the file (0x8003)
        lone = stack.pop()
        stack[-1].children.extend(lone.children)
        lone.children = []
    return root


def serialize(root):
    out = [MAGIC]

    def emit(c):
        out.append(struct.pack('<HI', c.tag, len(c.payload)) + c.payload)
        for k in c.children or ():
            emit(k)
        if c.closed:
            out.append(struct.pack('<H', (c.tag & 0x3fff) | 0x4000))
    for c in root.children:
        emit(c)
    return b''.join(out)


def _name(c):
    n = c.find(0x0009)
    return n[0].payload.split(b'\0')[0].decode('latin-1') if n else None


def walk(c):
    yield c
    for k in c.children or ():
        yield from walk(k)


def data_tables(root):
    """{table name: [column chunks]} for the data tables (container 0x8008 whose columns hold values)."""
    out = {}
    for t in walk(root):
        if t.tag == 0x8008 and _name(t) and not _name(t).startswith(('Mixed-effects', 'Project info')):
            cols = t.find(0x800f)
            if cols:
                out[_name(t)] = cols
    return out


def column_values(col):
    d = col.find(0x0010)[0].payload
    n = struct.unpack_from('<I', d, 2)[0]
    return [struct.unpack_from('<IIf', d, 6 + 12 * i)[2] for i in range(n)]


def read_tables(data):
    """{table: {column name: values}} (to check a file without Prism)."""
    return {t: {_name(c).rstrip(): column_values(c) for c in cols} for t, cols in data_tables(parse(data)).items()}


def set_column(col, name, values):
    n = len(values)
    head = list(struct.unpack('<15i', col.payload))
    head[13] = head[14] = n
    col.payload = struct.pack('<15i', *head)
    data = col.find(0x0010)[0]
    old = struct.unpack_from('<I', data.payload, 2)[0]
    fmt = [struct.unpack_from('<I', data.payload, 10 + 12 * i)[0] for i in range(old)]     # display format of each row
    data.payload = data.payload[:2] + struct.pack('<I', n) + b''.join(
        struct.pack('<IIf', 1, fmt[i] if i < old else 0, v) for i, v in enumerate(values))
    rows = col.find(0x00f3)[0]
    rows.payload = rows.payload[:12] + struct.pack('<I', n) + ROW * n
    if name is not None and name != _name(col):
        raw = name.encode('latin-1', 'replace')
        col.find(0x0009)[0].payload = raw + b'\0'
        d5 = col.find(0x00d5)[0]
        d5.payload = struct.pack('<I', len(raw) + 4) + raw + b'\0' + bytes([len(raw) & 0xff]) + d5.payload[-2:]
        f8 = col.find(0x008f)[0]
        f8.payload = f8.payload[:20] + struct.pack('<I', len(raw) + 4) + f8.payload[24:]


def fill(template, tables):
    """template bytes + {table: {condition: values}} -> bytes. Each table must exist in the template with the same
    number of columns; values with no finite number are left out. Raises ValueError otherwise."""
    root = parse(template)
    have = data_tables(root)
    for table, cols in tables.items():
        if table not in have:
            raise ValueError(f'The lab Prism file has no table "{table}".')
        if len(cols) != len(have[table]):
            raise ValueError(f'"{table}": {len(cols)} condition(s), the lab Prism file has {len(have[table])} columns '
                             f'({", ".join(_name(c).rstrip() for c in have[table])}).')
        for col, (cond, values) in zip(have[table], cols.items()):
            keep = [float(v) for v in values if v is not None and v == v and abs(v) != float('inf')]
            set_column(col, cond, keep)
    return serialize(root)


def columns(template=TEMPLATE):
    """Column names of the template's tables, or None if there is no template."""
    try:
        return {t: [_name(c).rstrip() for c in cols] for t, cols in data_tables(parse(Path(template).read_bytes())).items()}
    except (OSError, ValueError):
        return None


def write(path, tables, template=TEMPLATE):
    """Writes the lab Prism file with Tomadi's values. Returns None, or the reason it was not written."""
    try:
        data = Path(template).read_bytes()
    except OSError:
        return 'lab Prism template missing'
    try:
        out = fill(data, tables)
    except ValueError as e:
        return str(e)
    Path(path).write_bytes(out)
    return None
