from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from session_state import file_sha256

SKIP_DIRS = {".git", ".venv", "__pycache__", "build", "dist", "node_modules", "target", "vendor"}


def git(cwd: str, *args: str) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=cwd, input=b"", capture_output=True, check=True, timeout=5,
    ).stdout


def start(cwd: str) -> tuple[str, str]:
    root = os.fsdecode(git(cwd, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))
    try:
        base = git(root, "rev-parse", "--verify", "HEAD")
    except subprocess.CalledProcessError:
        base = git(root, "hash-object", "-t", "tree", "--stdin")
    return root, base.decode("ascii").strip()


def snapshot(root: str, base: str | None, cwd: str, applies: Callable[[str], bool]) -> dict[str, str]:
    if base is None:
        results = {}
        for folder, dirs, filenames in os.walk(cwd):
            dirs[:] = [name for name in dirs if name not in SKIP_DIRS]
            for name in filenames:
                path = str(Path(folder) / name)
                if applies(path):
                    results[path] = file_sha256(path)
        return results
    scope = Path(cwd).resolve().relative_to(Path(root).resolve()).as_posix()
    tracked = git(root, "diff", "--name-only", "--no-renames", "-z", base, "--", scope)
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", scope)
    paths = (str(Path(root) / os.fsdecode(item)) for item in set((tracked + untracked).split(b"\0")) if item)
    return {path: file_sha256(path) for path in paths if applies(path)}


def baseline_file(root: str, base: str, file: Path) -> bytes | None:
    """Read a regular file from the fixed working baseline, not the index or current HEAD."""
    path = file.relative_to(Path(root).resolve()).as_posix()
    entry = git(root, "--literal-pathspecs", "ls-tree", "-z", base, "--", path)
    if not entry:
        return None
    mode, _, blob = entry.split(b"\t", 1)[0].split(b" ")
    if mode not in (b"100644", b"100755"):
        raise ValueError("Expected a regular file in the test plan")
    return git(root, "cat-file", "blob", blob.decode("ascii"))
