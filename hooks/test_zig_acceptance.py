"""Real Zig compiler and adapter acceptance in Debug and ReleaseFast."""
from pathlib import Path
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

FIXTURE = {'Sample/.ai-specs-zig.json': '{"profile":"zig-single-module"}\n', 'Sample/src/root.zig': 'const std = @import("std");\n\nfn record(current: *u8, amount: u8) error{CountOverflow}!void {\n    const sum = @addWithOverflow(current.*, amount);\n    if (sum[1] != 0) return error.CountOverflow;\n    current.* = sum[0];\n}\n\nfn nextFrame(sequence: u8) u8 {\n    return sequence +% 1;\n}\n\ntest "normal and maximum admitted counts commit" {\n    var count: u8 = 250;\n    try record(&count, 4);\n    try std.testing.expectEqual(@as(u8, 254), count);\n    try record(&count, 1);\n    try std.testing.expectEqual(@as(u8, 255), count);\n}\n\ntest "overflow leaves prior state unchanged" {\n    var count: u8 = 250;\n    try std.testing.expectError(error.CountOverflow, record(&count, 6));\n    try std.testing.expectEqual(@as(u8, 250), count);\n}\n\ntest "wire sequence wraps by contract" {\n    try std.testing.expectEqual(@as(u8, 0), nextFrame(255));\n}\n\n// current work\n', 'Unrelated/README.md': 'ok\n'}


def acceptance(root):
    hooks = Path(__file__).resolve().parent
    entry = hooks / "adapter.py"
    for path, value in FIXTURE.items():
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(value)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@invalid",
                    "commit", "-qm", "fixture baseline"], cwd=root, check=True)
    with tempfile.TemporaryDirectory(prefix="zig-hook-state-") as state:
        env = os.environ | {k: state for k in ("TEMP", "TMP", "TMPDIR")}
        context = {"cwd": str(root), "session_id": "zig-" + uuid.uuid4().hex}

        def hook(event, **kw):
            return subprocess.run([sys.executable, str(entry), "--event", event], cwd=root, env=env,
                                  input=json.dumps(context | {"hook_event_name": event} | kw),
                                  text=True, capture_output=True)

        def record(args, environment=None):
            command = shlex.join(args)
            if args[1:3] == [str(entry), "--load-rules"]:
                command = f'python3 "{entry}" ' + shlex.join(args[2:])
            arguments = {"command": command, "workdir": str(root)}
            before = hook("PreToolUse", tool_name="Bash", tool_input=arguments)
            assert before.returncode == 0, (before.stdout, before.stderr)
            r = subprocess.run([sys.executable, *args[1:]], cwd=root,
                               env=environment or env, text=True, capture_output=True)
            h = hook("PostToolUse", tool_name="Bash", tool_input=arguments,
                     tool_response={"exit_code": r.returncode, "stdout": r.stdout + r.stderr})
            assert h.returncode == 0, (h.stdout, h.stderr)
            return r

        def stop(label, code):
            r = hook("Stop")
            print(label, r.returncode, r.stderr.strip(), flush=True)
            assert r.returncode == code, (label, r.stderr)

        for rule in (None, "backend/README.md", "backend/zig/README.md"):
            args = ["python3", str(entry), "--load-rules", "engineering"] + ([rule] if rule else [])
            assert record(args).returncode == 0
        source = "Sample/src/root.zig"
        file = root / source
        body = file.read_text()
        cmd = ["python3", str(hooks / "zig_verify.py"), "--root", str(root), "--project", "Sample", source]
        assert "backend/zig/README.md" not in record(
            ["python3", str(entry), "--load-rules", "engineering", "Unrelated/README.md"]
        ).stdout
        pre = hook("PreToolUse", tool_name="Edit", tool_input={"file_path": source})
        assert pre.returncode == 0, pre.stderr
        file.write_text(body + "\n// current source\n")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": source})
        stop("missing Zig result", 2)
        tools = Path(state) / "no zig"
        tools.mkdir()
        (tools / "git").symlink_to(shutil.which("git"))
        r = record(cmd, env | {"PATH": str(tools)})
        assert r.returncode and "expected Zig 0.17.1" in r.stderr, r.stderr
        stop("missing Zig tool", 2)

        r = record(cmd)
        assert r.returncode == 0 and '"executed": 3' in r.stdout, (r.stdout, r.stderr)
        stop("fresh full Zig tests in both modes", 0)
        cases = (
            (body.replace("if (sum[1] != 0) return error.CountOverflow;", "_ = sum[1];"), "TestExpectedError"),
            (re.sub(r'test "overflow leaves prior state unchanged" \{.*?\n\}',
                    'test "overflow leaves prior state unchanged" { return error.SkipZigTest; }', body, flags=re.S), "without skipping or failure"),
            ("pub const empty: u8 = 0;\n", "nonempty complete Zig test report"),
        )
        for bad, expected in cases:
            file.write_text(bad)
            stop("stale Zig result", 2)
            r = record(cmd)
            assert r.returncode and expected in r.stderr, (r.stdout, r.stderr)
            stop(expected, 2)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="zig synthetic project ") as tmp:
        acceptance(Path(tmp))
