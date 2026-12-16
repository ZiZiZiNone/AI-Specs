"""Verify the complete built-in Zig suite for a standalone single module."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from verification_inputs import fingerprint

DECLARATION = ".ai-specs-zig.json"
PROFILE = {"profile": "zig-single-module"}


def command(args, cwd, env=None):
    r = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=120)
    output = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", r.stdout + r.stderr)
    if r.returncode:
        raise ValueError(f"{Path(args[0]).name} exited {r.returncode}: {output[-3400:]}")
    return output


def cases(output):
    summary = re.findall(r"(?m)^All (\d+) tests? passed\.$", output)
    rows = re.findall(r"(?m)^(\d+)/(\d+) (root\.test\..+?)\.\.\.OK$", output)
    count = len(rows)
    if (count < 1 or summary != [str(count)]
            or [(int(index), int(total)) for index, total, _ in rows] != [(i, count) for i in range(1, count + 1)]
            or len({name for _, _, name in rows}) != count or re.search(r"(?m)\.\.\.(SKIP|FAIL)", output)):
        raise ValueError("expected a nonempty complete Zig test report without skipping or failure")
    return {name for _, _, name in rows}


def verify(project, changed, out):
    source = project / "src/root.zig"
    if (changed != [source] or not source.is_file() or set(project.rglob("*.zig")) != {source}
            or (project / "build.zig.zon").exists()):
        raise ValueError("expected the standalone src/root.zig module without a package build")
    zig = shutil.which("zig")
    env = os.environ | {"ZIG_GLOBAL_CACHE_DIR": str(out / "global"), "ZIG_LOCAL_CACHE_DIR": str(out / "local"),
                        "NO_COLOR": "1"}
    if not zig or command([zig, "version"], project, env).strip() != "0.17.1":
        raise ValueError("expected Zig 0.17.1")
    results = [cases(command([zig, "test", "-O", mode, "src/root.zig"], project, env))
               for mode in ("Debug", "ReleaseFast")]
    if results[0] != results[1]:
        raise ValueError("Debug and ReleaseFast executed different Zig tests")
    return len(results[0])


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
        raise ValueError("expected the committed Zig test profile")
    sources = sorted(set(args.sources))
    with tempfile.TemporaryDirectory(prefix="zig-verify ") as tmp:
        out = Path(tmp).resolve()
        snapshot = out / "source"
        snapshot.mkdir()
        before = fingerprint(root, snapshot=snapshot)
        if fingerprint(root, contents=snapshot) != before:
            raise ValueError("snapshot does not match original inputs")
        count = verify(snapshot / args.project, [snapshot / p for p in sources], out)
        if fingerprint(root) != before or fingerprint(root, contents=snapshot) != before:
            raise ValueError("sources changed during Zig verification")
    print("ZIG-RECEIPT " + json.dumps({"project": args.project, "sources": sources,
                                      "executed": count, "fingerprint": before}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
