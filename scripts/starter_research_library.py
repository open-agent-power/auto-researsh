"""Compatibility imports for the starter library in source checkouts."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from autoresearch.starter_research_library import FOLDER, MANIFEST, LocalOKSSourceCatalog, open_starter
