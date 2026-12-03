"""Focused tests for CP0 workspace permissions and patch scope."""

import sys

import pytest

from autoresearch.harness.tools import OUTPUT_LIMIT, Workspace, clip, git


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "code.py").write_text("answer = 1\n", encoding="utf-8")
    (tmp_path / "test_code.py").write_text("assert True\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "--all")
    git(tmp_path, "-c", "user.email=test@example.invalid", "-c", "user.name=Test", "commit", "-qm", "seed")
    return Workspace(tmp_path, ["code.py", "new.py"], [sys.executable, "-c", "print('public tests')"])


def test_edit_requires_an_owned_path(workspace):
    with pytest.raises(PermissionError, match="Owned-Paths"):
        workspace.apply_edit("test_code.py", "assert True", "assert False")
    for path in ("../code.py", "sub/../../code.py", ".git/config", "code.py:stream", "NUL.py"):
        with pytest.raises(ValueError):
            workspace.apply_edit(path, "answer = 1", "answer = 2")
    assert workspace.read_file("code.py") == "1: answer = 1\n"


def test_patch_contains_edits_and_new_owned_files(workspace):
    workspace.apply_edit("code.py", "answer = 1", "answer = 2")
    workspace.apply_edit("new.py", "", "meaning = 42\n")
    patch = workspace.patch()
    assert b"+answer = 2" in patch
    assert b"new file mode" in patch
    assert b"+meaning = 42" in patch


@pytest.mark.parametrize("filename", ["test_code.py", "ignored.txt"])
def test_changes_from_outside_the_edit_tool_are_rejected(workspace, filename):
    (workspace.root / filename).write_text("outside\n", encoding="utf-8")
    with pytest.raises(PermissionError, match="Owned-Paths"):
        workspace.patch()


def test_model_cannot_change_test_invocation(workspace):
    assert workspace.dispatch("run_shell {}") == (0, "public tests\n")
    with pytest.raises(TypeError):
        workspace.dispatch('run_shell {"command": "echo replaced"}')


@pytest.mark.parametrize("old_str", ["missing", "repeat"])
def test_failed_exact_edit_leaves_file_intact(workspace, old_str):
    source = workspace.root / "code.py"
    original = b"value = 'repeat repeat'\r\n"
    source.write_bytes(original)
    with pytest.raises(ValueError, match="exactly once"):
        workspace.apply_edit("code.py", old_str, "replacement")
    assert source.read_bytes() == original


def test_clip_keeps_the_boundary_and_reports_omitted_characters():
    head = "甲" * (OUTPUT_LIMIT // 2)
    tail = "乙" * (OUTPUT_LIMIT // 2)
    assert clip(head + tail) == head + tail
    assert clip(head + "中" + tail) == f"{head}\n[1 characters omitted]\n{tail}"
