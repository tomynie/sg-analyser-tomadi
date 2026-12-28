"""Calibration assistant (V10): choose the counting settings (prominence, minimum raw intensity) from granules
a person marked by hand, for ONE experiment, the same settings for every condition.

Method (docs/CALIBRATION.md):
1. Zones: small squares inside cells, drawn at random (seed recorded) from control and treated images in equal
   numbers. They are shown in random order with the condition hidden, so the person cannot favour a condition.
2. Truth: in each zone every local maximum found with the most permissive setting is shown the same way; the person
   clicks the ones that are real granules and adds any that were missed. The truth does not depend on the settings
   being tested.
3. Grid: every (prominence, minimum raw intensity) pair is run with the real detection (same engine, same code as the
   analysis, on the whole image) and compared with the truth: a detection within TOL pixels of a marked granule is a
   hit (one-to-one matching). Score = F1 of all zones together.
4. Checks before the settings are proposed:
   - honest accuracy: leave-one-image-out (settings chosen without an image, scored on it);
   - control vs treated: recall, precision and detected/true count ratio per group, because a setting that misses more
     granules in one group would bias the comparison;
   - stability: how many neighbouring settings score almost as well; a best value on the edge of the grid is flagged.
Nothing is changed automatically: the person applies the proposal, and the report (zones, clicks, all scores)
is saved next to the dataset for traceability.
"""
import dataclasses
import datetime
import json
import random
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

import sg_detection as det

PROMINENCES = (5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 80, 100)
INTENSITIES = (0, 10, 20, 30, 40, 50, 60, 80, 100)
LOCAL_PROMINENCES = (1, 2, 3, 4, 5, 6, 8, 10, 12, 15)   # 'Local multiscale' uses other units (default 3)


def grid_for(engine):
    return LOCAL_PROMINENCES if engine == 'Local multiscale' else PROMINENCES
TOL = 2.0                 # pixels: a detection this close to a marked granule is the same granule
ZONE = 64                 # zone side, pixels of the image
MIN_CELL_FRACTION = .6    # a zone is at least 60 % inside cells
NEAR_BEST = .02           # settings within 0.02 F1 of the best count as "as good"
MIN_GROUP_MARKS = 20          # granules marked per group before comparing control and treated
FILE = 'tomadi_calibration.json'
SCHEMA = 'TomadiCalibration/1'


@dataclasses.dataclass
class Zone:
    image: str            # path relative to the dataset folder
    y: int
    x: int
    size: int
    group: str            # 'Control' or 'Treated' (hidden from the person while marking)
    condition: str
    truth: list = dataclasses.field(default_factory=list)      # [[y, x], ...] in image coordinates
    candidates: list = dataclasses.field(default_factory=list)
    done: bool = False


def group_of(condition):
    return 'Control' if str(condition).casefold() == 'control' else 'Treated'


def pick_zones(images, n=12, size=ZONE, seed=None, rng=None):
    """images: [(key, condition, cell mask)]; n zones, half Control half Treated when both exist,
    spread over as many images as possible, then shuffled. Returns (zones, seed)."""
    seed = random.SystemRandom().randrange(10**9) if seed is None else seed
    rng = rng or random.Random(seed)
    by_group = {}
    for key, cond, m in images:
        by_group.setdefault(group_of(cond), []).append((key, cond, m))
    groups = sorted(by_group)
    want = {g: n // len(groups) + (i < n % len(groups)) for i, g in enumerate(groups)}
    zones = []
    for g in groups:
        pool = [im for im in by_group[g] if min(im[2].shape) >= size]
        rng.shuffle(pool)
        # every image gets its turn (round robin), so images with small or sparse cells are not left out
        spots = {key: _spots(m, size) for key, _, m in pool}
        k = turn = 0
        while k < want[g] and pool and turn < want[g] * len(pool) * 4:
            key, cond, m = pool[turn % len(pool)]
            turn += 1
            free = [(y, x) for y, x in spots[key]
                    if not any(z.image == key and abs(z.y - y) < size and abs(z.x - x) < size for z in zones)]
            if not free:
                continue
            y, x = free[rng.randrange(len(free))]
            zones.append(Zone(key, y, x, size, g, cond))
            k += 1
    rng.shuffle(zones)
    return zones, seed


def _spots(m, size, step=4):
    """Zone corners (every `step` px) whose cell fraction reaches MIN_CELL_FRACTION, or, in an image where no zone
    can, the best fraction the image offers (at least half of it in cells)."""
    c = np.pad((m > 0).astype(np.int64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    ys = np.arange(0, m.shape[0] - size + 1, step)
    xs = np.arange(0, m.shape[1] - size + 1, step)
    Y, X = np.meshgrid(ys, xs, indexing='ij')
    frac = (c[Y + size, X + size] - c[Y, X + size] - c[Y + size, X] + c[Y, X]) / size ** 2
    need = min(MIN_CELL_FRACTION, frac.max() - .05)
    if need < .5:
        return []
    ok = frac >= need
    return list(zip(Y[ok].tolist(), X[ok].tolist()))


def inside(points, z):
    p = np.asarray(points, dtype=int).reshape(-1, 2)
    keep = (p[:, 0] >= z.y) & (p[:, 0] < z.y + z.size) & (p[:, 1] >= z.x) & (p[:, 1] < z.x + z.size)
    return p[keep]


def counted(a, m, s, corrected, response):
    """Points the analysis counts with settings s, before manual edits: the engine's peaks after the intensity
    and local-contrast filters, inside accepted cells (same rule as compute)."""
    if s.reject_shape_count:
        raise ValueError('Turn off "Reject isolated shape failures from count too" to calibrate (it depends on areas).')
    peaks = det.detect(a, s, corrected, response)
    if not len(peaks):
        return peaks.reshape(-1, 2)
    cell = m[peaks[:, 0], peaks[:, 1]]
    ok = cell > 0
    if s.exclude_edge:
        edge = set(np.r_[m[0], m[-1], m[:, 0], m[:, -1]].tolist()) - {0}
        ok &= ~np.isin(cell, list(edge))
    return peaks[ok]


def candidates(a, m, base, z, corrected=None, response=None):
    """Every local maximum inside cells with the most permissive setting (lowest prominence, no intensity or contrast
    filter): what the person sorts into granules / not granules. Independent of the settings being tested."""
    if corrected is None:
        corrected, response = det.signals(a, base)
    s = dataclasses.replace(base, prominence=grid_for(base.engine)[0], count_min=0, local_min=0, reject_shape_count=False)
    return inside(counted(a, m, s, corrected, response), z).tolist()


CONTEXT = 8               # image pixels shown (dimmed) around a zone while marking


def display_range(a, m):
    """Contrast of an image for marking: 0.5-99.8 percentiles of the pixels inside cells (display only)."""
    cells = a[m > 0] if (m > 0).any() else a.ravel()
    lo, hi = np.percentile(cells, (.5, 99.8))
    return float(lo), float(max(hi, lo + 1))


def zone_view(a, z, rng, bright=1., context=CONTEXT):
    """8-bit picture of a zone and its dimmed border (display only; the analysis never sees it)."""
    oy, ox = z.y - context, z.x - context
    side = z.size + 2 * context
    crop = np.zeros((side, side), np.float32)
    y0, x0 = max(oy, 0), max(ox, 0)
    y1, x1 = min(oy + side, a.shape[0]), min(ox + side, a.shape[1])
    crop[y0 - oy:y1 - oy, x0 - ox:x1 - ox] = a[y0:y1, x0:x1]
    g = np.clip((crop - rng[0]) / (rng[1] - rng[0]) * bright, 0, 1) * 255
    dim = np.full_like(g, .45)
    dim[context:context + z.size, context:context + z.size] = 1
    return (g * dim).astype(np.uint8)


def mark(z, y, x, remove=False, reach=2.0):
    """A click at image position (y, x), floats, in zone z: on a candidate ring = toggle it; on a mark = remove it;
    elsewhere = add a missed granule; remove=True only removes the nearest mark. Clicks outside the zone are ignored.
    Same rule in both interfaces. Returns True if the marks changed."""
    if not (z.y - .5 <= y < z.y + z.size - .5 and z.x - .5 <= x < z.x + z.size - .5):
        return False
    d2 = lambda p: (p[0] - y) ** 2 + (p[1] - x) ** 2
    near = lambda pts: min(pts, key=d2, default=None)
    close = lambda p: p is not None and d2(p) <= reach ** 2
    truth = [list(p) for p in z.truth]
    m = near(truth)
    if remove:
        if not close(m):
            return False
        truth.remove(m)
    else:
        c = near(z.candidates)
        if close(c):
            c = list(c)
            truth.remove(c) if c in truth else truth.append(c)
        elif close(m):
            truth.remove(m)
        else:
            truth.append([int(round(y)), int(round(x))])
    z.truth = truth
    return True


def match(found, truth, tol=TOL):
    """One-to-one matching within tol pixels (optimal assignment). Returns (hits, false positives, misses)."""
    f, t = np.asarray(found, float).reshape(-1, 2), np.asarray(truth, float).reshape(-1, 2)
    if not len(f) or not len(t):
        return 0, len(f), len(t)
    d = np.hypot(f[:, None, 0] - t[None, :, 0], f[:, None, 1] - t[None, :, 1])
    cost = np.where(d <= tol, d, 1e6)
    r, c = linear_sum_assignment(cost)
    hits = int((cost[r, c] <= tol).sum())
    return hits, len(f) - hits, len(t) - hits


def scores(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else 0.
    recall = tp / (tp + fn) if tp + fn else 0.
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.
    ratio = (tp + fp) / (tp + fn) if tp + fn else float('nan')
    return dict(precision=precision, recall=recall, f1=f1, count_ratio=ratio, tp=tp, fp=fp, fn=fn)


def evaluate(zones, load, base, prominences=None, intensities=INTENSITIES, progress=lambda i, n: None, include=None):
    """Hits/false/missed per zone for every setting pair.
    load(image key) -> (a, m); base: Settings (engine, channel, Fiji folder, edges... kept as they are).
    Returns {(prominence, intensity): [(tp, fp, fn) per zone]}."""
    zones = [z for z in zones if z.done]
    prominences = prominences or grid_for(base.engine)
    if include:   # the settings in use are always scored, to compare with the proposal
        prominences, intensities = sorted({*prominences, include[0]}), sorted({*intensities, include[1]})
    table = {(p, i): [None] * len(zones) for p in prominences for i in intensities}
    images = sorted({z.image for z in zones})
    step, total = 0, len(images) * len(prominences)
    for key in images:
        a, m = load(key)
        corrected, response = det.signals(a, base)
        idx = [j for j, z in enumerate(zones) if z.image == key]
        for p in prominences:
            s0 = dataclasses.replace(base, prominence=p, count_min=0)
            pts = counted(a, m, s0, corrected, response)
            vals = a[pts[:, 0], pts[:, 1]] if len(pts) else np.zeros(0)
            for i in intensities:
                keep = pts[vals >= i]
                for j in idx:
                    table[(p, i)][j] = match(inside(keep, zones[j]), zones[j].truth)
            step += 1
            progress(step, total)
    return table


def pooled(rows, which=None):
    rows = [r for j, r in enumerate(rows) if which is None or j in which]
    tp, fp, fn = (sum(r[k] for r in rows) for k in range(3))
    return scores(tp, fp, fn)


def best(table, which=None, reference=None):
    """Setting with the highest pooled F1; ties go to the one closest to the reference (Fiji: prominence 30, 0)."""
    reference = reference or (30, 0)
    key = lambda pi: (round(pooled(table[pi], which)['f1'], 6),
                      -abs(np.log(pi[0] / reference[0])), -abs(pi[1] - reference[1]))
    return max(table, key=key)


def calibrate(zones, table, current):
    """Proposal and checks (see module docstring). current: (prominence, intensity) in use."""
    zones = [z for z in zones if z.done]
    prominences, intensities = sorted({p for p, _ in table}), sorted({i for _, i in table})
    chosen = best(table, reference=current)
    f1 = {k: pooled(v)['f1'] for k, v in table.items()}
    plateau = sorted(k for k, v in f1.items() if v >= f1[chosen] - NEAR_BEST)
    # leave-one-image-out: honest accuracy of the whole procedure
    images = sorted({z.image for z in zones})
    cv = [0, 0, 0]
    chosen_per_fold = []
    if len(images) >= 3:
        for key in images:
            train = {j for j, z in enumerate(zones) if z.image != key}
            test = {j for j, z in enumerate(zones) if z.image == key}
            pick = best(table, train, current)
            chosen_per_fold.append(pick)
            for j in test:
                for k in range(3):
                    cv[k] += table[pick][j][k]
    groups = {}
    for g in sorted({z.group for z in zones}):
        which = {j for j, z in enumerate(zones) if z.group == g}
        groups[g] = {'chosen': pooled(table[chosen], which),
                     'current': pooled(table[current], which) if current in table else None,
                     'zones': len(which), 'granules marked': sum(len(zones[j].truth) for j in which)}
    warnings = []
    s = pooled(table[chosen])
    if s['f1'] < .8:
        warnings.append(f'Agreement with your marks stays low (F1 {s["f1"]:.2f}): the detection may not suit these images; '
                        'check the marks and the images before using these settings.')
    few = [g for g in groups if groups[g]['granules marked'] < MIN_GROUP_MARKS]
    if len(groups) == 2 and few:
        warnings.append(' and '.join(f'{g} zones hold only {groups[g]["granules marked"]} marked granules' for g in few)
                        + f': at least {MIN_GROUP_MARKS} per group are needed to check that control and treated images '
                        'are detected equally well (false detections per group are still shown).')
    elif len(groups) == 2:
        r = [groups[g]['chosen']['count_ratio'] for g in groups]
        rec = [groups[g]['chosen']['recall'] for g in groups]
        if abs(r[0] - r[1]) > .10 or abs(rec[0] - rec[1]) > .10:
            warnings.append('Control and treated images are not detected equally well with these settings '
                            f'(count ratio {r[0]:.2f} vs {r[1]:.2f}, recall {rec[0]:.2f} vs {rec[1]:.2f}): '
                            'differences between conditions could partly come from the detection.')
    else:
        warnings.append('Only one group (control or treated) was marked: the balance between conditions is not checked.')
    if chosen[0] in (prominences[0], prominences[-1]) or chosen[1] == intensities[-1]:
        warnings.append('The best setting is on the edge of the tested range: the true optimum may lie outside it.')
    if len(set(chosen_per_fold)) > 1:
        spread = sorted(set(p for p, _ in chosen_per_fold))
        if spread[-1] / spread[0] > 2:
            warnings.append(f'Leaving one image out changes the best prominence a lot ({spread[0]} to {spread[-1]}): '
                            'mark more zones before trusting the proposal.')
    if sum(len(z.truth) for z in zones) < 150:
        warnings.append(f'Only {sum(len(z.truth) for z in zones)} granules marked: at least 150 are advised.')
    return {'chosen': {'prominence': chosen[0], 'count_min': chosen[1], **s},
            'current': {'prominence': current[0], 'count_min': current[1], **pooled(table[current])} if current in table else None,
            'cross_validated': scores(*cv) if len(images) >= 3 else None,
            'plateau': [list(k) for k in plateau],
            'groups': groups, 'warnings': warnings,
            'grid': {f'{p}|{i}': pooled(table[(p, i)])['f1'] for p, i in table}}


def save(folder, zones, seed, base, result, extra=None):
    """Report next to the dataset: zones, marks, settings tested and every score (traceability)."""
    doc = {'schema': SCHEMA, 'created': datetime.datetime.now().astimezone().isoformat(), 'seed': seed,
           'engine': base.engine, 'channel': base.channel, 'tolerance_px': TOL, 'zone_px': ZONE,
           'prominences': list(grid_for(base.engine)), 'intensities': list(INTENSITIES),
           'zones': [dataclasses.asdict(z) for z in zones], 'result': result, **(extra or {})}
    p = Path(folder) / FILE
    p.write_text(json.dumps(doc, indent=1, default=lambda o: o.item() if hasattr(o, 'item') else str(o)), encoding='utf-8')
    return p


def load_saved(folder):
    """Zones and marks of an earlier session (to continue or re-run), or None."""
    p = Path(folder) / FILE
    if not p.is_file():
        return None
    d = json.loads(p.read_text(encoding='utf-8'))
    if d.get('schema') != SCHEMA:
        return None
    zones = [Zone(**{k: v for k, v in z.items() if k in {f.name for f in dataclasses.fields(Zone)}}) for z in d['zones']]
    return zones, d.get('seed')
