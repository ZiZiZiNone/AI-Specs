"""Real package:test VM and adapter acceptance for the standalone Dart profile."""
from pathlib import Path
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

FIXTURE = {'Sample/.ai-specs-dart.json': '{"profile":"dart-vm-package-test"}\n', 'Sample/pubspec.yaml': "name: two_workers\nenvironment:\n  sdk: '>=3.14.4 <4.0.0'\ndev_dependencies:\n  test: 1.34.0\n", 'Sample/lib/workers.dart': "import 'dart:async';\n\nFuture<int> runExternalWork(\n    Future<void> ready, List<String> marks, bool Function() stopped) async {\n  await ready;\n  if (stopped()) return 0;\n  marks.add('archived');\n  return 7;\n}\n\n// current work\n", 'Sample/test/workers_test.dart': "import 'dart:async';\nimport 'package:test/test.dart';\nimport 'package:two_workers/workers.dart';\n\nvoid main() {\n  for (final stopOnError in [false, true]) {\n    test('eager error with owner stop=$stopOnError', () async {\n      final fail = Completer<int>();\n      final ready = Completer<void>();\n      final marks = <String>[];\n      var stopped = false;\n      final second = runExternalWork(ready.future, marks, () => stopped);\n      final firstError = expectLater(\n        Future.wait([fail.future, second], eagerError: true),\n        throwsStateError,\n      );\n      fail.completeError(StateError('first task failed'));\n      await firstError;\n      expect(marks, isEmpty);\n      stopped = stopOnError;\n      ready.complete();\n      expect(await second, stopOnError ? 0 : 7);\n      expect(marks, stopOnError ? isEmpty : ['archived']);\n    });\n  }\n\n  test('record wait separates failure from successful result', () async {\n    final failed = Future<int>.error(StateError('first task failed'));\n    final succeeded = Future<int>.value(7);\n    try {\n      await (failed, succeeded).wait;\n      fail('expected a partial result');\n    } on ParallelWaitError<(int?, int?), (AsyncError?, AsyncError?)> catch (e) {\n      expect(e.values, (null, 7));\n      expect(e.errors.$1?.error, isA<StateError>());\n      expect(e.errors.$2, isNull);\n    }\n  });\n}\n", 'Sample/.gitignore': '.dart_tool/\n', 'Unrelated/README.md': 'sample\n'}
FIXTURE["Sample/pubspec.lock"] = (Path(__file__).parent / "fixtures/dart/pubspec.lock").read_text()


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
    with tempfile.TemporaryDirectory(prefix="dart-hook-state-") as state:
        env = os.environ | {k: state for k in ("TEMP", "TMP", "TMPDIR")}
        context = {"cwd": str(root), "session_id": "dart-" + uuid.uuid4().hex}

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

        for rule in (None, "backend/README.md", "backend/dart/README.md"):
            args = ["python3", str(entry), "--load-rules", "engineering"] + ([rule] if rule else [])
            assert record(args).returncode == 0
        source = "Sample/lib/workers.dart"
        file = root / source
        body = file.read_text()
        cmd = ["python3", str(hooks / "dart_verify.py"), "--root", str(root), "--project", "Sample", source]
        assert "backend/dart/README.md" not in record(
            ["python3", str(entry), "--load-rules", "engineering", "Unrelated/README.md"]
        ).stdout
        pre = hook("PreToolUse", tool_name="Edit", tool_input={"file_path": source})
        assert pre.returncode == 0, pre.stderr
        file.write_text(body + "\n// current source\n")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": source})
        stop("missing Dart result", 2)
        tools = Path(state) / "no dart"
        tools.mkdir()
        (tools / "git").symlink_to(shutil.which("git"))
        r = record(cmd, env | {"PATH": str(tools)})
        assert r.returncode and "expected Dart SDK 3.14.4" in r.stderr, r.stderr
        stop("missing Dart tool", 2)

        def blocked_run(command, expected, environment=None):
            run = record(command, environment)
            assert run.returncode and expected in run.stderr, (run.returncode, run.stderr)
            stop(expected, 2)

        r = record(cmd)
        assert r.returncode == 0 and '"executed": 3' in r.stdout, (r.stdout, r.stderr)
        stop("fresh full Dart tests", 0)
        file.write_text(body.replace("if (stopped()) return 0;", "if (false) return 0;"))
        stop("stale Dart result", 2)
        blocked_run(cmd, '"result":"failure"')
        file.write_text(body)
        path = "Sample/test/workers_test.dart"
        tests = root / path
        good = tests.read_text()
        for bad, expected in (
            (good.rsplit("  });", 1)[0] + "  }, skip: true);\n}\n", "without skipping or retrying"),
            ("void main() {}\n", "No tests were found"),
        ):
            tests.write_text(bad)
            hook("PostToolUse", tool_name="Write", tool_input={"file_path": path})
            blocked_run([*cmd, path], expected)
        tests.write_text(good)
        blocked_run(cmd, "offline", env | {"PUB_CACHE": str(Path(state) / "empty-cache")})
        (root / "Sample/dart_test.yaml").write_text("tags: {}")
        blocked_run(cmd, "without test or dependency overrides")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="dart synthetic project ") as tmp:
        acceptance(Path(tmp))
