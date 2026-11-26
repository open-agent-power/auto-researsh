"""Validate v0.4 contracts from an editable Auto Research installation."""

from pathlib import Path

from autoresearch._contracts import main

if __name__ == "__main__":
    raise SystemExit(main(default_contracts_dir=Path(__file__).resolve().parents[1] / "contracts"))
