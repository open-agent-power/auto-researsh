"""Check that the Harness has no direct or statically named imports of evals."""

import argparse
import ast
import importlib.util
from pathlib import Path


def eval_imports(root: Path) -> list[str]:
    """Report imports that would let Harness bypass its artifact interface."""
    package = root / "src" / "autoresearch"
    harness = package / "harness"
    if not harness.is_dir():
        raise FileNotFoundError(harness)
    violations = []
    for path in sorted(harness.rglob("*.py")):
        parent = path.parent.relative_to(package)
        package_name = ".".join(("autoresearch", *parent.parts))
        source = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(source):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                name = node.module or ""
                if node.level:
                    name = importlib.util.resolve_name("." * node.level + name, package_name)
                names = [name, *(f"{name}.{alias.name}" for alias in node.names)]
            else:
                continue
            for name in names:
                if name in {"evals", "autoresearch.evals"} or name.startswith(("evals.", "autoresearch.evals.")):
                    relative_path = path.relative_to(root).as_posix()
                    violations.append(f"{relative_path}:{node.lineno}: Harness imports {name}")
                    break
    return violations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    try:
        violations = eval_imports(args.root)
    except (OSError, SyntaxError, ImportError, UnicodeError) as error:
        parser.exit(1, f"{error}\n")
    for violation in violations:
        print(violation)
    if violations:
        return 1
    print("Harness import boundary passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
