"""Regression tests for the Harness import boundary."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("statement", [
    "import autoresearch.evals",
    "import autoresearch.evals.sandbox_judge as judge",
    "from autoresearch import evals as judge",
    "from .. import evals",
    "from ..evals import sandbox_judge",
])
def test_harness_cannot_import_evals(tmp_path, statement):
    harness = tmp_path / "src" / "autoresearch" / "harness"
    harness.mkdir(parents=True)
    (harness / "sample.py").write_text(statement, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_imports.py"), "--root", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "harness/sample.py:1: Harness imports autoresearch.evals" in result.stdout


def test_other_imports_are_allowed(tmp_path):
    harness = tmp_path / "src" / "autoresearch" / "harness"
    harness.mkdir(parents=True)
    (harness / "sample.py").write_text(
        "from . import tools\nfrom .. import knowledge\n", encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_imports.py"), "--root", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
