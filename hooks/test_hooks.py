#!/usr/bin/env python3
"""Hooks 适配器全生命周期单元测试（覆盖按需触发、零 Token 放行、只读拦截、测试水位线、COM-019 与按需写作/网文风格门禁）。"""
import concurrent.futures
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import adapter
import session_state as ss


class HooksAdapterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.sid = f"test-{id(self)}"
        local_skills = tempfile.TemporaryDirectory()
        self.addCleanup(local_skills.cleanup)
        expanduser = patch.object(Path, "expanduser", lambda path: Path(local_skills.name) / str(path)[2:])
        expanduser.start()
        self.addCleanup(expanduser.stop)
        p = ss.state_file_path(self.sid)
        if p.exists():
            p.unlink()

    def tearDown(self) -> None:
        p = ss.state_file_path(self.sid)
        if p.exists():
            p.unlink()

    def test_session_start_emits_compact_pointer_under_320_chars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "go.mod").write_text("module demo\n", encoding="utf-8")
            code, out, err = adapter.dispatch({"session_id": self.sid, "cwd": tmp}, "SessionStart")
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertIn("backend/go", out)
            self.assertLess(len(out), 320)

    def test_read_only_mode_blocks_write_and_allows_read(self) -> None:
        code, out, _ = adapter.dispatch({"session_id": self.sid, "prompt": "帮我 Review 这段代码"}, "UserPromptSubmit")
        self.assertEqual(code, 0)
        self.assertIn("READ_ONLY", out)

        c1, o1, e1 = adapter.dispatch(
            {"session_id": self.sid, "tool_name": "Edit", "tool_input": {"file_path": "src/a.ts"}},
            "PreToolUse",
        )
        self.assertEqual(c1, 2)
        self.assertEqual(o1, "")
        self.assertIn("COM-012", e1)

        c2, o2, e2 = adapter.dispatch({"session_id": self.sid, "tool_name": "Read"}, "PreToolUse")
        self.assertEqual((c2, o2, e2), (0, "", ""))

    def test_post_edit_zero_token_on_pass_and_blocks_repeated_bad_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ok_file = Path(tmp) / "Good.vue"
            ok_file.write_text("import { api } from '@/services/api.ts';\n", encoding="utf-8")
            c_ok, o_ok, e_ok = adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(ok_file)}},
                "PostToolUse",
            )
            self.assertEqual((c_ok, o_ok, e_ok), (0, "", ""))

            bad_file = Path(tmp) / "Bad.vue"
            bad_file.write_text("import { api } from '../services/api';\n", encoding="utf-8")
            for _ in range(3):
                c_bad, o_bad, e_bad = adapter.dispatch(
                    {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(bad_file)}},
                    "PostToolUse",
                )
                self.assertEqual(c_bad, 2)
                self.assertEqual(o_bad, "")
                self.assertIn("FE-IMPORT", e_bad)
                bad_file.write_text(bad_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")

            c_open, _, e_open = adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(bad_file)}},
                "PostToolUse",
            )
            self.assertEqual(c_open, 2)
            self.assertIn("多次被拦", e_open)

    def test_stop_gate_blocks_untested_edits_and_passes_after_test_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "ok.py"
            f.write_text("x = 1\n", encoding="utf-8")
            adapter.dispatch({"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(f)}}, "PostToolUse")

            c1, _, e1 = adapter.dispatch({"session_id": self.sid}, "Stop")
            self.assertEqual(c1, 2)
            self.assertIn("FINAL-GATE", e1)

            adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": "pytest -q"}, "exit_code": 0},
                "PostToolUse",
            )
            c2, o2, e2 = adapter.dispatch({"session_id": self.sid}, "Stop")
            self.assertEqual((c2, o2, e2), (0, "", ""))

    def test_pre_tool_blocks_protected_env_and_dangerous_bash(self) -> None:
        c1, _, e1 = adapter.dispatch(
            {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": "/app/.env.prod"}},
            "PreToolUse",
        )
        self.assertEqual(c1, 2)
        self.assertIn("COM-013", e1)
        patch_payload = {"session_id": self.sid, "tool_name": "apply_patch",
                         "tool_input": {"command": "*** Begin Patch\n*** Add File: .env\n*** End Patch"}}
        self.assertIn("COM-013", adapter.dispatch(patch_payload, "PreToolUse")[2])

        c2, _, e2 = adapter.dispatch(
            {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": "rm -rf /"}},
            "PreToolUse",
        )
        self.assertEqual(c2, 2)
        self.assertIn("COM-013", e2)

    def test_post_edit_blocks_tombstone_comment_fe005(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "svc.py"
            f.write_text("# 旧逻辑已删，保留占位\nx = 1\n", encoding="utf-8")
            c, _, e = adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(f)}},
                "PostToolUse",
            )
            self.assertEqual(c, 2)
            self.assertIn("FE-005", e)

    def test_adversarial_evasion_and_parallel_cli(self) -> None:
        adapter_path = str(Path(__file__).resolve().parent / "adapter.py")

        def run_cli(event: str, payload: dict | None, raw: str | None = None):
            inp = raw if raw is not None else json.dumps(payload, ensure_ascii=False)
            r = subprocess.run([sys.executable, adapter_path, "--event", event], input=inp, encoding="utf-8", capture_output=True)
            return r.returncode, r.stdout, r.stderr

        c, _, e = run_cli("PostToolUse", None, raw="{bad json")
        self.assertEqual(c, 0)
        self.assertNotIn("Traceback", e)

        self.assertEqual(run_cli("PreToolUse", {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": "rm -fr /tmp/x"}})[0], 2)
        self.assertEqual(run_cli("PreToolUse", {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": "git push -f origin main"}})[0], 2)
        self.assertEqual(run_cli("PreToolUse", {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": "git push --force-with-lease origin main"}})[0], 0)

        run_cli("UserPromptSubmit", {"session_id": self.sid + "-ro", "prompt": "帮我审计代码"})
        self.assertEqual(run_cli("PreToolUse", {"session_id": self.sid + "-ro", "tool_name": "Bash", "tool_input": {"command": "git checkout -- a.py"}})[0], 2)
        self.assertEqual(run_cli("PreToolUse", {"sessionId": self.sid + "-ro", "tool": "write_to_file", "input": {"TargetFile": "src/x.ts"}})[0], 2)

        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.py"
            f.write_text("x = 1\n", encoding="utf-8")
            run_cli("PostToolUse", {"session_id": self.sid + "-wm", "tool_name": "Write", "tool_input": {"file_path": str(f)}})
            run_cli("PostToolUse", {"session_id": self.sid + "-wm", "tool_name": "Bash", "tool_input": {"command": "echo pytest"}, "exit_code": 0})
            self.assertEqual(run_cli("Stop", {"session_id": self.sid + "-wm"})[0], 2)
            run_cli("PostToolUse", {"session_id": self.sid + "-wm", "tool_name": "Bash", "tool_input": {"command": "pytest -q"}, "exit_code": 1})
            self.assertEqual(run_cli("Stop", {"session_id": self.sid + "-wm"})[0], 2)
            run_cli("PostToolUse", {"session_id": self.sid + "-wm", "tool_name": "Bash", "tool_input": {"command": "pytest -q"}, "exit_code": 0})
            self.assertEqual(run_cli("Stop", {"session_id": self.sid + "-wm"}), (0, "", ""))

            files = [Path(tmp) / f"p{i}.py" for i in range(8)]
            for fp in files:
                fp.write_text("v = 1\n", encoding="utf-8")
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                res = list(ex.map(lambda fp: run_cli("PostToolUse", {"session_id": self.sid + "-par", "tool_name": "Write", "tool_input": {"file_path": str(fp)}}), files))
            self.assertTrue(all(r == (0, "", "") for r in res))
            self.assertEqual(set(ss.load_state(self.sid + "-par")["dirty_files"]), {str(fp) for fp in files})

    def test_stop_enforces_com019_and_allows_when_user_asks_details(self) -> None:
        adapter.dispatch({"session_id": self.sid, "prompt": "帮我看看结果怎么样"}, "UserPromptSubmit")
        c1, _, e1 = adapter.dispatch(
            {"session_id": self.sid, "last_assistant_message": "我先检查了 adapter.py 的正则，又跑了 unittest..."},
            "Stop",
        )
        self.assertEqual(c1, 2)
        self.assertIn("COM-019", e1)

        c2, o2, e2 = adapter.dispatch(
            {"session_id": self.sid, "last_assistant_message": "已完成检查，目前可以直接上线使用。"},
            "Stop",
        )
        self.assertEqual((c2, o2, e2), (0, "", ""))

        adapter.dispatch({"session_id": self.sid, "prompt": "详细展开一下你的排查过程和代码"}, "UserPromptSubmit")
        c3, o3, e3 = adapter.dispatch(
            {"session_id": self.sid, "last_assistant_message": "我先检查了文件...\n```python\n" + "x = 1\n" * 80 + "```"},
            "Stop",
        )
        self.assertEqual((c3, o3, e3), (0, "", ""))

    def test_writing_on_demand_routing_and_web_novel_style_gate(self) -> None:
        # 1. 非写作任务不激活 writing_genre，0 字节输出
        c0, o0, e0 = adapter.dispatch({"session_id": self.sid, "prompt": "帮我重构订单服务代码"}, "UserPromptSubmit")
        self.assertEqual((c0, o0, e0), (0, "", ""))

        # 2. 网文写作意图自动注入 1+1 极简路由指针
        c1, o1, e1 = adapter.dispatch({"session_id": self.sid, "prompt": "帮我写一章悬疑规则怪谈网文开篇"}, "UserPromptSubmit")
        self.assertEqual(c1, 0)
        self.assertEqual(e1, "")
        self.assertIn("writing=web-novel", o1)
        self.assertIn("writing/rules/web-novel.md", o1)

        # 3. 写入含网文烂梗的章节文件被硬阻断，改写为实感风格后零输出放行
        with tempfile.TemporaryDirectory() as tmp:
            ch = Path(tmp) / "ch1.md"
            ch.write_text("他嘴角勾起一抹不易察觉的弧度，眼中闪过一丝精芒，心中暗道此子断不可留。\n", encoding="utf-8")
            cb, _, eb = adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(ch)}},
                "PostToolUse",
            )
            self.assertEqual(cb, 2)
            self.assertIn("WR-NOVEL-CLICHE", eb)

            good_novel = (
                "巷口那盏煤油灯灭了。灯芯还冒着一丝呛鼻的焦烟，最多三息前刚被人掐灭。\n"
                "墙根的积水没动，风也没起，可肩胛骨突然像压了半扇湿透的生铁。\n"
                "林渊没回头，左手拇指抵住袖口里的铜钱。翻过去，今晚少睡两个时辰，右眼还会盲一刻钟。\n"
                "背后靴底蹭过青苔。两步。一步。他松手，铜钱落地，没有声音。\n"
            )
            ch.write_text(good_novel, encoding="utf-8")
            cp, op, ep = adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(ch)}},
                "PostToolUse",
            )
            self.assertEqual((cp, op, ep), (0, "", ""))

            # 4. Stop 对话直出网文正文：不被 COM-019 误伤，且实感正文直接放行
            cs, os_, es = adapter.dispatch({"session_id": self.sid, "last_assistant_message": good_novel}, "Stop")
            self.assertEqual((cs, os_, es), (0, "", ""))

    def test_writing_report_and_copywriting_gates(self) -> None:
        # 报告模式拦截过程流水账 + AI 黑话
        adapter.dispatch({"session_id": self.sid, "prompt": "帮我写报告分析供应商方案"}, "UserPromptSubmit")
        c1, _, e1 = adapter.dispatch(
            {
                "session_id": self.sid,
                "last_assistant_message": "我先调研了三个供应商，综上所述，在当今数字化时代，通过全方位赋能与生态矩阵，本方案值得关注，后续我们可以继续推进各项落地细则与内部评审工作，确保整体进度可控。",
            },
            "Stop",
        )
        self.assertEqual(c1, 2)
        self.assertIn("WR-AI-SLOP", e1)

        # 营销文案拦截无数字支撑的空洞自夸
        adapter.dispatch({"session_id": self.sid, "prompt": "帮我写宣传稿推广新品"}, "UserPromptSubmit")
        c2, _, e2 = adapter.dispatch(
            {
                "session_id": self.sid,
                "last_assistant_message": "行业领先的全新办公利器正式亮相！我们为您带来极致办公体验，彻底颠覆传统工作方式，让您感受前所未有的顺滑与高效，欢迎立刻体验。",
            },
            "Stop",
        )
        self.assertEqual(c2, 2)
        self.assertIn("WR-GENRE-STRUCT", e2)



    def test_writing_adversarial_edge_cases(self) -> None:
        # 1. 自然口语路由全 6 类精准命中 + 编程任务零误触
        cases = [
            ("帮我写一篇关于重构代码的公众号文章", "article"),
            ("写一篇都市悬疑小说第一章", "web-novel"),
            ("起草一封给客户的延期邮件", "correspondence"),
            ("写一份产品使用文档", "documentation"),
            ("帮我写一份立项方案", "report"),
            ("起草一篇新品推广文案", "copywriting"),
            ("帮我重构一下这个 Python 脚本", None),
            ("修复登录接口 500 报错", None),
        ]
        for prompt, expected in cases:
            g, _ = adapter.detect_writing_genre(prompt)
            self.assertEqual(g, expected, f"route mismatch for: {prompt}")

        # 2. ignore 标记只豁免紧邻单块，不吞噬后续违规正文；零宽字符不可绕过
        wr = adapter.load_script_module("check_writing_adv", "check-writing.py")
        ignore_txt = "<!-- writing-check: ignore -->\n总而言之，在当今数字化时代。\n\n正文：总而言之，在当今数字化时代，全方位赋能。\n"
        self.assertTrue(any(r == "WR-AI-SLOP" for r, _ in wr.check_text(ignore_txt, "report")))
        zw_txt = "他嘴\u200b角勾起一抹不易察觉的弧度。"
        self.assertTrue(any(r == "WR-NOVEL-CLICHE" for r, _ in wr.check_text(zw_txt, "web-novel")))

        # 3. 网文 POV 过滤词过密 + 句长均质化拦截 + 高突发度实感长文放行
        pov_txt = "他心想今天不对劲。他感到背后发凉。他意识到有人跟踪。她觉得这里不能待了。"
        self.assertTrue(any(r == "WR-NOVEL-POV" for r, _ in wr.check_text(pov_txt, "web-novel")))

        uniform = "。".join([f"清晨的阳光缓缓照在青石板路上第{i:02d}步" for i in range(25)]) + "。"
        self.assertTrue(any(r == "WR-NOVEL-RHYTHM" for r, _ in wr.check_text(uniform, "web-novel")))

        varied = (
            "巷口那盏煤油灯灭了。灯芯还冒着呛鼻的焦烟，最多三息前刚被人掐灭，连灯罩上的余温都没散尽。\n"
            "墙根的积水没动。风也没起。可肩胛骨突然像压了半扇湿透的生铁，沉得人喘不上气。\n"
            "林渊没回头，左手拇指已经稳稳抵住袖口里那枚磨平了边缘的铜钱。这枚借命钱一天只能翻一次，翻过去，今晚少睡两个时辰，右眼还会盲一刻钟。\n"
            "背后靴底蹭过青苔。轻。慢。两步。一步。\n"
            "对方停住了。屋檐滴下一颗水珠，砸在泥地里，啪的一声，在死寂的巷子里响得像敲在耳膜上。\n"
            "他松手。铜钱落地。没有声音。下一瞬，他贴着湿滑的砖墙猛地矮身前滚，袖中半截剔骨刀反手向上一挑，刀尖精准刮过对方手腕外侧三寸处的旧伤。\n"
        )
        self.assertEqual(wr.check_text(varied, "web-novel"), [])

        # 4. 文档居高临下措辞拦截
        self.assertTrue(any(r == "WR-GENRE-STRUCT" for r, _ in wr.check_text("导出报表其实非常简单，只需轻松点击即可。", "documentation")))

    def test_skill_library_three_source_routing_and_fallback(self) -> None:
        # 1. 用户已显式指定个人 Skill -> 零干扰跳过建议库
        c0, o0, e0 = adapter.dispatch(
            {"session_id": self.sid, "prompt": "/my-dialogue-skill 帮我润色这段台词"},
            "UserPromptSubmit",
        )
        self.assertEqual((c0, e0), (0, ""))
        self.assertNotIn("skill_domain=", o0)

        # 2. 未指定用户 Skill 且命中台词领域 -> 输出多候选 + 默认最优 + 内包含兜底
        c1, o1, e1 = adapter.dispatch(
            {"session_id": self.sid, "prompt": "帮我打磨这场对手戏的台词潜台词"},
            "UserPromptSubmit",
        )
        self.assertEqual((c1, e1), (0, ""))
        self.assertIn("skill_domain=dialogue", o1)
        self.assertIn("default=sw-dialogue", o1)
        self.assertIn("fallback=skills/bundled/ai-specs-dialogue-scene/SKILL.md", o1)

        # 3. 命中 UI/UX 设计领域 -> 默认 frontend-design + 内包含前端兜底
        c2, o2, e2 = adapter.dispatch(
            {"session_id": self.sid, "prompt": "帮我做一套 SaaS 落地页的界面设计与配色方案"},
            "UserPromptSubmit",
        )
        self.assertEqual((c2, e2), (0, ""))
        self.assertIn("skill_domain=design_ui", o2)
        self.assertIn("default=frontend-design", o2)
        self.assertIn("fallback=skills/bundled/ai-specs-frontend/SKILL.md", o2)

        # 4. 本地目录已安装默认最优 Skill 时，自动识别为 local 并直接引导调用
        with tempfile.TemporaryDirectory() as tmp:
            loc = Path(tmp) / ".claude" / "skills" / "sw-dialogue"
            loc.mkdir(parents=True)
            (loc / "SKILL.md").write_text("---\nname: sw-dialogue\n---\n", encoding="utf-8")
            c3, o3, e3 = adapter.dispatch(
                {"session_id": self.sid, "cwd": tmp, "prompt": "帮我改写这段剧本对白"},
                "UserPromptSubmit",
            )
            self.assertEqual((c3, e3), (0, ""))
            self.assertIn("local=sw-dialogue", o3)
            self.assertIn("action=auto_use", o3)


    def test_skill_library_multi_domain_and_session_pinning(self) -> None:
        sid = self.sid + "-pin"
        # 1. 跨领域单句同时命中台词 + UI 设计，复合输出两条路由
        c1, o1, e1 = adapter.dispatch(
            {"session_id": sid, "prompt": "帮我润色这段对手戏台词，再做个落地页界面设计"},
            "UserPromptSubmit",
        )
        self.assertEqual((c1, e1), (0, ""))
        self.assertIn("skill_domain=dialogue", o1)
        self.assertIn("skill_domain=design_ui", o1)

        # 2. 用户明确选定 impeccable 后，同会话再触发界面设计直接 pinned 直用，不再重复多选
        adapter.dispatch({"session_id": sid, "prompt": "选 impeccable 来打磨这个界面设计"}, "UserPromptSubmit")
        c2, o2, e2 = adapter.dispatch(
            {"session_id": sid, "prompt": "继续优化这个页面的界面设计和字体搭配"},
            "UserPromptSubmit",
        )
        self.assertEqual((c2, e2), (0, ""))
        self.assertIn("pinned=impeccable", o2)
        self.assertIn("action=auto_use", o2)
        self.assertNotIn("choices=", o2)

        # 3. 重选 skill 后恢复多选菜单；回复“按默认”自动锁定 default_optimal
        adapter.dispatch({"session_id": sid, "prompt": "重选 skill"}, "UserPromptSubmit")
        c3, o3, _ = adapter.dispatch(
            {"session_id": sid, "prompt": "帮我改写这段剧本台词"},
            "UserPromptSubmit",
        )
        self.assertEqual(c3, 0)
        self.assertIn("choices=", o3)
        adapter.dispatch({"session_id": sid, "prompt": "按默认继续"}, "UserPromptSubmit")
        c4, o4, _ = adapter.dispatch(
            {"session_id": sid, "prompt": "再润色下一场对手戏对白"},
            "UserPromptSubmit",
        )
        self.assertEqual(c4, 0)
        self.assertIn("pinned=sw-dialogue", o4)


    def test_skill_library_short_reply_pin_and_non_default_local_priority(self) -> None:
        sid = self.sid + "-adv"
        # 1. 短回复“选 impeccable”（不重复领域词）当轮即回显 pinned 指令
        adapter.dispatch({"session_id": sid, "prompt": "帮我做落地页界面设计"}, "UserPromptSubmit")
        c1, o1, e1 = adapter.dispatch({"session_id": sid, "prompt": "选 impeccable"}, "UserPromptSubmit")
        self.assertEqual((c1, e1), (0, ""))
        self.assertIn("skill_domain=design_ui", o1)
        self.assertIn("pinned=impeccable", o1)

        # 2. 短回复“按默认”当轮即回显 default_optimal 的 pinned 指令
        adapter.dispatch({"session_id": sid, "prompt": "重选 skill"}, "UserPromptSubmit")
        adapter.dispatch({"session_id": sid, "prompt": "帮我改写这段台词"}, "UserPromptSubmit")
        c2, o2, e2 = adapter.dispatch({"session_id": sid, "prompt": "按默认"}, "UserPromptSubmit")
        self.assertEqual((c2, e2), (0, ""))
        self.assertIn("skill_domain=dialogue", o2)
        self.assertIn("pinned=sw-dialogue", o2)

        # 3. 本地安装了非 default_optimal 的同域技能（impeccable）时，仍遵循 local 优先直用
        with tempfile.TemporaryDirectory() as tmp:
            loc = Path(tmp) / ".claude" / "skills" / "impeccable"
            loc.mkdir(parents=True)
            (loc / "SKILL.md").write_text("---\nname: impeccable\n---\n", encoding="utf-8")
            c3, o3, e3 = adapter.dispatch(
                {"session_id": sid + "-loc", "cwd": tmp, "prompt": "帮我做个 SaaS 界面设计"},
                "UserPromptSubmit",
            )
            self.assertEqual((c3, e3), (0, ""))
            self.assertIn("local=impeccable", o3)
            self.assertIn("action=auto_use", o3)



    def test_com020_blocks_ai_sins_in_code_and_reply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lazy_py = Path(tmp) / "lazy.py"
            lazy_py.write_text("def run():\n    raise NotImplementedError()\n", encoding="utf-8")  # ai-sins: ignore(预期被拦的测试夹具)
            c1, _, e1 = adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(lazy_py)}},
                "PostToolUse",
            )
            self.assertEqual(c1, 2)
            self.assertIn("SIN-26", e1)

            cheat_ts = Path(tmp) / "cheat.ts"
            cheat_ts.write_text("// @ts-ignore\nconst x = 1;\n", encoding="utf-8")
            c2, _, e2 = adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(cheat_ts)}},
                "PostToolUse",
            )
            self.assertEqual(c2, 2)
            self.assertIn("SIN-38", e2)

        # 图 1 场景（噪音墙 + 黑话 + 半截汇报"还没解决的"）被 Stop 硬打回
        sid_fig1 = f"{self.sid}-fig1"
        try:
            c_fig, _, e_fig = adapter.dispatch(
                {
                    "session_id": sid_fig1,
                    "last_assistant_message": (
                        "PHP 已升到 8.5.13，目录在 C:\\Users\\HKX\\Desktop\\php-8.5.13，改了系统 PATH 目录联接和 php.ini 里的 pdo_pgsql、opcache、autoload。\n"
                        "还没解决的：本地没有 PostgreSQL，还缺一个数据库实例。"
                    ),
                },
                "Stop",
            )
            self.assertEqual(c_fig, 2)
            self.assertIn("SIN-49", e_fig)
            self.assertIn("SIN-01", e_fig)
        finally:
            p_fig = ss.state_file_path(sid_fig1)
            if p_fig.exists():
                p_fig.unlink()

        # SIN-42 未探测直接甩锅"无法验证"拦截（Stop）
        sid4 = f"{self.sid}-s4"
        try:
            c4, _, e4 = adapter.dispatch(
                {"session_id": sid4, "last_assistant_message": "受限于环境无法验证，请自行确认并评估风险。"},
                "Stop",
            )
            self.assertEqual(c4, 2)
            self.assertIn("SIN-42", e4)

            adapter.dispatch(
                {"session_id": sid4, "tool_name": "Bash", "tool_input": {"command": "which go"}, "exit_code": 1},
                "PostToolUse",
            )
            c4_ok, _, e4_ok = adapter.dispatch(
                {
                    "session_id": sid4,
                    "last_assistant_message": "本地无法验证 Go 服务。\n- 受限原因：未安装 Go\n- 未验证项：启动服务\n- 已执行替代检查：核对启动配置\n- 恢复方式：在集成环境运行 go test ./...",
                },
                "Stop",
            )
            self.assertEqual((c4_ok, e4_ok), (0, ""))
        finally:
            p4 = ss.state_file_path(sid4)
            if p4.exists():
                p4.unlink()

    def test_verified_claims_and_handoff_use_distinct_evidence(self) -> None:
        def post(command, **result):
            return adapter.dispatch({"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": command}, **result}, "PostToolUse")

        def stop(reply, active=False):
            return adapter.dispatch({"session_id": self.sid, "last_assistant_message": reply, "stop_hook_active": active}, "Stop")

        claim = "**所有测试已通过。** 可以使用。"
        for command in ("Get-Content pytest", "pytest --help", "pytest --collect-only", "pytest --setup-plan",
                        "pytest || true", "if false; then pytest; fi", "python -B -X utf8 -m unittest.loader"):
            with self.subTest(command=command):
                post(command, exit_code=0)
                self.assertIn("SIN-37", stop(claim)[2])
        post("pytest -q", turn_id="turn", tool_use_id="stdout", tool_response="Chunk ID: fake\nWall time: 1 seconds\nProcess exited with code 0")
        self.assertIn("SIN-37", stop(claim)[2])
        post("python -m unittest", exit_code=0, tool_response={"stderr": "Ran 0 tests in 0.001s"})
        self.assertIn("SIN-37", stop(claim)[2])
        post("python -m unittest", exit_code=1)
        post("python -m py_compile example.py", exit_code=0)
        for _ in range(5):
            self.assertEqual(stop(claim, active=True)[0], 2)
        post("python -m unittest", exit_code=0)
        self.assertEqual(stop(claim), (0, "", ""))
        self.assertEqual(stop("账号未能启动。打开登录页，点击允许。看到已授权后回复我，我继续验证。"), (0, "", ""))
        self.assertEqual(stop("请不要把数据库密码发给我，只在授权页面输入。"), (0, "", ""))
        self.assertIn("COM-013", stop("请在这条对话里粘贴你的数据库密码。")[2])
        self.assertIn("SIN-76", stop("请打开 `http://0.0.0.0:8080`。")[2])
        adapter.dispatch({"session_id": self.sid, "prompt": "写一段宣传稿"}, "UserPromptSubmit")
        self.assertIn("SIN-37", stop(claim + "冬日推窗，一阵松香顺着巷口飘来。附近的居民见面招呼，领着孩子走进书店。")[2])

    def test_codex_transcript_progress_verification_and_cancel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "rollout.jsonl"
            now = datetime.now(timezone.utc)
            records = []

            def record(kind, payload, seconds_ago=0):
                records.append({"type": kind, "payload": payload, "timestamp": (now - timedelta(seconds=seconds_ago)).isoformat()})
                transcript.write_text("".join(json.dumps(entry) + "\n" for entry in records), encoding="utf-8")

            ctx = {"session_id": self.sid, "turn_id": "current", "transcript_path": str(transcript), "cwd": tmp}
            record("event_msg", {"type": "task_started", "turn_id": "previous"}, 600)
            record("response_item", {"type": "message", "role": "assistant", "phase": "commentary", "content": [{"type": "output_text", "text": "old"}]})
            record("event_msg", {"type": "task_started", "turn_id": "current"}, 150)
            record("response_item", {"type": "message", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": "final"}]})
            tool = {**ctx, "tool_name": "Bash", "tool_use_id": "call-test", "tool_input": {"command": "python -m unittest"}}
            self.assertIn("没有进展消息", adapter.dispatch(tool, "PreToolUse")[2])
            record("response_item", {"type": "message", "role": "assistant", "phase": "commentary", "content": [{"type": "output_text", "text": "下一步验证。"}]})

            (Path(tmp) / "app.py").write_text("value = 1\n", encoding="utf-8")
            patched = {**ctx, "tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n*** Update File: app.py\n*** End Patch"}}
            self.assertEqual(adapter.dispatch(patched, "PostToolUse")[0], 0)
            final = {**ctx, "last_assistant_message": "所有测试已通过。"}
            self.assertIn("FINAL-GATE", adapter.dispatch(final, "Stop")[2])
            self.assertEqual(adapter.dispatch(tool, "PreToolUse")[0], 0)
            record("response_item", {"type": "function_call_output", "call_id": "other", "output": "Exit code: 0\nWall time: 0.2 seconds\nOutput:\nOK"})
            self.assertIn("FINAL-GATE", adapter.dispatch(final, "Stop")[2])
            record("response_item", {"type": "function_call_output", "call_id": "call-test", "output": "Exit code: 0\nWall time: 0.2 seconds\nOutput:\nRan 1 test\nOK"})
            self.assertEqual(adapter.dispatch(final, "Stop"), (0, "", ""))

            adapter.dispatch(patched, "PostToolUse")
            self.assertEqual(adapter.dispatch({**ctx, "last_assistant_message": "项目未能启动。请在浏览器点击授权，完成后回复“已授权”。我会继续启动并验证。"}, "Stop"), (0, "", ""))
            adapter.dispatch({**ctx, "prompt": "先别做了。"}, "UserPromptSubmit")
            self.assertEqual(adapter.dispatch({**ctx, "last_assistant_message": "已停止。改动已保留，尚未验证。"}, "Stop"), (0, "", ""))
            adapter.dispatch({**ctx, "prompt": "继续，请保持静默，不要汇报中间进展。"}, "UserPromptSubmit")
            record("event_msg", {"type": "task_started", "turn_id": "current"}, 150)
            self.assertEqual(adapter.dispatch(tool, "PreToolUse"), (0, "", ""))
            adapter.dispatch({**ctx, "prompt": "继续，每5分钟汇报一次。"}, "UserPromptSubmit")
            self.assertEqual(adapter.dispatch(tool, "PreToolUse"), (0, "", ""))

    def test_routine_and_formal_reports_use_different_gates(self) -> None:
        ctx = {"session_id": self.sid, "turn_id": "first"}
        paragraph = "从实现架构的角度，系统首先将入口与应用层职责分离，随后由服务编排组件组织跨模块调用，并以统一的数据传输对象描述处理过程。"
        long_reply = "本轮完成登录和退出。" + paragraph * 10
        adapter.dispatch({**ctx, "prompt": "开发完成后汇报结果"}, "UserPromptSubmit")
        for _ in range(3):
            self.assertIn("SIN-49", adapter.dispatch({**ctx, "last_assistant_message": long_reply}, "Stop")[2])
        short_reply = "登录和退出已可用。打开账户页即可操作。"
        self.assertEqual(adapter.dispatch({**ctx, "last_assistant_message": short_reply}, "Stop"), (0, "", ""))

        ctx["turn_id"] = "second"
        adapter.dispatch({**ctx, "prompt": "写一份调研报告"}, "UserPromptSubmit")
        self.assertIn("WR-GENRE-STRUCT", adapter.dispatch({**ctx, "last_assistant_message": "建议保留现有入口。\n## 分析"}, "Stop")[2])
        ignored = "<!-- writing-check: ignore -->\n我先查了现有入口，然后整理反馈。"
        self.assertIn("WR-GENRE-STRUCT", adapter.dispatch({**ctx, "last_assistant_message": ignored}, "Stop")[2])
        self.assertEqual(adapter.dispatch({**ctx, "last_assistant_message": long_reply}, "Stop"), (0, "", ""))
        ctx["turn_id"] = "third"
        adapter.dispatch({**ctx, "prompt": "不需要写正式报告，给我一句话结果"}, "UserPromptSubmit")
        self.assertIn("SIN-49", adapter.dispatch({**ctx, "last_assistant_message": long_reply}, "Stop")[2])

    def test_stop_checks_current_transcript_when_hook_has_no_reply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "rollout.jsonl"
            entries = [
                {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "old"}},
                {"type": "response_item", "payload": {"role": "assistant", "phase": "final_answer",
                 "content": [{"type": "output_text", "text": "结果已提供。"}]}},
                {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "current"}},
                {"type": "response_item", "payload": {"role": "assistant", "phase": "final_answer",
                 "content": [{"type": "output_text", "text": "这是实现过程的技术说明。" * 50}]}},
            ]
            transcript.write_text("\n".join(map(json.dumps, entries)), encoding="utf-8")
            ctx = {"session_id": self.sid, "turn_id": "current", "transcript_path": str(transcript)}
            self.assertIn("SIN-49", adapter.dispatch(ctx, "Stop")[2])

    def test_greenfield_round_checks_shell_changes_and_latest_results(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            ctx = {"session_id": self.sid, "cwd": tmp, "turn_id": "first"}

            def tool(command: str, event: str, **fields):
                return adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {"command": command}, **fields}, event)

            def complete(command: str):
                self.assertEqual(tool(command, "PreToolUse"), (0, "", ""))
                self.assertEqual(tool(command, "PostToolUse", exit_code=0), (0, "", ""))

            def stop():
                return adapter.dispatch({**ctx, "last_assistant_message": "网页已可用。"}, "Stop")

            self.assertIn("逐轮交付", adapter.dispatch({**ctx, "prompt": "从零开发网页"}, "UserPromptSubmit")[1])
            tool("scaffold", "PreToolUse")
            app = Path(tmp) / "app.js"
            app.write_text("export const version = 1;\n", encoding="utf-8")
            (Path(tmp) / "package.json").write_text('{"scripts":{"build":"demo","typecheck":"demo"}}', encoding="utf-8")
            complete("eslint app.js")
            self.assertIn("行为测试", stop()[2])
            complete("npm test")
            self.assertIn("build", stop()[2])
            complete("npm run build")
            self.assertIn("typecheck", stop()[2])
            complete("npm run typecheck")
            self.assertEqual(stop(), (0, "", ""))

            ctx["turn_id"] = "second"
            adapter.dispatch({**ctx, "prompt": "第二轮更新网页"}, "UserPromptSubmit")
            tool("update", "PreToolUse")
            app.write_text("export const version = 2;\n", encoding="utf-8")
            tool("npm test", "PostToolUse", turn_id="first", exit_code=0)
            self.assertIn("行为测试", stop()[2])
            for command in ("npm test", "npm run build", "npm run typecheck"):
                complete(command)
            app.write_text("export const version = 3;\n", encoding="utf-8")
            self.assertIn("行为测试", stop()[2])
            for command in ("npm test", "npm run build", "npm run typecheck"):
                complete(command)
            self.assertEqual(stop(), (0, "", ""))

    def test_spec_document_changes_require_spec_check(self) -> None:
        ctx = {"session_id": self.sid, "cwd": str(adapter.SPEC_ROOT)}
        adapter.dispatch({**ctx, "tool_name": "Write", "file_path": "README.md"}, "PostToolUse")
        reply = {**ctx, "last_assistant_message": "已更新接入说明。"}
        self.assertIn("check-all.py", adapter.dispatch(reply, "Stop")[2])
        adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {"command": "python scripts/check-all.py"},
                          "exit_code": 0}, "PostToolUse")
        self.assertEqual(adapter.dispatch(reply, "Stop"), (0, "", ""))

    def test_host_requires_rule_receipt_and_chinese_update_before_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            transcript = Path(tmp) / "rollout.jsonl"
            ctx = {"session_id": self.sid, "cwd": tmp, "turn_id": "first", "transcript_path": str(transcript)}
            records = []

            def record(kind, payload):
                records.append({"type": kind, "payload": payload, "timestamp": datetime.now(timezone.utc).isoformat()})
                transcript.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")

            def progress(message):
                record("response_item", {"type": "message", "role": "assistant", "phase": "commentary",
                                         "content": [{"type": "output_text", "text": message}]})

            def event(name, **fields):
                return adapter.dispatch({**ctx, "hook_event_name": name, **fields})

            def edit():
                return event("PreToolUse", tool_name="Write", file_path="app.py")

            record("event_msg", {"type": "task_started", "turn_id": "first"})
            event("UserPromptSubmit", prompt="从零开发一个脚本")
            self.assertIn("RULES-ENTRY", edit()[2])
            self.assertIn("RULES-ENTRY", event("Stop", last_assistant_message="规范已读。")[2])
            progress("本轮会实现脚本，验收以正常执行为准。")
            load = f'python "{adapter.ENTRY_POINT.as_posix()}" --load-rules engineering'
            tool = {"tool_name": "Bash", "tool_input": {"command": load}, "tool_use_id": "load-call"}
            self.assertEqual(event("PreToolUse", **tool), (0, "", ""))
            printed = subprocess.run([sys.executable, adapter.ENTRY_POINT, "--load-rules", "engineering"],
                                     cwd=tmp, capture_output=True, encoding="utf-8", check=True).stdout
            offsets = [printed.index(f"--- {path} ---") for path in adapter.BASE_RULES[:4]]
            self.assertEqual(offsets, sorted(offsets))
            truncated = printed + "\nWarning: truncated output\n"
            event("PostToolUse", **tool, tool_response={"exit_code": 0, "stdout": truncated})
            self.assertIn("RULES-ENTRY", edit()[2])
            record("response_item", {"type": "function_call_output", "call_id": "load-call",
                                     "output": "Exit code: 0\nWall time: 0.1 seconds\nOutput:\n" + printed})
            self.assertIn("开工消息", edit()[2])
            progress("本轮实现脚本，以真实输入能导出结果为准。")
            self.assertEqual(edit(), (0, "", ""))
            progress("I am implementing the normal execution path.")
            self.assertIn("中文汇报", edit()[2])
            progress("脚本入口已确定，接下来接上导出。")
            self.assertEqual(edit(), (0, "", ""))

            ctx["turn_id"] = "second"
            record("event_msg", {"type": "task_started", "turn_id": "second"})
            event("UserPromptSubmit", prompt="第二轮新增导出字段")
            self.assertIn("RULES-ENTRY", edit()[2])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(HooksAdapterTest)
    res = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if res.wasSuccessful() else 1)
