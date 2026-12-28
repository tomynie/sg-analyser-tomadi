"""EXPERIMENTAL half-max granule area in a batch (Settings.half_max, off by default).

Definition: docs/HALF_MAX_DEFINITION.md (sg_area_methods.half_max with floor='clip').
Adds Half_max_EXPERIMENTAL.xlsx and one control image per image; changes no other output.
"""
from pathlib import Path
import numpy as np
import xlsxwriter
from PIL import Image
from skimage.segmentation import find_boundaries
import sg_area_methods as am

WORKBOOK = 'Half_max_EXPERIMENTAL.xlsx'
FULL, LIMITED = 'Estimated half-max area', 'Half-max limited by area threshold'
GRANULE_HEADER = ['Image', 'Cell ID', 'X (px)', 'Y (px)', 'Raw intensity', 'Threshold-rule area (µm²)',
                  'Threshold-rule status', 'Half-max area (µm²)', 'Half-max status', 'Local level (median 17×17)',
                  'Peak height (smoothed)', 'Contour level']
IMAGE_HEADER = ['Image', 'Condition', 'Experiment', 'Granules', 'Half-max measured', FULL, LIMITED,
                'Mean half-max area, all measured (µm²)', 'Median half-max area, all measured (µm²)',
                f'Mean area, "{FULL}" only (µm²)', 'Mean threshold-rule area (µm²)']


def measure(d, granules, s, sx, sy):
    """granules: the application's granule rows [image, cell, x, y, intensity, area, status] (accepted cells).
    Returns (rows, regions): one row per granule (GRANULE_HEADER) and a label image of the measured contours."""
    sig = d['corrected'] if s.corrected_area else d['a']
    peaks = np.array([(g[3], g[2]) for g in granules], int).reshape(-1, 2)
    regions = np.zeros(sig.shape, np.int32); info = {}
    res = am.half_max(sig, d['m'], s.threshold, peaks, floor='clip', regions=regions, info=info) if len(peaks) else {}
    rows = []
    for k, g in enumerate(granules):
        px, status = res[k]; i = info.get(k, {})
        rows.append([g[0], g[1], g[2], g[3], g[4], g[5], g[6], None if px is None else float(px * sx * sy), status,
                     i.get('background'), i.get('peak'), i.get('level')])
    statuses = np.array([''] + [r[8] for r in rows], object)
    return rows, (regions, statuses)


def control_image(d, regions):
    """Original signal (grey), half-max contours: green = full half-max, magenta = limited by the threshold."""
    labels, statuses = regions
    a = d['a']; rgb = np.repeat(a[..., None], 3, axis=2).astype(np.uint8)
    edge = find_boundaries(labels, connectivity=2, mode='inner') & (labels > 0)
    limited = statuses[labels] == LIMITED
    rgb[edge & ~limited] = [35, 220, 105]; rgb[edge & limited] = [235, 95, 220]
    rgb[find_boundaries(d['m'], connectivity=1, mode='inner') & (d['m'] > 0)] = [30, 165, 255]
    return Image.fromarray(rgb).resize((a.shape[1] * 2, a.shape[0] * 2), Image.Resampling.NEAREST)


def summary(rows, used):
    by = {}
    for r in rows:
        by.setdefault(r[0], []).append(r)
    out = []
    for name, rr in by.items():
        hm = [r[7] for r in rr if r[7] is not None]; full = [r[7] for r in rr if r[8] == FULL]
        thr = [r[5] for r in rr if r[5] is not None]
        cond, expid = used.get(name, ('', ''))
        out.append([name, cond, expid, len(rr), len(hm), len(full), sum(r[8] == LIMITED for r in rr),
                    float(np.mean(hm)) if hm else None, float(np.median(hm)) if hm else None,
                    float(np.mean(full)) if full else None, float(np.mean(thr)) if thr else None])
    return out


def export(out, rows, used, settings):
    path = Path(out) / WORKBOOK
    if len(rows) >= 1048576:                       # never truncate silently (P0.3)
        raise ValueError(f'{WORKBOOK}: {len(rows)} granules exceed the Excel row limit')
    with xlsxwriter.Workbook(str(path), {'nan_inf_to_errors': True}) as w:
        bold = w.add_format({'bold': True}); warn = w.add_format({'bold': True, 'font_color': '#B00020'})
        wrap = w.add_format({'text_wrap': True, 'valign': 'top'})
        rd = w.add_worksheet('Read me'); rd.set_column(0, 0, 120)
        text = [('EXPERIMENTAL MEASURE: HALF-MAX GRANULE AREA', warn),
                ('Not validated yet. Not used by any other sheet, statistic or Prism file of this run.', warn),
                ('Definition (docs/HALF_MAX_DEFINITION.md): each counted granule is outlined at half height between its peak '
                 'and the local level around it (median over 17 x 17 pixels), inside its own basin and cell, but never below '
                 'the area threshold. When half height is below the threshold, the granule is measured with the threshold rule '
                 f'and its status is "{LIMITED}".', wrap),
                (f'Brightness-independent areas are only those with status "{FULL}". Areas "{LIMITED}" depend on brightness '
                 'as the threshold rule does. Compare conditions with both columns of the Images sheet, never one alone.', wrap),
                ('Control images: Control_images/*_Half-max_EXPERIMENTAL.png (green = full half-max, magenta = limited by threshold, '
                 'blue = Cellpose outlines).', wrap),
                (f'Run ID: {settings.get("Run ID")} | Version: {settings.get("Version")} | Engine: {settings.get("Engine")} | '
                 f'Area threshold: {settings.get("threshold")}', None)]
        for i, (t, f) in enumerate(text):
            rd.write(i, 0, t, f)
        for name, header, data in (('Images', IMAGE_HEADER, summary(rows, used)), ('Granules', GRANULE_HEADER, rows)):
            sh = w.add_worksheet(name); sh.write_row(0, 0, header, bold); sh.freeze_panes(1, 0)
            sh.set_column(0, 0, 34); sh.set_column(1, len(header), 16)
            for i, r in enumerate(data, 1):
                for j, v in enumerate(r):
                    if v is None:
                        sh.write_blank(i, j, None)
                    else:
                        sh.write(i, j, v)
    return path
