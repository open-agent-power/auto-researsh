"""Workspace-bound tools for the CP0 defect-repair Harness."""

import json
import ntpath
import os
import re
import subprocess
import tempfile
from itertools import islice
from pathlib import Path, PurePosixPath, PureWindowsPath

OUTPUT_LIMIT = 6_000
MAX_FILE_BYTES = 512_000
is_reserved = getattr(ntpath, "isreserved", lambda name: PureWindowsPath(name).is_reserved())


def clip(text: str) -> str:
    if len(text) <= OUTPUT_LIMIT:
        return text
    half = OUTPUT_LIMIT // 2
    return f"{text[:half]}\n[{len(text) - OUTPUT_LIMIT} characters omitted]\n{text[-half:]}"


def restricted_env() -> dict[str, str]:
    """Keep model credentials and user Git settings out of subprocesses."""
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "TMPDIR", "PATHEXT"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    return env | {
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1",
    }


def git(root: Path, *argv: str) -> bytes:
    result = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-c", f"core.hooksPath={os.devnull}", *argv],
        cwd=root, env=restricted_env(), capture_output=True, check=False, timeout=60,
    )
    if result.returncode:
        raise RuntimeError(clip(result.stderr.decode("utf-8", "replace")))
    return result.stdout


def paths_from_git(output: bytes) -> set[str]:
    return {name for name in output.decode("utf-8").split("\0") if name}


class Workspace:
    def __init__(self, root: Path, owned_paths: list[str], public_test_cmd: list[str]):
        self.root = root.resolve(strict=True)
        self.tracked = paths_from_git(git(root, "ls-files", "-z"))
        self.owned = frozenset(owned_paths)
        self.public_test_cmd = tuple(public_test_cmd)
        for name in self.owned:
            self.path(name)

    def path(self, name: str) -> Path:
        if not isinstance(name, str) or not name or re.search(r'[\\:\x00-\x1f<>\"|?*]', name):
            raise ValueError("Use a repository-relative POSIX file path.")
        relative = PurePosixPath(name)
        if (relative.is_absolute() or relative.as_posix() != name
                or is_reserved(name)
                or any(part in {".", ".."} or part.casefold() == ".git"
                       or part.rstrip(" .") != part for part in relative.parts)):
            raise ValueError("Use a repository-relative POSIX file path.")
        target = self.root.joinpath(*relative.parts)
        if not relative.parts or target.resolve() != target or target.is_symlink() or target.is_dir():
            raise PermissionError("Symlinked paths and directories are outside the tool boundary.")
        return target

    def read_file(self, path: str, start_line: int = 1, end_line: int = 80) -> str:
        file = self.path(path)
        if path not in self.tracked and path not in self.owned:
            raise PermissionError("Reads require a tracked file or an owned path.")
        if type(start_line) is not int or type(end_line) is not int or not 1 <= start_line <= end_line:
            raise ValueError("Line numbers must be positive integers in ascending order.")
        if file.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("File exceeds the read limit.")
        with file.open(encoding="utf-8") as stream:
            lines = islice(stream, start_line - 1, min(end_line, start_line + 119))
            return clip("".join(f"{index}: {line}" for index, line in enumerate(lines, start_line)))

    def search_code(self, query: str, glob: str = "*.py") -> str:
        if not isinstance(query, str) or not 1 <= len(query) <= 160 or not isinstance(glob, str):
            raise ValueError("Provide a nonempty text query of at most 160 characters and a path glob.")
        matches = []
        for name in sorted(self.tracked | self.owned):
            if not PurePosixPath(name).match(glob):
                continue
            try:
                path = self.path(name)
                if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
                    continue
                with path.open(encoding="utf-8") as stream:
                    for number, line in enumerate(stream, 1):
                        if query in line:
                            matches.append(f"{name}:{number}: {line.strip()[:240]}")
                            if len(matches) == 25:
                                return clip("\n".join(matches))
            except (OSError, UnicodeError, PermissionError, ValueError):
                continue
        return clip("\n".join(matches)) or "No matches."

    def apply_edit(self, path: str, old_str: str, new_str: str) -> str:
        target = self.path(path)
        if path not in self.owned:
            raise PermissionError(f"Owned-Paths forbids editing {path}.")
        if not isinstance(old_str, str) or not isinstance(new_str, str) or len(new_str) > 40_000:
            raise ValueError("Replacement must be text of at most 40000 characters.")
        if target.exists():
            if not old_str or target.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("Existing files require a nonempty match and a bounded file size.")
            content = target.read_bytes().decode("utf-8")
            # Match exact file newlines even when arguments contain LF on Windows.
            if "\r\n" in content and "\r" not in old_str and "\r" not in new_str:
                old_str, new_str = old_str.replace("\n", "\r\n"), new_str.replace("\n", "\r\n")
            if content.count(old_str) != 1:
                raise ValueError("old_str must match exactly once.")
            updated = content.replace(old_str, new_str, 1)
        else:
            if old_str or not new_str:
                raise ValueError("A new file requires an empty old_str and nonempty content.")
            updated = new_str
        target.write_bytes(updated.encode("utf-8"))
        return f"Edited {path}."

    def run_shell(self) -> tuple[int, str]:
        """Run the preselected public test argv. Model input supplies no command."""
        with tempfile.TemporaryFile() as output:
            try:
                result = subprocess.run(
                    self.public_test_cmd, cwd=self.root, env=restricted_env(), shell=False,
                    stdout=output, stderr=subprocess.STDOUT, timeout=45, check=False,
                )
                code = result.returncode
            except subprocess.TimeoutExpired:
                code = 124
            size = output.tell()
            output.seek(0)
            if size <= OUTPUT_LIMIT:
                text = output.read().decode("utf-8", "replace")
            else:
                half = OUTPUT_LIMIT // 2
                head = output.read(half)
                output.seek(-half, os.SEEK_END)
                tail = output.read(half)
                text = f"{head.decode('utf-8', 'replace')}\n[{size - OUTPUT_LIMIT} bytes omitted]\n{tail.decode('utf-8', 'replace')}"
        return code, text.replace("\r\n", "\n")

    def checked_changes(self) -> set[str]:
        changed = paths_from_git(git(self.root, "diff", "--name-only", "--no-renames", "-z", "HEAD", "--"))
        new = paths_from_git(git(self.root, "ls-files", "--others", "-z"))
        unauthorized = (changed | new) - self.owned
        if unauthorized:
            raise PermissionError(f"Unexpected changes outside Owned-Paths: {sorted(unauthorized)}")
        for name in changed | new:
            self.path(name)
        return new

    def patch(self) -> bytes:
        for name in sorted(self.checked_changes()):
            git(self.root, "add", "--intent-to-add", "--", name)
        return git(self.root, "diff", "--binary", "--no-ext-diff", "HEAD", "--")

    def dispatch(self, command: str) -> tuple[int, str]:
        name, _, arguments = command.strip().partition(" ")
        tools = {
            "read_file": self.read_file,
            "search_code": self.search_code,
            "apply_edit": self.apply_edit,
            "run_shell": self.run_shell,
        }
        if name not in tools:
            raise ValueError("Unknown tool. Use a tool name followed by one JSON object.")
        values = json.loads(arguments)
        if not isinstance(values, dict):
            raise ValueError("Tool arguments must be a JSON object.")
        if name == "run_shell":
            self.checked_changes()
        result = tools[name](**values)
        if name == "run_shell":
            self.checked_changes()
        return result if isinstance(result, tuple) else (0, result)
