"""Real LuaUnit suite and adapter acceptance, including false greens."""
import argparse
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

FIXTURE = {
    "Sample/.ai-specs-lua.json": '{"profile":"lua-luaunit"}\n',
    "Sample/src/events.lua": """local M = {}
function M.active(queue, last)
    local result = {}
    for index = 1, last do
        if queue[index] ~= nil then
            result[#result + 1] = queue[index]
        end
    end
    return result
end
return M
""",
    "Sample/tests/suite.lua": """local lu = require("luaunit")
local events = require("events")
return {
    testEmpty = function() lu.assertEquals(events.active({}, 0), {}) end,
    testDense = function() lu.assertEquals(events.active({"join", "move"}, 2), {"join", "move"}) end,
    testSparse = function()
        lu.assertEquals(events.active({[1]="join", [3]=false, [4]="leave"}, 4), {"join", false, "leave"})
    end,
}
""",
    "Unrelated/README.md": 'ok\n',
}


def acceptance(root, luaunit):
    hooks = Path(__file__).resolve().parent
    entry = hooks / "adapter.py"
    for path, value in FIXTURE.items():
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(value)
    library = root / "Sample/vendor/luaunit.lua"
    library.parent.mkdir()
    shutil.copyfile(luaunit, library)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@invalid",
                    "commit", "-qm", "fixture baseline"], cwd=root, check=True)
    with tempfile.TemporaryDirectory(prefix="lua-hook-state-") as state:
        env = os.environ | {k: state for k in ("TEMP", "TMP", "TMPDIR")}
        context = {"cwd": str(root), "session_id": "lua-" + uuid.uuid4().hex}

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

        assert hook("Stop").returncode == 0
        for rule in (None, "backend/README.md", "backend/lua/README.md"):
            args = ["python3", str(entry), "--load-rules", "engineering"] + ([rule] if rule else [])
            assert record(args).returncode == 0
        source = "Sample/src/events.lua"
        file = root / source
        body = file.read_text()
        cmd = ["python3", str(hooks / "lua_verify.py"), "--root", str(root), "--project", "Sample", source]
        assert "backend/lua/README.md" not in record(
            ["python3", str(entry), "--load-rules", "engineering", "Unrelated/README.md"]
        ).stdout
        pre = hook("PreToolUse", tool_name="Edit", tool_input={"file_path": source})
        assert pre.returncode == 0, pre.stderr
        file.write_text(body + "\n-- current source\n")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": source})
        stop("missing Lua result", 2)
        tools = Path(state) / "no lua"
        tools.mkdir()
        (tools / "git").symlink_to(shutil.which("git"))
        r = record(cmd, env | {"PATH": str(tools)})
        assert r.returncode and "expected Lua 5.5.1" in r.stderr, r.stderr
        stop("missing Lua tool", 2)

        r = record(cmd)
        assert r.returncode == 0 and '"executed": 3' in r.stdout, (r.stdout, r.stderr)
        stop("fresh complete LuaUnit tests", 0)
        suite = root / "Sample/tests/suite.lua"
        suite_body = suite.read_text()
        cases = (
            (file, body.replace("for index = 1, last do", "for index in ipairs(queue) do"), "did not pass"),
            (suite, suite_body.replace("testSparse = function()", 'testSparse = function() lu.skip("demo")'), "did not pass"),
            (suite, "return {}\n", "no LuaUnit tests"),
            (suite, "os.exit(0)\n", "nonempty complete LuaUnit test report"),
        )
        for target, bad, expected in cases:
            original = target.read_text()
            target.write_text(bad)
            stop("stale Lua result", 2)
            scoped_cmd = cmd if target == file else cmd + ["Sample/tests/suite.lua"]
            r = record(scoped_cmd)
            assert r.returncode and expected in r.stderr, (r.stdout, r.stderr)
            stop(expected, 2)
            target.write_text(original)
        dependency = library.read_bytes()
        library.write_bytes(dependency + b"\n")
        r = record(cmd + ["Sample/vendor/luaunit.lua"])
        assert r.returncode and "expected pure Lua sources" in r.stderr, (r.stdout, r.stderr)
        stop("modified verifier dependency", 2)
        library.write_bytes(dependency)



if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--luaunit", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lua synthetic project ") as tmp:
        acceptance(Path(tmp), args.luaunit)
