"""Verify a complete LuaUnit suite in a standalone Lua project."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from verification_inputs import fingerprint

DECLARATION = ".ai-specs-lua.json"
PROFILE = {"profile": "lua-luaunit"}


def command(args, cwd, env=None):
    r = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=120)
    output = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", r.stdout + r.stderr)
    if r.returncode:
        raise ValueError(f"{Path(args[0]).name} exited {r.returncode}: {output[-3400:]}")
    return output


LUAUNIT_SHA = "150ed14606ea66c6a02b3142dde02bdf6d48764fcd2af6bf85bfecd7d98a7d0b"
SUITE_RUNNER = Path(__file__).resolve().with_name("LuaUnitSuite.lua")


def verify(project, changed):
    suite = project / "tests/suite.lua"
    library = project / "vendor/luaunit.lua"
    src = project / "src"
    if (not suite.is_file() or not all(p == suite or p.is_relative_to(src) for p in changed)
            or any(p != suite and p != library and not p.is_relative_to(src) for p in project.rglob("*.lua"))
            or any(project.glob("*.rockspec")) or not list(src.rglob("*.lua"))):
        raise ValueError("expected pure Lua sources under src/ and the complete tests/suite.lua")
    if not library.is_file() or hashlib.sha256(library.read_bytes()).hexdigest() != LUAUNIT_SHA:
        raise ValueError("expected the unmodified LuaUnit 3.5 library in vendor/luaunit.lua")
    lua = shutil.which("lua")
    if not lua or not re.match(r"^Lua 5\.5\.1[ \t]", command([lua, "-E", "-v"], project)):
        raise ValueError("expected Lua 5.5.1")
    output = command([lua, "-E", str(SUITE_RUNNER)], project)
    plans = re.findall(r"(?m)^1\.\.(\d+)$", output)
    rows = re.findall(r"(?m)^ok +([0-9]+)\ttest([A-Za-z0-9_]+)$", output)
    count = len(rows)
    if (count < 1 or plans != [str(count)]
            or re.findall(r"(?m)^LUAUNIT-EXECUTED (\d+)$", output) != [str(count)]
            or [int(index) for index, _ in rows] != list(range(1, count + 1))
            or len({name for _, name in rows}) != count
            or re.search(r"(?mi)^(?:not ok\b|ok .*# (?:SKIP|TODO)\b)", output)):
        raise ValueError("expected a nonempty complete LuaUnit test report")
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("sources", nargs="+")
    args = parser.parse_args()
    root = args.root.resolve()
    if not sys.platform.startswith("linux") or Path(command(["git", "rev-parse", "--show-toplevel"], root).strip()) != root:
        raise ValueError("expected a Linux Git worktree root")
    for value in (args.project, *args.sources):
        path = Path(value)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != value:
            raise ValueError("expected canonical paths relative to the Git root")
    marker = root / args.project / DECLARATION
    initial = command(["git", "show", "HEAD:" + marker.relative_to(root).as_posix()], root)
    if marker.is_symlink() or marker.read_text() != initial or json.loads(initial) != PROFILE:
        raise ValueError("expected the committed LuaUnit test profile")
    sources = sorted(set(args.sources))
    with tempfile.TemporaryDirectory(prefix="lua-verify ") as tmp:
        out = Path(tmp).resolve()
        snapshot = out / "source"
        snapshot.mkdir()
        before = fingerprint(root, snapshot=snapshot)
        if fingerprint(root, contents=snapshot) != before:
            raise ValueError("snapshot does not match original inputs")
        count = verify(snapshot / args.project, [snapshot / p for p in sources])
        if fingerprint(root) != before or fingerprint(root, contents=snapshot) != before:
            raise ValueError("sources changed during Lua verification")
    print("LUA-RECEIPT " + json.dumps({"project": args.project, "sources": sources,
                                      "executed": count, "fingerprint": before}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
