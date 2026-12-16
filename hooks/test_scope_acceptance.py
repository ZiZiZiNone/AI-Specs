"""External acceptance for a benign two-project change; does not import candidate logic."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ENTRY = REPO / "hooks/adapter.py"
COMMON = {"README.md", "common/rules/constitution.md", "common/principles.md",
          "common/protocol/task-boundary.md", "common/protocol/task-analysis.md",
          "common/rules/communication.md", "common/protocol/final-gate.md", "common/rules/command-shell.md"}
STACK = {"backend/README.md", "backend/python/README.md", "backend/go/README.md"}

def write(root, name, content):
    path = root / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(content, encoding="utf-8")

def run(cwd, *cmd):
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)

def fixture(root):
    write(root, "app/pyproject.toml", '[project]\nname="orders"\nversion="0.1.0"\n')
    write(root, "app/orders.py", "def allowed(qty): return qty > 0\n")
    write(root, "app/test_order.py", "import unittest\nfrom orders import allowed\nclass Orders(unittest.TestCase):\n def test_order(self): self.assertTrue(allowed(1)); self.assertFalse(allowed(0))\n")
    write(root, "app/examples/__init__.py", "")
    write(root, "app/examples/test_demo.py", "import unittest\nclass Demo(unittest.TestCase):\n def test_add(self): self.assertEqual(2 + 2, 4)\n")
    write(root, "worker/go.mod", "module orders.example/worker\n\ngo 1.22\n")
    write(root, "worker/order.go", "package worker\nfunc Allowed(qty int) bool { return qty > 0 }\n")
    write(root, "worker/order_test.go", 'package worker\nimport "testing"\nfunc TestOrder(t *testing.T) { if !Allowed(1) || Allowed(0) { t.Fatal("wrong quantity validation") } }\n')
    write(root, "worker/examples/add_test.go", 'package examples\nimport "testing"\nfunc TestAdd(t *testing.T) { if 2+2!=4 { t.Fatal("wrong sum") } }\n')

def acceptance(tmp):
    root = Path(tmp)
    fixture(root)
    state_dir = root / "state"
    state_dir.mkdir()
    env = dict(os.environ, TMPDIR=str(state_dir), TEMP=str(state_dir), TMP=str(state_dir))
    ctx = {"cwd": str(root), "session_id": "scope-" + uuid.uuid4().hex}

    def hook(event, **kw):
        return subprocess.run(
            [sys.executable, str(ENTRY), "--event", event], cwd=root,
            input=json.dumps(ctx | {"hook_event_name": event} | kw),
            text=True, encoding="utf-8", capture_output=True, env=env,
        )


    def record(cwd, args, command):
        result = run(cwd, *args)
        output = result.stdout + result.stderr
        hook(
            "PostToolUse", tool_name="Bash", tool_input={"command": command, "workdir": str(cwd)},
            tool_response={"exit_code": result.returncode, "stdout": output},
        )
        return result.returncode, output
    python = "python" if os.name == "nt" else "python3"

    def load(part=None):
        args = [sys.executable, str(ENTRY), "--load-rules", "engineering"]
        command = f'{python} "{ENTRY.as_posix()}" --load-rules engineering'
        if part:
            args.append(part)
            command += f" {part}"
        code, out = record(root, args, command)
        assert code==0, out
        return {s[4:-4] for s in out.splitlines() if s.startswith("--- ") and s.endswith(" ---")}
    assert load()==COMMON
    def before(path):
        return hook("PreToolUse",tool_name="Edit",tool_input={"file_path":path})
    assert load("backend/README.md")=={"backend/README.md"}
    missing=before("app/orders.py")
    assert missing.returncode==2 and "backend/python/README.md" in missing.stderr and "backend/go/README.md" not in missing.stderr,missing.stderr
    missing=before("worker/order.go")
    assert missing.returncode==2 and "backend/go/README.md" in missing.stderr,missing.stderr
    for path in sorted(STACK):
        assert load(path)=={path}
    assert before("app/orders.py").returncode==before("worker/order.go").returncode==0
    for path in ("app/orders.py","worker/order.go"):
        hook("PostToolUse",tool_name="Write",tool_input={"file_path":path})
    def verify(where, args):
        code, output=record(root/where,args," ".join(args))
        assert code==0, output
        assert "Ran " in output if where=="app" else "ok" in output
    verify("app",[python,"-m","unittest","discover","-s","examples"])
    verify("worker",["go","test","./examples/..."])
    status_narrow=hook("Stop").returncode
    verify("app",[python,"-m","unittest","discover","-v"])
    status_one=hook("Stop").returncode
    verify("worker",["go","test","-race","./..."])
    status_both=hook("Stop").returncode
    for where, path, broken, test in (("app","app/orders.py","def allowed(qty): return True\n",[python,"-m","unittest","discover"]),
                                       ("worker","worker/order.go","package worker\nfunc Allowed(qty int) bool { return true }\n",["go","test","./..."])):
        original = (root/path).read_text()
        write(root,path,broken)
        assert run(root/where,*test).returncode != 0
        write(root,path,original)
    actual=(status_narrow,status_one,status_both)
    print("narrow checks, one full check, both full checks:", actual)
    assert actual == (2, 2, 0)


if __name__ == "__main__":
    if not shutil.which("go"):
        sys.exit("BLOCKED: Go is required for the mixed-stack smoke.")
    with tempfile.TemporaryDirectory(prefix="scope ") as tmp:
        acceptance(tmp)
