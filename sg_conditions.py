"""Condition (amino acid) recognition from folder and file names (V10).

Where the name is read, in this order (the same places as V7-V9):
  1. a folder whose whole name is a condition (deepest first), e.g. EXAMPLE/Alanine/...;
  2. the first word of the file name, e.g. "Pro 1.1_MERGED_MAX.tif", "ALA_1.1_001.tif".
A folder name is never split into words: "12.2.2026 Pro Heat Shock" may also hold Control images.

What is recognised:
  - exact: full names (Alanine, ...), 3-letter codes (Ala, Gly, ...), Control spellings (Ctrl, Contrôle, ...),
    and names the lab confirmed earlier (saved in the user config), case and accents ignored;
  - ambiguous: "Glu" and "Asp" are used in labs for both the amide and the acid (this lab's "Glu/Gly/Pro"
    series is Glutamine/Glycine/Proline, while the standard code Glu is Glutamate): never guessed, the
    person chooses once and the choice is remembered;
  - typo: one or two letters wrong in a word of 4 letters or more ("Alanin", "Contrl", "Glycinne"), only when
    a single condition is that close. 3-letter codes must be exact (Gly and Glu differ by one letter).
Status per image: exact, typo (recognised, shown for checking), conflict (folder and file name name two
different conditions), ambiguous, unknown (nothing recognised). Conflict and unknown block the batch until a person
chooses the condition; the choice is written to conditions.csv like any manual condition.
"""
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

AMINO_ACIDS = {
    'Alanine': 'ala', 'Arginine': 'arg', 'Asparagine': 'asn', 'Aspartate': None, 'Cysteine': 'cys',
    'Glutamine': 'gln', 'Glutamate': None, 'Glycine': 'gly', 'Histidine': 'his', 'Isoleucine': 'ile',
    'Leucine': 'leu', 'Lysine': 'lys', 'Methionine': 'met', 'Phenylalanine': 'phe', 'Proline': 'pro',
    'Serine': 'ser', 'Threonine': 'thr', 'Tryptophan': 'trp', 'Tyrosine': 'tyr', 'Valine': 'val',
}
EXTRA = {'Control': ['ctrl', 'ctl', 'control', 'controle', 'controls', 'contr'],
         'Aspartate': ['asparticacid', 'aspartic'], 'Glutamate': ['glutamicacid', 'glutamic'],
         'Tryptophan': ['tryptophane'], 'Cysteine': ['cystein']}
AMBIGUOUS = {'glu': ('Glutamine', 'Glutamate'), 'asp': ('Asparagine', 'Aspartate')}
STATUSES = ('csv', 'manual', 'exact', 'typo', 'conflict', 'ambiguous', 'unknown')
BLOCKING = ('conflict', 'ambiguous', 'unknown')


def norm(s):
    """casefold, accents removed, letters only: 'Contrôle' -> 'controle', 'Glutamic acid' -> 'glutamicacid'."""
    s = unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode().casefold()
    return re.sub(r'[^a-z]', '', s)


def vocabulary(custom=None):
    """normalized spelling -> condition name. custom: {spelling: name} confirmed by the lab (wins)."""
    v = {}
    for name, code in AMINO_ACIDS.items():
        v[norm(name)] = name
        if code:
            v[code] = name
    for name, spellings in EXTRA.items():
        v[norm(name)] = name
        for x in spellings:
            v[x] = name
    for spelling, name in (custom or {}).items():
        if norm(spelling) and name:
            v[norm(spelling)] = name
    return v


def distance(a, b):
    """Optimal string alignment distance (insertions, deletions, substitutions, swaps of neighbours)."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = a[i - 1] != b[j - 1]
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[len(a)][len(b)]


def exact(token, vocab):
    return vocab.get(norm(token))


def typo(token, vocab):
    """Condition one or two edits away, if exactly one condition is that close; else None."""
    t = norm(token)
    if len(t) < 4:
        return None
    limit = 1 if len(t) <= 6 else 2
    best = {}
    for spelling, name in vocab.items():
        if len(spelling) < 4 or abs(len(spelling) - len(t)) > limit:
            continue
        dd = distance(t, spelling)
        if dd <= limit:
            best[name] = min(dd, best.get(name, 99))
    if not best:
        return None
    top = min(best.values())
    names = [n for n, dd in best.items() if dd == top]
    return names[0] if len(names) == 1 else None


@dataclass(frozen=True)
class Detection:
    condition: str
    status: str          # one of STATUSES
    source: str          # the folder or word it was read from
    note: str = ''


def prefix(stem):
    return re.split(r'[_ ]', stem)[0]


def detect(rel, custom=None):
    """rel: image path relative to the dataset folder (Path or str). custom: {spelling: name} confirmed by the lab."""
    rel = Path(rel)
    vocab = vocabulary(custom)
    folders = list(reversed(rel.parts[:-1]))
    word = prefix(rel.stem)
    folder_hit = next(((exact(p, vocab), p) for p in folders if exact(p, vocab)), None)
    word_hit = exact(word, vocab)
    if folder_hit and word_hit and folder_hit[0] != word_hit:
        return Detection(folder_hit[0], 'conflict', f'{folder_hit[1]} / {word}',
                         f'folder says {folder_hit[0]}, file name says {word_hit}')
    if folder_hit:
        return Detection(folder_hit[0], 'exact', folder_hit[1])
    if word_hit:
        return Detection(word_hit, 'exact', word)
    for p in folders + [word]:              # only when no folder names the condition
        if norm(p) in AMBIGUOUS:
            x, y = AMBIGUOUS[norm(p)]
            return Detection(p, 'ambiguous', p, f'"{p}" can mean {x} or {y}: choose once, it is remembered')
    for p in folders:
        hit = typo(p, vocab)
        if hit:
            return Detection(hit, 'typo', p, f'read "{p}" as {hit}')
    hit = typo(word, vocab)
    if hit:
        return Detection(hit, 'typo', word, f'read "{word}" as {hit}')
    return Detection(word, 'unknown', word, 'not a known condition')


def rememberable(source):
    """Only a plain word (letters only, 3 or more) is saved as a spelling: "X12" or "A 1" are never remembered."""
    s = str(source).strip()
    return len(norm(s)) >= 3 and all(ch.isalpha() or ch == ' ' for ch in s)


def groups(detections):
    """Rows for the conditions table: one per (source, condition, status), with its images."""
    out = {}
    for key, d in detections.items():
        out.setdefault((d.source, d.condition, d.status, d.note), []).append(key)
    order = {s: i for i, s in enumerate(BLOCKING + ('typo', 'exact', 'manual', 'csv'))}
    return sorted(out.items(), key=lambda kv: (order.get(kv[0][2], 9), kv[0][0].casefold()))


def blocking(detections):
    """Images whose condition still needs a person (conflict, ambiguous, unknown)."""
    return sorted(k for k, d in detections.items() if d.status in BLOCKING)
