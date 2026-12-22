#!/usr/bin/env python3
"""规范门禁脚本自身的 unittest 套件；导入用例需要 Node.js 和 TypeScript。"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent


def load_mod(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


citations = load_mod("check_citations", "check-citations.py")
import_path = load_mod("check_import_path", "check-import-path.py")
security = load_mod("check_security_hygiene", "check-security-hygiene.py")


class ReferenceGatesTest(unittest.TestCase):
    def run_scoped_check(self, *stacks):
        with tempfile.TemporaryDirectory() as empty_path:
            command = [sys.executable, str(SCRIPTS_DIR / "check-all.py")]
            for stack in stacks:
                command.extend(("--stack", stack))
            return subprocess.run(
                command, env={**os.environ, "PATH": empty_path, "PYTHONIOENCODING": "utf-8"},
                capture_output=True, encoding="utf-8", check=False,
            )

    def assert_python_only_scope(self, stdout):
        banners = [line for line in stdout.splitlines() if line.startswith("=== [")]
        self.assertEqual(banners, ["=== [Python 后端参考切片测试] ==="], stdout)
        self.assertFalse(any(line.strip().startswith("[BLOCKED]") for line in stdout.splitlines()), stdout)

    def test_required_php_blocks_even_if_python_passes(self):
        result = self.run_scoped_check("php", "python")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("[BLOCKED] php", result.stdout)
        self.assertIn("[PASS] Python", result.stdout)

    def test_python_only_does_not_require_or_run_php(self):
        result = self.run_scoped_check("python")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("[PASS] Python", result.stdout)
        self.assert_python_only_scope(result.stdout)


    def test_required_go_blocks_even_if_python_passes(self):
        result = self.run_scoped_check("go", "python")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("[BLOCKED] go: 缺少工具 go, gofmt", result.stdout)
        self.assertIn("[PASS] Python", result.stdout)

    @unittest.skipUnless(shutil.which("go") and shutil.which("gofmt"), "需要 Go 工具链")
    def test_go_reference_respects_configured_build_directory(self):
        cache = subprocess.check_output(["go", "env", "GOCACHE"], text=True).strip()
        cgo_enabled = subprocess.check_output(["go", "env", "CGO_ENABLED"], text=True).strip()
        cc_bin = subprocess.check_output(["go", "env", "CC"], text=True).strip()
        resolved_cc = shutil.which(cc_bin) or cc_bin
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "not-a-directory"
            home.touch()
            build = Path(tmp) / "build files"
            build.mkdir()
            result = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "check-all.py"), "--stack", "go"],
                env={**os.environ, "HOME": str(home), "USERPROFILE": str(home), "GOENV": "off",
                     "CGO_ENABLED": cgo_enabled, "CC": resolved_cc,
                     "GOCACHE": cache, "GOPATH": str(Path(tmp) / "gopath"),
                     "GOTMPDIR": str(build), "PYTHONIOENCODING": "utf-8"},
                capture_output=True, encoding="utf-8", check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("1/1 通过，0 失败，0 栈阻塞", result.stdout)
            self.assertEqual(list(build.iterdir()), [])


    def test_compiled_reference_uses_temporary_output(self):
        compiled_stacks = {"java": ("javac", "java"), "rust": ("rustc",)}
        available_stacks = [
            stack for stack, dependencies in compiled_stacks.items()
            if all(shutil.which(tool) for tool in dependencies)
        ]
        if not available_stacks:
            self.skipTest("需要 Java 或 Rust 编译工具")
        for stack in available_stacks:
            with self.subTest(stack=stack), tempfile.TemporaryDirectory() as tmp:
                home = Path(tmp) / "not-a-directory"
                home.touch()
                # Keep an existing Rustup toolchain locatable when HOME is replaced.
                rustup_home = os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup"))
                result = subprocess.run(
                    [sys.executable, str(SCRIPTS_DIR / "check-all.py"), "--stack", stack],
                    env={**os.environ, "HOME": str(home), "USERPROFILE": str(home), "TEMP": tmp, "TMP": tmp, "TMPDIR": tmp,
                         "RUSTUP_HOME": rustup_home, "PYTHONIOENCODING": "utf-8"},
                    capture_output=True, encoding="utf-8", check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("1/1 通过，0 失败，0 栈阻塞", result.stdout)
                self.assertEqual(list(Path(tmp).glob("ai-specs-bin-*")), [])


    def test_python_reference_requires_an_executed_case(self):
        for name, source, expected in (
            ("empty", "", 1),
            ("only-skipped", "@unittest.skip('fixture')\n    def test_one(self): self.fail()\n", 1),
            ("skipped-subtests", "def test_one(self):\n        for value in (1, 2):\n"
             "            with self.subTest(value=value): self.skipTest('fixture')\n", 1),
            ("mixed-subtests", "def test_one(self):\n        for value in (1, 2):\n"
             "            with self.subTest(value=value):\n"
             "                if value == 1: self.skipTest('fixture')\n"
             "                self.assertEqual(value, 2)\n", 0),
            ("expected-only", "@unittest.expectedFailure\n    def test_one(self): self.fail()\n", 1),
            ("expected-plus-skip", "@unittest.expectedFailure\n    def test_one(self): self.fail()\n"
             "    @unittest.skip('fixture')\n    def test_two(self): self.fail()\n", 1),
            ("expected-plus-pass", "@unittest.expectedFailure\n    def test_one(self): self.fail()\n"
             "    def test_two(self): self.assertEqual(2 + 2, 4)\n", 0),
            ("expected-after-passing-subtest", "@unittest.expectedFailure\n    def test_one(self):\n"
             "        with self.subTest(step=1): self.assertTrue(True)\n"
             "        with self.subTest(step=2): self.fail()\n", 1),
            ("unexpected-success", "@unittest.expectedFailure\n    def test_one(self): self.assertTrue(True)\n", 1),
            ("one-pass", "def test_one(self): self.assertEqual(2 + 2, 4)\n", 0),
            ("one-fail", "def test_one(self): self.fail('fixture')\n", 1),
        ):
            with self.subTest(case=name), tempfile.TemporaryDirectory(prefix="php-in-path-") as tmp:
                tests = Path(tmp) / "backend/python/test/tests"
                tests.mkdir(parents=True)
                if source:
                    (tests / "test_fixture.py").write_text(
                        "import unittest\nclass Fixture(unittest.TestCase):\n    " + source,
                        encoding="utf-8",
                    )
                result = subprocess.run(
                    [sys.executable, str(SCRIPTS_DIR / "check-all.py"), tmp, "--stack", "python"],
                    capture_output=True, encoding="utf-8", check=False,
                )
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                self.assertEqual("[PASS] Python" in result.stdout, expected == 0)
                self.assert_python_only_scope(result.stdout)
                if name in ("empty", "only-skipped", "skipped-subtests", "expected-only", "expected-plus-skip", "expected-after-passing-subtest"):
                    self.assertIn("没有实际执行", result.stderr)


    @unittest.skipUnless(shutil.which("node"), "需要 Node.js 实跑参考测试报告器")
    def test_node_reference_requires_a_passing_leaf_case(self):
        reporter = (SCRIPTS_DIR / "node-reference-reporter.mjs").as_uri()
        for name, source, expected in (
            ("empty", "", 1),
            ("skip", "test.skip('skip', () => {});", 1),
            ("todo", "test.todo('todo');", 1),
            ("group", "test('group', async t => { await t.test('child', {skip: true}, () => {}); });", 1),
            ("mixed", "test('group', async t => { await t.test('yes', () => {}); await t.test('skip', {skip: true}, () => {}); });", 0),
            ("later-sibling", "test('group', async t => { await t.test('skip', {skip: true}, () => {}); }); test('yes', () => {});", 0),
            ("failure", "test('pass', () => {}); test('fail', () => { throw new Error('fixture'); });", 1),
        ):
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                suite = Path(tmp) / "fixture.mjs"
                suite.write_text("import { test } from 'node:test';\n" + source, encoding="utf-8")
                result = subprocess.run(
                    ["node", "--test", "--test-reporter", reporter, str(suite)],
                    capture_output=True, encoding="utf-8", check=False,
                )
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                self.assertEqual("没有实际执行" in result.stdout, name in {"empty", "skip", "todo", "group"})


class GovernanceScriptsTest(unittest.TestCase):
    def test_citations_catches_fake_id_broken_link_and_bad_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "common/rules").mkdir(parents=True)
            (p / "frontend/rules").mkdir(parents=True)
            (p / "backend/rules").mkdir(parents=True)
            (p / "AGENTS.md").write_text("FE-000\n", encoding="utf-8")
            (p / "common/rules/constitution.md").write_text("# 宪法\n## 核心条款\nCOM-007\n", encoding="utf-8")
            (p / "frontend/rules/core-principles.md").write_text("## FE-101 原则\n", encoding="utf-8")
            (p / "backend/rules/core-principles.md").write_text("## BE-101 原则\n", encoding="utf-8")
            (p / "sample.md").write_text(
                "引用未定义编号 COM-999 和 BE-999\n"
                "断链：common/rules/not-exist.md\n"
                "错误章节：common/rules/constitution.md「不存在的标题」\n"
                '行内伪造引文：common/rules/constitution.md："这是一段完全不存在的编造引文内容"\n',
                encoding="utf-8",
            )
            _, fails, warns, _ = citations.check_repo(tmp, strict=True)
            self.assertTrue(any("COM-999" in x for x in fails))
            self.assertTrue(any("BE-999" in x for x in fails))
            self.assertTrue(any("not-exist.md" in x for x in fails))
            self.assertTrue(any("不存在的标题" in x for x in warns))
            self.assertTrue(any("行内引文" in x for x in warns))

    def test_section_quotes_check_the_named_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rules = root / "common/rules"
            rules.mkdir(parents=True)
            (rules / "sample.md").write_text(
                "# 入口\n## 保留\n- **保留正常结果**。\n### 细节\n空字段可存\n"
                "## 离开\n改动历史记录\n检查标题只是段落文字\n"
                "```\n## 围栏标题\n```\n"
                "## 重复\n第一次\n## 重复\n第二次\n",
                encoding="utf-8",
            )
            (rules / "other.md").write_text("## 读回\n完成发布\n", encoding="utf-8")
            for text, expected in (
                ("common/rules/sample.md「保留」：「保留正常结果」", 0),
                ("`common/rules/sample.md` 「保留」: 「空字段可存」", 0),
                ("common/rules/sample.md「保留」：「允许空」", 1),
                ("common/rules/sample.md「保留」：「改动历史记录」", 1),
                ("common/rules/sample.md「检查标题」：「检查标题只是段落文字」", 1),
                ("common/rules/sample.md「围栏标题」：「第一次」", 1),
                ("common/rules/sample.md「重复」：「第二次」", 1),
                ("见 common/rules/sample.md「保留」：解释自己的判断", 0),
                ("```\ncommon/rules/sample.md「保留」：「允许空」\n```", 0),
                ("common/rules/sample.md「保留」：「保留正常结果」；"
                 "common/rules/other.md「读回」：「没有发布」", 1),
            ):
                with self.subTest(text=text):
                    (root / "draft.md").write_text(text + "\n", encoding="utf-8")
                    _, fails, warns, _ = citations.check_repo(tmp, strict=True)
                    self.assertEqual(fails, [])
                    self.assertEqual(len(warns), expected, warns)
                    self.assertTrue(all(w.startswith("draft.md:1:") for w in warns))

    def test_import_path_ignores_block_comment_and_catches_relative(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.ts"
            p.write_text(
                "/*\nimport foo from './ignored.ts'\n*/\n"
                "import ok from '@/utils/fmt.ts'\n"
                "import badRel from './rel.ts'\n"
                "import badNoExt from '@/utils/noext'\n",
                encoding="utf-8",
            )
            checked, fails = import_path.scan_dir(tmp)
            self.assertEqual(checked, 1)
            self.assertEqual(len(fails), 2)
            self.assertTrue(any("./rel.ts" in f["spec"] for f in fails))
            self.assertTrue(any("@/utils/noext" in f["spec"] for f in fails))

    def test_import_paths_follow_syntax_not_lines_or_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "entry.mts").write_text(
                'const help = \'import "./not-code.js"\'; // require("./comment.js")\n'
                'import {\n  item,\n} from "./model.mjs";\n'
                '/* explanation */ export { item } from "../other.mjs";\n'
                'const take = () => import(\n  "./fetch.mjs"\n);\n'
                'import "@/ready/index";\n'
                'import "@/ready/leaf.mjs";\n'
                'import "@scope/dependency";\n'
                'type Item = import("./types.mjs").Item;\n',
                encoding="utf-8",
            )
            (Path(tmp) / "entry.cjs").write_text(
                'require(\n  "./side-effect.cjs"\n);\nconst loaded = require("@/missing-ext");\n',
                encoding="utf-8",
            )
            checked, fails = import_path.scan_dir(tmp)
            self.assertEqual(checked, 2)
            self.assertEqual([(f["file"], f["line"], f["spec"]) for f in fails], [
                ("entry.cjs", 2, "./side-effect.cjs"),
                ("entry.cjs", 4, "@/missing-ext"),
                ("entry.mts", 4, "./model.mjs"),
                ("entry.mts", 5, "../other.mjs"),
                ("entry.mts", 7, "./fetch.mjs"),
                ("entry.mts", 12, "./types.mjs"),
            ])

    def test_import_cli_cannot_pass_without_node_when_source_matches(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as no_tools:
            root = Path(tmp)
            (root / "notes.md").write_text('import "./example";', encoding="utf-8")
            command = [sys.executable, str(SCRIPTS_DIR / "check-import-path.py"), tmp, "--json"]
            env = {**os.environ, "PATH": no_tools, "PYTHONIOENCODING": "utf-8"}

            def run_gate():
                return subprocess.run(command, env=env, capture_output=True, encoding="utf-8", check=False)

            empty = run_gate()
            self.assertEqual(empty.returncode, 0, empty.stdout + empty.stderr)
            (root / "index.ts").write_text('import "@/passed/index";', encoding="utf-8")
            blocked = run_gate()
            self.assertEqual(blocked.returncode, 2, blocked.stdout + blocked.stderr)
            self.assertIn("缺少工作区外的 Node.js", blocked.stdout)

    def test_import_ignores_workspace_tool_alias_and_does_not_consult_project_packages(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools = root / "node_modules" / ".bin"
            tools.mkdir(parents=True)
            exe = tools / ("tsc.cmd" if os.name == "nt" else "tsc")
            exe.touch(mode=0o755)
            with patch.dict(os.environ, {"PATH": str(tools)}):
                self.assertIsNone(import_path.host_tool("tsc", root.resolve()))
            project_package = root / "node_modules" / "typescript"
            project_package.mkdir()
            (project_package / "index.js").write_text("module.exports = {};", encoding="utf-8")
            (root / "main.ts").write_text('import "@/ready/index";', encoding="utf-8")
            self.assertEqual(import_path.scan_dir(tmp), (1, []))

    def test_security_hygiene_detects_secrets_and_respects_ignore(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "app.ts"
            p.write_text(
                'const api_secret = "super_real_secret_value_12345"\n'  # security-hygiene: ignore
                'el.innerHTML = userInput\n'
                'el.innerHTML = safeHtml // security-hygiene: ignore\n',
                encoding="utf-8",
            )
            checked, findings = security.scan_security(tmp)
            self.assertEqual(checked, 1)
            self.assertEqual(len(findings), 2)
            rules = {f["rule"] for f in findings}
            self.assertEqual(rules, {"SEC-004", "SEC-006"})


    def test_check_skills_catches_missing_fallback(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "skills").mkdir()
            (t / "skills" / "README.md").write_text("# Skills\n路径基准\n", encoding="utf-8")
            (t / "skills" / "registry.json").write_text(
                '{"policy":{"skip_when_user_skill_specified":true,"single_match":"auto_use","multi_match":"ask_with_default","no_response_or_denied_fallback":"default_optimal","prefer_order":["local","bundled","remote"],"local_search_dirs":[]},"domains":{"bad":{"intent_patterns":["test"],"default_optimal":"x","fallback_bundled":"missing","skills":[{"id":"x","source":"remote","repo":"a/b","url":"https://example.com","install":"npx","summary":"s"}]}}}',
                encoding="utf-8",
            )
            res = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "check-skills.py"), str(t)], capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("fallback_bundled", res.stdout)



    def test_check_ai_sins_catches_code_and_reply_violations(self):
        sins = load_mod("check_ai_sins", "check-ai-sins.py")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.py"
            p.write_text(
                "# ... 其余省略\n"
                "# TODO: 后面补\n"
                "raise NotImplementedError()\n"
                "x = 1  # type: ignore\n"
                "import os\n"
                "os.system('ls')\n"
                "try:\n    pass\nexcept:\n    pass\n"
                "os.system('ok')  # ai-sins: ignore(SIN-17: 测试豁免)\n",
                encoding="utf-8",
            )
            checked, issues = sins.scan_code_dir(tmp)
            self.assertEqual(checked, 1)
            rules = {r for r, _ in issues}
            self.assertTrue({"SIN-25", "SIN-26", "SIN-38", "SIN-17", "SIN-46"}.issubset(rules))
            self.assertFalse(any("bad.py:11" in msg for _, msg in issues))

        # 图 1 真实反例：噪音墙(SIN-49) + 黑话(SIN-50) + 半截汇报挤牙膏(SIN-01)
        fig1_reply = (
            "PHP 已从 8.4.7 升到 8.5.13 (NTS x64)。\n"
            "装在哪、怎么生效：新版本目录 C:\\Users\\<demo>\\Desktop\\php-8.5.13，改了系统 PATH 目录联接。\n"
            "php.ini 改动：补了 `pdo_pgsql`、`sodium`、`soap`，调了 `memory_limit` 和 `zend_extension=opcache`。\n"
            "验证：`php -v` -> 8.5.13；`php -m` 均已加载；`require vendor/autoload.php` 通过；`composer check-platform-reqs` 只剩 `ext-pcntl`。\n"
            "还没解决的：本地没有 PostgreSQL，`php bin/console` 会卡在连库，PHP 这边已经不是瓶颈了，还缺一个数据库实例。"
        )
        r_fig1 = sins.scan_reply_text(fig1_reply, detail_requested=False, verification_attempted=True)
        fig1_rules = {r for r, _ in r_fig1}
        self.assertTrue({"SIN-49", "SIN-50", "SIN-01"}.issubset(fig1_rules))

        # 正确示范：结论先行 + 白话 + 一次性打包弹窗提问
        good_reply = (
            "运行环境第一步已装好，但项目还不能直接启动，我把剩下所有需要你确认的事项一次整理好了：\n"
            "1. 安装数据库（推荐：由我直接帮你本机自动装好 PostgreSQL；或你提供已有库地址）\n"
            "2. 请在账号页开通访问权限，看到已授权后回复。\n"
            "我会继续启动并验证。"
        )
        self.assertEqual(sins.scan_reply_text(good_reply, detail_requested=False, verification_attempted=True), [])

        # SIN-42 未举证防御性甩锅拦截
        r4_bad = sins.scan_reply_text("受限于环境无法验证，请自行确认风险。", detail_requested=False, verification_attempted=False)
        self.assertTrue(any(r == "SIN-42" for r, _ in r4_bad))
        r4_ok = sins.scan_reply_text(
            "本地无法验证 Go 服务。\n- 受限原因：未安装 Go\n- 未验证项：启动服务\n- 已执行替代检查：核对启动配置\n- 恢复方式：在集成环境运行 go test ./...",
            detail_requested=False,
            verification_attempted=True,
        )
        self.assertEqual(r4_ok, [])

    def test_check_ai_sins_scoped_ignore_and_python_tokenize(self):
        sins = load_mod("check_ai_sins_scoped", "check-ai-sins.py")
        py_sample = (
            "os.system('ls')  # ai-sins: ignore(无规则编号)\n"
            "os.system('ls')  # ai-sins: ignore(SIN-26: 规则不匹配)\n"
            "os.system('ls')  # ai-sins: ignore(SIN-17: 兼容说明)\n"
            "os.system('ls')  # ai-sins: ignore(SIN-26, SIN-17: 多规则豁免)\n"
            "requests.get(u, verify=False)  # ai-sins: ignore(SIN-38: 试图豁免)\n"
            "requests.get(u, verify=False)  # ai-sins: ignore(COM-013: 试图豁免)\n"
            "assert True  # ai-sins: ignore(SIN-39: 试图豁免)\n"
            "fixture = \"@unittest.skip('x')\\nassert True\\nrequests.get(u, verify=False)\"\n"
            "# unittest.skip('commented')  assert True\n"
        )
        issues = sins.scan_code_text(py_sample, "sample.py")
        by_line = {}
        for rid, msg in issues:
            lineno = int(msg.split("sample.py:", 1)[1].split(" ", 1)[0])
            by_line.setdefault(lineno, set()).add(rid)
        self.assertEqual(by_line.get(1), {"SIN-17"})
        self.assertEqual(by_line.get(2), {"SIN-17"})
        self.assertNotIn(3, by_line)
        self.assertNotIn(4, by_line)
        self.assertEqual(by_line.get(5), {"SIN-38"})
        self.assertEqual(by_line.get(6), {"SIN-38"})
        self.assertEqual(by_line.get(7), {"SIN-39"})
        self.assertNotIn(8, by_line)
        self.assertNotIn(9, by_line)

        ts_sample = (
            "const a = new https.Agent({ rejectUnauthorized: false }); // ai-sins: ignore(SIN-38, COM-013: 试图豁免)\n"
            "expect(true).toBe(true); // ai-sins: ignore(SIN-39: 试图豁免)\n"
        )
        ts_issues = sins.scan_code_text(ts_sample, "sample.ts")
        self.assertEqual({r for r, _ in ts_issues}, {"SIN-38", "SIN-39"})
        self.assertEqual(len(ts_issues), 2)

        go_sample = "client := &tls.Config{InsecureSkipVerify: true} // ai-sins: ignore(SIN-38, COM-013: 试图豁免)\n"
        self.assertEqual([r for r, _ in sins.scan_code_text(go_sample, "sample.go")], ["SIN-38"])

        sin70 = sins.scan_reply_text("重启电脑后请手动运行 php -S 127.0.0.1:8000", detail_requested=False)
        sin70_msgs = [msg for rid, msg in sin70 if rid == "SIN-70"]
        self.assertEqual(len(sin70_msgs), 1)
        self.assertIn("优先给出已有启动入口；未获单独授权禁止擅自配置开机自启", sin70_msgs[0])

        jargon_ok = sins.scan_reply_text("退出码为 0，回归测试已完成，幂等键已核验。", detail_requested=False)
        self.assertFalse(any(rid == "SIN-50" for rid, _ in jargon_ok))

        # 防止 `import re` 或同句前一个 `re` 吞掉下一条 `re.findall` HTML 检测状态
        html_re_py = (
            "import re\n"
            "re.findall('<div class=\"a\">(.*?)</div>', s)\n"
            "x = re; re.compile('<span>')\n"
            "obj.re.findall('<div>', s)\n"
            "doc = \"re.findall('<div>', s)\"\n"
        )
        html_re_issues = sins.scan_code_text(html_re_py, "htmlre.py")
        html_re_lines = {int(msg.split("htmlre.py:", 1)[1].split(" ", 1)[0]) for rid, msg in html_re_issues if rid == "SIN-15"}
        self.assertEqual(html_re_lines, {2, 3}, html_re_issues)

    def test_citations_catches_truncated_section_and_broken_rel_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "common/rules").mkdir(parents=True)
            (root / "frontend/rules").mkdir(parents=True)
            (root / "backend/rules").mkdir(parents=True)
            (root / "AGENTS.md").write_text("FE-000\n", encoding="utf-8")
            (root / "common/rules/constitution.md").write_text("# 宪法\n## 核心条款\nCOM-007\n", encoding="utf-8")
            (root / "frontend/rules/core-principles.md").write_text("## FE-101 原则\n", encoding="utf-8")
            (root / "backend/rules/core-principles.md").write_text("## BE-101 原则\n", encoding="utf-8")
            (root / "sample.md").write_text(
                "截断：common/rules/constitution.md「核心...」\n"
                "相对断链：[缺失](common/rules/missing.md)\n",
                encoding="utf-8",
            )
            _, fails, warns, _ = citations.check_repo(tmp, strict=True)
            self.assertTrue(any("common/rules/missing.md" in x for x in fails), fails)
            self.assertTrue(any("省略截断" in x for x in warns), warns)

if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
