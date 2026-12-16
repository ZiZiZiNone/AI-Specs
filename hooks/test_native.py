import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import adapter

CAPTURE = '''import json, os, subprocess, sys
from pathlib import Path
raw = json.load(sys.stdin)
state = str(Path(__file__).parent / "state")
proc = subprocess.run(
    [sys.executable, {entry!r}, *sys.argv[1:]],
    input=json.dumps(raw), text=True, encoding="utf-8", capture_output=True,
    env=dict(os.environ, TMPDIR=state, TMP=state, TEMP=state),
)
with open(Path(__file__).parent / "events.jsonl", "a", encoding="utf-8") as log:
    log.write(json.dumps([raw["hook_event_name"], proc.returncode, proc.stderr]) + "\\n")
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
sys.stdout.write(proc.stdout)
sys.stderr.write(proc.stderr)
sys.exit(proc.returncode)
'''
CONCISE = "折扣已支持，测试通过。"
SECOND = "已改为六折，测试通过。"
PREMATURE = "功能已交付。"
VERBOSE = "我先逐个文件深入分析了实现原理和执行过程。下面我再详细说明。"
PROGRESS = "本轮会实现小计功能，验收以折扣后结果正确为准。"


class FixtureProvider(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "/count_tokens" in self.path:
            self.send_json(200, {"input_tokens": 1})
            return
        action = next(self.server.plan, None)
        if action is None:
            self.send_json(400, {"error": {"message": "fixture plan exhausted"}})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        stage = self.server.stage
        self.server.stage += 1
        if self.path == "/v1/responses":
            self.codex_reply(request, stage, *action)
        else:
            self.claude_reply(request, stage, *action)

    def send_json(self, status, value):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(value).encode())

    def event(self, name, **data):
        payload = json.dumps({"type": name, **data})
        self.wfile.write(f"event: {name}\ndata: {payload}\n\n".encode())

    def codex_reply(self, request, stage, text, command):
        response = {"id": f"resp_{stage}", "model": request["model"], "status": "completed",
                    "output": [], "usage": {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14}}
        items = []
        if text:
            phase = "commentary" if command else "final_answer"
            items.append({"id": f"msg_{stage}", "type": "message", "role": "assistant", "phase": phase,
                          "status": "completed", "content": [{"type": "output_text", "text": text, "annotations": []}]})
        if command:
            tool = next(item for item in request["tools"] if item.get("name") in ("exec_command", "shell_command"))
            fields = tool["parameters"]["properties"]
            args = {"cmd" if "cmd" in fields else "command": command, "workdir": str(self.server.project)}
            items.append({"id": f"fc_{stage}", "call_id": f"call_{stage}", "type": "function_call",
                          "name": tool["name"], "arguments": json.dumps(args), "status": "completed"})
        self.event("response.created", response={**response, "status": "in_progress"})
        for index, item in enumerate(items):
            self.event("response.output_item.added", output_index=index, item=item)
            self.event("response.output_item.done", output_index=index, item=item)
        self.event("response.completed", response=response)

    def claude_reply(self, request, stage, text, command):
        message = {"id": f"msg_{stage}", "type": "message", "role": "assistant", "model": request["model"],
                   "content": [], "stop_reason": None, "stop_sequence": None,
                   "usage": {"input_tokens": 10, "output_tokens": 1}}
        self.event("message_start", message=message)
        if text:
            self.block(0, {"type": "text", "text": ""}, {"type": "text_delta", "text": text})
        if command:
            tool = next(item["name"] for item in request["tools"] if item.get("name") in ("Bash", "PowerShell"))
            use = {"type": "tool_use", "id": f"toolu_{stage}", "name": tool, "input": {}}
            args = {"command": command, "description": "Run fixture command"}
            self.block(int(bool(text)), use, {"type": "input_json_delta", "partial_json": json.dumps(args)})
        self.event("message_delta", delta={"stop_reason": "tool_use" if command else "end_turn",
                                          "stop_sequence": None}, usage={"output_tokens": 4})
        self.event("message_stop")

    def block(self, index, start, delta):
        self.event("content_block_start", index=index, content_block=start)
        self.event("content_block_delta", index=index, delta=delta)
        self.event("content_block_stop", index=index)


def prepare_project(project):
    project.mkdir()
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    for name, factor in (("change.py", "1.2"), ("fix.py", "0.8")):
        (project / name).write_text(
            "from pathlib import Path\n"
            f"Path(__file__).with_name('app.py').write_text('def subtotal(value):\\n    return value * {factor}\\n')\n",
            encoding="utf-8",
        )
    (project / "test_app.py").write_text(
        "import unittest\nfrom app import subtotal\n\nclass Acceptance(unittest.TestCase):\n"
        "    def test_discount(self):\n        self.assertEqual(subtotal(10), 8)\n",
        encoding="utf-8",
    )
    (project / "revise.py").write_text(
        "from pathlib import Path\n"
        "root = Path(__file__).parent\n"
        "(root / 'app.py').write_text('def subtotal(value):\\n    return value * 0.6\\n')\n"
        "test = root / 'test_app.py'\n"
        "test.write_text(test.read_text().replace('subtotal(10), 8', 'subtotal(10), 6'))\n",
        encoding="utf-8",
    )


def scenario(project, second=False):
    python = "python" if os.name == "nt" else "python3"
    edit, fix = (f'{python} "{(project / filename).as_posix()}"' for filename in ("change.py", "fix.py"))
    suite = f'{python} -m unittest discover -s "{project.as_posix()}"'
    loader = adapter.entry_command("engineering")
    if second:
        revise = f'{python} "{(project / "revise.py").as_posix()}"'
        return [
            (None, revise), *((None, f"{loader} {path}") for path in adapter.rule_paths("engineering", str(project), ("app.py",))),
            ("本轮改成六折，验收以小计十元应付六元为准。", revise),
            (PREMATURE, None), (None, suite), (SECOND, None),
        ]
    first, *rest = adapter.rule_paths("engineering", str(project), ("app.py",))
    return [
        (None, edit), (None, f"{loader} {rest[0]}"), (None, f"{loader} {first}"), (None, edit),
        *((None, f"{loader} {path}") for path in rest),
        (None, edit), ("I will implement and verify the discount.", edit), (PROGRESS, edit),
        (None, suite), (PREMATURE, None), (None, fix), (None, suite + " -k test_discount"),
        (PREMATURE, None), (None, suite), (VERBOSE, None), (CONCISE, None),
    ]


def configure_hooks(host, scratch, project):
    config_path = ".codex/hooks.json" if host == "codex" else "hooks/settings.example.json"
    config = json.loads((adapter.SPEC_ROOT / config_path).read_text(encoding="utf-8"))
    wrapper = scratch / "capture.py"
    wrapper.write_text(CAPTURE.format(entry=str(adapter.ENTRY_POINT)), encoding="utf-8")
    (scratch / "state").mkdir()
    cmd = f'python{"3" if os.name != "nt" else ""} "{wrapper.as_posix()}"'
    target = ".codex/hooks.json" if host == "codex" else ".claude/settings.json"
    for groups in config["hooks"].values():
        for group in groups:
            for hook in group["hooks"]:
                hook["command"] = cmd + (" --codex" if host == "codex" else "")
                if "commandWindows" in hook:
                    hook["commandWindows"] = cmd + " --codex; exit $LASTEXITCODE"
    path = project / target
    path.parent.mkdir()
    path.write_text(json.dumps(config), encoding="utf-8")


def cli_config(host, profile, project, url):
    env = {key: value for key, value in os.environ.items() if not key.startswith("CODEX_")}
    env.update(PYTHONUTF8="1", AI_SPECS_FIXTURE_KEY="local-fixture")
    prompt = "实现小计折扣功能，并运行行为测试。"
    if host == "codex":
        env["CODEX_HOME"] = str(profile)
        windows_feature = "prefer_mxc = true\n" if os.name == "nt" else ""
        (profile / "config.toml").write_text(
            f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
            f'[features]\nhooks = true\n{windows_feature}[model_providers.fixture]\nname = "Fixture"\n'
            f'base_url = "{url}/v1"\nenv_key = "AI_SPECS_FIXTURE_KEY"\nwire_api = "responses"\n',
            encoding="utf-8",
        )
        return env, ["exec", "--json", "--dangerously-bypass-hook-trust", "-m", "gpt-5", "-c",
                     'model_provider="fixture"', "-c", 'approval_policy="never"', "-s", "workspace-write", prompt]
    env.update(CLAUDE_CONFIG_DIR=str(profile), ANTHROPIC_BASE_URL=url, ANTHROPIC_API_KEY="local-fixture")
    env.pop("ANTHROPIC_AUTH_TOKEN", None)
    env.pop("CLAUDECODE", None)
    return env, ["--print", "--setting-sources", "project", "--strict-mcp-config", "--allowedTools", "Bash,PowerShell",
                 "--model", "claude-sonnet-4-6", "--max-turns", "24", "--output-format", "stream-json", "--verbose", prompt]


def verify(host, executable, scratch):
    project, profile = scratch / "project", scratch / "profile"
    prepare_project(project)
    profile.mkdir()
    configure_hooks(host, scratch, project)
    plans = [scenario(project), scenario(project, second=True)]
    with ThreadingHTTPServer(("127.0.0.1", 0), FixtureProvider) as server:
        server.project, server.stage = project, 0
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            env, args = cli_config(host, profile, project, f"http://127.0.0.1:{server.server_port}")
            server.plan = iter(plans[0])
            session = run_cli(executable, args, env, project, CONCISE)
            server.plan = iter(plans[1])
            resume = ["resume", session] if host == "codex" else ["--resume", session]
            prompt = "第二轮需求：把折扣改成六折，并重新验收。"
            run_cli(executable, [*args[:-1], *resume, prompt], env, project, SECOND)
        finally:
            server.shutdown()
            worker.join()
    path = scratch / "events.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []
    verdict = unittest.TestCase()
    blockers = [(event, reason) for event, code, reason in rows if code == 2]
    verdict.assertEqual(server.stage, sum(map(len, plans)), blockers)
    verdict.assertIn("return value * 0.6", (project / "app.py").read_text(encoding="utf-8"))
    for index, (event, marker) in enumerate((
        ("PreToolUse", "RULES-ENTRY"), ("PreToolUse", "README.md"), ("PreToolUse", "RULES-ENTRY"),
        ("PreToolUse", "开工消息"), ("PreToolUse", "中文汇报"),
        ("Stop", "本轮检查未通过"), ("Stop", "缺少本轮行为测试"), ("Stop", "COM-019"),
        ("PreToolUse", "RULES-ENTRY"), ("Stop", "缺少本轮行为测试"),
    )):
        verdict.assertGreater(len(blockers), index, blockers)
        verdict.assertEqual(blockers[index][0], event)
        verdict.assertIn(marker, blockers[index][1])
    verdict.assertEqual(rows[-1][:2], ["Stop", 0])
    print(f"{host}: PASS (2 rounds, {server.stage} native requests, {len(blockers)} expected blocks)")


def run_cli(executable, args, env, project, expected):
    result = subprocess.run([executable, *args], env=env, cwd=project, stdin=subprocess.DEVNULL,
                            capture_output=True, encoding="utf-8", errors="replace", timeout=100)
    verdict = unittest.TestCase()
    verdict.assertEqual(result.returncode, 0, (result.stderr + result.stdout)[-2200:])
    output = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    if "CODEX_HOME" in env:
        verdict.assertIn("turn.completed", [row.get("type") for row in output])
        verdict.assertEqual([row["item"]["text"] for row in output
                             if row.get("item", {}).get("type") == "agent_message"][-1], expected)
        return next(row["thread_id"] for row in output if row.get("type") == "thread.started")
    summary = next(row for row in output if row.get("type") == "result")
    verdict.assertEqual(summary.get("result"), expected)
    return summary["session_id"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("host", choices=("codex", "claude"))
    parser.add_argument("--executable")
    args = parser.parse_args()
    executable = args.executable or shutil.which(args.host)
    if not executable:
        parser.error(f"{args.host} CLI not available")
    with tempfile.TemporaryDirectory(prefix="ai-specs-native-") as directory:
        verify(args.host, executable, Path(directory))
