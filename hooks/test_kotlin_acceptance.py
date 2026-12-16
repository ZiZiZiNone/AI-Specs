"""Real opt-in Kotlin CLI and JUnit adapter acceptance. No Gradle required."""
from pathlib import Path
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

FIXTURE = {
    "Orders/src/main/kotlin/Orders.kt": "import java.io.IOException\n\nsuspend fun loadTotal(load: suspend () -> Int): Int =\n    try { load() } catch (e: IOException) { -1 }\n",
    "Orders/src/test/kotlin/OrdersTest.kt": "import java.io.IOException\nimport kotlinx.coroutines.*\nimport org.junit.Assert.assertEquals\nimport org.junit.Test\n\nclass OrdersTest {\n    @Test fun handledIO() = runBlocking {\n        assertEquals(7, loadTotal { 7 })\n        assertEquals(-1, loadTotal { throw IOException(\"unavailable\") })\n    }\n\n    @Test fun canceledLoadNeverWrites() = runBlocking {\n        val started = CompletableDeferred<Unit>()\n        val writes = mutableListOf<Int>()\n        var cleaned = 0\n        val worker = launch {\n            try {\n                writes += loadTotal {\n                    started.complete(Unit)\n                    awaitCancellation()\n                }\n            } finally {\n                cleaned++\n            }\n        }\n        started.await()\n        worker.cancelAndJoin()\n        assertEquals(emptyList<Int>(), writes)\n        assertEquals(1, cleaned)\n    }\n}\n",
    "Orders/.ai-specs-kotlin.json": "{\"profile\":\"jvm-junit4-kotlinc\"}\n"
}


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
    with tempfile.TemporaryDirectory(prefix="kotlin-hook-state-") as state:
        env = os.environ | {k: state for k in ("TEMP", "TMP", "TMPDIR")}
        context = {"cwd": str(root), "session_id": "kotlin-" + uuid.uuid4().hex}

        def hook(event, **kw):
            return subprocess.run([sys.executable, str(entry), "--event", event], cwd=root, env=env,
                                  input=json.dumps(context | {"hook_event_name": event} | kw),
                                  text=True, capture_output=True)

        def record(args, environment=None):
            command = shlex.join(args)
            if args[1:3] == [str(entry), "--load-rules"]:
                command = f'python3 "{entry}" ' + shlex.join(args[2:])
            tool_input = {"command": command, "workdir": str(root)}
            before = hook("PreToolUse", tool_name="Bash", tool_input=tool_input)
            assert before.returncode == 0, (before.stdout, before.stderr)
            r = subprocess.run([sys.executable, *args[1:]], cwd=root, env=environment or env,
                               text=True, capture_output=True)
            h = hook("PostToolUse", tool_name="Bash", tool_input=tool_input,
                     tool_response={"exit_code": r.returncode, "stdout": r.stdout + r.stderr})
            assert h.returncode == 0, (h.stdout, h.stderr)
            return r

        def stop(label, expected):
            r = hook("Stop")
            print(label, r.returncode, r.stderr.strip(), flush=True)
            assert r.returncode == expected, (label, r.stderr)

        for rule in (None, "backend/README.md", "backend/kotlin/README.md"):
            assert record(["python3", str(entry), "--load-rules", "engineering"] + ([rule] if rule else [])).returncode == 0
        source = "Orders/src/main/kotlin/Orders.kt"
        file = root / source
        body = file.read_text()
        declaration = root / "Orders/.ai-specs-kotlin.json"
        cmd = ["python3", str(hooks / "kotlin_verify.py"), "--root", str(root), "--project", "Orders", source]
        pre = hook("PreToolUse", tool_name="Edit", tool_input={"file_path": source})
        assert pre.returncode == 0, pre.stderr
        file.write_text(body + "\n// changed source\n")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": source})
        stop("missing tests", 2)
        no_compiler = Path(state) / "no compiler"
        no_compiler.mkdir()
        for name in ("git", "java"):
            (no_compiler / name).symlink_to(shutil.which(name))
        r = record(cmd, env | {"PATH": str(no_compiler)})
        assert r.returncode and "kotlinc or java is missing" in r.stderr, r.stderr
        stop("missing tool", 2)
        original = declaration.read_text()
        declaration.write_text(original + "\n")
        stop("changed declaration", 2)
        declaration.write_text(original)
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": declaration.relative_to(root).as_posix()})
        r = record(cmd)
        assert r.returncode == 0 and '"executed": 2' in r.stdout, (r.stdout, r.stderr)
        stop("fresh full run", 0)
        file.write_text(body.replace("try { load() } catch (e: IOException) { -1 }",
                                     "runCatching { load() }.getOrElse { -1 }"))
        stop("stale result", 2)
        r = record(cmd)
        assert r.returncode and "expected:<[]> but was:<[-1]>" in r.stderr, r.stderr
        stop("broken cancellation behavior", 2)
        file.write_text(body + "\n// restored behavior\n")
        test = root / "Orders/src/test/kotlin/OrdersTest.kt"
        valid_test = test.read_text()
        for content, expected in (
            (valid_test.replace("@Test fun canceledLoadNeverWrites", "@org.junit.Ignore @Test fun canceledLoadNeverWrites"),
             "JUNIT-EVIDENCE 1 1 0 expected=2"),
            (valid_test.replace("val started = CompletableDeferred<Unit>()",
                                "org.junit.Assume.assumeTrue(false)\n        val started = CompletableDeferred<Unit>()"),
             "JUNIT-EVIDENCE 2 0 0 expected=2 assumptions=1"),
            ("class NoTests\n", "no JUnit tests found"),
        ):
            test.write_text(content)
            hook("PostToolUse", tool_name="Write", tool_input={"file_path": test.relative_to(root).as_posix()})
            r = record([*cmd, test.relative_to(root).as_posix()])
            assert r.returncode and expected in r.stderr, r.stderr
            stop(expected, 2)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="kotlin synthetic project ") as tmp:
        acceptance(Path(tmp))
