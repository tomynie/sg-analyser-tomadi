"""Run identifiers and file names (V10).

Every output file already carries the run ID in its name, so the run ID is what makes a name readable
and unique: ISO date, stress technique, time and a random code, for example
    2026-12-07_HeatShock_143512_a1b2c3
gives  Alanine_2026-12-07_HeatShock_143512_a1b2c3.xlsx  and  Tomadi_Prism_2026-12-07_HeatShock_143512_a1b2c3.pzfx.
The date sorts correctly in any file explorer, the technique says what the file is about, and the time plus
6 random hex digits (16.7 million values per second) make two runs never share a name.
"""
import datetime
import re
import uuid

SLUGS = {'Not specified': 'NoTechnique', 'Heat Shock': 'HeatShock', 'Sodium arsenite (As)': 'Arsenite'}
MAX_LABEL = 40


def clean_label(label):
    """A user-typed technique label: trimmed, single spaces, 1-40 printable characters. Raises ValueError."""
    label = ' '.join(str(label or '').split())
    if not label or len(label) > MAX_LABEL or not label.isprintable():
        raise ValueError(f'Technique name: 1 to {MAX_LABEL} printable characters.')
    return label


def slug(method):
    """Technique part of a file name: letters and digits only, CamelCase (Windows-safe, no spaces)."""
    if method in SLUGS:
        return SLUGS[method]
    words = re.findall(r'[A-Za-z0-9]+', str(method or ''))
    return ''.join(w[:1].upper() + w[1:] for w in words)[:24] or 'Other'


def run_id(method='Not specified', now=None):
    now = now or datetime.datetime.now()
    return f"{now:%Y-%m-%d}_{slug(method)}_{now:%H%M%S}_{uuid.uuid4().hex[:6]}"


# Recognises run IDs written by V10 (above) and by V7-V9 (YYYYMMDD_HHMMSS_ffffff_8hex).
RUN_ID_PATTERN = r'(?:\d{4}-\d{2}-\d{2}_[A-Za-z0-9]+_\d{6}_[0-9a-f]{6}|\d{8}_\d{6}_\d{6}_[0-9a-f]{8})'
