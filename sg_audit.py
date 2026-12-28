"""Maxima audit of the current image (shared by the classic and the PySide6 interfaces, V10).

export(): the exact 8-bit signal analysed + every maximum with its decision, to redo the detection in Fiji.
compare(): a Fiji 'Find Maxima > List' table against the raw maxima of the application (exact pixel match).
Moved out of sg_v4.gui() without change, so both interfaces give the same files and the same verdict.
"""
import csv
from dataclasses import asdict
from pathlib import Path

import tifffile as tif

NOTE = ('Raw maxima = full-image engine output before optional filters, cell assignment and edits. Raw maxima view shows '
        'these points. Fiji comparison: open the exported exact 8-bit TIFF, reset threshold and ROI, match prominence, '
        'strict and edge settings, then Find Maxima → List. Compare X/Y coordinates (zero-based).')


def summary(snapshot):
    return '\n'.join(f'{k}: {v}' for k, v in sorted(snapshot['audit_counts'].items())) + '\n\n' + NOTE


def export(folder, snapshot, settings, rid):
    import xlsxwriter
    path = Path(folder) / ('Fiji_Audit_' + rid)
    path.mkdir()
    tif.imwrite(path / (rid + '_exact_signal.tif'), snapshot['a'], imagej=True, metadata={'unit': 'pixel'})
    with xlsxwriter.Workbook(str(path / (rid + '_Maxima_audit.xlsx'))) as book:
        sh = book.add_worksheet('Coordinates')
        sh.write_row(0, 0, ['Image', 'X (px)', 'Y (px)', 'Cell ID', 'Raw intensity', 'Source', 'Decision'])
        sh.freeze_panes(1, 0)
        for i, row in enumerate(snapshot['audit_rows'], 1):
            sh.write_row(i, 0, row)
        sh.set_column(0, 0, 45)
        sh.set_column(1, 5, 16)
        sh.set_column(6, 6, 36)
        st = book.add_worksheet('Settings')
        st.write_row(0, 0, ['Parameter', 'Value'])
        for i, (k, val) in enumerate(asdict(settings).items(), 1):
            st.write_row(i, 0, [k, str(val)])
        st.set_column(0, 0, 28)
        st.set_column(1, 1, 80)
    return path


def read_fiji_list(path, shape):
    """(y, x) points of a Fiji Find Maxima List saved as CSV/TSV. Raises ValueError on anything doubtful."""
    with open(path, encoding='utf-8-sig', newline='') as h:
        sample = h.read(4096)
        h.seek(0)
        dialect = csv.Sniffer().sniff(sample, delimiters=',;\t')
        reader = csv.DictReader(h, dialect=dialect)
        headers = {k.strip().casefold(): k for k in reader.fieldnames or []}
        if not {'x', 'y'} <= set(headers):
            raise ValueError('Expected columns X and Y from Fiji Find Maxima → List.')
        pts = []
        for row in reader:
            if not row.get(headers['x'], '').strip():
                continue
            x, y = float(row[headers['x']]), float(row[headers['y']])
            if not x.is_integer() or not y.is_integer() or not (0 <= x < shape[1] and 0 <= y < shape[0]):
                raise ValueError('Coordinates must be integer pixels inside the exact exported image.')
            pts.append((int(y), int(x)))
    return pts


def compare(path, snapshot):
    """Returns (text, only_fiji, only_app)."""
    pts = read_fiji_list(path, snapshot['a'].shape)
    fiji = set(pts)
    native = set(map(tuple, snapshot['raw_peaks'].tolist()))
    only_fiji, only_app = fiji - native, native - fiji
    text = (f'Fiji list: {len(pts)} rows, {len(fiji)} unique points\nNative raw: {len(native)}\n'
            f'Exact shared coordinates: {len(fiji & native)}\nOnly Fiji: {len(only_fiji)}\nOnly application: {len(only_app)}\n')
    text += ('Exact raw coordinate match.' if not only_fiji and not only_app else
             'Raw difference: check exact TIFF, ImageJ version, prominence, ROI, threshold and strict/edge options.')
    return text, only_fiji, only_app


def save_comparison(dest, rid, text, only_fiji, only_app, m):
    import xlsxwriter
    path = Path(dest) / (rid + '_Fiji_coordinate_comparison.xlsx')
    with xlsxwriter.Workbook(str(path)) as wb:
        sh = wb.add_worksheet('Differences')
        sh.write_row(0, 0, ['Source', 'X (px)', 'Y (px)', 'Cell ID'])
        rows = [('Only Fiji', p) for p in sorted(only_fiji)] + [('Only application', p) for p in sorted(only_app)]
        for i, (label, (y, x)) in enumerate(rows, 1):
            sh.write_row(i, 0, [label, x, y, int(m[y, x])])
        sh.set_column(0, 3, 22)
        ss = wb.add_worksheet('Summary')
        ss.write(0, 0, text)
        ss.set_column(0, 0, 110)
    return path
