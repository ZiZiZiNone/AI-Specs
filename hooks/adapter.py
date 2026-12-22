#!/usr/bin/env python3
"""AI-Specs 低 Token Hooks 适配器，接受 Claude Code、Codex 与通用 JSON 事件。

退出码契约：
- 0：放行（除 SessionStart/UserPromptSubmit 极简路由指针外，严格 0 字节输出，零 Token 消耗）
- 2：硬阻断（stderr 输出最多三条纠偏提示，重复违规仍阻断）

用法：echo '<hook_json>' | python3 hooks/adapter.py [--event <EventName>]
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import time
import tokenize
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

import dart_verify
import dotnet_verify
import kotlin_verify
import ruby_verify
import zig_verify
from verification_inputs import fingerprint
import engineering
import session_state as ss
import worktree

HOOKS_DIR = Path(__file__).resolve().parent
SPEC_ROOT = HOOKS_DIR.parent
SCRIPTS_DIR = SPEC_ROOT / "scripts"

MAX_ERRORS_PER_BLOCK = 3
PROGRESS_INTERVAL_SECONDS = 120
TRANSCRIPT_TAIL_BYTES = 2 * 1024 * 1024

FRONTEND_EXTS = engineering.JS_SCRIPT_SUFFIXES
WRITING_EXTS = (".md", ".txt")
WRITE_TOOLS = {"write", "edit", "multiedit", "write_to_file", "replace_file_content", "create_file", "apply_patch"}
SHELL_TOOLS = {"bash", "powershell", "execute_bash", "exec_command", "shell_command"}
REVIEW_REQUEST_RE = re.compile(r"代码审查|审查代码|审计|诊断|答疑|复盘|\breview\b", re.I)
READ_ONLY_DIRECTIVE_RE = re.compile(
    r"(?:^|[，。；,:;\s])\s*只读(?=$|[，。；,:;\s]|模式|审查|检查|分析|诊断)"
    r"|(?:不要|不得|禁止|暂不)(?:直接|实际|先)?(?:改动|修改|改代码|写入|写代码)"
    r"|\b(?:read.only mode|review only|do not (?:write|change|edit|modify))\b", re.I
)
WRITE_REQUEST_RE = re.compile(
    r"(?:^|[，。；,;\n]|并(?:且)?|然后|再|接着)\s*(?:(?:请|帮我|直接|现在|先|同时)\s*)*"
    r"(?:修复|修改|重构|实现|新增|写代码|升级)(?!建议|方案|思路|计划|步骤|原因|说明|清单)"
    r"|\b(?:and|then)\s+(?:fix|modify|implement|refactor|edit)\b", re.I
)
DETAIL_REQUEST_RE = re.compile(
    r"详细(?:展开|说明|解释|列出)|(?:展开|解释|展示|列出|贴出|给我看|告诉我).{0,18}"
    r"(?:技术细节|原理|过程|源码|日志|命令)|怎么做的|"
    r"\b(?:show|list|explain|include|provide)\b.{0,45}\b(?:source code|source|commands?|logs?|stack trace|technical details|implementation)\b",
    re.I,
)
DETAIL_DENIAL_RE = re.compile(r"(?:别|不要|无需|不用|不必|不需要|禁止).{0,12}(?:源码|代码|路径|日志|命令|细节|过程|原理|详细)|\b(?:don't|do not|no)\b.{0,25}\b(?:logs?|commands?|source|details)\b", re.I)
QUIET_PROGRESS_RE = re.compile(r"(?:别|不要|无需|不用)(?:再)?(?:发|报|汇报|更新)(?:中间)?(?:进度|进展)|保持静默|只(?:告诉我|给我|发)(?:最终|最后的)结果|\b(?:no progress updates|only (?:send|give me) the final result)\b", re.I)
PROGRESS_INTERVAL_RE = re.compile(
    r"(?:每隔?|every\s+)\s*(\d{1,4})\s*(分钟|秒|minutes?|seconds?)\s*(?:汇报|发|报|更新|(?:send|give|report) (?:a )?progress)",
    re.I,
)
CANCEL_RE = re.compile(
    r"^(?:先)?(?:停止|暂停|停下|别做了|不用做了|不用继续|不要继续|取消这次任务|到此为止|到这里|stop|cancel)"
    r"(?:\s*[,，]\s*(?:只)?(?:告诉我|汇报|说一下|report|tell me)\s*(?:当前)?(?:的)?(?:进度|进展|状态|(?:the )?status))?\s*[。！.!]?\s*$",
    re.I,
)
ROUND_START_RE = re.compile(r"从零(?:开始)?|从头(?:开发|搭建)|下一轮|第[二三四五六七八九十\d]+轮|许愿式|\bfrom scratch\b", re.I)
ENGINEERING_RE = re.compile(r"开发|修复|实现|重构|代码审查|排查|编写.{0,6}(?:代码|脚本)|\b(?:implement|debug|refactor|code review|fix|build)\b", re.I)
WRITING_ROUTES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("web-novel", re.compile(r"(?:写|创作|续写|改写|润色).{0,14}(?:小说|网文|章节|开篇)|网文|黄金三章|规则怪谈|无限流|小说大纲"), "writing/rules/web-novel.md"),
    ("copywriting", re.compile(r"宣传稿|营销文案|推广文案|品牌软文|种草文案|详情页文案|落地页文案|新闻通稿|发布稿|(?:写|起草|撰写|润色).{0,10}文案"), "writing/rules/copywriting.md"),
    ("correspondence", re.compile(r"(?:写|起草|回复|拟定).{0,14}(?:邮件|通知|公告|致函|函件|纪要)|会议纪要|全员公告"), "writing/rules/correspondence.md"),
    ("report", re.compile(r"(?:写|起草|撰写|生成|整理|交付|输出|提交一份).{0,12}(?:报告|方案|复盘|总结|备忘录)|(?:写|给|出|做)(?:我|一份|一篇|个)*\s*(?:立项方案|调研报告|竞品分析|技术汇报)|^\s*(?:立项方案|调研报告|竞品分析)\s*$"), "writing/rules/report.md"),
    ("article", re.compile(r"公众号|专栏文章|深度文章|行业评论|(?:写|撰写|润色).{0,14}(?:文章|长文|新闻稿)"), "writing/rules/article.md"),
    ("documentation", re.compile(r"操作手册|产品手册|使用文档|使用手册|帮助文档|知识库文档|操作指南|使用教程|(?:写|编写).{0,6}sop"), "writing/rules/documentation.md"),
)
LIFECYCLE_ROUTES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("lifecycle", re.compile(r"从零(?:做|开发|搭建)|全链路|工业级|模块化单体|微服务拆分|多租户|测试金字塔|\bplaywright\b|契约测试", re.I), "common/rules/lifecycle-blueprint.md"),
    ("delivery", re.compile(r"\b(?:ci/?cd|docker(?:file)?|terraform|iac|gitops|kubernetes|k8s|slo|sbom)\b|feature\s*flag|灰度发布|金丝雀|错误预算", re.I), "common/rules/delivery-and-ops.md"),
    ("ai-app", re.compile(r"\b(?:rag|llm|evals)\b|\b(?:llm|rag|agent|prompt|model)\s+eval\b|模型网关|提示词版本|智能体(?:工程|安全)|模型评测|评测集|评估集|回归评测|黄金评测", re.I), "common/rules/ai-app-engineering.md"),
    ("product-analytics", re.compile(r"产品发现|双轨敏捷|event\s*taxonomy|埋点|a/?b\s*实验|功能下线|架构决策记录|(?<![A-Za-z0-9_/\\-])(?-i:ADR)(?![A-Za-z0-9_/\\-])", re.I), "common/rules/product-and-analytics.md"),
    ("design-system", re.compile(r"设计系统|设计令牌|design\s*tokens?|主题切换", re.I), "frontend/rules/design-system.md"),
    ("flutter", re.compile(r"\bflutter\b|\briverpod\b", re.I), "frontend/frameworks/mobile-cross-platform/flutter.md"),
    ("react-native", re.compile(r"\breact[\s-]?native\b|\bexpo\b|\btestflight\b", re.I), "frontend/frameworks/mobile-cross-platform/react-native.md"),
)

GIT_GLOBAL_OPTS = (
    r"(?:(?:-[Cc]\s+(?:\"[^\"]*\"|'[^']*'|\S+)"
    r"|--(?:git-dir|work-tree|exec-path|namespace)(?:=|\s+)(?:\"[^\"]*\"|'[^']*'|\S+)"
    r"|--no-pager|--bare|--literal-pathspecs|-P)\s+)*"
)
DANGEROUS_BASH = (
    re.compile(
        r"""\brm(?=(?:[^;&|\r\n]*\s)(?:--recursive\b|-[a-zA-Z]*[rR][a-zA-Z]*\b))"""
        r"""(?=(?:[^;&|\r\n]*\s)(?:--force\b|-[a-zA-Z]*f[a-zA-Z]*\b))"""
        r"""\s+[^;&|\r\n]*\s["']?(?:/|\.|~|\*)"""
    ),
    re.compile(
        rf"\bgit\s+{GIT_GLOBAL_OPTS}push\b[^;&|\r\n]*"
        r"(?:--force(?:-with-lease|-if-includes)?\b|\s-[a-z]*f[a-z]*\b|--no-verify\b)"
    ),
    re.compile(
        rf"""\bgit\s+{GIT_GLOBAL_OPTS}commit\b(?:[^;&|\r\n"']|"[^"]*"|'[^']*')*"""
        r"""(?:--no-verify\b|\s-[a-ln-zA-Z]*n[a-zA-Z]*\b)"""
    ),
    re.compile(r"\bchmod\s+(?:-[^\s;&|\r\n]+\s+)*0*777\b"),
    re.compile(r"\bRemove-Item\b(?=[^;&|\r\n]*\s-Recurse\b)(?=[^;&|\r\n]*\s-Force\b)", re.I),
    re.compile(r"\b(?:rd|rmdir)\b(?=[^;&|\r\n]*\s/s\b)(?=[^;&|\r\n]*\s/q\b)", re.I),
    re.compile(r"\b(?:DROP\s+(?:DATABASE|TABLE)|TRUNCATE\s+TABLE)\b", re.I),
)
PYTHON_CMD = r"(?:python(?:3(?:\.\d+)?)?(?:\.exe)?|py(?:\s+-3(?:\.\d+)?)?)\s+(?:(?:-B|-X\s+utf8)\s+)*"
TEST_CMD_RE = re.compile(
    rf"^(?:{PYTHON_CMD}(?:-m\s+(?:pytest|unittest|py_compile)|(?:[\w./\\-]+[/\\])?(?:check-all|check-writing|check-citations|check-spec-integrity|check-ai-sins|check-dogfood|check-security-hygiene|check-skills|test-scripts|test_hooks|test_antigravity)\.py)|"
    r"pytest|vitest|jest|tsc|eslint|mypy|ruff\s+check|go\s+(?:test|vet|build)|php\s+(?:-l|test[/\\]\S+)|"
    r"node\s+--test|cargo\s+(?:\+[a-z0-9._-]+\s+)?(?:test|check)|(?:\.[/\\])?gradlew?(?:\.bat)?\s+test|dotnet\s+test|"
    r"(?:npm|pnpm|yarn)\s+(?:test|run(?:-script)?\s+(?:test(?::[\w-]+)?|typecheck|lint|build))|(?:pnpm|yarn)\s+(?:test:[\w-]+|typecheck|lint|build))(?=\s|$)",
    re.I,
)
PROBE_CMD_RE = re.compile(r"^(?:which|command\s+-v|where\.exe|Get-Command)\s+\S+", re.I)
NON_VERIFY_ARGS_RE = re.compile(r"(?:^|\s)['\"]?(?:--(?:help|version|collect-only|listTests|list-tests|dry-run|list|showConfig|fixtures(?:-per-test)?|markers|setup-(?:plan|only))|-h|-V|-list|--?collectonly)(?=['\"]?(?:\s|$|=))")
SHELL_CONTROL_RE = re.compile(r"[;&|<>`$\r\n]")
CODEX_EXIT_RE = re.compile(r"\AChunk ID: [^\r\n]+\r?\nWall time: [^\r\n]+\r?\nProcess exited with code (-?\d+)\b")
CODEX_SHELL_EXIT_RE = re.compile(r"\AExit code: (-?\d+)\r?\nWall time: [^\r\n]+\r?\n(?:Total output lines: \d+\r?\n)?Output:")
EMPTY_TEST_RE = re.compile(r"^\s*(?:Ran 0 tests\b|(?:no tests (?:ran|collected|found)|collected 0 items)\b|[#ℹ] tests 0$)", re.I | re.M)
TEST_RUNNER_RE = re.compile(r"(?:^|[\s/\\])(?:pytest|unittest|vitest|jest|test|--test|test_hooks\.py|test_antigravity\.py|test-scripts\.py)(?=[\s/\\]|$)", re.I)
PHP_SUITE_RE = re.compile(
    r"(?:(?:php\s+)?(?:vendor[/\\]bin[/\\])?(?:phpunit|pest)(?:\.bat)?|php\s+artisan\s+test|"
    r"composer\s+(?:run(?:-script)?\s+)?test|php\s+(?:\.[/\\])?(tests?[/\\][\w.-]+\.php))", re.I,
)
PHP_LINT_RE = re.compile(r'''^php\s+-l\s+(?:"([^"]+)"|'([^']+)'|([^\s]+))$''', re.I)
PHP_TEST_RESULT_RE = re.compile(
    r"(?m)^\s*(?:PHP tests passed=[1-9]\d* failed=0|OK \([1-9]\d* tests?, [1-9]\d* assertions?\)|"
    r"Tests:\s+(?:\d+ (?:skipped|incomplete|risky),\s+)*[1-9]\d* passed\b[^\r\n]*)\s*$"
)
TEST_LANGUAGE = {
    "python": {"pytest"}, "go": {"go"}, "rust": {"cargo"},
    "java": {"gradle", "gradlew", "./gradlew", ".\\gradlew", "gradlew.bat", "./gradlew.bat", ".\\gradlew.bat"},
    "javascript": {"npm", "pnpm", "yarn", "node", "vitest", "jest"},
}
FOCUSED_TEST_ARGS_RE = re.compile(
    r"(?:^|\s)(?:-k|-t|-run|--grep|--filter|--test-name-pattern|--testPathPattern[s]?|--tests)(?=\s|=|$)|::\w",
    re.I,
)
PACKAGE_DIR_RE = re.compile(r'^(npm\s+--prefix|pnpm\s+--dir|yarn\s+--cwd)\s+(?:"([^"]+)"|\'([^\']+)\'|(\S+))\s+(.+)$', re.I)
NO_OP_SCRIPT_RE = re.compile(r"(?:echo(?:[ \t][^&|;<>\r\n]*)?|true|:|exit(?:[ \t]+(?:/b[ \t]+)?0)?)", re.I)
SPEC_CHECK_RE = re.compile(rf"^{PYTHON_CMD}scripts[/\\]check-all\.py\s*$", re.I)
ENTRY_CMD_RE = re.compile(rf'^{PYTHON_CMD}(?:"([^"]+)"|([^\s]+))\s+--load-rules\s+([a-z-]+)(?:\s+([\w./-]+))?\s*$', re.I)
REPORT_DENIAL_RE = re.compile(r"(?:别|不要|无需|不用|不必|不需要|禁止).{0,20}(?:报告|方案|复盘|总结|备忘录|技术汇报)")
TRUNCATED_OUTPUT_RE = re.compile(r"(?im)^\s*[^\w\r\n]*(?:warning:\s*)?(?:output truncated|truncated output|\d+\s+(?:tokens truncated|lines omitted))")
ENTRY_POINT = HOOKS_DIR / "adapter.py"
READ_COMMAND_RE = re.compile(
    r"^(?:rg|ls|dir|pwd|Get-Location|Get-Content|Get-ChildItem|Get-Item|Test-Path|Get-Command|cat|head|tail|"
    r"git\s+(?:status|diff|log|show|ls-files|rev-parse))(?=\s|$)", re.I
)
READ_CMD_UNSAFE_RE = re.compile(r"(?:^|\s)--output(?:\s|=|$)", re.I)
CHINESE_RE = re.compile(r"[\u3400-\u9fff]")
ROUND_UPDATE_RE = re.compile(r"(?:本轮|这轮|接下来|我会|我将|我先).{0,130}(?:验收|验证|测试|可用|为准|算完成)", re.S)
BASE_RULES = (
    "README.md", "common/rules/constitution.md", "common/principles.md",
    "common/protocol/task-boundary.md", "common/protocol/task-analysis.md",
    "common/rules/communication.md", "common/protocol/final-gate.md", "common/rules/command-shell.md",
)
PATCH_PATH_RE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", re.M)
PROTECTED_PATH_RE = re.compile(
    r"(?:^|/)(?:\.env(?!\.example(?:$|/))(?:\.[\w.-]+)?|(?:id_rsa|id_ed25519)(?!\.pub(?:$|/))(?:$|/)|credentials\.json(?:$|/)|internal/dao/internal/)",
    re.I,
)


def is_read_only_shell(cmd: str) -> bool:
    stripped = cmd.strip()
    return bool(
        stripped
        and READ_COMMAND_RE.match(stripped)
        and not SHELL_CONTROL_RE.search(cmd)
        and not READ_CMD_UNSAFE_RE.search(stripped)
    )


def load_script_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def detect_writing_genre(prompt: str) -> tuple[str | None, str | None]:
    """按需识别写作场景；编码任务返回 (None, None) 确保 0 Token 消耗。"""
    p = prompt.lower()
    for genre, pattern, rule_path in WRITING_ROUTES:
        clauses = re.split(r"[，,。；;\n]+", p) if genre == "report" else (p,)
        if any(pattern.search(clause) and not (genre == "report" and REPORT_DENIAL_RE.search(clause)) for clause in clauses):
            return genre, rule_path
    return None, None


def detect_lifecycle_routes(prompt: str) -> list[tuple[str, str]]:
    """按需路由全链路/交付/AI 应用/跨端主题，最多返回 3 条，无关闲聊返回空列表。"""
    hits = [(topic, path) for topic, pattern, path in LIFECYCLE_ROUTES if pattern.search(prompt)]
    return hits[:3]


USER_SKILL_RE = re.compile(
    r"(?:^|\s)/[a-z][a-z0-9_-]{1,40}(?:\s|$)|(?:使用|调用|启用|按|用)\s*[a-z0-9_-]{2,40}\s*(?:skill|技能)",
    re.I,
)
RESET_SKILL_RE = re.compile(r"重选\s*skill|切换\s*skill|清除\s*skill|重置\s*skill", re.I)
DEFAULT_PICK_RE = re.compile(r"按默认|用默认|默认最优|就默认")


def _find_local_skill(skill_id: str, search_dirs: list[str], cwd: str) -> str | None:
    for d in search_dirs:
        base = Path(d).expanduser() if d.startswith("~") else (Path(cwd) / d)
        cand = base / skill_id / "SKILL.md"
        if cand.is_file():
            return str(cand)
    return None


CONTINUE_WITHOUT_INSTALL_RE = re.compile(
    r"^\s*(?:(?:不装|不安装|暂不安装|不用安装|跳过安装)[，,。！!\s]*(?:直接)?(?:继续(?:做|写)?|照常继续)?|直接继续)[。！!\s]*$"
)


def resolve_skill_recommendations(ctx: dict[str, Any], state: dict[str, Any]) -> list[str]:
    """Return skill paths to read, never install commands or proof of reading."""
    prompt = ctx["prompt"]
    if not prompt:
        return []
    if USER_SKILL_RE.search(prompt):
        state.pop("last_skill_domains", None)
        return []
    reg_path = SPEC_ROOT / "skills" / "registry.json"
    if not reg_path.is_file():
        return []
    registry = json.loads(reg_path.read_text(encoding="utf-8"))
    policy = registry.get("policy") or {}
    domains = registry.get("domains") or {}
    dirs = policy.get("local_search_dirs") or []
    max_choices = int(policy.get("max_choices") or 3)
    pinned = state.setdefault("skill_choices", {})
    recent = [domain for domain in state.get("last_skill_domains", []) if domain in domains]

    if RESET_SKILL_RE.search(prompt):
        pinned.clear()
        state.pop("last_skill_domains", None)
        return []

    matched = [
        domain for domain, cfg in domains.items()
        if any(re.search(pattern, prompt.lower()) for pattern in cfg.get("intent_patterns", []))
    ]
    fallback_reply = bool(CONTINUE_WITHOUT_INSTALL_RE.fullmatch(prompt))
    default_reply = bool(DEFAULT_PICK_RE.search(prompt))
    if fallback_reply or default_reply:
        matched = list(dict.fromkeys([*matched, *recent]))
        if not fallback_reply:
            for domain in recent:
                pinned[domain] = domains[domain]["default_optimal"]
    for domain in (recent or list(domains)):
        for skill in domains[domain]["skills"]:
            name = skill["id"]
            if re.search(rf"(?:选(?:择)?|用|启用|采用|切到)\s*{re.escape(name)}(?![a-z0-9_-])", prompt, re.I):
                pinned[domain] = name
                if domain not in matched:
                    matched.append(domain)
                break
    matched = matched[:3]
    if not matched:
        state.pop("last_skill_domains", None)
        return []
    state["last_skill_domains"] = matched

    hints = []
    for domain in matched:
        cfg = domains[domain]
        skills = {skill["id"]: skill for skill in cfg["skills"]}
        selected = pinned.get(domain)
        local_ids = [selected] if selected in skills else list(dict.fromkeys([cfg["default_optimal"], *skills]))
        local = next(((sid, path) for sid in local_ids if (path := _find_local_skill(sid, dirs, ctx["cwd"]))), None)
        requested = skills.get(selected, {})
        if requested.get("source") == "bundled":
            path = requested["path"]
            local = None
        elif local is None:
            path = skills[cfg["fallback_bundled"]]["path"]

        prefix = f"[AI-Specs] skill_domain={domain}"
        if selected:
            prefix += f" | pinned={selected}"
        if local:
            sid, path = local
            hints.append(f"{prefix} | local={sid} | action=read_local | path={path}")
            continue
        if not (SPEC_ROOT / path).is_file():
            hints.append(f"{prefix} | action=unavailable")
            continue
        if not selected and not fallback_reply:
            alternatives = ",".join(list(skills)[:max_choices])
            prefix += f" | choices={alternatives} | default={cfg['default_optimal']}"
        hints.append(f"{prefix} | action=read_bundled | fallback={path}")
    return hints


def normalize_payload(raw: dict[str, Any], cli_event: str | None) -> dict[str, Any]:
    tool_in = raw.get("tool_input") or raw.get("input") or {}
    if not isinstance(tool_in, dict):
        tool_in = {}
    file_path = (
        tool_in.get("file_path")
        or tool_in.get("filePath")
        or tool_in.get("path")
        or tool_in.get("TargetFile")
        or raw.get("file_path")
        or ""
    )
    command = tool_in.get("command") or tool_in.get("cmd") or ""
    event = cli_event or raw.get("hook_event_name") or raw.get("event") or ""
    response = raw.get("tool_response")
    output = response if isinstance(response, str) else str(response.get("stdout") or "") if isinstance(response, dict) else ""
    exit_code = raw.get("tool_exit_code", raw.get("exit_code"))
    claude = "permission_mode" in raw and not raw.get("turn_id") and "model" not in raw
    if isinstance(response, dict):
        exit_code = response.get("exit_code", exit_code)
        if response.get("interrupted") is True or response.get("is_error") is True:
            exit_code = 1
        elif exit_code is None and claude and event == "PostToolUse" and all(
            key in response for key in ("stdout", "stderr", "interrupted", "isImage")
        ) and response["interrupted"] is False and response["isImage"] is False:
            # Claude Code routes a failed Bash invocation to PostToolUseFailure.
            exit_code = 0
    if event == "PostToolUseFailure" and exit_code in (None, 0):
        exit_code = 1
    return {
        "event": event,
        "host_event": raw.get("hook_event_name") == event and bool(event),
        "session_id": str(raw.get("session_id") or raw.get("sessionId") or "default"),
        "cwd": str(raw.get("cwd") or os.getcwd()),
        "has_workspace": bool(raw.get("cwd")),
        "command_cwd": str(tool_in.get("workdir") or raw.get("cwd") or os.getcwd()),
        "prompt": str(raw.get("prompt") or raw.get("user_prompt") or ""),
        "tool_name": str(raw.get("tool_name") or raw.get("tool") or "").lower(),
        "file_path": str(file_path),
        "command": str(command),
        "exit_code": exit_code if type(exit_code) is int else None,
        "tool_output": output,
        "verification_output": output + ("\n" + str(response.get("stderr") or "") if isinstance(response, dict) else ""),
        "assistant_reply": str(raw.get("last_assistant_message") or raw.get("assistant_message") or ""),
        "transcript_path": raw.get("transcript_path"),
        "turn_id": raw.get("turn_id") or raw.get("prompt_id"),
        "claude": claude,
        "tool_use_id": raw.get("tool_use_id"),
    }


def detect_stacks(cwd: str) -> list[str]:
    return list(dict.fromkeys(route for project in engineering.hinted_projects(Path(cwd).resolve())
                              for route in project.routes()))


def rule_paths(scope: str, cwd: str, targets: tuple[str, ...] | None = None) -> tuple[str, ...]:
    if scope == "engineering":
        root = Path(cwd).resolve()
        projects = ({project: () for project in engineering.hinted_projects(root)}
                    if targets is None else engineering.scope_for(root, targets))
        return BASE_RULES + engineering.route_files(projects)
    return next(
        (("writing/rules/core.md", path) for genre, _, path in WRITING_ROUTES if genre == scope), ()
    )


def rule_selection(scope: str, cwd: str, part: str | None = None) -> tuple[str, ...]:
    paths = rule_paths(scope, cwd, () if scope == "engineering" else None)
    allowed = paths + engineering.selectable_files() if scope == "engineering" else paths
    return paths if part is None else (part,) if part in allowed else ()


def entry_command(scope: str) -> str:
    python_cmd = "python" if os.name == "nt" else "python3"
    return f'{python_cmd} "{ENTRY_POINT.as_posix()}" --load-rules {scope}'


def complete_rule_output(kind: str, output: str) -> bool:
    _, scope, paths = kind.split(":", 2)
    return (
        not TRUNCATED_OUTPUT_RE.search(output)
        and all(f"--- {path} ---" in output for path in paths.split(","))
        and f"[AI-Specs] RULES-END {scope}" in output
    )


def unread_rules(scope: str, cwd: str, state: dict[str, Any], targets: tuple[str, ...] = ()) -> tuple[str, ...]:
    loaded = {
        path for kind, code in state["verification"].values()
        if code == 0 and kind.startswith(f"rules:{scope}:") for path in kind.split(":", 2)[2].split(",")
    }
    return tuple(path for path in rule_paths(scope, cwd, targets) if path not in loaded)


def entry_check(ctx: dict[str, Any], state: dict[str, Any], targets: tuple[str, ...] = ()) -> tuple[int, str, str] | None:
    if not ctx["host_event"] or state["cancelled"]:
        return None
    scopes = []
    if state.get("require_engineering") or state["dirty_files"]:
        scopes.append("engineering")
    if state.get("writing_genre"):
        scopes.append(state["writing_genre"])
    for scope in scopes:
        root = str(workspace_root(ctx, state))
        paths = tuple(str((Path(ctx["cwd"]) / target).resolve()) for target in targets) + tuple(state["dirty_files"])
        missing = unread_rules(scope, root, state, paths)
        if missing:
            cmd = entry_command(scope)
            if not ctx["claude"] and missing == rule_paths(scope, root, ()):
                return 2, "", f"[BLOCK RULES-ENTRY] 运行 {cmd} 并读完输出。若截断，在末尾加 {missing[0]} 逐份加载"
            return 2, "", f"[BLOCK RULES-ENTRY] 继续读取本轮规范：{cmd} {missing[0]}"
    return None


def handle_session_start(ctx: dict[str, Any]) -> tuple[int, str, str]:
    stacks = detect_stacks(ctx["cwd"])
    stack_str = ",".join(stacks) if stacks else "common-only"
    out = f"[AI-Specs] root={SPEC_ROOT} | stack={stack_str} | must_read=README.md,common/rules/constitution.md,common/principles.md,common/protocol/task-boundary.md | 许愿式编程=common/rules/communication.md"
    return 0, out, ""


def handle_user_prompt(ctx: dict[str, Any], state: dict[str, Any]) -> tuple[int, str, str]:
    turn_id = ctx["turn_id"]
    if turn_id and ctx["prompt"].strip() == state.get("last_stop_reason"):
        return 0, "", ""
    if not turn_id or turn_id != state["turn_id"]:
        issues = sync_workspace(state)
        if issues and issues[0][0] == "FINAL-GATE":
            return format_block(state, "edit", issues)
        state.update(turn_id=turn_id, workspace=None, verification={}, pending_verification={},
                     entry_times={}, require_engineering=False)
    p = ctx["prompt"].lower()
    is_ro = bool(READ_ONLY_DIRECTIVE_RE.search(p) or (REVIEW_REQUEST_RE.search(p) and not WRITE_REQUEST_RE.search(p)))
    state["mode"] = "READ_ONLY" if is_ro else "WRITE"
    state["detail_requested"] = any(
        DETAIL_REQUEST_RE.search(clause) and not DETAIL_DENIAL_RE.search(clause)
        for clause in re.split(r"[，,。；;\n]+", p)
    )
    state["quiet_progress"] = bool(QUIET_PROGRESS_RE.search(p))
    cadence = PROGRESS_INTERVAL_RE.search(p)
    state["progress_interval"] = (
        max(1, int(cadence[1])) * (60 if cadence[2].startswith(("分钟", "min")) else 1)
        if cadence else PROGRESS_INTERVAL_SECONDS
    )
    state["cancelled"] = bool(CANCEL_RE.match(p.strip()))
    genre, rule_path = detect_writing_genre(ctx["prompt"])
    state["writing_genre"] = genre
    if is_ro or (not genre and (ENGINEERING_RE.search(p) or ROUND_START_RE.search(p))):
        state["require_engineering"] = True

    hints: list[str] = []
    if is_ro:
        hints.append("[AI-Specs] mode=READ_ONLY (COM-012: 只读审查档，禁止修改文件)")
    elif ROUND_START_RE.search(p):
        hints.append("[AI-Specs] 本轮按 common/protocol/task-analysis.md 的「逐轮交付」执行")
    if genre and rule_path:
        hints.append(f"[AI-Specs] writing={genre} | load=writing/rules/core.md,{rule_path}")
    for topic, path in detect_lifecycle_routes(ctx["prompt"]):
        hints.append(f"[AI-Specs] lifecycle={topic} | load={path}")
    if ctx["host_event"] and not state["cancelled"] and (state.get("require_engineering") or genre):
        scopes = (["engineering"] if state.get("require_engineering") else []) + ([genre] if genre else [])
        for scope in scopes:
            cmd = entry_command(scope)
            if ctx["claude"]:
                paths = "、".join(rule_paths(scope, ctx["cwd"]))
                hints.append(f"[AI-Specs] 逐条运行 {cmd} <路径>，依序读取 {paths}")
            else:
                hints.append(f"[AI-Specs] 先运行 {cmd}，保留完整输出")
        if not state["quiet_progress"]:
            hints.append("[AI-Specs] 查清信息后立即用中文告诉用户本轮做什么、怎样验收，再动手。后续进度用中文。")
    hints.extend(resolve_skill_recommendations(ctx, state))
    return 0, "\n".join(hints), ""


def transcript_entries(ctx: dict[str, Any]):
    if not isinstance(ctx["turn_id"], str) or not isinstance(ctx["transcript_path"], str):
        return
    try:
        with Path(ctx["transcript_path"]).open("rb") as transcript:
            size = transcript.seek(0, os.SEEK_END)
            if size > TRANSCRIPT_TAIL_BYTES:
                transcript.seek(size - TRANSCRIPT_TAIL_BYTES)
                transcript.readline(TRANSCRIPT_TAIL_BYTES)
            else:
                transcript.seek(0)
            lines = transcript.read(TRANSCRIPT_TAIL_BYTES).splitlines()
    except OSError:
        return
    for line in lines:
        try:
            entry = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(entry, dict):
            continue
        if ctx["claude"]:
            if not entry.get("isSidechain") and entry.get("type") in ("user", "assistant"):
                yield entry
        elif isinstance(entry.get("payload"), dict):
            yield entry


def overdue_progress(ctx: dict[str, Any], entries, interval: int) -> bool:
    """Only judge silence when a supported transcript identifies the current turn."""
    if ctx["claude"]:
        started, messages = claude_progress(ctx, entries)
        latest = messages[-1][0] if messages else started
        return bool(latest and time.time() - latest >= interval)
    latest = None
    for entry in entries:
        payload = entry["payload"]
        started = entry.get("type") == "event_msg" and payload.get("type") == "task_started"
        progress = (
            latest is not None and entry.get("type") == "response_item"
            and payload.get("type") == "message" and payload.get("role") == "assistant"
            and payload.get("phase") == "commentary" and isinstance(payload.get("content"), list)
            and any(isinstance(part, dict) and part.get("type") == "output_text"
                    and isinstance(part.get("text"), str) and part["text"].strip() for part in payload["content"])
        )
        if started:
            latest = None
        if progress or (started and payload.get("turn_id") == ctx["turn_id"]):
            try:
                stamp = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    return False
                latest = stamp.timestamp()
            except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
                return False
    return latest is not None and time.time() - latest >= interval


def transcript_time(entry: dict[str, Any]) -> float:
    try:
        stamp = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
        return stamp.timestamp() if stamp.tzinfo is not None else 0
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
        return 0


def claude_progress(ctx: dict[str, Any], entries: list[dict[str, Any]]) -> tuple[float, list[tuple[float, str]]]:
    active_prompt, started = None, 0.0
    messages = []
    for entry in entries:
        prompt = entry.get("promptId")
        if entry["type"] == "user" and prompt and prompt != active_prompt:
            active_prompt, started = prompt, transcript_time(entry)
            messages = []
        if active_prompt != ctx["turn_id"] or entry["type"] != "assistant":
            continue
        message = entry.get("message")
        if not isinstance(message, dict) or message.get("stop_reason") == "end_turn":
            continue
        parts = message.get("content")
        if isinstance(parts, list):
            for part in parts:
                msg = part.get("text") if isinstance(part, dict) and part.get("type") == "text" else None
                if isinstance(msg, str) and msg.strip():
                    messages.append((transcript_time(entry), msg))
    return (started, messages) if active_prompt == ctx["turn_id"] else (0, [])


def progress_messages(ctx: dict[str, Any], entries: list[dict[str, Any]]) -> list[tuple[float, str]]:
    if ctx["claude"]:
        return claude_progress(ctx, entries)[1]
    active = False
    messages = []
    for entry in entries:
        payload = entry["payload"]
        if entry.get("type") == "event_msg" and payload.get("type") == "task_started":
            active = payload.get("turn_id") == ctx["turn_id"]
            messages = []
        if not active or entry.get("type") != "response_item" or payload.get("role") != "assistant" or payload.get("phase") != "commentary":
            continue
        parts = payload.get("content")
        if isinstance(parts, list):
            for part in parts:
                message = part.get("text") if isinstance(part, dict) and part.get("type") == "output_text" else None
                if isinstance(message, str) and message.strip() and not message.lstrip().startswith("::"):
                    messages.append((transcript_time(entry), message))
    return messages


def check_progress_language(ctx: dict[str, Any], state: dict[str, Any], messages, *, before_work: bool):
    if (not ctx["host_event"] or not ctx["turn_id"] or not ctx["transcript_path"]
            or state["cancelled"] or state["quiet_progress"]):
        return None
    if messages and not CHINESE_RE.search(messages[-1][1]):
        return 2, "", "[BLOCK COM-019] 请立即用中文汇报当前进展和下一步"
    if before_work and (state.get("require_engineering") or state.get("writing_genre") or state["dirty_files"]):
        since = max(state["entry_times"].values(), default=0)
        if not any(stamp >= since and CHINESE_RE.search(msg) and ROUND_UPDATE_RE.search(msg) for stamp, msg in messages):
            return 2, "", "[BLOCK COM-019] 查清必要信息后先发一段中文开工消息，例如「本轮会修复进门报错，验收以正常登录为准。」"
    return None


def progress_block() -> tuple[int, str, str]:
    return 2, "", "[BLOCK COM-019] 已超过进度间隔且没有进展消息 -> 先告诉用户当前结果和下一步，再继续"


def is_source(path: str) -> bool:
    return engineering.language(Path(path)) is not None or Path(path).suffix.lower() == ".sql"


def is_spec_file(path: str) -> bool:
    return Path(path).is_relative_to(SPEC_ROOT) and path.endswith((".md", ".py", ".json", ".yml", ".sh", ".mjs"))


def is_watched_file(path: str) -> bool:
    return (is_source(path) or is_spec_file(path) or path.endswith(WRITING_EXTS)
            or Path(path).name in {engineering.CHECKS_DECLARATION, kotlin_verify.DECLARATION})


def watch_workspace(ctx: dict[str, Any], state: dict[str, Any]) -> None:
    if state["workspace"] is not None or not ctx["has_workspace"]:
        return
    try:
        root, base = worktree.start(ctx["cwd"])
    except (OSError, subprocess.SubprocessError):
        root, base = ctx["cwd"], None
    try:
        seen = worktree.snapshot(root, base, ctx["cwd"], is_watched_file)
    except (OSError, subprocess.SubprocessError):
        return
    state["workspace"] = {"root": root, "base": base, "cwd": ctx["cwd"], "seen": seen}


def drop_removed_php_scratch(state: dict[str, Any], workspace: dict[str, Any], current: dict[str, str]) -> None:
    if workspace["base"] is None:
        return
    scope = Path(workspace["cwd"]).resolve()
    root = Path(workspace["root"])
    missing = {}
    for fp in state["dirty_files"]:
        path = Path(fp)
        if path.suffix == ".php" and fp not in current and path.is_relative_to(scope):
            try:
                path.lstat()
            except FileNotFoundError:
                missing[fp] = path.relative_to(root).as_posix()
            except OSError:
                continue
    if not missing:
        return
    try:
        indexed = worktree.git(str(root), "--literal-pathspecs", "ls-files", "--cached", "-z", "--", *missing.values())
    except (OSError, subprocess.SubprocessError):
        return
    kept = {os.fsdecode(item) for item in indexed.split(b"\0")}
    state["dirty_files"] = [fp for fp in state["dirty_files"] if fp not in missing or missing[fp] in kept]


def sync_workspace(state: dict[str, Any]) -> list[tuple[str, str]]:
    workspace = state["workspace"]
    if workspace is None:
        return []
    try:
        current = worktree.snapshot(workspace["root"], workspace["base"], workspace["cwd"], is_watched_file)
    except (OSError, subprocess.SubprocessError):
        return [("FINAL-GATE", "[BLOCK FINAL-GATE] 无法对照本轮工作区改动 -> 恢复 Git 检查后再交付")]
    seen = workspace["seen"]
    changes = [fp for fp in sorted(seen.keys() | current.keys()) if seen.get(fp) != current.get(fp)]
    if changes and state["mode"] == "READ_ONLY":
        return [("COM-012", "[BLOCK COM-012] 只读轮次发现工作区改动 -> 核对来源并向用户说明影响")]
    workspace["seen"] = current
    issues = []
    for fp in changes:
        issues.extend(check_written_file(fp, state))
    drop_removed_php_scratch(state, workspace, current)
    return issues


def handle_pre_tool(ctx: dict[str, Any], state: dict[str, Any]) -> tuple[int, str, str]:
    tool = ctx["tool_name"]
    fp = ctx["file_path"].replace("\\", "/")
    cmd = ctx["command"]
    mutating_tool = tool in WRITE_TOOLS or (tool in SHELL_TOOLS and not is_read_only_shell(cmd))
    kind = verification_kind(ctx, state) if tool in SHELL_TOOLS else None
    is_loader = kind is not None and kind.startswith("rules:")
    if state["cancelled"] and mutating_tool:
        return 2, "", "[BLOCK] 用户已要求停止，等待明确恢复后再执行"

    if state.get("mode") == "READ_ONLY":
        if tool in WRITE_TOOLS:
            return 2, "", f"[BLOCK COM-012] 当前处于 READ_ONLY 授权面，禁止写文件 {fp} -> 请仅将问题写入审查报告"
        if mutating_tool and not is_loader:
            return 2, "", "[BLOCK COM-012] 当前处于 READ_ONLY 授权面，禁止执行写磁盘命令 -> 改用只读核验命令"

    paths = PATCH_PATH_RE.findall(cmd) if tool == "apply_patch" else [fp]
    if tool in WRITE_TOOLS and any(PROTECTED_PATH_RE.search(path.replace("\\", "/")) for path in paths):
        return 2, "", "[BLOCK COM-013] 禁止直接改写受保护路径（密钥或自动生成目录）-> 改用环境变量或扩展层"

    if tool in SHELL_TOOLS and cmd:
        for pat in DANGEROUS_BASH:
            if pat.search(cmd):
                return 2, "", "[BLOCK COM-013] 拦截高危破坏性命令 -> 请改用安全可回滚操作"

    if tool in WRITE_TOOLS and any(is_source(path) or is_spec_file(str((Path(ctx["cwd"]) / path).resolve())) for path in paths if path):
        state["require_engineering"] = True
    entries = list(transcript_entries(ctx))
    if ctx["host_event"] and (tool in SHELL_TOOLS or tool in WRITE_TOOLS):
        collect_verification(ctx, state, entries)
        if is_loader:
            _, scope, paths = kind.split(":", 2)
            missing = unread_rules(scope, ctx["command_cwd"], state)
            if len(missing) > 1 and paths in missing[1:]:
                return 2, "", f"[BLOCK RULES-ENTRY] 先读取 {entry_command(scope)} {missing[0]}"
        else:
            required_entry = entry_check(ctx, state, tuple(paths) if tool in WRITE_TOOLS else ())
            if required_entry:
                return required_entry

    progress = check_progress_language(ctx, state, progress_messages(ctx, entries), before_work=bool(mutating_tool and not is_loader))
    if progress:
        return progress
    if not state["quiet_progress"] and not state["cancelled"] and overdue_progress(ctx, entries, state.get("progress_interval", PROGRESS_INTERVAL_SECONDS)):
        return progress_block()
    if tool in SHELL_TOOLS or tool in WRITE_TOOLS:
        watch_workspace(ctx, state)
    if is_loader:
        if ctx["turn_id"]:
            track_verification(ctx, state)
    elif kind:
        issues = sync_workspace(state)
        if issues:
            return format_block(state, "edit", issues)
        required_entry = entry_check(ctx, state)
        if required_entry:
            return required_entry
        if ctx["turn_id"]:
            track_verification(ctx, state)
    return 0, "", ""


def needs_import_gate(fp: str, root: Path) -> bool:
    if not fp.endswith(FRONTEND_EXTS):
        return False
    scoped = engineering.scope_for(root, (fp,))
    routes = [route for project, paths in scoped.items() for route in project.routes(paths)]
    return bool(routes) and all(route in (engineering.VUE, engineering.REACT, engineering.MINIPROGRAM)
                                for route in routes)


def source_gate_key(fp: str, imports: bool) -> str:
    return f"{fp}::imports:{int(imports)}"


TOMBSTONE_RE = re.compile(r"旧逻辑已删|墓碑注释")


def _extract_non_py_comments(text: str, suffix: str) -> list[tuple[int, str]]:
    """提取非 Python 源码中的注释片段，跳过引号内的字面量。"""
    comments: list[tuple[int, str]] = []
    block_end: str | None = None
    hash_comment = suffix in {".php", ".rb", ".sh", ".yml", ".yaml", ".sql"}
    sql_comment = suffix == ".sql"
    for line_no, line in enumerate(text.splitlines(), 1):
        parts: list[str] = []
        quote: str | None = None
        i, n = 0, len(line)
        while i < n:
            if block_end:
                end = line.find(block_end, i)
                if end == -1:
                    parts.append(line[i:])
                    break
                parts.append(line[i : end + len(block_end)])
                i = end + len(block_end)
                block_end = None
                continue
            ch = line[i]
            if quote:
                if ch == "\\":
                    i += 2
                    continue
                if ch == quote:
                    quote = None
                i += 1
                continue
            if ch in ("'", '"', "`"):
                quote = ch
                i += 1
                continue
            if line.startswith("//", i) or (hash_comment and ch == "#") or (sql_comment and line.startswith("--", i)):
                parts.append(line[i:])
                break
            if line.startswith("/*", i):
                block_end = "*/"
                parts.append("/*")
                i += 2
                continue
            if line.startswith("<!--", i):
                block_end = "-->"
                parts.append("<!--")
                i += 4
                continue
            i += 1
        if parts:
            comments.append((line_no, " ".join(parts)))
    return comments


def iter_comment_lines(text: str, suffix: str) -> list[tuple[int, str]]:
    """提取源码中的注释文本及行号，避免字符串字面量或正则定义误触发 FE-005。"""
    if suffix != ".py":
        return _extract_non_py_comments(text, suffix)
    comments: list[tuple[int, str]] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                comments.append((tok.start[0], tok.string))
    except (tokenize.TokenError, IndentationError):
        seen = {line_no for line_no, _ in comments}
        for line_no, line in enumerate(text.splitlines(), 1):
            if line_no not in seen and line.lstrip().startswith("#"):
                comments.append((line_no, line))
    return comments


def scan_single_file(fp: str, workspace: Path, imports: bool) -> list[tuple[str, str]]:
    """按扩展名懒加载对应 L2 校验器，返回 [(ruleId, compact_msg)]。"""
    issues: list[tuple[str, str]] = []
    p = Path(fp)
    if not p.is_file():
        return issues

    sec = load_script_module("check_security_hygiene", "check-security-hygiene.py")
    text = p.read_text(encoding="utf-8", errors="ignore")
    for i, line in enumerate(text.splitlines(), 1):
        if "security-hygiene: ignore" in line:
            continue
        for rule_id, desc, pattern, exts in sec.RULES:
            if p.name.endswith(exts) and pattern.search(line):
                issues.append((rule_id, f"[BLOCK {rule_id}] {p.name}:{i} {desc} -> 按 common/rules/security.md 修复"))

    if imports:
        imp = load_script_module("check_import_path", "check-import-path.py")
        try:
            for finding in imp.scan_file(p, workspace):
                issues.append(("FE-IMPORT", f"[BLOCK FE-IMPORT] {p.name}:{finding['line']} {finding['reason']}"))
        except (OSError, RuntimeError, ValueError) as error:
            issues.append(("FE-IMPORT", f"[BLOCK FE-IMPORT] {p.name} 导入检查未完成：{error}"))
    for i, comment in iter_comment_lines(text, p.suffix.lower()):
        if TOMBSTONE_RE.search(comment):
            issues.append(("FE-005", f"[BLOCK FE-005] {p.name}:{i} 禁止残留墓碑注释 -> 删净旧实现痕迹"))

    sins = load_script_module("check_ai_sins", "check-ai-sins.py")
    issues.extend(sins.scan_code_text(text, str(p)))
    return issues


def scan_writing_file(fp: str, genre: str) -> list[tuple[str, str]]:
    p = Path(fp)
    if not p.is_file():
        return []
    wr = load_script_module("check_writing", "check-writing.py")
    text = p.read_text(encoding="utf-8", errors="ignore")
    return wr.check_text(text, genre, allow_example_ignores=False)


def format_block(state: dict[str, Any], target: str, issues: list[tuple[str, str]]) -> tuple[int, str, str]:
    primary_rule = issues[0][0]
    attempts = ss.record_block(state, primary_rule, target)
    top_lines = [msg for _, msg in issues[:MAX_ERRORS_PER_BLOCK]]
    if attempts >= 3:
        top_lines[0] += "。同一问题多次被拦，请更换核对方式或如实说明阻塞，勿原样重试"
    if len(issues) > MAX_ERRORS_PER_BLOCK:
        top_lines.append(f"...(+{len(issues) - MAX_ERRORS_PER_BLOCK} 处同类问题)")
    return 2, "", "\n".join(top_lines)


def no_tests_executed(output: str) -> bool:
    output = output.replace("\r\n", "\n")
    if EMPTY_TEST_RE.search(output):
        return True
    ran = re.search(r"(?m)^Ran (\d+) tests?\b", output)
    skipped = re.search(r"(?m)^OK \(skipped=(\d+)", output)
    if ran and skipped and ran[1] == skipped[1]:
        return True
    if re.search(r"(?m)^[#ℹ] tests \d+$", output) and re.findall(r"(?m)^[#ℹ] pass (\d+)$", output) == ["0"]:
        return True
    rust = re.findall(r"(?m)^test result: ok\. (\d+) passed;", output)
    if rust and all(count == "0" for count in rust):
        return True
    java = re.findall(r"Tests run: (\d+), Failures: \d+, Errors: \d+, Skipped: (\d+)", output)
    if java and all(ran == skipped for ran, skipped in java):
        return True
    go = re.findall(r"(?m)^(?:ok|\?)\s+\S.*$", output)
    if go and all(line.endswith("[no test files]") for line in go):
        return True
    return bool(
        re.search(r"(?m)^[ =]*(?:\d+ (?:skipped|deselected|xfailed)(?:, )?)+ in [\d.]+s[ =]*$", output)
        and not re.search(r"\b\d+ passed\b", output)
    )


def workspace_root(ctx: dict[str, Any], state: dict[str, Any]) -> Path:
    workspace = state["workspace"]
    return Path(workspace["root"] if workspace else ctx["cwd"]).resolve()


def package_scripts(folder: Path) -> dict[str, Any]:
    package = json.loads((folder / "package.json").read_text(encoding="utf-8-sig"))
    scripts = package.get("scripts") if isinstance(package, dict) else None
    return scripts if isinstance(scripts, dict) else {}


def runs_package_script(folder: Path | None, name: str) -> bool:
    if folder is None:
        return False
    try:
        script = package_scripts(folder).get(name)
    except (OSError, ValueError):
        return False
    return isinstance(script, str) and bool(script.strip()) and not NO_OP_SCRIPT_RE.fullmatch(script.strip())


def php_suite_kind(cmd: str, cwd: Path, root: Path) -> str | None:
    suite = PHP_SUITE_RE.fullmatch(cmd)
    if not suite or engineering.project_for("php", cwd, root).root != cwd:
        return None
    if suite[1]:
        target = cwd / suite[1]
        if not target.is_file() or not target.resolve().is_relative_to(cwd):
            return None
    if cmd.lower().startswith("composer "):
        try:
            scripts = json.loads((cwd / "composer.json").read_text(encoding="utf-8-sig")).get("scripts")
        except (OSError, ValueError, AttributeError):
            return None
        if not isinstance(scripts, dict) or not scripts.get("test"):
            return None
    return engineering.Project("php", cwd).receipt("test")


def unittest_start(project: engineering.Project, state: dict[str, Any]) -> Path | None:
    declaration = project.root / engineering.CHECKS_DECLARATION
    workspace = state["workspace"]
    try:
        if declaration.is_symlink():
            return None
        current = declaration.read_bytes() if declaration.is_file() else None
        original = (worktree.baseline_file(workspace["root"], workspace["base"], declaration)
                    if workspace and workspace["base"] else None)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if current != original:
        return None
    if original is None:
        return project.root
    return engineering.declared_unittest_start(project, original)


def dotnet_arguments(command: str) -> tuple[Path, str, str, tuple[str, ...]] | None:
    a = engineering.suite_arguments(command)
    if (not a or len(a) < 9 or a[0] not in {"python3", "python"}
            or not Path(a[1]).is_absolute() or Path(a[1]).resolve() != HOOKS_DIR / "dotnet_verify.py"
            or a[2:7:2] != ["--root", "--owner", "--suite"]):
        return None
    if not Path(a[3]).is_absolute() or any(Path(v).is_absolute() or v.startswith("-") for v in (a[5], a[7], *a[8:])):
        return None
    return Path(a[3]).resolve(), a[5], a[7], tuple(a[8:])


def dotnet_requirement(root: Path, project: Path, state: dict[str, Any]) -> tuple[Path, Path, str] | None:
    ws = state["workspace"]
    declaration = root / engineering.CHECKS_DECLARATION
    try:
        if project.suffix.lower() != ".csproj" or declaration.is_symlink() or not ws or not ws["base"]:
            return None
        prior = worktree.baseline_file(ws["root"], ws["base"], declaration)
        if prior is None or declaration.read_bytes() != prior:
            return None
        pairs = json.loads(prior)["dotnet"]
        if not isinstance(pairs, dict):
            return None
        selected = []
        for owner, suite in pairs.items():
            if not isinstance(suite, str) or Path(owner).is_absolute() or Path(suite).is_absolute():
                return None
            o = (root / owner).resolve()
            t = (root / suite).resolve()
            if project not in (o, t):
                continue
            if o == t:
                return None
            selected.append((dotnet_verify.scoped(root, owner, ".csproj"),
                             dotnet_verify.scoped(root, suite, ".csproj")))
        if len(selected) != 1:
            return None
        owner, suite = selected[0]
        # Each member must be uniquely paired, not just the changed project.
        if sum((root / k).resolve() in (owner, suite) or (root / v).resolve() in (owner, suite)
               for k, v in pairs.items()) != 1:
            return None
        digest = dotnet_verify.fingerprint(root)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return None
    return owner, suite, f"test:dotnet:{owner}@{digest}"


def dotnet_verification_kind(args, root: Path, state: dict[str, Any]) -> str | None:
    arg_root, owner, suite, passed_sources = args
    if arg_root != root:
        return None
    owner_path = (root / owner).resolve()
    required = dotnet_requirement(root, owner_path, state)
    if not required:
        return None
    o, t, kind = required
    if owner != o.relative_to(root).as_posix() or suite != t.relative_to(root).as_posix():
        return None
    scope = engineering.scope_for(root, tuple(state["dirty_files"]))
    paths = {p.relative_to(root).as_posix() for project in (o, t)
             for p in scope.get(engineering.Project("dotnet", project), ())}
    return kind if paths and set(passed_sources) == paths else None


SCOPED_RUNNERS = {"cpp_verify.py": "cpp", "c_verify.py": "c", "kotlin_verify.py": "kotlin", "swift_verify.py": "swift", "ruby_verify.py": "ruby", "dart_verify.py": "dart", "zig_verify.py": "zig"}


def scoped_arguments(command):
    args = engineering.suite_arguments(command)
    if (not args or len(args) < 7 or args[0] not in {"python3", "python"}
            or not Path(args[1]).is_absolute() or Path(args[1]).resolve().parent != HOOKS_DIR
            or Path(args[1]).resolve().name not in SCOPED_RUNNERS
            or args[2:6:2] != ["--root", "--project"] or not Path(args[3]).is_absolute()):
        return None
    return SCOPED_RUNNERS[Path(args[1]).resolve().name], Path(args[3]).resolve(), args[5], tuple(args[6:])


def scoped_requirement(root, project, state):
    if engineering.project_boundary(project.language, project.root, root) != project.root:
        return None
    try:
        if project.language in {"kotlin", "ruby", "dart", "zig"}:
            runner = {"kotlin": kotlin_verify, "ruby": ruby_verify, "dart": dart_verify, "zig": zig_verify}[project.language]
            path = project.root / runner.DECLARATION
            ws = state["workspace"]
            if path.is_symlink() or not path.is_file() or not ws or not ws["base"]:
                return None
            initial = worktree.baseline_file(ws["root"], ws["base"], path)
            if initial != path.read_bytes() or json.loads(initial) != runner.PROFILE:
                return None
        return f"test:{project.language}:{project.root}@{fingerprint(root)}"
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def scoped_verification_kind(args, root, state):
    language, arg_root, folder, sources = args
    if arg_root != root or Path(folder).is_absolute():
        return None
    owner = (root / folder).resolve()
    if not owner.is_relative_to(root) or folder != owner.relative_to(root).as_posix():
        return None
    project = engineering.Project(language, owner)
    changed = engineering.scope_for(root, tuple(state["dirty_files"])).get(project, ())
    if not changed or set(sources) != {p.relative_to(root).as_posix() for p in changed}:
        return None
    return scoped_requirement(root, project, state)


def verification_kind(ctx: dict[str, Any], state: dict[str, Any]) -> str | None:
    cmd = ctx["command"].strip()
    if SHELL_CONTROL_RE.search(cmd) or NON_VERIFY_ARGS_RE.search(cmd):
        return None
    loader = ENTRY_CMD_RE.fullmatch(cmd)
    if loader and (Path(ctx["command_cwd"]) / (loader[1] or loader[2])).resolve() == ENTRY_POINT:
        paths = rule_selection(loader[3], ctx["command_cwd"], loader[4])
        return "rules:" + loader[3] + ":" + ",".join(paths) if paths else None
    cwd = Path(ctx["command_cwd"]).resolve()
    selected = PACKAGE_DIR_RE.fullmatch(cmd)
    if selected:
        cwd = (cwd / (selected[2] or selected[3] or selected[4])).resolve()
        if not (cwd / "package.json").is_file():
            return None
        cmd = f"{selected[1].split()[0]} {selected[5]}"
    root = workspace_root(ctx, state)
    if (args := scoped_arguments(cmd)) is not None:
        return scoped_verification_kind(args, root, state) if cwd == root else None
    if (args := dotnet_arguments(cmd)) is not None:
        return dotnet_verification_kind(args, root, state) if cwd == root else None
    if not cwd.is_relative_to(root):
        return None
    if lint := PHP_LINT_RE.fullmatch(cmd):
        target = (cwd / next(part for part in lint.groups() if part is not None)).resolve()
        if target.is_relative_to(root) and target.suffix.lower() == ".php":
            return f"syntax:php:{target}"
    if php_check := php_suite_kind(cmd, cwd, root):
        return php_check
    if (scope := engineering.maven_test_scope(cmd)) is not None:
        if not scope:
            return "focused-test"
        if not (cwd / "pom.xml").is_file():
            return "check"
        return engineering.Project("java", cwd).receipt("test")
    check = TEST_CMD_RE.match(cmd)
    if not check:
        return "probe" if PROBE_CMD_RE.match(cmd) else None
    if cwd == SPEC_ROOT and SPEC_CHECK_RE.fullmatch(cmd):
        return "spec"
    if check[0].lower().startswith("php "):
        return "check"
    parts = check[0].lower().split()
    if parts[0].lower() in {"npm", "pnpm", "yarn"}:
        script = parts[-1]
        if not runs_package_script(cwd, script):
            return "no-check"
        if script in ("build", "typecheck"):
            return engineering.Project("javascript", cwd).receipt(script)
    if not TEST_RUNNER_RE.search(check[0]):
        return "check"
    args = cmd[check.end():].strip()
    if FOCUSED_TEST_ARGS_RE.search(args):
        return "focused-test"
    adapter = parts[0]
    name = next((name for name, runners in TEST_LANGUAGE.items() if adapter in runners), None)
    if not name and (adapter.startswith("python") or adapter == "py") and "-m" in parts:
        name = "python"
    if name is None:
        return "check"
    project = engineering.project_for(name, cwd, root)
    if cwd != project.root:
        return "check"
    runner = " ".join(parts)
    start = unittest_start(project, state) if runner.endswith(" -m unittest") else None
    if not engineering.whole_suite(project, runner, args, tuple(state["dirty_files"]), unittest_start=start):
        return "focused-test"
    return project.receipt("test")


def is_behavior_test(kind: str) -> bool:
    return kind.startswith("test:")


def invalid_verification(kind: str, output: str, command: str = "") -> bool:
    if kind.startswith(("test:cpp:", "test:c:", "test:kotlin:", "test:swift:", "test:ruby:", "test:dart:", "test:zig:")):
        args = scoped_arguments(command)
        if not args or kind.split(":")[1] != args[0]:
            return True
        language, _, project, sources = args
        records = re.findall(rf"(?m)^{language.upper()}-RECEIPT (\{{[^\r\n]*\}})\r?$", output)
        if len(records) != 1:
            return True
        try:
            row = json.loads(records[0])
            executed = row.get("executed")
            return not (type(executed) is int and executed > 0 and row.get("project") == project
                        and row.get("sources") == sorted(set(sources))
                        and row.get("fingerprint") == kind.rsplit("@", 1)[1])
        except (ValueError, AttributeError):
            return True
    if kind.startswith("test:dotnet:"):
        args = dotnet_arguments(command)
        records = re.findall(r"(?m)^DOTNET-RECEIPT (\{[^\r\n]*\})\r?$", output)
        if not args or len(records) != 1:
            return True
        _, owner, suite, sources = args
        try:
            r = json.loads(records[0])
            executed = r.get("executed")
            return not (type(executed) is int and executed > 0 and r.get("owner") == owner
                        and r.get("suite") == suite and r.get("sources") == sorted(set(sources))
                        and r.get("fingerprint") == kind.rsplit("@", 1)[1])
        except (ValueError, AttributeError):
            return True
    if kind.startswith("test:java:") and engineering.maven_test_scope(command):
        clean = re.sub(r"\x1b\[[0-9;]*m", "", output)
        rows = re.findall(r"(?m)^\[INFO\] Tests run: (\d+), Failures: (\d+), Errors: (\d+), Skipped: (\d+)\b", clean)
        return not rows or not any(int(ran) > int(skipped) for ran, _, _, skipped in rows) or any(
            int(failed) or int(errors) for _, failed, errors, _ in rows)
    if kind.startswith("test:rust:"):
        clean = re.sub(r"\x1b\[[0-9;]*m", "", output)
        return not re.search(r"(?m)^test result: ok\. [1-9]\d* passed;", clean)
    if kind.startswith("test:php:") and not PHP_TEST_RESULT_RE.search(output):
        return True
    if kind.startswith("syntax:php:"):
        return "No syntax errors detected in " not in output
    return kind == "no-check" or (is_behavior_test(kind) or kind == "focused-test") and no_tests_executed(output)


def verification_key(ctx: dict[str, Any]) -> str:
    return hashlib.sha256(f"{ctx['command_cwd']}\n{ctx['command'].strip()}".encode("utf-8")).hexdigest()


def track_verification(ctx: dict[str, Any], state: dict[str, Any]) -> None:
    kind = verification_kind(ctx, state)
    if not kind:
        return
    key = verification_key(ctx)
    call_id = ctx["tool_use_id"]
    code = ctx["exit_code"]
    is_entry = kind.startswith("rules:")
    if is_entry and code == 0 and not complete_rule_output(kind, ctx["tool_output"]):
        code = None if ctx["turn_id"] and isinstance(call_id, str) else 1
    if code is None and isinstance(call_id, str) and ctx["turn_id"]:
        state["pending_verification"][call_id] = [key, kind, ctx["command"]]
    elif ctx["event"] != "PreToolUse":
        if isinstance(call_id, str):
            state["pending_verification"].pop(call_id, None)
        empty = invalid_verification(kind, ctx["verification_output"], ctx["command"])
        state["verification"][key] = [kind, 1 if code == 0 and empty else code]
        if code == 0 and is_entry:
            state["entry_times"][kind] = time.time()


def handle_post_tool(ctx: dict[str, Any], state: dict[str, Any]) -> tuple[int, str, str]:
    tool = ctx["tool_name"]
    cmd = ctx["command"].strip()
    if tool in SHELL_TOOLS:
        track_verification(ctx, state)
        return 0, "", ""

    if tool not in WRITE_TOOLS or ctx["event"] == "PostToolUseFailure":
        return 0, "", ""
    paths = PATCH_PATH_RE.findall(cmd) if tool == "apply_patch" else [ctx["file_path"]]
    issues = []
    for path in dict.fromkeys(paths):
        if path:
            fp = str((Path(ctx["cwd"]) / path.strip()).resolve())
            issues.extend(check_written_file(fp, state, workspace_root(ctx, state)))
    return format_block(state, "edit", issues) if issues else (0, "", "")


def invalidate_verification(state: dict[str, Any]) -> None:
    state["verification"] = {key: row for key, row in state["verification"].items() if row[0].startswith("rules:")}
    state["pending_verification"] = {key: row for key, row in state["pending_verification"].items() if row[1].startswith("rules:")}


def check_written_file(fp: str, state: dict[str, Any], preferred_scope: Path | None = None) -> list[tuple[str, str]]:
    if Path(fp).name in {engineering.CHECKS_DECLARATION, kotlin_verify.DECLARATION}:
        invalidate_verification(state)
    genre = state["writing_files"].get(fp) or state.get("writing_genre")
    is_writing = bool(genre and fp.endswith(WRITING_EXTS))
    is_dev = is_source(fp) or is_spec_file(fp)
    if not is_writing and not is_dev:
        return []

    if is_writing:
        state["writing_files"][fp] = genre
    if is_dev:
        if fp not in state["dirty_files"]:
            state["dirty_files"].append(fp)
        invalidate_verification(state)

    h = ss.file_sha256(fp)
    known_root = (state.get("workspace") or {}).get("root")
    root = Path(known_root or preferred_scope or Path(fp).parent).resolve()
    imports = not is_writing and needs_import_gate(fp, root)
    cache_key = f"{fp}::{genre}" if is_writing else source_gate_key(fp, imports)
    if h and state["checked_hashes"].get(cache_key) == h:
        return []
    issues = scan_writing_file(fp, genre) if is_writing else (
        scan_single_file(fp, root, imports) if is_source(fp) else []
    )
    if not issues and h:
        state["checked_hashes"][cache_key] = h
    return issues


def collect_verification(ctx: dict[str, Any], state: dict[str, Any], entries) -> None:
    if ctx["claude"]:
        return
    pending = state["pending_verification"]
    completed = {}
    for entry in entries:
        payload = entry["payload"]
        item = payload.get("item")
        if (entry.get("type") == "event_msg" and payload.get("type") == "item_completed"
                and payload.get("turn_id") == ctx["turn_id"] and isinstance(item, dict)
                and item.get("type") == "CommandExecution" and isinstance(item.get("id"), str)):
            completed[item["id"]] = item
        if entry.get("type") != "response_item" or payload.get("type") != "function_call_output":
            continue
        call_id = payload.get("call_id")
        output = payload.get("output")
        if not isinstance(call_id, str) or call_id not in pending or not isinstance(output, str):
            continue
        item = completed.get(call_id, {})
        code = item.get("exit_code")
        if type(code) is not int:
            match = CODEX_EXIT_RE.match(output) or CODEX_SHELL_EXIT_RE.match(output)
            if not match:
                continue
            code = int(match[1])
        key, kind, *command = pending.pop(call_id)
        raw_cwd = item.get("cwd")
        if isinstance(raw_cwd, str) and raw_cwd.startswith("file://") and command:
            native = {**ctx, "command_cwd": url2pathname(urlsplit(raw_cwd).path), "command": command[0]}
            kind = verification_kind(native, state)
            if not kind:
                continue
            key = verification_key(native)
        if code == 0 and kind.startswith("rules:") and not complete_rule_output(kind, output):
            code = 1
        empty = invalid_verification(kind, output, command[0] if command else "")
        state["verification"][key] = [kind, 1 if code == 0 and empty else code]
        if code == 0 and kind.startswith("rules:"):
            state["entry_times"][kind] = transcript_time(entry)


def required_checks(ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, str]:
    root = workspace_root(ctx, state)
    paths = tuple(state["dirty_files"])
    required = {}
    if any(is_spec_file(fp) for fp in paths):
        required["spec"] = "规范库全量门禁 python scripts/check-all.py"
    for fp in paths:
        path = Path(fp)
        if path.is_relative_to(root) and path.suffix.lower() == ".php" and path.is_file():
            required[f"syntax:php:{path}"] = f"{path.relative_to(root).as_posix()} 的 PHP 语法检查"
    scope = engineering.scope_for(root, paths)
    for project in scope:
        label = "当前项目" if project.root == root else project.root.relative_to(root).as_posix()
        if project.language in SCOPED_RUNNERS.values():
            kind = scoped_requirement(root, project, state)
            runtime = {"c": "CMake / CTest", "cpp": "CMake / CTest",
                       "kotlin": "Kotlin/JVM 直接 JUnit", "swift": "SwiftPM / Swift Testing", "ruby": "Ruby / Minitest", "dart": "Dart VM / package:test", "zig": "Zig 单模块"}[project.language]
            action = "完整测试" if project.language in {"ruby", "dart"} else "构建和完整测试"
            required[kind or project.receipt("scope")] = (
                f"{label} 的全新 {runtime} {action}" if kind else
                f"{label} 的 {runtime} 项目归属和可验证的 Git 工作区")
            continue
        if project.language == "dotnet":
            check = dotnet_requirement(root, project.root, state)
            if check is None:
                required[project.receipt("scope")] = f"{label} 的 .NET 项目归属、已提交测试项目声明和有效工作区"
            else:
                required[check[2]] = f"{check[0].relative_to(root).as_posix()} ↔ {check[1].relative_to(root).as_posix()} 的 .NET 有效范围测试"
            continue
        required[project.receipt("test")] = f"{label} 的 {engineering.LABELS[project.language]} 行为测试"
        if project.language == "python" and unittest_start(project, state) is None:
            required[project.receipt("suite-declaration")] = f"{label} 已确认、未变更的 Python 测试入口声明"
        if project.language != "javascript" or not (project.root / "package.json").is_file():
            continue
        try:
            scripts = package_scripts(project.root)
        except (OSError, ValueError):
            required[project.receipt("manifest")] = f"{label} 的有效 package.json"
            continue
        for kind in ("build", "typecheck"):
            if scripts.get(kind):
                required[project.receipt(kind)] = f"{label} 的 {kind} 脚本"
    owned = {path for files in scope.values() for path in files}
    if any(is_source(fp) and not engineering.language(Path(fp)) and Path(fp).resolve() not in owned for fp in paths):
        required["unclassified"] = "未识别源码的项目、语言及对应检查"
    return required


def recent_final_reply(ctx: dict[str, Any], entries: list[dict[str, Any]]) -> str:
    if ctx["claude"]:
        return ""
    active = False
    message = ""
    for entry in entries:
        payload = entry["payload"]
        if entry["type"] == "event_msg" and payload.get("type") == "task_started":
            active = payload.get("turn_id") == ctx["turn_id"]
            message = ""
        if active and entry["type"] == "response_item" and payload.get("role") == "assistant" and payload.get("phase") == "final_answer":
            parts = payload.get("content")
            if isinstance(parts, list):
                message = "\n".join(part["text"] for part in parts if isinstance(part, dict)
                                    and part.get("type") == "output_text" and isinstance(part.get("text"), str))
    return message.strip()


def handle_stop(ctx: dict[str, Any], state: dict[str, Any]) -> tuple[int, str, str]:
    entries = list(transcript_entries(ctx))
    reply = ctx["assistant_reply"].strip() or recent_final_reply(ctx, entries)
    if reply and not state["quiet_progress"] and not state["cancelled"] and overdue_progress(ctx, entries, state.get("progress_interval", PROGRESS_INTERVAL_SECONDS)):
        return progress_block()
    sins = load_script_module("check_ai_sins", "check-ai-sins.py")
    if not state["cancelled"]:
        issues = sync_workspace(state)
        if issues:
            return format_block(state, "edit", issues)
        for fp, genre in state["writing_files"].items():
            digest = ss.file_sha256(fp)
            if digest and state["checked_hashes"].get(f"{fp}::{genre}") != digest:
                issues = scan_writing_file(fp, genre)
                if issues:
                    return format_block(state, "edit", issues)
    dirty = state.get("dirty_files") or []
    root = workspace_root(ctx, state)
    for fp in dirty if not state["cancelled"] else ():
        digest = ss.file_sha256(fp)
        imports = needs_import_gate(fp, root)
        cache_key = source_gate_key(fp, imports)
        if digest and state["checked_hashes"].get(cache_key) != digest:
            issues = scan_single_file(fp, root, imports) if is_source(fp) else []
            if issues:
                return format_block(state, "edit", issues)
            state["checked_hashes"][cache_key] = digest
            invalidate_verification(state)

    collect_verification(ctx, state, entries)
    required_entry = entry_check(ctx, state)
    if required_entry:
        return required_entry
    progress = check_progress_language(ctx, state, progress_messages(ctx, entries), before_work=bool(dirty or state["writing_files"]))
    if progress:
        return progress
    evidence = [row for row in state["verification"].values() if not row[0].startswith("rules:")]
    checks = [code for kind, code in evidence if kind != "probe"]
    tests = [code for kind, code in evidence if is_behavior_test(kind) or kind == "spec"]
    checks_verified = bool(checks) and all(code == 0 for code in checks)
    tests_verified = bool(tests) and all(code == 0 for code in tests)
    verification_failed = any(code not in (None, 0) for _, code in evidence)
    unverified = verification_failed and sins.has_unverified_disclosure(reply)
    required = required_checks(ctx, state) if dirty and not state["cancelled"] else {}
    passed = {kind for kind, code in evidence if code == 0}
    if "spec" in passed and Path(ctx["cwd"]).resolve() == SPEC_ROOT:
        # The repository-wide gate does not run the scoped .NET, C++, or Kotlin verifier.
        passed.update(kind for kind in required if
                      (is_behavior_test(kind) and not kind.startswith(("test:dotnet:", "test:cpp:", "test:c:", "test:kotlin:", "test:swift:", "test:ruby:", "test:dart:", "test:zig:")))
                      or kind.startswith("syntax:php:"))
    missing = [label for kind, label in required.items() if kind not in passed]
    if dirty and (missing or not checks_verified) and not (unverified or state["cancelled"] or sins.has_permission_handoff(reply)):
        need = "、".join(missing) if missing else "通过的验证记录"
        failed = any(kind in required and code not in (None, 0) for kind, code in evidence)
        state_text = f"本轮检查未通过：{need}" if failed else f"修改后缺少{need}"
        return format_block(state, "session", [(
            "FINAL-GATE", f"[BLOCK FINAL-GATE] {state_text} -> 修复后实跑适用检查；受限时写明未验证项及恢复方式",
        )])

    genre = state.get("writing_genre")
    creative_reply = bool(genre in ("web-novel", "article", "copywriting") and not dirty and not evidence)
    formal_reply = bool(genre == "report" and not state["writing_files"])
    detail_requested = state["detail_requested"] or formal_reply
    if not reply and (dirty or genre) and ctx["transcript_path"] and not state["cancelled"]:
        return format_block(state, "reply", [("COM-019", "[BLOCK COM-019] 缺少本轮汇报正文 -> 给出结果和核验状态")])
    if reply and genre and (formal_reply or len(reply) >= 40):
        wr = load_script_module("check_writing", "check-writing.py")
        issues = wr.check_text(reply, genre, allow_example_ignores=False)
        if issues:
            return format_block(state, "reply", issues)

    if reply:
        sin_issues = sins.scan_reply_text(
            reply,
            detail_requested=detail_requested,
            verification_attempted=verification_failed,
            tests_verified=tests_verified and all(not is_behavior_test(kind) or kind in passed for kind in required),
            checks_verified=checks_verified and not missing,
            creative_reply=creative_reply,
        )
        if sin_issues:
            return format_block(state, "reply", sin_issues)

    if reply and not creative_reply and not detail_requested:
        has_code_dump = "```" in reply and len(reply) > 350
        has_process_open = bool(re.match(r"^(?:我先|首先我|第一步|我检查了|我查看了|我执行了)", reply))
        if not unverified and (has_code_dump or has_process_open):
            return format_block(state, "reply", [(
                "COM-019", "[BLOCK COM-019] 请先说结论，仅保留用户需要的结果、影响和操作",
            )])
    if checks_verified and not missing and not state["cancelled"]:
        state["dirty_files"] = []
    state["writing_files"] = {}
    ss.clear_retries_for_file(state, "edit")
    ss.clear_retries_for_file(state, "reply")
    ss.clear_retries_for_file(state, "session")
    return 0, "", ""


def dispatch(raw: dict[str, Any], cli_event: str | None = None) -> tuple[int, str, str]:
    ctx = normalize_payload(raw, cli_event)
    sid = ctx["session_id"]
    with ss.session_lock(sid):
        state = ss.load_state(sid)
        if state["turn_id"] and ctx["turn_id"] != state["turn_id"]:
            if ctx["event"] in ("PostToolUse", "PostToolUseFailure", "Stop", "TaskCompleted"):
                return 0, "", ""
            if ctx["event"] == "PreToolUse":
                return 2, "", "[BLOCK] 会话已换轮，请在当前轮执行"
        result = handle_event(ctx, state)
        if ctx["event"] == "Stop":
            state["last_stop_reason"] = result[2]
        ss.save_state(sid, state)
        return result


def handle_event(ctx: dict[str, Any], state: dict[str, Any]) -> tuple[int, str, str]:
    ev = ctx["event"]

    if ev == "SessionStart":
        return handle_session_start(ctx)
    if ev == "UserPromptSubmit":
        return handle_user_prompt(ctx, state)
    if ev == "PreToolUse":
        return handle_pre_tool(ctx, state)
    if ev in ("PostToolUse", "PostToolUseFailure"):
        return handle_post_tool(ctx, state)
    if ev in ("Stop", "TaskCompleted"):
        return handle_stop(ctx, state)
    return 0, "", ""


def main() -> int:
    if len(sys.argv) in (3, 4) and sys.argv[1] == "--load-rules":
        sys.stdout.reconfigure(encoding="utf-8")
        paths = rule_selection(sys.argv[2], os.getcwd(), sys.argv[3] if len(sys.argv) == 4 else None)
        if not paths:
            return 1
        for relative in paths:
            print(f"\n--- {relative} ---\n{(SPEC_ROOT / relative).read_text(encoding='utf-8-sig')}")
        print(f"\n[AI-Specs] RULES-END {sys.argv[2]}")
        return 0
    cli_event = None
    if "--event" in sys.argv:
        idx = sys.argv.index("--event")
        if idx + 1 < len(sys.argv):
            cli_event = sys.argv[idx + 1]
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raw_txt = sys.stdin.read().strip()
    try:
        raw = json.loads(raw_txt) if raw_txt else {}
    except ValueError:
        return 0
    if not isinstance(raw, dict):
        return 0
    if "--antigravity" in sys.argv:
        import antigravity_adapter

        return antigravity_adapter.run_cli(sys.modules[__name__], raw, cli_event)
    code, out, err = dispatch(raw, cli_event)
    if out:
        if "--codex" in sys.argv:
            event = cli_event or raw.get("hook_event_name")
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": out}}))
        else:
            print(out)
    if err:
        print(err, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
