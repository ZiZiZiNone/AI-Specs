#!/usr/bin/env python3
"""Hooks 适配器全生命周期单元测试（覆盖按需触发、零 Token 放行、只读拦截、测试水位线、COM-019 与按需写作/网文风格门禁）。"""
import concurrent.futures
import errno
import json
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import adapter
import kotlin_verify
import swift_verify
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

    def test_swift_package_scope_requires_a_direct_test_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Package.swift").touch()
            routes = adapter.engineering.route_files(adapter.engineering.scope_for(root, ("Sources/A.swift",)))
            self.assertEqual(routes, ("backend/README.md", "backend/swift/README.md"))
            self.assertFalse(adapter.is_source("Package.swift"))
            targets = [
                {"name": "A", "c99name": "A", "path": "Sources", "sources": ["A.swift"], "type": "library"},
                {"name": "TestA", "c99name": "TestA", "path": "Tests", "sources": ["TestA.swift"],
                 "type": "test", "target_dependencies": ["A"]},
            ]
            swift_verify.scope(root, [root / "Sources/A.swift"], targets, {"TestA.behavior()"})
            with self.assertRaisesRegex(ValueError, "directly depends"):
                swift_verify.scope(root, [root / "Sources/A.swift"],
                                   [targets[0], targets[1] | {"target_dependencies": []}], {"TestA.behavior()"})
            with self.assertRaisesRegex(ValueError, "each SwiftPM test target"):
                swift_verify.scope(root, [root / "Sources/A.swift"], targets, {"Other.behavior()"})

    def test_c_and_cpp_routes_and_receipts_stay_separate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "CMakeLists.txt").touch()
            cases = {"entry.c": "c", "entry.cpp": "cpp", "entry.h": None, "entry.C": None}
            for path, language in cases.items():
                scope = adapter.engineering.scope_for(root, (path,))
                routes = adapter.engineering.route_files(scope)
                self.assertEqual(routes, (("backend/README.md", f"backend/{language}/README.md")
                                          if language else ()))
            scope = adapter.engineering.scope_for(root, ("entry.c", "entry.cpp"))
            self.assertEqual({p.language for p in scope}, {"c", "cpp"})
            command = f'python3 "{adapter.HOOKS_DIR}/c_verify.py" --root "{root}" --project . entry.c'
            data = {"project": ".", "sources": ["entry.c"], "executed": 1, "fingerprint": "current"}
            output = "C-RECEIPT " + json.dumps(data)
            self.assertFalse(adapter.invalid_verification(f"test:c:{root}@current", output, command))
            self.assertTrue(adapter.invalid_verification(f"test:cpp:{root}@current", output, command))

    def test_kotlin_route_stays_scoped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "orders").mkdir()
            (root / "orders/build.gradle.kts").touch()
            scope = adapter.engineering.scope_for(root, ("orders/Entry.kt", "worker.py"))
            self.assertEqual(set(scope), {adapter.engineering.Project("kotlin", root / "orders"),
                                          adapter.engineering.Project("python", root)})
            self.assertIn("backend/kotlin/README.md", adapter.engineering.route_files(scope))
            unrelated = adapter.engineering.scope_for(root, ("worker.py",))
            self.assertNotIn("backend/kotlin/README.md", adapter.engineering.route_files(unrelated))

    def test_kotlin_receipt_is_language_and_input_bound(self) -> None:
        root = Path(tempfile.gettempdir()).resolve() / "Fixture"
        command = f'python3 "{adapter.HOOKS_DIR}/kotlin_verify.py" --root "{root}" --project Orders Orders/A.kt'
        receipt = {"project": "Orders", "sources": ["Orders/A.kt"], "executed": 2, "fingerprint": "current"}
        kind = f"test:kotlin:{root / 'Orders'}@current"
        def invalid(record):
            return adapter.invalid_verification(kind, "KOTLIN-RECEIPT " + json.dumps(record), command)
        self.assertFalse(invalid(receipt))
        self.assertTrue(invalid(receipt | {"sources": ["Orders/Other.kt"]}))
        self.assertTrue(invalid(receipt | {"fingerprint": "previous"}))
        self.assertTrue(invalid(receipt | {"executed": 0}))
        self.assertTrue(adapter.invalid_verification(f"test:cpp:{root / 'Orders'}@current", "", command))

    def test_kotlin_requires_real_nonempty_passing_test_records(self) -> None:
        self.assertEqual(kotlin_verify.executed_tests("JUNIT-EVIDENCE 2 0 0 expected=2 assumptions=0"), 2)
        for output in ("", "JUNIT-EVIDENCE 0 0 0 expected=0", "JUNIT-EVIDENCE 1 1 0 expected=2",
                       "JUNIT-EVIDENCE 1 0 0 expected=2", "JUNIT-EVIDENCE 2 0 1 expected=2",
                       "JUNIT-EVIDENCE 2 0 0 expected=2 assumptions=1"):
            with self.assertRaises(ValueError):
                kotlin_verify.executed_tests(output)

    def test_session_start_emits_compact_pointer_under_320_chars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "go.mod").write_text("module demo\n", encoding="utf-8")
            code, out, err = adapter.dispatch({"session_id": self.sid, "cwd": tmp}, "SessionStart")
            self.assertEqual(code, 0)
            self.assertEqual(err, "")
            self.assertIn("backend/go", out)
            self.assertLess(len(out), 320)

    def test_rule_entry_routes_each_supported_stack(self) -> None:
        cases = (
            ("go.mod", "module sample\n", "backend/go"),
            ("composer.json", "{}", "backend/php"),
            ("pyproject.toml", "[project]\n", "backend/python"),
            ("Cargo.toml", "[package]\n", "backend/rust"),
            ("pom.xml", "<project />", "backend/java"),
            ("build.gradle", "", "backend/java"),
            ("build.gradle.kts", "", "backend/java"),
            ("package.json", '{"dependencies":{"express":"1"}}', "backend/typescript"),
            ("package.json", '{"dependencies":{"vue":"1"}}', "frontend/frameworks/vue3"),
            ("package.json", '{"dependencies":{"next":"1"}}', "frontend/frameworks/react"),
            ("package.json", '{"devDependencies":{"miniprogram-api-typings":"1"}}', "frontend/frameworks/miniprogram"),
            ("package.json", '{"dependencies":{"expo":"52"}}', "frontend/frameworks/mobile-cross-platform"),
            ("package.json", '{"dependencies":{"react-native":"0.76"}}', "frontend/frameworks/mobile-cross-platform"),
            ("pubspec.yaml", "dependencies:\n  flutter:\n    sdk: flutter\n", "frontend/frameworks/mobile-cross-platform"),
            ("project.config.json", '{}', "frontend/frameworks/miniprogram"),
        )
        for manifest, content, stack in cases:
            with self.subTest(stack=stack), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / manifest).write_text(content, encoding="utf-8")
                self.assertEqual(adapter.detect_stacks(tmp), [stack])
                rules = adapter.rule_paths("engineering", tmp)
                self.assertEqual(rules[:len(adapter.BASE_RULES)], adapter.BASE_RULES)
                self.assertIn(f"{stack}/README.md", rules)
                self.assertTrue(all((adapter.SPEC_ROOT / rule).is_file() for rule in rules))
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "package.json").write_text('{"name":"vue-react-next-express-training"}', encoding="utf-8")
            self.assertEqual(adapter.detect_stacks(tmp), [])

    def test_lifecycle_routes_stay_on_demand_and_capped(self) -> None:
        self.assertEqual(adapter.detect_lifecycle_routes("你好，今天天气真不错"), [])
        self.assertEqual(adapter.detect_lifecycle_routes("帮我修复登录 Bug"), [])
        self.assertEqual(adapter.detect_lifecycle_routes("普通聊天：给我讲个笑话"), [])
        self.assertEqual(adapter.detect_lifecycle_routes("帮我写一个 Vue 3 登录页"), [])
        self.assertEqual(adapter.detect_lifecycle_routes("帮我修复 Python eval() 注入漏洞"), [])
        self.assertEqual(adapter.detect_lifecycle_routes("排查 PHP eval 函数安全问题"), [])
        self.assertEqual(adapter.detect_lifecycle_routes("把 /adr/1 接口改成 404"), [])
        self.assertEqual(adapter.detect_lifecycle_routes("把 /ADR/1 接口改成 404"), [])
        self.assertEqual(adapter.detect_lifecycle_routes("重命名 foo_ADR 和 ADR-1 路由"), [])
        hits = adapter.detect_lifecycle_routes("从零做一个带 RAG、灰度发布、埋点实验和 Flutter 的全链路 App")
        self.assertEqual(len(hits), 3)
        self.assertEqual([topic for topic, _ in hits], ["lifecycle", "delivery", "ai-app"])
        self.assertEqual(
            adapter.detect_lifecycle_routes("帮我加一个 RAG 知识库检索和 Eval 评测集"),
            [("ai-app", "common/rules/ai-app-engineering.md")],
        )
        self.assertEqual(
            adapter.detect_lifecycle_routes("做一个 LLM eval 框架"),
            [("ai-app", "common/rules/ai-app-engineering.md")],
        )
        self.assertEqual(
            adapter.detect_lifecycle_routes("写一份 ADR"),
            [("product-analytics", "common/rules/product-and-analytics.md")],
        )
        self.assertEqual(
            adapter.detect_lifecycle_routes("补充一条架构决策记录"),
            [("product-analytics", "common/rules/product-and-analytics.md")],
        )
        self.assertEqual(
            adapter.detect_lifecycle_routes("帮我设计双轨敏捷和 A/B 实验埋点"),
            [("product-analytics", "common/rules/product-and-analytics.md")],
        )
        self.assertEqual(
            adapter.detect_lifecycle_routes("从零做一个 SaaS 多租户平台"),
            [("lifecycle", "common/rules/lifecycle-blueprint.md")],
        )
        self.assertEqual(
            adapter.detect_lifecycle_routes("把 React 项目部署到 Kubernetes 并做灰度发布"),
            [("delivery", "common/rules/delivery-and-ops.md")],
        )
        self.assertEqual(
            adapter.detect_lifecycle_routes("帮我做一个 Flutter 列表页"),
            [("flutter", "frontend/frameworks/mobile-cross-platform/flutter.md")],
        )
        self.assertEqual(
            adapter.detect_lifecycle_routes("用 Expo + React Native 打包 TestFlight"),
            [("react-native", "frontend/frameworks/mobile-cross-platform/react-native.md")],
        )
        self.assertEqual(
            adapter.detect_lifecycle_routes("帮我搭建 Design Tokens 和暗黑模式"),
            [("design-system", "frontend/rules/design-system.md")],
        )
        self.assertEqual(adapter.detect_lifecycle_routes("配置 Design Tokens 暗黑主题"), [("design-system", "frontend/rules/design-system.md")])
        self.assertEqual(adapter.detect_lifecycle_routes("用 Expo 发 TestFlight"), [("react-native", "frontend/frameworks/mobile-cross-platform/react-native.md")])

    def test_dotnet_routing_matches_changed_csharp_not_unrelated_python(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "App.csproj").touch()
            (root / "Order.cs").touch()
            self.assertIn("backend/dotnet/README.md", adapter.rule_paths("engineering", tmp, ("Order.cs",)))
            self.assertNotIn("backend/dotnet/README.md", adapter.rule_paths("engineering", tmp, ("worker.py",)))
            self.assertEqual(adapter.engineering.projects_for(root, ("Order.cs",))[0].root, root / "App.csproj")
            (root / "Second.csproj").touch()
            self.assertEqual(adapter.engineering.projects_for(root, ("Order.cs",))[0].root, root)

    def test_dotnet_receipt_requires_visible_matching_nonempty_evidence(self) -> None:
        entry = adapter.HOOKS_DIR / "dotnet_verify.py"
        root = Path(tempfile.gettempdir()).resolve() / "workspace"
        cmd = f'python3 "{entry}" --root "{root}" --owner "A.csproj" --suite "A.Tests.csproj" "Order.cs"'
        kind = f"test:dotnet:{root / 'A.csproj'}@fingerprint"
        data = dict(owner="A.csproj", suite="A.Tests.csproj", sources=["Order.cs"],
                    fingerprint="fingerprint", executed=2)
        encode = lambda value: "DOTNET-RECEIPT " + json.dumps(value)
        self.assertFalse(adapter.invalid_verification(kind, encode(data), cmd))
        for overwrite in (dict(executed=0), dict(fingerprint="old"), dict(sources=["Elsewhere.cs"]),
                          dict(suite="Other.Tests.csproj")):
            self.assertTrue(adapter.invalid_verification(kind, encode(data | overwrite), cmd))
        self.assertTrue(adapter.invalid_verification(kind, "Passed: 2", cmd))
        self.assertIsNone(adapter.dotnet_arguments(cmd.replace("--owner", "--filter")))

    def test_js_compiler_config_does_not_hide_package_or_create_a_second_suite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            (src / "tsconfig.json").write_text("{}", encoding="utf-8")
            targets = ("src/order.ts",)

            self.assertEqual(adapter.engineering.projects_for(root, targets)[0].root, src)
            (root / "package.json").write_text(
                '{"dependencies":{"express":"5"},"scripts":{"test":"node --test"}}',
                encoding="utf-8",
            )
            self.assertEqual(adapter.engineering.projects_for(root, targets)[0].root, root)
            self.assertIn("backend/typescript/README.md", adapter.rule_paths("engineering", tmp, targets))

            (src / "package.json").write_text('{"scripts":{"test":"node --test"}}', encoding="utf-8")
            self.assertEqual(adapter.engineering.projects_for(root, targets)[0].root, src)
            self.assertNotIn("backend/typescript/README.md", adapter.rule_paths("engineering", tmp, targets))

    def test_commonjs_and_esm_share_required_js_test_evidence(self) -> None:
        for suffix in (".cjs", ".mjs"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                (project / "package.json").write_text('{"scripts":{"test":"node --test"}}', encoding="utf-8")
                source = project / ("order" + suffix)
                source.write_text("function valid(qty) { return qty > 0; }\n", encoding="utf-8")
                ctx = {"cwd": tmp, "session_id": self.sid + suffix}
                self.addCleanup(ss.state_file_path(ctx["session_id"]).unlink, missing_ok=True)
                adapter.dispatch({**ctx, "tool_name": "Write", "tool_input": {"file_path": str(source)}}, "PostToolUse")
                initial = adapter.dispatch(ctx, "Stop")
                self.assertEqual(initial[0], 2)
                self.assertIn("JS/TS", initial[2])
                adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {"command": "node --test"},
                                  "tool_response": {"exit_code": 0, "stdout": "# tests 1\n# pass 1\n"}}, "PostToolUse")
                self.assertEqual(adapter.dispatch(ctx, "Stop"), (0, "", ""))

    def test_framework_routes_follow_file_evidence_in_a_mixed_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "package.json").write_text(
                '{"dependencies":{"react":"19","vue":"3","express":"5"}}',
                encoding="utf-8",
            )
            vue = "frontend/frameworks/vue3/README.md"
            react = "frontend/frameworks/react/README.md"
            mini = "frontend/frameworks/miniprogram/README.md"
            backend = "backend/typescript/README.md"
            for name, jsx_source in (("V.tsx", "vue"), ("R.tsx", "react")):
                (root / name).write_text(
                    f"/** @jsxImportSource {jsx_source} */\nexport const Order = () => <button>Order</button>;",
                    encoding="utf-8",
                )
            cases = {
                ("Order.vue",): {vue},
                ("pages/order.wxml", "pages/order.wxss"): {mini},
                ("V.tsx",): {vue},
                ("R.tsx",): {react},
                ("Order.vue", "R.tsx"): {vue, react},
                ("Ambiguous.tsx",): {vue, react, backend},
                ("Order.vue", "service.ts"): {vue, react, backend},
            }
            for paths, expected in cases.items():
                with self.subTest(paths=paths):
                    routes = set(adapter.rule_paths("engineering", tmp, paths))
                    self.assertEqual(routes & {vue, react, mini, backend}, expected)
            (root / "package.json").unlink()
            routes = adapter.rule_paths("engineering", tmp, ("Order.vue",))
            self.assertIn(vue, routes)
            self.assertNotIn(react, routes)

    def test_php_target_without_composer_requires_only_applicable_entry_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "unrelated").mkdir()
            (root / "unrelated" / "package.json").write_text('{"dependencies":{"vue":"3"}}', encoding="utf-8")
            (root / "src").mkdir()
            (root / "src" / "index.php").write_text("<?php\ndeclare(strict_types=1);\n", encoding="utf-8")
            c = {"session_id": self.sid, "cwd": tmp}
            cli = str(adapter.ENTRY_POINT)
            def record(part=None):
                args = ["--load-rules", "engineering"] + ([part] if part else [])
                out = subprocess.run([sys.executable, cli, *args], cwd=tmp, capture_output=True,
                                     check=True, encoding="utf-8").stdout
                adapter.dispatch({**c, "tool_name": "Bash",
                                  "tool_input": {"command": f'python "{cli}" ' + " ".join(args)},
                                  "tool_response": {"exit_code": 0, "stdout": out}}, "PostToolUse")
            def before(path):
                return adapter.dispatch({**c, "hook_event_name": "PreToolUse", "tool_name": "Edit",
                                         "tool_input": {"file_path": path}}, "PreToolUse")
            record()
            self.assertEqual(before("notes.txt")[0], 0)
            for part in ("backend/README.md", "backend/php/README.md", "backend/php/style.md", "backend/php/testing.md"):
                blocked = before("src/index.php")
                self.assertIn("RULES-ENTRY", blocked[2])
                self.assertIn(part, blocked[2])
                self.assertNotIn("vue3", blocked[2])
                record(part)
            self.assertEqual(before("src/index.php"), (0, "", ""))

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

    def test_write_authorization_distinguishes_requests_from_descriptions(self) -> None:
        for prompt, writable in (
            ("请代码审查这次修改，列出风险和修复建议。", False),
            ("诊断这次失败，只给修复方案，不要修改文件。", False),
            ("Review the proposed fix and do not modify files.", False),
            ("只读，检查库存查询。", False),
            ("实现一个只读库存查询函数。", True),
            ("先代码审查，再修复发现的缺陷。", True),
            ("Review and fix the failing test.", True),
        ):
            with self.subTest(prompt=prompt):
                ctx = {"session_id": self.sid}
                adapter.dispatch({**ctx, "prompt": prompt}, "UserPromptSubmit")
                result = adapter.dispatch({**ctx, "tool_name": "Edit", "file_path": "app.py"}, "PreToolUse")
                self.assertEqual(result[0], 0 if writable else 2)

    def test_read_only_shell_blocks_writes_from_powershell_and_scripts(self) -> None:
        ctx = {"session_id": self.sid, "prompt_id": "review", "permission_mode": "default"}
        adapter.dispatch({**ctx, "prompt": "只读，检查工作区。"}, "UserPromptSubmit")
        for tool, command in (("PowerShell", "Set-Content app.py 'seed'"), ("Bash", "python update.py")):
            with self.subTest(command=command):
                settings = json.loads((adapter.HOOKS_DIR / "settings.example.json").read_text(encoding="utf-8"))
                for event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
                    self.assertIn(tool, settings["hooks"][event][0]["matcher"].split("|"))
                call = {**ctx, "tool_name": tool, "tool_input": {"command": command}}
                self.assertIn("COM-012", adapter.dispatch(call, "PreToolUse")[2])
        read = {**ctx, "tool_name": "PowerShell", "tool_input": {"command": "Get-Content app.py"}}
        self.assertEqual(adapter.dispatch(read, "PreToolUse"), (0, "", ""))

    def test_post_edit_zero_token_on_pass_and_blocks_repeated_bad_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "package.json").write_text('{"dependencies":{"vue":"3"}}', encoding="utf-8")
            ok_file = Path(tmp) / "Good.ts"
            ok_file.write_text("import { api } from '@/services/api.ts';\n", encoding="utf-8")
            c_ok, o_ok, e_ok = adapter.dispatch(
                {"cwd": tmp, "session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(ok_file)}},
                "PostToolUse",
            )
            self.assertEqual((c_ok, o_ok, e_ok), (0, "", ""))

            bad_file = Path(tmp) / "Bad.ts"
            bad_file.write_text("import { api } from '../services/api';\n", encoding="utf-8")
            for _ in range(3):
                c_bad, o_bad, e_bad = adapter.dispatch(
                    {"cwd": tmp, "session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(bad_file)}},
                    "PostToolUse",
                )
                self.assertEqual(c_bad, 2)
                self.assertEqual(o_bad, "")
                self.assertIn("FE-IMPORT", e_bad)
                bad_file.write_text(bad_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")

            c_open, _, e_open = adapter.dispatch(
                {"cwd": tmp, "session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(bad_file)}},
                "PostToolUse",
            )
            self.assertEqual(c_open, 2)
            self.assertIn("多次被拦", e_open)

    def test_import_gate_uses_the_changed_files_own_frontend_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "package.json").write_text('{"dependencies":{"vue":"3"}}', encoding="utf-8")
            server = root / "server"
            server.mkdir()
            manifest = server / "package.json"
            manifest.write_text('{"dependencies":{"express":"5"}}', encoding="utf-8")
            handler = server / "handler.ts"
            handler.write_text('import "./model.js";', encoding="utf-8")
            ui = root / "view.ts"
            ui.write_text('import "./model.js";', encoding="utf-8")
            state = ss.default_state()
            self.assertEqual(adapter.check_written_file(str(handler), state, root), [])
            self.assertEqual(adapter.check_written_file(str(ui), state, root)[0][0], "FE-IMPORT")
            manifest.write_text('{"dependencies":{"react":"19","express":"5"}}', encoding="utf-8")
            self.assertEqual(adapter.check_written_file(str(handler), state, root), [])
            manifest.write_text('{"dependencies":{"react":"19"}}', encoding="utf-8")
            self.assertEqual(adapter.check_written_file(str(handler), state, root)[0][0], "FE-IMPORT")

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
        self.assertEqual(adapter.dispatch(
            {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": "/app/.env.example"}},
            "PreToolUse",
        )[0], 0)
        for blocked_env in ("/app/.env.production", "/app/.env.example.local"):
            self.assertEqual(adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": blocked_env}},
                "PreToolUse",
            )[0], 2)

        c2, _, e2 = adapter.dispatch(
            {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": "rm -rf /"}},
            "PreToolUse",
        )
        self.assertEqual(c2, 2)
        self.assertIn("COM-013", e2)

    def test_post_edit_blocks_tombstone_comment_fe005(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Python 真实注释仍拦截，字符串字面量与正则定义放行
            py_bad = root / "svc.py"
            py_bad.write_text("# 旧逻辑已删，保留占位\nx = 1\n", encoding="utf-8")
            c, _, e = adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": str(py_bad)}},
                "PostToolUse",
            )
            self.assertEqual(c, 2)
            self.assertIn("FE-005", e)

            py_str = root / "pattern.py"
            py_str.write_text('PAT = r"旧逻辑已删|墓碑注释"\nMSG = "# 旧逻辑已删"\n', encoding="utf-8")
            self.assertEqual(
                [r for r, _ in adapter.scan_single_file(str(py_str), root, False) if r == "FE-005"],
                [],
            )

            # Python 语法不完整时回退到注释前缀扫描仍拦截真实注释
            py_broken = root / "broken.py"
            py_broken.write_text('s = "unclosed\n# 旧逻辑已删\n', encoding="utf-8")
            self.assertIn(
                "FE-005",
                [r for r, _ in adapter.scan_single_file(str(py_broken), root, False)],
            )

            # 非 Python 源码：引号字面量放行，// 和 /* */ 注释仍拦截
            js_ok = root / "fixture.js"
            js_ok.write_text('export const a = "旧逻辑已删";\nexport const b = "http://x // 墓碑注释";\n', encoding="utf-8")
            self.assertEqual(
                [r for r, _ in adapter.scan_single_file(str(js_ok), root, False) if r == "FE-005"],
                [],
            )
            for name, content in (
                ("line.js", "const x = 1; // 墓碑注释\n"),
                ("block.js", "/*\n * 旧逻辑已删\n */\nconst x = 1;\n"),
                ("inline_block.js", "/* 旧逻辑已删 */\n"),
            ):
                js_bad = root / name
                js_bad.write_text(content, encoding="utf-8")
                with self.subTest(name=name):
                    self.assertIn(
                        "FE-005",
                        [r for r, _ in adapter.scan_single_file(str(js_bad), root, False)],
                    )

            # 适配器自身与本测试文件中的正则/夹具字符串不得误触发 FE-005
            for own_file in (adapter.HOOKS_DIR / "adapter.py", Path(__file__).resolve()):
                self.assertEqual(
                    [r for r, _ in adapter.scan_single_file(str(own_file), adapter.SPEC_ROOT, False) if r == "FE-005"],
                    [],
                )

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
        self.assertEqual(run_cli("PreToolUse", {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": "git push --force-with-lease origin main"}})[0], 2)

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
            self.assertIn("action=read_local", o3)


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
        self.assertIn("action=read_bundled", o2)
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
            self.assertIn("action=read_local", o3)



    def test_skill_declined_install_resolves_and_opens_bundled_guide(self) -> None:
        with tempfile.TemporaryDirectory() as cwd:
            ctx = {"session_id": self.sid, "cwd": cwd}
            adapter.dispatch({**ctx, "prompt": "写一段人物对话"}, "UserPromptSubmit")
            code, out, err = adapter.dispatch({**ctx, "prompt": "不安装，继续写"}, "UserPromptSubmit")
            self.assertEqual((code, err), (0, ""))
            route = next(line for line in out.splitlines() if "skill_domain=dialogue" in line)
            self.assertIn("action=read_bundled", route)
            self.assertNotIn("npx", out)
            path = route.split(" | fallback=", 1)[1]
            self.assertEqual(path, "skills/bundled/ai-specs-dialogue-scene/SKILL.md")
            self.assertIn("遮名测试", (adapter.SPEC_ROOT / path).read_text(encoding="utf-8"))

    def test_explicit_personal_skill_clears_prior_suggestion(self) -> None:
        with tempfile.TemporaryDirectory() as cwd:
            ctx = {"session_id": self.sid, "cwd": cwd}
            code, first, err = adapter.dispatch({**ctx, "prompt": "写一段人物对话"}, "UserPromptSubmit")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("skill_domain=dialogue", first)
            for prompt in ("使用 my-personal skill 写一段人物对话", "按默认", "修复 Python 订单计算并运行单元测试"):
                code, out, err = adapter.dispatch({**ctx, "prompt": prompt}, "UserPromptSubmit")
                self.assertEqual((code, err), (0, ""))
                self.assertNotIn("skill_domain=", out)

    def test_com020_blocks_ai_sins_in_code_and_reply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lazy_py = Path(tmp) / "lazy.py"
            lazy_py.write_text("def run():\n    raise NotImplementedError()\n", encoding="utf-8")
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
                        "PHP 已升到 8.5.13，目录在 C:\\Users\\demo\\Desktop\\php-8.5.13，改了系统 PATH 目录联接和 php.ini 里的 pdo_pgsql、opcache、autoload。\n"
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

    def test_stop_requires_tests_to_execute_in_each_changed_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = {"session_id": self.sid, "cwd": tmp}
            for name in ("catalog", "pricing"):
                package = root / name
                package.mkdir()
                (package / "package.json").write_text('{"scripts":{"test":"node --test"}}', encoding="utf-8")
                source = package / "app.js"
                source.write_text("export const version = 1;\n", encoding="utf-8")
                adapter.dispatch({**ctx, "tool_name": "Write", "file_path": str(source)}, "PostToolUse")

            def checked(package, command, output):
                adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {
                    "command": command, "workdir": str(root / package),
                }, "tool_response": {"exit_code": 0, "stdout": output}}, "PostToolUse")

            checked("catalog", "npm test", "1 passed")
            self.assertIn("pricing", adapter.dispatch(ctx, "Stop")[2])
            checked("pricing", "npm test", "# tests 1\n# pass 0\n# fail 0\n# skipped 1\n")
            self.assertIn("pricing", adapter.dispatch(ctx, "Stop")[2])
            checked("pricing", "npm test", "# tests 2\n# pass 1\n# fail 0\n# skipped 1\n")
            self.assertEqual(adapter.dispatch(ctx, "Stop"), (0, "", ""))

    def test_mixed_projects_require_separate_language_receipts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = {"session_id": self.sid, "cwd": tmp}
            (root / "package.json").write_text('{"scripts":{"test":"node --test"}}', encoding="utf-8")
            (root / "svc").mkdir()
            (root / "svc" / "go.mod").write_text("module demo\n", encoding="utf-8")
            for path, source in (("app.py", "VALUE = 1\n"), ("ui.js", "const value = 1;\n"),
                                 ("svc/order.go", "package order\n")):
                (root / path).write_text(source, encoding="utf-8")
                adapter.dispatch({**ctx, "tool_name": "Write",
                                  "tool_input": {"file_path": path}}, "PostToolUse")

            def run(command, output, cwd=root):
                adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {
                    "command": command, "workdir": str(cwd),
                }, "tool_response": {"exit_code": 0, "stdout": output}}, "PostToolUse")

            run("npm test", "ℹ tests 0\nℹ pass 0")
            self.assertIn("JS/TS 行为测试", adapter.dispatch(ctx, "Stop")[2])
            run("npm test", "ℹ tests 1\nℹ pass 1")
            self.assertIn("Python 行为测试", adapter.dispatch(ctx, "Stop")[2])
            run("python -m unittest discover", "Ran 1 test in 0.001s\nOK")
            self.assertIn("svc 的 Go 行为测试", adapter.dispatch(ctx, "Stop")[2])
            run("go test ./...", "ok demo 0.001s\n", root / "svc")
            self.assertEqual(adapter.dispatch(ctx, "Stop"), (0, "", ""))

    def test_project_suite_scope_distinguishes_explicit_root_from_partial_checks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="suite ") as tmp:
            root = Path(tmp).resolve()
            (root / "go.mod").touch()
            ctx = adapter.normalize_payload({"cwd": tmp}, "PostToolUse")
            state = ss.default_state()
            state["dirty_files"] = [str(root / "internal" / "order.go")]
            for command in (
                "python3 -m unittest discover -v",
                f'python3 -m unittest discover -s "{root.as_posix()}"',
                "go test -race -v ./...",
            ):
                with self.subTest(command=command):
                    kind = adapter.verification_kind({**ctx, "command": command}, state)
                    self.assertTrue(kind.startswith("test:"), kind)
            for command in (
                "python3 -m unittest discover -s examples",
                "python3 -m unittest discover -p test_smoke.py",
                "go test ./examples/...",
                "go test -short ./...",
                "go test",
            ):
                with self.subTest(command=command):
                    kind = adapter.verification_kind({**ctx, "command": command}, state)
                    self.assertEqual(kind, "focused-test")

    def test_unittest_checks_match_the_unchanged_project_declaration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / ".ai-specs-checks.json"
            plan.write_text('{"unittest":{"start_directory":"tests"}}', encoding="utf-8")
            (root / "tests").mkdir()
            (root / "examples").mkdir()
            (root / "pyproject.toml").write_text("[project]\nname = \"orders\"\n", encoding="utf-8")
            for args in (("init", "-q"), ("add", "."), ("-c", "user.name=Fixture",
                         "-c", "user.email=qa@example.invalid", "commit", "-qm", "setup")):
                subprocess.run(["git", *args], cwd=root, check=True)

            ctx = {"cwd": tmp, "session_id": self.sid}
            adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {"command": "pwd"}}, "PreToolUse")
            normalized = adapter.normalize_payload(ctx, "PostToolUse")
            state = ss.load_state(self.sid)

            def check(args):
                return adapter.verification_kind({
                    **normalized, "command": f"python3 -m unittest discover {args}".strip(),
                }, state)

            self.assertTrue(check("-s tests -v").startswith("test:python:"))
            self.assertEqual(check("-s examples"), "focused-test")
            self.assertEqual(check(""), "focused-test")
            plan.write_text('{"unittest":{"start_directory":"examples"}}', encoding="utf-8")
            state["dirty_files"] = [str(root / "orders.py")]
            self.assertIn(
                f"suite-declaration:python:{root.resolve()}", adapter.required_checks(normalized, state),
            )
            self.assertEqual(check("-s examples"), "focused-test")
            self.assertEqual(check("-s tests"), "focused-test")
            plan.unlink()
            self.assertEqual(check(""), "focused-test")

    def test_migration_scope_is_shared_by_routes_and_behavior_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "app").mkdir()
            (root / "ui").mkdir()
            (root / "app/pyproject.toml").touch()
            (root / "ui/package.json").write_text('{"dependencies":{"vue":"3"}}', encoding="utf-8")
            path = str(root / "app/001_quantity.sql")
            ctx = adapter.normalize_payload({"cwd": tmp}, "Stop")
            state = ss.default_state()
            state["dirty_files"] = [path]
            rules = adapter.rule_paths("engineering", tmp, (path,))
            self.assertIn("backend/python/README.md", rules)
            self.assertNotIn("frontend/frameworks/vue3/README.md", rules)
            self.assertEqual(
                set(adapter.required_checks(ctx, state)), {f"test:python:{root / 'app'}"},
            )
            (root / "app/go.mod").touch()
            rules = adapter.rule_paths("engineering", tmp, (path,))
            self.assertNotIn("backend/python/README.md", rules)
            self.assertNotIn("backend/go/README.md", rules)
            self.assertEqual(set(adapter.required_checks(ctx, state)), {"unclassified"})
            state["dirty_files"] = [str(root / "ui/001_quantity.sql")]
            self.assertEqual(set(adapter.required_checks(ctx, state)), {"unclassified"})

    def test_php_syntax_receipts_require_each_changed_existing_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = {"session_id": self.sid, "cwd": tmp}
            (root / "test").mkdir()
            (root / "test" / "run.php").write_text("<?php\n", encoding="utf-8")
            for path in ("one.php", "two with space.php"):
                (root / path).write_text("<?php\n", encoding="utf-8")
                adapter.dispatch({**ctx, "tool_name": "Write",
                                  "tool_input": {"file_path": path}}, "PostToolUse")

            def run(command, output, code=0):
                adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {"command": command},
                                  "tool_response": {"exit_code": code, "stdout": output}}, "PostToolUse")

            run("php test/run.php", "PHP tests passed=1 failed=0")
            self.assertIn("one.php 的 PHP 语法检查", adapter.dispatch(ctx, "Stop")[2])
            run("php -l one.php", "No syntax errors detected in one.php")
            self.assertIn("two with space.php 的 PHP 语法检查", adapter.dispatch(ctx, "Stop")[2])
            run('php -l "two with space.php"', "Parse error", 255)
            self.assertIn("two with space.php 的 PHP 语法检查", adapter.dispatch(ctx, "Stop")[2])
            run('php -l "two with space.php"', "No syntax errors detected in two with space.php")
            self.assertEqual(adapter.dispatch(ctx, "Stop"), (0, "", ""))

    def test_python_result_cannot_replace_php_suite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = {"session_id": self.sid, "cwd": tmp}
            (root / "test").mkdir()
            (root / "test" / "run.php").write_text("<?php\n", encoding="utf-8")
            for name, source in (("order.php", "<?php\n"), ("test_order.py", "TOTAL = 3\n")):
                (root / name).write_text(source, encoding="utf-8")
                adapter.dispatch({**ctx, "tool_name": "Write",
                                  "tool_input": {"file_path": name}}, "PostToolUse")

            def checked(cmd, code=0, output=""):
                adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {"command": cmd},
                                  "tool_response": {"exit_code": code, "stdout": output}}, "PostToolUse")

            checked("python -m unittest discover", output="Ran 1 test in 0.001s\nOK")
            self.assertIn("PHP 行为测试", adapter.dispatch(ctx, "Stop")[2])
            checked("php -l order.php", output="No syntax errors detected in order.php")
            self.assertIn("PHP 行为测试", adapter.dispatch(ctx, "Stop")[2])
            for code, output in ((127, ""), (0, "PHP tests passed=0 failed=0")):
                checked("php test/run.php", code, output)
                self.assertIn("PHP 行为测试", adapter.dispatch(ctx, "Stop")[2])
            checked("php test/run.php", output="PHP tests passed=1 failed=0")
            self.assertEqual(adapter.dispatch(ctx, "Stop"), (0, "", ""))

    def test_php_test_evidence_uses_the_changed_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = {"session_id": self.sid, "cwd": tmp}
            for name in ("store", "neighbor"):
                folder = root / name
                folder.mkdir()
                (folder / "composer.json").write_text('{"scripts":{"test":"phpunit"}}', encoding="utf-8")
            (root / "store" / "order.php").write_text("<?php\n", encoding="utf-8")
            adapter.dispatch({**ctx, "tool_name": "Write",
                              "tool_input": {"file_path": "store/order.php"}}, "PostToolUse")

            def checked(folder, command, output):
                adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {
                    "command": command, "workdir": str(root / folder),
                }, "tool_response": {"exit_code": 0, "stdout": output}}, "PostToolUse")

            checked("neighbor", "composer test", "OK (2 tests, 2 assertions)")
            self.assertIn("store 的 PHP 行为测试", adapter.dispatch(ctx, "Stop")[2])
            checked("store", "composer test", "Tests: 2 skipped")
            self.assertIn("store 的 PHP 行为测试", adapter.dispatch(ctx, "Stop")[2])
            checked("store", "composer test", "OK (1 test, 1 assertion)")
            checked("store", "php -l order.php", "No syntax errors detected in order.php")
            self.assertEqual(adapter.dispatch(ctx, "Stop"), (0, "", ""))

    def test_standalone_php_runner_identifies_nested_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = {"session_id": self.sid, "cwd": tmp}
            for folder in (root / "orders", root / "catalog"):
                (folder / "src").mkdir(parents=True)
                (folder / "test").mkdir()
                (folder / "test" / "run.php").write_text("<?php\n", encoding="utf-8")
                (folder / "src" / "order.php").write_text("<?php\n", encoding="utf-8")
            adapter.dispatch({**ctx, "tool_name": "Write",
                              "tool_input": {"file_path": "orders/src/order.php"}}, "PostToolUse")

            def checked(folder):
                adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {
                    "command": "php test/run.php", "workdir": str(root / folder),
                }, "tool_response": {"exit_code": 0, "stdout": "PHP tests passed=1 failed=0"}}, "PostToolUse")

            checked("catalog")
            self.assertIn("orders 的 PHP 行为测试", adapter.dispatch(ctx, "Stop")[2])
            checked("orders")
            adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {
                "command": "php -l src/order.php", "workdir": str(root / "orders"),
            }, "tool_response": {"exit_code": 0, "stdout": "No syntax errors detected in src/order.php"}}, "PostToolUse")
            self.assertEqual(adapter.dispatch(ctx, "Stop"), (0, "", ""))

    def test_package_scripts_that_only_echo_cannot_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctx = {"session_id": self.sid, "cwd": tmp}
            package = Path(tmp) / "package.json"
            (Path(tmp) / "app.js").write_text("export const discount = 0.8;\n", encoding="utf-8")
            names = ("test", "build", "typecheck")

            def check(scripts):
                package.write_text(json.dumps({"scripts": dict(zip(names, scripts))}), encoding="utf-8")
                adapter.dispatch({**ctx, "tool_name": "Write", "file_path": str(package)}, "PostToolUse")
                for command in ("npm test", "npm run build", "npm run typecheck"):
                    adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {"command": command},
                                      "tool_response": {"exit_code": 0, "stdout": "PASSED"}}, "PostToolUse")
                return adapter.dispatch(ctx, "Stop")

            blocked = check(("echo PASSED", "echo PASSED", "exit 0"))[2]
            for label in ("行为测试", "build", "typecheck"):
                self.assertIn(label, blocked)
            self.assertEqual(check(("node --test", "tsc -p tsconfig.build.json", "tsc --noEmit")), (0, "", ""))

    def test_php_scope_ignores_removed_scratch_file_but_not_project_deletion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = {"session_id": self.sid, "cwd": tmp}
            tracked = root / "existing.php"
            tracked.write_text("<?php\n", encoding="utf-8")
            for args in (("init", "-q"), ("add", "existing.php"),
                         ("-c", "user.name=Fixture", "-c", "user.email=qa@example.invalid",
                          "commit", "-qm", "fixture")):
                subprocess.run(["git", *args], cwd=tmp, check=True)

            def event(e, tool, **fields):
                return adapter.dispatch({**ctx, "tool_name": tool, **fields}, e)

            self.assertEqual(event("PreToolUse", "Bash", tool_input={"command": "pwd"})[0], 0)
            scratch = root / "scratch.php"
            scratch.write_text("<?php\n", encoding="utf-8")
            event("PostToolUse", "Write", file_path=str(scratch))
            self.assertIn("PHP 行为测试", adapter.dispatch(ctx, "Stop")[2])
            scratch.unlink()
            event("PostToolUse", "Edit", file_path=str(scratch))
            self.assertEqual(adapter.dispatch(ctx, "Stop"), (0, "", ""))

            scratch.write_text("<?php\n", encoding="utf-8")
            event("PostToolUse", "Write", file_path=str(scratch))
            subprocess.run(["git", "add", "scratch.php"], cwd=tmp, check=True)
            scratch.unlink()
            event("PostToolUse", "Edit", file_path=str(scratch))
            self.assertIn("PHP 行为测试", adapter.dispatch(ctx, "Stop")[2])
            subprocess.run(["git", "reset", "-q", "HEAD", "--", "scratch.php"], cwd=tmp, check=True)
            self.assertEqual(adapter.dispatch(ctx, "Stop"), (0, "", ""))

            tracked.unlink()
            event("PostToolUse", "Edit", file_path=str(tracked))
            self.assertIn("PHP 行为测试", adapter.dispatch(ctx, "Stop")[2])

    def test_native_command_cwd_and_explicit_package_targets_are_scoped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            project.mkdir()
            package = project / "package with spaces"
            other = Path(tmp) / "another-project"
            for folder in (package, other):
                folder.mkdir()
                (folder / "package.json").write_text('{"scripts":{"test":"node --test"}}', encoding="utf-8")
            ctx = adapter.normalize_payload({"cwd": str(project), "turn_id": "current", "model": "fixture",
                                             "permission_mode": "default"}, "PostToolUse")
            self.assertFalse(ctx["claude"])
            state = ss.default_state()
            outside = {**ctx, "command": f'npm --prefix "{other}" test'}
            targeted = {**ctx, "command": 'npm --prefix "package with spaces" test'}
            self.assertIsNone(adapter.verification_kind(outside, state))
            self.assertEqual(adapter.verification_kind(targeted, state), f"test:javascript:{package}")
            command = {**ctx, "tool_use_id": "run", "command": "npm test"}
            adapter.track_verification(command, state)
            completed = {"type": "event_msg", "payload": {"type": "item_completed", "turn_id": "current", "item": {
                "type": "CommandExecution", "id": "run", "cwd": package.as_uri(), "exit_code": 0,
            }}}
            result = {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "run", "output": "1 passed"}}
            adapter.collect_verification(ctx, state, [completed, result])
            self.assertEqual(list(state["verification"].values()), [[f"test:javascript:{package}", 0]])

    def test_maven_scope_and_observed_execution_are_separate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            (project / "pom.xml").write_text("<project/>", encoding="utf-8")
            ctx = adapter.normalize_payload({"cwd": tmp, "session_id": self.sid}, "PostToolUse")
            state = ss.default_state()
            for cmd in ("mvn -B -ntp test", "mvn clean test", "./mvnw --batch-mode test"):
                with self.subTest(cmd=cmd):
                    self.assertEqual(adapter.verification_kind({**ctx, "command": cmd}, state), f"test:java:{project}")
            for cmd in ("mvn test -Dtest=LabelTest", "mvn -pl labels test", "mvn test -DskipTests",
                        "mvn -f another-pom.xml test", "mvn test -Ponly-labels"):
                with self.subTest(cmd=cmd):
                    self.assertEqual(adapter.verification_kind({**ctx, "command": cmd}, state), "focused-test")
            kind = f"test:java:{project}"
            for output, rejected in (
                ("[INFO] BUILD SUCCESS", True),
                ("[INFO] Tests run: 0, Failures: 0, Errors: 0, Skipped: 0", True),
                ("[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 2", True),
                ("[INFO] Tests run: 2, Failures: 1, Errors: 0, Skipped: 0", True),
                ("\x1b[0m[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 1", False),
            ):
                self.assertEqual(adapter.invalid_verification(kind, output, "mvn test"), rejected)

    def test_rule_receipt_uses_visible_output_instead_of_full_process_capture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctx = adapter.normalize_payload({"cwd": tmp, "turn_id": "current", "model": "fixture",
                                             "permission_mode": "default"}, "PostToolUse")
            command = {**ctx, "command": adapter.entry_command("engineering"), "tool_use_id": "load"}
            state = ss.default_state()
            adapter.track_verification(command, state)
            complete = "\n".join(f"--- {path} ---" for path in adapter.BASE_RULES) + "\n[AI-Specs] RULES-END engineering"
            executed = {"type": "event_msg", "payload": {"type": "item_completed", "turn_id": "current", "item": {
                "type": "CommandExecution", "id": "load", "exit_code": 0, "aggregated_output": complete,
            }}}
            displayed = {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "load",
                                                                "output": "Warning: truncated output\n" + complete}}
            adapter.collect_verification(ctx, state, [executed, displayed])
            self.assertEqual(next(iter(state["verification"].values()))[1], 1)

    def test_stop_rejects_all_skipped_and_legacy_only_tests(self) -> None:
        for suite, suffix, testcase in (
            ("focused", "test_sample.Acceptance.test_legacy", "def test_legacy(self): assert subtotal(10) == 10"),
            ("skipped", "", "@unittest.skip('fixture')\n    def test_discount(self): assert subtotal(10, 0.2) == 8"),
        ):
            with self.subTest(suite=suite), tempfile.TemporaryDirectory() as tmp:
                sid = f"{self.sid}-{suite}"
                self.addCleanup(ss.state_file_path(sid).unlink, missing_ok=True)
                ctx = {"session_id": sid, "cwd": tmp, "turn_id": "discount"}
                source = Path(tmp) / "subtotal.py"
                source.write_text("def subtotal(value, discount=0):\n    return value * (1 + discount)\n", encoding="utf-8")
                (Path(tmp) / "test_sample.py").write_text(
                    f"import unittest\nfrom subtotal import subtotal\n\nclass Acceptance(unittest.TestCase):\n    {testcase}\n",
                    encoding="utf-8",
                )
                command = ["-m", "unittest", "-v", *suffix.split()]
                result = subprocess.run([sys.executable, *command], cwd=tmp, capture_output=True, text=True, check=True)
                adapter.dispatch({**ctx, "prompt": "实现小计折扣"}, "UserPromptSubmit")
                adapter.dispatch({**ctx, "tool_name": "Write", "file_path": str(source)}, "PostToolUse")
                adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {"command": "python " + " ".join(command)},
                                  "tool_response": {"exit_code": result.returncode, "stderr": result.stderr}}, "PostToolUse")
                self.assertIn("FINAL-GATE", adapter.dispatch(ctx, "Stop")[2])

    def test_runner_outputs_match_zero_and_executed_cases(self) -> None:
        cases = (
            ("====== 2 skipped, 1 deselected in 0.02s ======\r\n", "1 passed, 2 skipped in 0.01s"),
            ("# tests 1\r\n# pass 0\r\n# skipped 1\r\n", "# tests 2\n# pass 1\n# skipped 1"),
            ("ℹ tests 0\nℹ pass 0\n", "ℹ tests 1\nℹ pass 1\n"),
            ("ℹ tests 1\nℹ pass 0\nℹ skipped 1\n", "ℹ tests 2\nℹ pass 1\nℹ skipped 1\n"),
            ("test result: ok. 0 passed; 0 failed; 2 ignored;", "test result: ok. 1 passed; 0 failed; 2 ignored;"),
            ("Tests run: 3, Failures: 0, Errors: 0, Skipped: 3", "Tests run: 3, Failures: 0, Errors: 0, Skipped: 2"),
            ("? example/one [no test files]\n? example/two [no test files]", "? example/one [no test files]\nok example/two 0.005s"),
        )
        for skipped, exercised in cases:
            with self.subTest(skipped=skipped):
                self.assertTrue(adapter.no_tests_executed(skipped))
                self.assertFalse(adapter.no_tests_executed(exercised))

    def test_quiet_user_can_load_rules_and_edit_without_commentary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "rollout.jsonl"
            transcript.write_text("", encoding="utf-8")
            ctx = {"session_id": self.sid, "cwd": tmp, "turn_id": "quiet", "transcript_path": str(transcript)}
            reply = adapter.dispatch({**ctx, "hook_event_name": "UserPromptSubmit",
                                      "prompt": "实现小计函数。只告诉我最终结果。"})
            self.assertNotIn("查清信息后", reply[1])
            loader = f'python "{adapter.ENTRY_POINT.as_posix()}" --load-rules engineering'
            printed = subprocess.run([sys.executable, adapter.ENTRY_POINT, "--load-rules", "engineering"],
                                     cwd=tmp, capture_output=True, encoding="utf-8", check=True).stdout
            adapter.dispatch({**ctx, "hook_event_name": "PostToolUse", "tool_name": "Bash",
                              "tool_input": {"command": loader}, "tool_response": {"exit_code": 0, "stdout": printed}})
            for path in ("backend/README.md", "backend/python/README.md"):
                observed = subprocess.run([sys.executable, adapter.ENTRY_POINT, "--load-rules", "engineering", path],
                                          cwd=tmp, capture_output=True, encoding="utf-8", check=True).stdout
                adapter.dispatch({**ctx, "hook_event_name": "PostToolUse", "tool_name": "Bash",
                                  "tool_input": {"command": f"{loader} {path}"},
                                  "tool_response": {"exit_code": 0, "stdout": observed}})
            self.assertEqual(adapter.dispatch({**ctx, "hook_event_name": "PreToolUse",
                                               "tool_name": "Write", "file_path": "subtotal.py"}), (0, "", ""))

    def test_codex_transcript_progress_verification_and_cancel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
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
            (Path(tmp) / "package.json").write_text(
                '{"scripts":{"test":"node --test","build":"tsc -p tsconfig.build.json","typecheck":"tsc --noEmit"}}',
                encoding="utf-8",
            )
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

    def test_cancel_and_resume_keep_changes_without_a_post_tool_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            ctx = {"session_id": self.sid, "cwd": tmp, "turn_id": "original"}
            tool = {"tool_name": "Bash", "tool_input": {"command": "python update.py"}}
            adapter.dispatch({**ctx, "prompt": "实现新功能"}, "UserPromptSubmit")
            self.assertEqual(adapter.dispatch({**ctx, **tool}, "PreToolUse")[0], 0)
            (Path(tmp) / "app.py").write_text("total = 2\n", encoding="utf-8")

            paused = {**ctx, "turn_id": "paused"}
            adapter.dispatch({**paused, "prompt": "先暂停，告诉我进展。"}, "UserPromptSubmit")
            self.assertIn("停止", adapter.dispatch({**paused, **tool}, "PreToolUse")[2])
            self.assertIn("已换轮", adapter.dispatch({**ctx, **tool}, "PreToolUse")[2])
            self.assertEqual(adapter.dispatch({**paused, "last_assistant_message": "已停止。改动仍待验证。"}, "Stop")[0], 0)
            self.assertEqual(adapter.dispatch({**ctx, "last_assistant_message": "旧轮结束。"}, "Stop")[0], 0)

            resumed = {**ctx, "turn_id": "resumed"}
            adapter.dispatch({**resumed, "prompt": "继续验证修改。"}, "UserPromptSubmit")
            test_tool = {"tool_name": "Bash", "tool_input": {"command": "python -m unittest"}, "tool_exit_code": 0}
            adapter.dispatch({**ctx, **test_tool}, "PostToolUse")
            final = {**resumed, "last_assistant_message": "功能已交付。"}
            self.assertIn("FINAL-GATE", adapter.dispatch(final, "Stop")[2])
            adapter.dispatch({**resumed, **test_tool}, "PostToolUse")
            self.assertEqual(adapter.dispatch(final, "Stop"), (0, "", ""))

    def test_shared_worktree_concurrent_session_cannot_reuse_test_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            other_sid = f"{self.sid}-parallel"
            self.addCleanup(ss.state_file_path(other_sid).unlink, missing_ok=True)
            first = {"session_id": self.sid, "cwd": tmp, "turn_id": "one"}
            second = {"session_id": other_sid, "cwd": tmp, "turn_id": "other"}
            edit = {"tool_name": "Write", "file_path": "app.py"}
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                pending = [pool.submit(adapter.dispatch, {**ctx, **edit}, "PreToolUse") for ctx in (first, second)]
                self.assertEqual([result.result()[0] for result in pending], [0, 0])
            app = root / "app.py"
            app.write_text("value = 1\n", encoding="utf-8")
            adapter.dispatch({**first, **edit}, "PostToolUse")
            test_tool = {"tool_name": "Bash", "tool_input": {"command": "pytest -q"}}
            self.assertEqual(adapter.dispatch({**first, **test_tool}, "PreToolUse")[0], 0)
            adapter.dispatch({**first, **test_tool, "tool_exit_code": 0}, "PostToolUse")
            app.write_text("value = 2\n", encoding="utf-8")
            adapter.dispatch({**second, **edit}, "PostToolUse")
            for ctx in (first, second):
                self.assertIn("FINAL-GATE", adapter.dispatch(ctx, "Stop")[2])
            adapter.dispatch({**first, **test_tool, "tool_exit_code": 0}, "PostToolUse")
            self.assertEqual(adapter.dispatch(first, "Stop"), (0, "", ""))
            self.assertIn("FINAL-GATE", adapter.dispatch(second, "Stop")[2])

    def test_reference_check_cannot_replace_project_behavior_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "app.py").write_text("TOTAL = 3\n", encoding="utf-8")
            ctx = {"session_id": self.sid, "cwd": tmp}
            adapter.dispatch({**ctx, "tool_name": "Write", "file_path": "app.py"}, "PostToolUse")
            reply = {**ctx, "last_assistant_message": "已更新业务代码。"}
            reference = (adapter.SPEC_ROOT / "scripts/check-all.py").as_posix()
            for command in (f"python {reference} --stack php", f"python {reference}"):
                with self.subTest(command=command):
                    adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {"command": command},
                                      "exit_code": 0}, "PostToolUse")
                    self.assertIn("Python 行为测试", adapter.dispatch(reply, "Stop")[2])
            adapter.dispatch({**ctx, "tool_name": "Bash", "tool_input": {"command": "python -m unittest discover"},
                              "exit_code": 0}, "PostToolUse")
            self.assertEqual(adapter.dispatch(reply, "Stop"), (0, "", ""))

    def test_spec_document_changes_require_spec_check(self) -> None:
        ctx = {"session_id": self.sid, "cwd": str(adapter.SPEC_ROOT)}
        adapter.dispatch({**ctx, "tool_name": "Write", "file_path": "README.md"}, "PostToolUse")
        reply = {**ctx, "last_assistant_message": "已更新接入说明。"}
        self.assertIn("check-all.py", adapter.dispatch(reply, "Stop")[2])
        adapter.dispatch({**ctx, "tool_name": "Bash",
                          "tool_input": {"command": "python scripts/check-all.py --stack php"},
                          "exit_code": 0}, "PostToolUse")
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
            for path in ("backend/README.md", "backend/python/README.md"):
                self.assertIn(path, edit()[2])
                observed = subprocess.run([sys.executable, adapter.ENTRY_POINT, "--load-rules", "engineering", path],
                                          cwd=tmp, capture_output=True, encoding="utf-8", check=True).stdout
                event("PostToolUse", tool_name="Bash", tool_input={"command": f"{load} {path}"},
                      tool_response={"exit_code": 0, "stdout": observed})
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

    def test_hardened_dangerous_bash_protected_paths_and_read_only_output(self) -> None:
        dangerous = (
            "rm -r -f /",
            "rm --recursive --force /",
            'rm -rf "/"',
            "git -C . push --force",
            "git push --force-with-lease origin main",
            'git commit -nm "skip"',
            "git commit -am msg -nm skip",
            "chmod 0777 app.sh",
            "chmod -R 777 dist",
            "Remove-Item -Recurse -Force ./build",
            "cmd /c rd /s /q build",
        )
        for cmd in dangerous:
            with self.subTest(dangerous=cmd):
                code, _, err = adapter.dispatch(
                    {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": cmd}},
                    "PreToolUse",
                )
                self.assertEqual(code, 2, cmd)
                self.assertIn("COM-013", err)

        safe_cmds = (
            'git commit -m "mention -n and --no-verify"',
            "git commit -mnew",
            "chmod 755 run.sh",
            "Remove-Item temp.txt",
        )
        for cmd in safe_cmds:
            with self.subTest(safe=cmd):
                self.assertEqual(
                    adapter.dispatch(
                        {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": cmd}},
                        "PreToolUse",
                    )[0],
                    0,
                    cmd,
                )

        for blocked in (".env", ".env.local", ".env.prod", ".env.production", ".env.example.local", "id_rsa", "id_ed25519", "config/credentials.json"):
            with self.subTest(blocked_path=blocked):
                self.assertEqual(
                    adapter.dispatch(
                        {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": blocked}},
                        "PreToolUse",
                    )[0],
                    2,
                    blocked,
                )
        for allowed in (".env.example", "keys/id_rsa.pub", "keys/id_ed25519.pub"):
            with self.subTest(allowed_path=allowed):
                self.assertEqual(
                    adapter.dispatch(
                        {"session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": allowed}},
                        "PreToolUse",
                    )[0],
                    0,
                    allowed,
                )

        adapter.dispatch({"session_id": self.sid, "prompt": "只读审查代码"}, "UserPromptSubmit")
        for ro_bad in ("git diff --output=evil.patch", "git log --output=x", "git show --output=x", "git diff --output x"):
            with self.subTest(ro_bad=ro_bad):
                code, _, err = adapter.dispatch(
                    {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": ro_bad}},
                    "PreToolUse",
                )
                self.assertEqual(code, 2, ro_bad)
                self.assertIn("COM-012", err)
        self.assertEqual(
            adapter.dispatch(
                {"session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": "git diff --stat"}},
                "PreToolUse",
            )[0],
            0,
        )

    def test_correspondence_priority_and_expanded_test_commands(self) -> None:
        self.assertEqual(
            adapter.detect_writing_genre("帮我起草一封关于报告延期的邮件"),
            ("correspondence", "writing/rules/correspondence.md"),
        )
        commands = (
            "python3.11 -m pytest",
            "py -3.11 -m pytest",
            "cargo +nightly test",
            "gradlew test",
            "./gradlew test",
            "dotnet test",
            "npm run test:unit",
            "pnpm test:e2e",
            "python scripts/check-dogfood.py",
            "python scripts/check-security-hygiene.py hooks",
            "python scripts/check-skills.py",
            "python hooks/test_antigravity.py",
        )
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assertIsNotNone(adapter.TEST_CMD_RE.match(cmd), cmd)

    def test_session_lock_windows_retries_deadlock_and_times_out_cleanly(self) -> None:
        calls = []

        def flaky_locking(fd, mode, nbytes):
            calls.append(mode)
            if mode == 2 and calls.count(2) < 3:
                raise OSError(errno.EDEADLK, "Resource deadlock avoided")

        fake_msvcrt = types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=flaky_locking)
        with (
            patch.object(ss.os, "name", "nt"),
            patch.dict(sys.modules, {"msvcrt": fake_msvcrt}),
            patch.object(ss.time, "sleep") as sleep_mock,
        ):
            with ss.session_lock(self.sid + "-win"):
                pass
        self.assertEqual(calls, [2, 2, 2, 0])
        self.assertEqual(sleep_mock.call_count, 2)

        def always_locked(fd, mode, nbytes):
            raise OSError(errno.EDEADLK, "Resource deadlock avoided")

        stuck_msvcrt = types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=always_locked)
        ticks = iter([0.0, 0.0, 1.0, 6.0])
        with (
            patch.object(ss.os, "name", "nt"),
            patch.dict(sys.modules, {"msvcrt": stuck_msvcrt}),
            patch.object(ss.time, "monotonic", side_effect=lambda: next(ticks)),
            patch.object(ss.time, "sleep"),
        ):
            with self.assertRaises(TimeoutError):
                with ss.session_lock(self.sid + "-win-timeout"):
                    pass


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(HooksAdapterTest)
    res = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if res.wasSuccessful() else 1)
