"""Check that a Tomadi run folder is complete and unmodified since the analysis.

Usage:
    .venv\Scripts\python.exe tools\verify_run.py <SG_V10_... folder> [more folders]
Exit code 0 only if every folder verifies.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sg_manifest  # noqa: E402


def main(folders):
    ok = True
    for f in folders:
        problems = sg_manifest.verify(f)
        print(f'{f}: ' + ('OK' if not problems else f'{len(problems)} problem(s)'))
        for p in problems:
            print('   ', p)
        ok &= not problems
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]) if len(sys.argv) > 1 else print(__doc__) or 2)
