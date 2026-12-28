"""EXPERIMENTAL: nucleus-guided cells (sg_cell_methods.py) vs Cellpose masks on EXAMPLE; read-only.

    .venv\Scripts\python.exe tools\cell_seg_eval.py
"""
import sys
from pathlib import Path
import numpy as np, tifffile as tif
ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT)]
import sg_v4, sg_cell_methods as cm

def match(a, b):
    """cells of a vs cells of b: IoU of best partner; merges = a-cell covering >=2 b-cells (>=30% each)."""
    ia, ib = a.ravel(), b.ravel()
    na, nb = a.max() + 1, b.max() + 1
    inter = np.bincount(ia * nb + ib, minlength=na * nb).reshape(na, nb)
    sa, sb = np.bincount(ia, minlength=na), np.bincount(ib, minlength=nb)
    ious = []; merged = 0
    for i in range(1, na):
        if sa[i] == 0: continue
        row = inter[i, 1:]; j = row.argmax() + 1
        ious.append(row[j - 1] / (sa[i] + sb[j] - row[j - 1]))
        merged += int(np.sum(row >= 0.3 * sb[1:].clip(1)) >= 2)
    return np.array(ious), merged

s = sg_v4.Settings(engine='Legacy Python', prominence=30, threshold=45)
for p in sg_v4.scan(ROOT / 'EXAMPLE')[0]:
    raw = tif.imread(p.signal); nuc, sig = raw[0], raw[1]
    a, m, sx, sy = sg_v4.load(p, s)
    lab, nl = cm.cells(sig, nuc, return_nuclei=True)
    iou_cp, _ = match(m, lab); iou_me, _ = match(lab, m)
    # nuclei (ours) per Cellpose cell: 0 or >=2 flags a possible Cellpose error
    per = [len(set(np.unique(nl[(m == c) & (nl > 0)])) ) for c in range(1, m.max() + 1) if (m == c).any()]
    res = {}
    for name, mask in (('Cellpose', m), ('Nuclei', lab)):
        d = sg_v4.compute(a, mask, sx, sy, s, p.signal.name)
        rows = d['results'][0][0]
        res[name] = (len(rows), np.mean([r[2] for r in rows]), np.mean([r[3] for r in rows]) * 100)
    print(f"{p.signal.name}: Cellpose cells found by Nuclei (IoU>0.5) {np.mean(iou_cp > .5):.0%}, median IoU {np.median(iou_cp):.2f} | "
          f"Nuclei cells matching Cellpose {np.mean(iou_me > .5):.0%} | Cellpose cells with 0 / >=2 of our nuclei: {per.count(0)} / {sum(x >= 2 for x in per)}")
    for k, (n, g, pct) in res.items():
        print(f"     {k:8s} cells {n:3d}  granules/cell {g:5.1f}  % cells with SG {pct:5.1f}")
