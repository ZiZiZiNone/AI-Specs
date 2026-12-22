#!/usr/bin/env python3
"""Antigravity 原生 Hooks 适配器单元测试与真实 CLI 管道验证。"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(HOOKS_DIR))

import adapter
import antigravity_adapter
import session_state as ss


def run_cli(payload: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, str(HOOKS_DIR / "adapter.py"), "--antigravity"],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    assert proc.stderr == "", f"unexpected stderr: {proc.stderr}"
    return json.loads(proc.stdout)


class AntigravityAdapterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.conv = f"test-ag-{uuid.uuid4().hex[:10]}"
        self.sid = f"ag:{self.conv}"

    def tearDown(self) -> None:
        p = ss.state_file_path(self.sid)
        if p.exists():
            p.unlink()

    def _base(self, event: str, cwd: str, prompt: str = "") -> dict:
        return {
            "conversationId": self.conv,
            "workspacePaths": [cwd],
            "cwd": cwd,
            "lastUserInput": prompt,
            "hookEventName": event,
        }

    def test_session_start_emits_compact_protojson(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "pyproject.toml").write_text('[project]\nname="x"\n', encoding="utf-8")
            out = run_cli(self._base("SessionStart", tmp))
            self.assertEqual(set(out.keys()), {"injectSteps"})
            msg = out["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("backend/python", msg)
            self.assertLess(len(msg), 320)

    def test_casual_chat_stays_zero_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = run_cli({**self._base("PreInvocation", tmp, "你好，今天天气真不错"), "invocationNum": 0})
            self.assertEqual(out, {})
            stop = run_cli({**self._base("Stop", tmp, "你好"), "terminationReason": "NO_TOOL_CALL"})
            self.assertEqual(stop, {"decision": "allow"})

    def test_pre_tool_blocks_dangerous_cmd_protected_path_and_unread_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
            bad_cmd = run_cli({
                **self._base("PreToolUse", tmp, "帮我推送"),
                "toolCall": {"id": "c1", "name": "run_command", "args": {"CommandLine": "git push --force origin main"}},
            })
            self.assertEqual(bad_cmd["decision"], "deny")

            env_write = run_cli({
                **self._base("PreToolUse", tmp, "改配置"),
                "toolCall": {"id": "c2", "name": "write_file", "args": {"Path": ".env.prod"}},
            })
            self.assertEqual(env_write["decision"], "deny")

            unread_write = run_cli({
                **self._base("PreToolUse", tmp, "开发订单功能"),
                "toolCall": {"id": "c3", "name": "write_file", "args": {"Path": "app.py"}},
            })
            self.assertEqual(unread_write["decision"], "deny")
            self.assertIn("RULES-ENTRY", unread_write["reason"])

            # 读完必读四件后放行
            for rel in antigravity_adapter.MANDATORY_FOUR:
                run_cli({
                    **self._base("PostToolUse", tmp, "开发订单功能"),
                    "toolCall": {"id": f"r-{rel}", "name": "read_file", "args": {"Path": str(adapter.SPEC_ROOT / rel)}},
                })
            allowed = run_cli({
                **self._base("PreToolUse", tmp, "开发订单功能"),
                "toolCall": {"id": "c4", "name": "write_file", "args": {"Path": "app.py"}},
            })
            self.assertEqual(allowed, {"decision": "allow"})

    def test_read_only_mode_blocks_mutating_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_cli({**self._base("PreInvocation", tmp, "只读审查代码"), "invocationNum": 0})
            denied = run_cli({
                **self._base("PreToolUse", tmp, "只读审查代码"),
                "toolCall": {"id": "ro1", "name": "edit_file", "args": {"Path": "app.py"}},
            })
            self.assertEqual(denied["decision"], "deny")
            self.assertIn("READ_ONLY", denied["reason"])

    def test_post_tool_violation_surfaces_next_pre_invocation_and_stop_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
            for rel in antigravity_adapter.MANDATORY_FOUR:
                run_cli({
                    **self._base("PostToolUse", tmp, "实现功能"),
                    "toolCall": {"id": f"r-{rel}", "name": "read_file", "args": {"Path": str(adapter.SPEC_ROOT / rel)}},
                })
            bad_py = Path(tmp) / "bad.py"
            bad_py.write_text("import os\nos.system('ls')\n", encoding="utf-8")
            post = run_cli({
                **self._base("PostToolUse", tmp, "实现功能"),
                "toolCall": {"id": "w1", "name": "write_file", "args": {"Path": str(bad_py)}},
            })
            self.assertEqual(post, {})

            # 即使 invocationNum > 0，待修阻塞也立刻注入
            nxt = run_cli({**self._base("PreInvocation", tmp, "实现功能"), "invocationNum": 2})
            self.assertEqual(set(nxt.keys()), {"injectSteps", "terminationBehavior"})
            self.assertIn("SIN-17", nxt["injectSteps"][0]["systemMessage"]["systemMessage"])

            # Stop 在未修复且未测试前要求继续
            stop1 = run_cli({**self._base("Stop", tmp, "实现功能"), "terminationReason": "NO_TOOL_CALL"})
            self.assertEqual(stop1["decision"], "continue")
            # continuationActive=True 且同签名不死循环
            stop2 = run_cli({
                **self._base("Stop", tmp, "实现功能"),
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": True,
            })
            self.assertEqual(stop2, {"decision": "allow"})

            # 用户取消永远放行
            bad_stop = run_cli({**self._base("Stop", tmp, "实现功能"), "terminationReason": "USER_CANCELED"})
            self.assertEqual(bad_stop, {"decision": "allow"})

    def test_pre_invocation_debounces_within_same_turn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = run_cli({**self._base("PreInvocation", tmp, "帮我修复登录 Bug"), "invocationNum": 0})
            self.assertIn("injectSteps", first)
            second = run_cli({**self._base("PreInvocation", tmp, "帮我修复登录 Bug"), "invocationNum": 1})
            self.assertEqual(second, {})
            dup0 = run_cli({**self._base("PreInvocation", tmp, "帮我修复登录 Bug"), "invocationNum": 0})
            self.assertEqual(dup0, {})

    def test_stop_allows_when_background_running_or_repeated_exec(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = ss.load_state(self.sid)
            state["dirty_files"] = [str(adapter.SPEC_ROOT / "README.md")]
            ss.save_state(self.sid, state)

            busy = run_cli({
                **self._base("Stop", tmp, "维护规范"),
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": False,
            })
            self.assertEqual(busy, {"decision": "allow"})

            first = run_cli({
                **self._base("Stop", tmp, "维护规范"),
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
                "executionNum": 0,
            })
            self.assertEqual(first["decision"], "continue")

            repeated = run_cli({
                **self._base("Stop", tmp, "维护规范"),
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
                "executionNum": 1,
                "continuationActive": False,
            })
            self.assertEqual(repeated, {"decision": "allow"})

            state = ss.load_state(self.sid)
            state["verification"] = {"k": ["spec", 0]}
            ss.save_state(self.sid, state)
            passed = run_cli({
                **self._base("Stop", tmp, "维护规范"),
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
            })
            self.assertEqual(passed, {"decision": "allow"})

    def test_pre_invocation_surfaces_lifecycle_routes_on_demand(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = run_cli({
                **self._base("PreInvocation", tmp, "从零做一个带 RAG 和灰度发布的全链路 App"),
                "invocationNum": 0,
            })
            msg = out["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("common/rules/lifecycle-blueprint.md", msg)
            self.assertIn("common/rules/delivery-and-ops.md", msg)
            self.assertIn("common/rules/ai-app-engineering.md", msg)

    def test_stop_deduplicates_pending_and_rescanned_issues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
            for rel in antigravity_adapter.MANDATORY_FOUR:
                run_cli({
                    **self._base("PostToolUse", tmp, "实现功能"),
                    "toolCall": {"id": f"r-{rel}", "name": "read_file", "args": {"Path": str(adapter.SPEC_ROOT / rel)}},
                })
            bad_py = Path(tmp) / "bad.py"
            bad_py.write_text("# 旧逻辑已删\nx = 1\n", encoding="utf-8")
            run_cli({
                **self._base("PostToolUse", tmp, "实现功能"),
                "toolCall": {"id": "w1", "name": "write_file", "args": {"Path": str(bad_py)}},
            })
            stop = run_cli({**self._base("Stop", tmp, "实现功能"), "terminationReason": "NO_TOOL_CALL"})
            self.assertEqual(stop["decision"], "continue")
            lines = stop["reason"].splitlines()
            self.assertEqual(len(lines), len(set(lines)))
            self.assertTrue(any("FE-005" in line for line in lines))
            self.assertTrue(any("FINAL-GATE" in line for line in lines))

    def test_pre_shell_enforces_rules_entry_and_read_only_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            denied = run_cli({
                **self._base("PreToolUse", tmp, "修复登录"),
                "toolCall": {"id": "s1", "name": "run_command", "args": {"CommandLine": "python update.py"}},
            })
            self.assertEqual(denied["decision"], "deny")
            self.assertIn("RULES-ENTRY", denied["reason"])

            readonly_cmd = run_cli({
                **self._base("PreToolUse", tmp, "修复登录"),
                "toolCall": {"id": "s2", "name": "run_command", "args": {"CommandLine": "git status"}},
            })
            self.assertEqual(readonly_cmd, {"decision": "allow"})

            loader = f'python "{adapter.ENTRY_POINT.as_posix()}" --load-rules engineering'
            allowed_loader = run_cli({
                **self._base("PreToolUse", tmp, "修复登录"),
                "toolCall": {"id": "s3", "name": "run_command", "args": {"CommandLine": loader}},
            })
            self.assertEqual(allowed_loader, {"decision": "allow"})

            for rel in antigravity_adapter.MANDATORY_FOUR:
                run_cli({
                    **self._base("PostToolUse", tmp, "修复登录"),
                    "toolCall": {"id": f"r-{rel}", "name": "read_file", "args": {"Path": str(adapter.SPEC_ROOT / rel)}},
                })
            allowed = run_cli({
                **self._base("PreToolUse", tmp, "修复登录"),
                "toolCall": {"id": "s4", "name": "run_command", "args": {"CommandLine": "python update.py"}},
            })
            self.assertEqual(allowed, {"decision": "allow"})

            run_cli({**self._base("PreInvocation", tmp, "只读审查代码"), "invocationNum": 0})
            ro_out = run_cli({
                **self._base("PreToolUse", tmp, "只读审查代码"),
                "toolCall": {"id": "s5", "name": "run_command", "args": {"CommandLine": "git diff --output=evil.patch"}},
            })
            self.assertEqual(ro_out["decision"], "deny")
            self.assertIn("COM-012", ro_out["reason"])

    def test_record_rule_read_uses_explicit_cwd_only(self) -> None:
        state = ss.default_state()
        antigravity_adapter._record_rule_read(adapter, state, "README.md", "")
        self.assertEqual(state.get("ag_read_rules", []), [])
        antigravity_adapter._record_rule_read(adapter, state, "README.md", str(adapter.SPEC_ROOT))
        self.assertEqual(state.get("ag_read_rules"), ["README.md"])

    def test_stop_rescans_writing_files_after_pre_invocation_drain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_cli({**self._base("PreInvocation", tmp, "帮我写一章悬疑网文开篇"), "invocationNum": 0})
            ch = Path(tmp) / "ch1.md"
            ch.write_text("他嘴角勾起一抹不易察觉的弧度，眼中闪过一丝精芒。\n", encoding="utf-8")
            run_cli({
                **self._base("PostToolUse", tmp, "帮我写一章悬疑网文开篇"),
                "toolCall": {"id": "w1", "name": "write_file", "args": {"Path": str(ch)}},
            })
            drained = run_cli({**self._base("PreInvocation", tmp, "帮我写一章悬疑网文开篇"), "invocationNum": 1})
            self.assertIn("WR-NOVEL-CLICHE", drained["injectSteps"][0]["systemMessage"]["systemMessage"])

            stop_bad = run_cli({**self._base("Stop", tmp, "帮我写一章悬疑网文开篇"), "terminationReason": "NO_TOOL_CALL"})
            self.assertEqual(stop_bad["decision"], "continue")
            self.assertIn("WR-NOVEL-CLICHE", stop_bad["reason"])

            ch.write_text("巷口煤油灯灭了。灯芯冒着焦烟，林渊摸向袖口铜钱，没回头。\n", encoding="utf-8")
            stop_ok = run_cli({**self._base("Stop", tmp, "帮我写一章悬疑网文开篇"), "terminationReason": "NO_TOOL_CALL"})
            self.assertEqual(stop_ok, {"decision": "allow"})

    def test_stop_clears_ag_injected_turn_for_repeated_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first = run_cli({**self._base("PreInvocation", tmp, "帮我修复登录 Bug"), "invocationNum": 0})
            self.assertIn("injectSteps", first)
            dup = run_cli({**self._base("PreInvocation", tmp, "帮我修复登录 Bug"), "invocationNum": 0})
            self.assertEqual(dup, {})

            busy_stop = run_cli({
                **self._base("Stop", tmp, "帮我修复登录 Bug"),
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": False,
            })
            self.assertEqual(busy_stop, {"decision": "allow"})
            self.assertEqual(
                run_cli({**self._base("PreInvocation", tmp, "帮我修复登录 Bug"), "invocationNum": 0}),
                {},
            )

            end_stop = run_cli({
                **self._base("Stop", tmp, "帮我修复登录 Bug"),
                "terminationReason": "NO_TOOL_CALL",
                "fullyIdle": True,
            })
            self.assertEqual(end_stop, {"decision": "allow"})
            self.assertEqual(ss.load_state(self.sid).get("ag_injected_turn"), "")

            next_turn = run_cli({**self._base("PreInvocation", tmp, "帮我修复登录 Bug"), "invocationNum": 0})
            self.assertIn("injectSteps", next_turn)


if __name__ == "__main__":
    unittest.main()
