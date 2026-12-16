"""Real SwiftPM test and adapter acceptance for the Swift Testing profile."""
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
    "Sample/Package.swift": "// swift-tools-version: 6.0\nimport PackageDescription\n\nlet package = Package(\n    name: \"Ownership\",\n    targets: [\n        .target(name: \"Ownership\"),\n        .testTarget(name: \"OwnershipTests\", dependencies: [\"Ownership\"]),\n    ]\n)\n",
    "Sample/Sources/Ownership/Ownership.swift": "actor Gate {\n    private var started = false\n    private var released = false\n    private var startWaiter: CheckedContinuation<Void, Never>?\n    private var endWaiter: CheckedContinuation<Void, Never>?\n\n    func waitForStart() async {\n        if !started {\n            await withCheckedContinuation { startWaiter = $0 }\n        }\n    }\n\n    func work() async -> Bool {\n        started = true\n        startWaiter?.resume()\n        startWaiter = nil\n        if !released {\n            await withCheckedContinuation { endWaiter = $0 }\n        }\n        return Task.isCancelled\n    }\n\n    func release() {\n        released = true\n        endWaiter?.resume()\n        endWaiter = nil\n    }\n}\n\npublic func runCase(structured: Bool, cancelParent: Bool) async -> Bool {\n    let gate = Gate()\n    let parent = Task {\n        if structured {\n            async let child = gate.work()\n            return await child\n        }\n        let child = Task { await gate.work() }\n        return await child.value\n    }\n    await gate.waitForStart()\n    if cancelParent { parent.cancel() }\n    await gate.release()\n    return await parent.value\n}\n\n",
    "Sample/Tests/OwnershipTests/OwnershipTests.swift": "import Ownership\nimport Testing\n\n@Test func structuredChildFollowsCanceledParent() async {\n    let cancelled = await runCase(structured: true, cancelParent: true)\n    #expect(cancelled)\n}\n\n@Test func noCancellationDoesNotCancelChild() async {\n    let cancelled = await runCase(structured: true, cancelParent: false)\n    #expect(!cancelled)\n}\n",
    "Sample/.gitignore": ".build/\n.swiftpm/\n"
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
    with tempfile.TemporaryDirectory(prefix="swift-hook-state-") as state:
        env = os.environ | {k: state for k in ("TEMP", "TMP", "TMPDIR")}
        context = {"cwd": str(root), "session_id": "swift-" + uuid.uuid4().hex}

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

        for rule in (None, "backend/README.md", "backend/swift/README.md"):
            args = ["python3", str(entry), "--load-rules", "engineering"] + ([rule] if rule else [])
            assert record(args).returncode == 0
        source = "Sample/Sources/Ownership/Ownership.swift"
        file = root / source
        body = file.read_text()
        cmd = ["python3", str(hooks / "swift_verify.py"), "--root", str(root), "--project", "Sample", source]
        pre = hook("PreToolUse", tool_name="Edit", tool_input={"file_path": source})
        assert pre.returncode == 0, pre.stderr
        file.write_text(body + "\n// current source\n")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": source})
        stop("missing Swift result", 2)
        tools = Path(state) / "no swift"
        tools.mkdir()
        (tools / "git").symlink_to(shutil.which("git"))
        r = record(cmd, env | {"PATH": str(tools)})
        assert r.returncode and "expected Swift 6.4.4" in r.stderr, r.stderr
        stop("missing Swift tool", 2)
        r = record(cmd)
        assert r.returncode == 0 and '"executed": 2' in r.stdout, (r.stdout, r.stderr)
        stop("fresh full Swift test", 0)
        file.write_text(body.replace("async let child = gate.work()", "let task = Task { await gate.work() }")
                        .replace("return await child\n", "return await task.value\n"))
        stop("stale result", 2)
        r = record(cmd)
        assert r.returncode and "Expectation failed: cancelled" in r.stderr, r.stderr
        stop("failed cancellation assertion", 2)
        file.write_text(body + "\n// restored behavior\n")
        path = "Sample/Tests/OwnershipTests/OwnershipTests.swift"
        tests = root / path
        good = tests.read_text()
        for bad, expected in (
            (good.replace("@Test func structuredChild", "@Test(.disabled()) func structuredChild"),
             "Swift Testing recorded an issue or skipped a test"),
            (good.replace("#expect(cancelled)", 'withKnownIssue("fixture issue") { #expect(!cancelled) }'),
             "Swift Testing recorded an issue or skipped a test"),
            ("import Testing\n", "expected complete, unambiguous and nonempty"),
        ):
            tests.write_text(bad)
            hook("PostToolUse", tool_name="Write", tool_input={"file_path": path})
            r = record([*cmd, path])
            assert r.returncode and expected in r.stderr, r.stderr
            stop(expected, 2)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="swift synthetic project ") as tmp:
        acceptance(Path(tmp))
