"""Real Minitest and adapter acceptance for the standalone Ruby profile."""
from pathlib import Path
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

FIXTURE = {'Sample/.ai-specs-ruby.json': '{"profile":"ruby-minitest-lib-test"}\n', 'Sample/lib/worker.rb': 'def complete(item, mode)\n  finished = Queue.new\n  worker = Thread.new do\n    Thread.current.report_on_exception = false\n    raise ArgumentError, "empty item" if item.empty?\n    item.upcase\n  ensure\n    finished << :finished\n  end\n  finished.pop\n  mode == "await" ? worker.value : :success\nend\n', 'Sample/test/worker_test.rb': "require 'minitest/autorun'\nrequire_relative '../lib/worker'\nclass WorkerTest < Minitest::Test\n  def test_returns_actual_result\n    assert_equal 'RECEIPT', complete('receipt', 'await')\n  end\n  def test_propagates_failure\n    mode = 'await'\n    e = assert_raises(ArgumentError) { complete('', mode) }\n    assert_equal 'empty item', e.message\n  end\nend\n", 'Unrelated/README.md': 'sample\n'}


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
    with tempfile.TemporaryDirectory(prefix="ruby-hook-state-") as state:
        env = os.environ | {k: state for k in ("TEMP", "TMP", "TMPDIR")}
        context = {"cwd": str(root), "session_id": "ruby-" + uuid.uuid4().hex}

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

        for rule in (None, "backend/README.md", "backend/ruby/README.md"):
            args = ["python3", str(entry), "--load-rules", "engineering"] + ([rule] if rule else [])
            assert record(args).returncode == 0
        source = "Sample/lib/worker.rb"
        file = root / source
        body = file.read_text()
        cmd = ["python3", str(hooks / "ruby_verify.py"), "--root", str(root), "--project", "Sample", source]
        assert "backend/ruby/README.md" not in record(
            ["python3", str(entry), "--load-rules", "engineering", "Unrelated/README.md"]
        ).stdout
        pre = hook("PreToolUse", tool_name="Edit", tool_input={"file_path": source})
        assert pre.returncode == 0, pre.stderr
        file.write_text(body + "\n# current source\n")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": source})
        stop("missing Ruby result", 2)
        tools = Path(state) / "no ruby"
        tools.mkdir()
        (tools / "git").symlink_to(shutil.which("git"))
        r = record(cmd, env | {"PATH": str(tools)})
        assert r.returncode and "expected Ruby 3.4.13" in r.stderr, r.stderr
        stop("missing Ruby tool", 2)

        def blocked_run(command, expected):
            run = record(command)
            assert run.returncode and expected in run.stderr, (run.returncode, run.stderr)
            stop(expected, 2)

        r = record(cmd)
        assert r.returncode == 0 and '"executed": 2' in r.stdout, (r.stdout, r.stderr)
        stop("fresh full Ruby tests", 0)
        file.write_text(body.replace('mode == "await" ? worker.value : :success', ":success"))
        stop("stale Ruby result", 2)
        blocked_run(cmd, "2 failures")
        file.write_text(body)
        path = "Sample/test/worker_test.rb"
        tests = root / path
        good = tests.read_text()
        for bad in (good.replace("def test_propagates_failure", "def test_propagates_failure\n    skip 'not run'"),
                    "require 'minitest/autorun'\n"):
            tests.write_text(bad)
            hook("PostToolUse", tool_name="Write", tool_input={"file_path": path})
            blocked_run([*cmd, path], "expected all discovered Minitest cases")
        tests.write_text(good)
        (root / "Sample/.ai-specs-ruby.json").write_text("{}")
        blocked_run(cmd, "expected the committed Ruby test profile")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ruby synthetic project ") as tmp:
        acceptance(Path(tmp))
