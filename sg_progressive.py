"""Optional threshold-ladder split. No change to detection or reference count.
Only split a component if all of its detected peaks survive at a level at
which each belongs to a distinct connected component. Grow the resulting
cores back inside the original support using intensity watershed.
The core and grown areas are estimates, not ground-truth individual sizes.
"""
import numpy as np
from scipy import ndimage as ndi
from skimage.segmentation import watershed

STRUCT=np.ones((3,3),bool)

def split_component(signal,region,coords,base_threshold):
    """Return local labels, separation threshold, core pixel counts; or reason.
    coords in local y,x, all inside the base component. Local labels 1..n.
    No marker vanishing or forced separation when no isolating level exists.
    """
    coords=np.asarray(coords,dtype=int).reshape(-1,2)
    if len(coords)<2:return None,None,None,'Not a multi-peak component'
    yy,xx=coords.T
    if not np.all(region[yy,xx]):return None,None,None,'Marker outside component'
    highest=float(np.min(signal[yy,xx]))
    # Float corrected images: use 1 intensity-unit steps and the weakest peak
    # level as a final candidate. Raw 8-bit images use each integer level.
    levels=list(np.arange(float(base_threshold)+1,highest+1e-8,1.0))
    if highest>base_threshold and (not levels or levels[-1]<highest-1e-8):levels.append(highest)
    for level in levels:
        core,n=ndi.label(region & (signal>=level),STRUCT)
        ids=core[yy,xx]
        if np.any(ids==0):break
        if len(set(ids))!=len(coords):continue
        marker=np.zeros(region.shape,np.int32)
        sizes=[]
        for k,idx in enumerate(ids,1):
            c=core==idx;marker[c]=k;sizes.append(int(c.sum()))
        # Unseeded bright islands are not assigned a new granule. The watershed
        # grows the independently resolved cores back to the original threshold.
        labels=watershed(-signal.astype(np.float32),marker,mask=region,connectivity=STRUCT)
        if np.any(region & (labels==0)):return None,None,None,'Incomplete growth'
        return labels,float(level),sizes,'Resolved cores; grown areas estimated'
    return None,None,None,'No level separates all peaks before weakest disappears'


# ---------------------------------------------------------------------------------------------------------------
# V10.3: Progressive split V2 (the user's threshold ladder, developed). Docs: docs/PROGRESSIVE_V2.md.
#   1. separation = the threshold ladder, per sub-group: inside an above-threshold component the threshold is
#      raised one step at a time; as soon as the component breaks into parts holding different peaks, each part
#      continues alone from that level (no cluster is abandoned because a weak peak vanished first);
#   2. peaks on one hill with no dip between them share it by intensity basins (status "no dip");
#   3. size = each granule's own threshold: half way between its peak and the diffuse level of its cell
#      (median of the cell's pixels below the area threshold), never below the area threshold. A bright granule
#      no longer looks bigger because of its halo, and the area hardly depends on the threshold chosen.
# Detection and counting are unchanged: same peaks, same cells.
V2_FRACTION = 0.5
V2_STATUS = 'Estimated progressive V2 area'
V2_NO_DIP = 'Estimated progressive V2 area (no dip)'


def ladder_groups(signal, region, coords, level):
    """[(peak indices, core mask)]: the threshold ladder applied separately to every sub-group."""
    out = []
    stack = [(list(range(len(coords))), float(level), region)]
    while stack:
        idx, lev, reg = stack.pop()
        if len(idx) == 1:
            out.append((idx, reg))
            continue
        yy = np.array([coords[i][0] for i in idx])
        xx = np.array([coords[i][1] for i in idx])
        top = float(signal[yy, xx].min())
        done = False
        for L in np.arange(lev + 1, top + 1e-6, 1.0):
            core, _ = ndi.label(reg & (signal >= L), STRUCT)
            ids = core[yy, xx]
            if np.any(ids == 0):
                break                                   # the weakest peak vanished before the group split
            if len(set(ids.tolist())) > 1:
                for c in sorted(set(ids.tolist())):
                    stack.append(([i for i, v in zip(idx, ids) if v == c], L, core == c))
                done = True
                break
        if not done:
            out.append((idx, reg))
    return out


def cell_levels(signal, cells, threshold):
    """Diffuse level of every cell: median of its pixels below the area threshold."""
    lab = cells.ravel()
    v = signal.ravel().astype(np.float64)
    below = (v < threshold) & (lab > 0)
    out = {}
    if below.any():
        order = np.argsort(lab[below], kind='stable')
        lb, vb = lab[below][order], v[below][order]
        ids, starts = np.unique(lb, return_index=True)
        for c, a, b in zip(ids, starts, list(starts[1:]) + [len(lb)]):
            out[int(c)] = float(np.median(vb[a:b]))
    return out


def own_level_component(signal, region, coords, threshold, base, fraction=V2_FRACTION):
    """One above-threshold component (local arrays). Returns labels (1..n, 0 = not part of any granule) and the
    status of each peak."""
    signal = signal.astype(np.float32)
    marker = np.zeros(region.shape, np.int32)
    status = ['Measured' if len(coords) == 1 else V2_STATUS] * len(coords)
    groups = ladder_groups(signal, region, coords, threshold) if len(coords) > 1 else [([0], region)]
    for idx, core in groups:
        if len(idx) == 1:
            marker[core] = idx[0] + 1
        else:
            for i in idx:
                marker[coords[i]] = i + 1
                status[i] = V2_NO_DIP
    basins = watershed(-signal, marker, mask=region, connectivity=STRUCT)
    labels = np.zeros(region.shape, np.int32)
    for i, (y, x) in enumerate(coords, 1):
        peak = float(signal[max(0, y - 1):y + 2, max(0, x - 1):x + 2].max())
        level = max(float(threshold), base + fraction * (peak - base))
        keep = (basins == i) & (signal >= level)
        part, _ = ndi.label(keep, STRUCT)
        v = part[y, x]
        if v == 0 and keep.any():                       # the peak pixel itself is under: keep the brightest part
            v = part[np.unravel_index(np.argmax(np.where(keep, signal, -1)), signal.shape)]
        labels[(part == v) & (part > 0) if v else (basins == i)] = i
    return labels, status
