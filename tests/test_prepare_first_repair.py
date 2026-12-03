"""Check how the public preparation CLI handles an existing run."""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prepare_first_repair.py"


def test_prepare_refuses_existing_run_without_overwriting_artifacts(tmp_path):
    run = tmp_path / "existing-run"
    run.mkdir()
    trace = run / "trace.jsonl"
    trace.write_bytes(b'{"seq":1}\n')

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(run)],
        capture_output=True,
        timeout=15,
    )

    assert result.returncode == 1
    assert b"existing-run" in result.stderr
    assert b"Traceback" not in result.stderr
    assert list(run.iterdir()) == [trace]
    assert trace.read_bytes() == b'{"seq":1}\n'
