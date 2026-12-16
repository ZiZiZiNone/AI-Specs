"""Exercise missing Rust target coverage with real Cargo on a synthetic cart."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid

entry = Path(__file__).resolve().with_name("adapter.py")
cargo = shutil.which("cargo")
if cargo is None:
    sys.exit("BLOCKED: Cargo is required for the Rust acceptance test.")
env = dict(os.environ)

with tempfile.TemporaryDirectory(prefix="cargo-scope-") as tmp:
    root = Path(tmp)
    for folder in ("src", "tests"):
        (root / folder).mkdir()
    (root / "Cargo.toml").write_text('[package]\nname = "cart_example"\nversion = "0.1.0"\nedition = "2021"\n', encoding="utf-8")
    change = root / "src/lib.rs"
    code = '''pub fn line_total() -> u32 { %s }
#[cfg(test)]
mod tests { #[test] fn label_shows() { assert_eq!(["Order", "total"].join(" "), "Order total"); } }
'''
    change.write_text(code % 4, encoding="utf-8")
    (root / "tests/cart_total.rs").write_text(
        '#[test] fn cart_total() { assert_eq!(cart_example::line_total(), 3); }\n', encoding="utf-8")

    def run(*args, **kw):
        return subprocess.run(args, cwd=root, env=env, encoding="utf-8", capture_output=True, **kw)

    run("git", "init", "-q", check=True)
    run("git", "add", ".", check=True)
    run("git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "Fixture", check=True)
    scratch = root / ".git" / "scratch"
    scratch.mkdir()
    env.update(TMPDIR=str(scratch), TMP=str(scratch), TEMP=str(scratch), CARGO_TARGET_DIR=str(root / ".git" / "target"))

    def scenario(quantity, options):
        run("git", "restore", str(change), check=True)
        session = "rust-" + uuid.uuid4().hex

        def hook(event, **kw):
            message = json.dumps({"cwd": str(root), "session_id": session, "hook_event_name": event, **kw})
            return run(sys.executable, str(entry), "--event", event, input=message)

        def observe(args, label):
            inp = {"command": label, "workdir": str(root)}
            before = hook("PreToolUse", tool_name="Bash", tool_input=inp)
            assert before.returncode == 0, before.stderr
            result = run(*args)
            callback = hook("PostToolUse", tool_name="Bash", tool_input=inp,
                            tool_response={"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
            assert callback.returncode == 0, callback.stderr
            return result

        for page in ("", "backend/README.md", "backend/rust/README.md"):
            flags = ["--load-rules", "engineering", *([page] if page else [])]
            load = observe([sys.executable, str(entry), *flags], f'python3 "{entry}" ' + " ".join(flags))
            assert load.returncode == 0, load.stderr
            if page:
                assert f"--- {page} ---" in load.stdout, load.stdout
        before = hook("PreToolUse", tool_name="Edit", tool_input={"file_path": str(change)})
        assert before.returncode == 0, before.stderr
        shutil.rmtree(env["CARGO_TARGET_DIR"], ignore_errors=True)
        change.write_text(code % quantity, encoding="utf-8")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": str(change)})
        args = ("test", *options)
        check = observe([str(cargo), *args], "cargo " + " ".join(args))
        marker = "test cart_total ..." in check.stdout
        if check.returncode != 0 and not marker: print(check.stderr[:1500])
        stop = hook("Stop")
        print("cargo:", args, "test:", check.returncode, "integration target observed:", marker, "hook:", stop.returncode)
        if stop.stderr:
            print(stop.stderr.strip())
        return check.returncode, marker, stop.returncode

    narrow = scenario(0, ("--lib",))
    broken = scenario(0, ())
    fixed = scenario(3, ("--color", "never"))
    assert narrow[:2] == (0, False) and broken[:2] == (101, True) and fixed[:2] == (0, True)
    result = tuple(x[2] for x in (narrow, broken, fixed))
    print("narrow / failed complete / passed complete:", result)
    assert result == (2, 2, 0)
