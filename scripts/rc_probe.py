"""Confirm that both a mismatched report and a changed acquisition are detected."""

import json
from pathlib import Path
import sys
import tempfile

from bench_input import _bind, example_files, FORMAT
from bench_session import digest
from bench_verify import verify


def probe(report):
    before = digest(report)
    mismatch = verify(report, demo=True, scenario="motion")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        originals, _ = example_files(folder, "keep")
        marks = {k: digest(p) for k, p in originals.items()}
        # A file check only. Demonstration sweeps are never declared measurements.
        note = dict(
            schema=FORMAT, facts=dict(kind="file_check", plane="SMA"), digests=marks
        )
        _bind(note, marks, {})
        copy = folder / "external-copy.s1p"
        copy.write_bytes(originals["L2"].read_bytes() + b"\n! file changed\n")
        try:
            _bind(note, marks | {"L2": digest(copy)}, {})
            stopped = False
        except ValueError:
            stopped = True
        unchanged = marks == {
            k: digest(p) for k, p in originals.items()
        } and before == digest(report)
    return dict(
        stale_report=not mismatch["matches"],
        stale_files=stopped,
        originals_unchanged=unchanged,
    )


if __name__ == "__main__":
    print(json.dumps(probe(Path(sys.argv[1]))))
