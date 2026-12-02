#!/usr/bin/env python3
"""AI-Specs 低 Token Hooks 适配器，接受 Claude Code、Codex 与通用 JSON 事件。

退出码契约：
- 0：放行（除 SessionStart/UserPromptSubmit 极简路由指针外，严格 0 字节输出，零 Token 消耗）
- 2：硬阻断（stderr 输出最多三条纠偏提示，重复违规仍阻断）

用法：echo '<hook_json>' | python3 hooks/adapter.py [--event <EventName>]
"""
from __future__ import annotations

import importlib.util
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import session_state as ss

HOOKS_DIR = Path(__file__).resolve().parent
SPEC_ROOT = HOOKS_DIR.parent
SCRIPTS_DIR = SPEC_ROOT / "scripts"

MAX_ERRORS_PER_BLOCK = 3
PROGRESS_INTERVAL_SECONDS = 120
TRANSCRIPT_TAIL_BYTES = 2 * 1024 * 1024

FRONTEND_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".vue")
SOURCE_EXTS = FRONTEND_EXTS + (".py", ".go", ".php", ".java", ".rs")
WRITING_EXTS = (".md", ".txt")
WRITE_TOOLS = {"write", "edit", "multiedit", "write_to_file", "replace_file_content", "create_file", "apply_patch"}
SHELL_TOOLS = {"bash", "execute_bash", "exec_command", "shell_command"}
READ_ONLY_KEYWORDS = ("review", "代码审查", "审计", "只读", "诊断", "答疑", "不要改代码")
WRITE_OVERRIDE_KEYWORDS = ("修复", "修改", "重构", "实现", "新增", "写代码", "升级")
DETAIL_REQUEST_RE = re.compile(
    r"详细(?:展开|说明|解释|列出)|(?:展开|解释|展示|列出|贴出|给我看|告诉我).{0,18}"
    r"(?:技术细节|原理|过程|源码|日志|命令)|怎么做的|"
    r"\b(?:show|list|explain|include|provide)\b.{0,45}\b(?:source code|source|commands?|logs?|stack trace|technical details|implementation)\b",
    re.I,
)
DETAIL_DENIAL_RE = re.compile(r"(?:别|不要|无需|不用|不必|禁止).{0,12}(?:源码|代码|路径|日志|命令|细节|过程|原理)|\b(?:don't|do not|no)\b.{0,25}\b(?:logs?|commands?|source|details)\b", re.I)
QUIET_PROGRESS_RE = re.compile(r"(?:别|不要|无需|不用)(?:再)?(?:发|报|汇报|更新)(?:中间)?(?:进度|进展)|保持静默|只(?:告诉我|给我|发)(?:最终|最后的)结果|\b(?:no progress updates|only (?:send|give me) the final result)\b", re.I)
PROGRESS_INTERVAL_RE = re.compile(
    r"(?:每隔?|every\s+)\s*(\d{1,4})\s*(分钟|秒|minutes?|seconds?)\s*(?:汇报|发|报|更新|(?:send|give|report) (?:a )?progress)",
    re.I,
)
CANCEL_RE = re.compile(r"^(?:先)?(?:停止|暂停|停下|别做了|不用做了|不用继续|不要继续|取消这次任务|到此为止|到这里|stop|cancel)\s*[。！.!]?\s*$", re.I)
WRITING_ROUTES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("web-novel", re.compile(r"(?:写|创作|续写|改写|润色).{0,14}(?:小说|网文|章节|开篇)|网文|黄金三章|规则怪谈|无限流|小说大纲"), "writing/rules/web-novel.md"),
    ("copywriting", re.compile(r"宣传稿|营销文案|推广文案|品牌软文|种草文案|详情页文案|落地页文案|新闻通稿|发布稿|(?:写|起草|撰写|润色).{0,10}文案"), "writing/rules/copywriting.md"),
    ("report", re.compile(r"(?:写|起草|撰写|生成).{0,12}(?:报告|方案|复盘|总结|备忘录)|立项方案|调研报告|竞品分析"), "writing/rules/report.md"),
    ("article", re.compile(r"公众号|专栏文章|深度文章|行业评论|(?:写|撰写|润色).{0,14}(?:文章|长文|新闻稿)"), "writing/rules/article.md"),
    ("documentation", re.compile(r"操作手册|产品手册|使用文档|使用手册|帮助文档|知识库文档|操作指南|使用教程|(?:写|编写).{0,6}sop"), "writing/rules/documentation.md"),
    ("correspondence", re.compile(r"(?:写|起草|回复|拟定).{0,14}(?:邮件|通知|公告|致函|函件|纪要)|会议纪要|全员公告"), "writing/rules/correspondence.md"),
)

DANGEROUS_BASH = (
    re.compile(r"\brm\s+-(?:[a-z]*r[a-z]*f|[a-z]*f[a-z]*r)\s+(?:/|\.|~|\*)"),
    re.compile(r"\bgit\s+push\b.*(?:--force(?![-\w])|\s-f\b|--no-verify\b)"),
    re.compile(r"\bgit\s+commit\b.*(?:--no-verify\b|\s-n\b)"),
    re.compile(r"\bchmod\s+777\b"),
    re.compile(r"\b(?:DROP\s+(?:DATABASE|TABLE)|TRUNCATE\s+TABLE)\b", re.I),
)
PYTHON_CMD = r"(?:python(?:3)?(?:\.exe)?|py(?:\s+-3)?)\s+(?:(?:-B|-X\s+utf8)\s+)*"
TEST_CMD_RE = re.compile(
    rf"^(?:{PYTHON_CMD}(?:-m\s+(?:pytest|unittest|py_compile)|(?:[\w./\\-]+[/\\])?(?:check-all|check-writing|check-citations|check-spec-integrity|check-ai-sins|test-scripts|test_hooks)\.py)|"
    r"pytest|vitest|jest|tsc|eslint|mypy|ruff\s+check|go\s+(?:test|vet|build)|php\s+(?:-l|test[/\\]\S+)|"
    r"node\s+--test|cargo\s+(?:test|check)|(?:mvn|gradle)\s+test|"
    r"(?:npm|pnpm|yarn)\s+(?:test|run\s+(?:test|typecheck|lint|build)))(?=\s|$)",
    re.I,
)
PROBE_CMD_RE = re.compile(r"^(?:which|command\s+-v|where\.exe|Get-Command)\s+\S+", re.I)
NON_VERIFY_ARGS_RE = re.compile(r"(?:^|\s)['\"]?(?:--(?:help|version|collect-only|listTests|list-tests|dry-run|list|showConfig|fixtures(?:-per-test)?|markers|setup-(?:plan|only))|-h|-V|-list|--?collectonly)(?=['\"]?(?:\s|$|=))")
SHELL_CONTROL_RE = re.compile(r"[;&|<>`$\r\n]")
CODEX_EXIT_RE = re.compile(r"\AChunk ID: [^\r\n]+\r?\nWall time: [^\r\n]+\r?\nProcess exited with code (-?\d+)\b")
CODEX_SHELL_EXIT_RE = re.compile(r"\AExit code: (-?\d+)\r?\nWall time: [^\r\n]+\r?\n(?:Total output lines: \d+\r?\n)?Output:")
EMPTY_TEST_RE = re.compile(r"^\s*(?:Ran 0 tests\b|(?:no tests (?:ran|collected|found)|collected 0 items)\b|# tests 0$)", re.I | re.M)
TEST_RUNNER_RE = re.compile(r"(?:^|[\s/\\])(?:pytest|unittest|vitest|jest|test|--test|check-all\.py|test_hooks\.py|test-scripts\.py)(?=[\s/\\]|$)")
PATCH_PATH_RE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", re.M)
PROTECTED_PATH_RE = re.compile(r"(?:^|/)(?:\.env(?:\.local|\.prod)?|id_rsa|internal/dao/internal/)")


def load_script_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def detect_writing_genre(prompt: str) -> tuple[str | None, str | None]:
    """按需识别写作场景；编码任务返回 (None, None) 确保 0 Token 消耗。"""
    p = prompt.lower()
    for genre, pattern, rule_path in WRITING_ROUTES:
        if pattern.search(p):
            return genre, rule_path
    return None, None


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


def _update_pinned_skills(prompt: str, state: dict[str, Any], domains: dict[str, Any]) -> list[str]:
    if RESET_SKILL_RE.search(prompt):
        state["skill_choices"] = {}
        return []
    choices = state.setdefault("skill_choices", {})
    newly_pinned: list[str] = []
    if DEFAULT_PICK_RE.search(prompt):
        for did in state.get("last_skill_domains") or []:
            if did in domains:
                choices[did] = domains[did].get("default_optimal", "")
                newly_pinned.append(did)
        return newly_pinned
    p_low = prompt.lower()
    for did, cfg in domains.items():
        for sk in cfg.get("skills") or []:
            sid = sk.get("id", "")
            if sid and re.search(rf"(?:选|用|启用|采用|切到|选择)\s*{re.escape(sid.lower())}\b", p_low):
                choices[did] = sid
                newly_pinned.append(did)
    return newly_pinned


def _format_domain_hint(did: str, cfg: dict[str, Any], ctx: dict[str, Any], state: dict[str, Any]) -> str:
    skills = cfg.get("skills") or []
    search_dirs = ctx.get("_skill_dirs") or []
    max_choices = int(ctx.get("_max_choices") or 3)
    default_id = cfg.get("default_optimal", "")
    fb_id = cfg.get("fallback_bundled", "")
    fb_path = next((s.get("path", "") for s in skills if s.get("id") == fb_id), "")
    pinned = (state.get("skill_choices") or {}).get(did)
    if pinned:
        sk = next((s for s in skills if s.get("id") == pinned), None)
        if sk:
            loc = _find_local_skill(pinned, search_dirs, ctx["cwd"])
            src = f"local:{loc}" if loc else f"{sk['source']}:{sk.get('path') or sk.get('install') or pinned}"
            return f"[AI-Specs] skill_domain={did} | pinned={pinned}({src}) | fallback={fb_path} | action=auto_use"
    local_hits = [(s["id"], _find_local_skill(s["id"], search_dirs, ctx["cwd"])) for s in skills]
    local_hits = [(sid, lp) for sid, lp in local_hits if lp]
    if local_hits:
        best = next(((sid, lp) for sid, lp in local_hits if sid == default_id), local_hits[0])
        return f"[AI-Specs] skill_domain={did} | local={best[0]}({best[1]}) | action=auto_use"
    if len(skills) == 1:
        only = skills[0]
        ref = only.get("path") or only.get("install") or only["id"]
        return f"[AI-Specs] skill_domain={did} | single={only['id']}({only['source']}:{ref}) | action=auto_use"
    top = [f"{s['id']}({s['source']})" for s in skills[:max_choices]]
    return (
        f"[AI-Specs] skill_domain={did} | choices={','.join(top)} "
        f"| default={default_id} | fallback={fb_path} | policy=ask_or_default_optimal"
    )


def resolve_skill_recommendations(ctx: dict[str, Any], state: dict[str, Any]) -> list[str]:
    """无用户 Skill 时按需查 skills/registry.json，支持多域复合匹配、本地优先与会话内选择记忆。"""
    prompt = ctx["prompt"]
    if not prompt or USER_SKILL_RE.search(prompt):
        return []
    reg_path = SPEC_ROOT / "skills" / "registry.json"
    if not reg_path.is_file():
        return []
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    policy = reg.get("policy") or {}
    domains = reg.get("domains") or {}
    newly_pinned = _update_pinned_skills(prompt, state, domains)

    ctx_meta = {
        "cwd": ctx["cwd"],
        "_skill_dirs": policy.get("local_search_dirs") or [],
        "_max_choices": int(policy.get("max_choices") or 3),
    }
    p_low = prompt.lower()
    matched = [
        did for did, cfg in domains.items()
        if any(re.search(pat, p_low) for pat in (cfg.get("intent_patterns") or []))
    ]
    for did in newly_pinned:
        if did not in matched:
            matched.append(did)
    matched = matched[:3]
    if matched:
        state["last_skill_domains"] = matched
    return [_format_domain_hint(did, domains[did], ctx_meta, state) for did in matched]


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
    exit_code = raw.get("tool_exit_code", raw.get("exit_code"))
    if isinstance(response, dict):
        exit_code = response.get("exit_code", exit_code)
        if response.get("interrupted") is True or response.get("is_error") is True:
            exit_code = 1
        elif exit_code is None and "permission_mode" in raw and event == "PostToolUse" and all(
            key in response for key in ("stdout", "stderr", "interrupted", "isImage")
        ) and response["interrupted"] is False and response["isImage"] is False:
            # Claude Code routes a failed Bash invocation to PostToolUseFailure.
            exit_code = 0
    if event == "PostToolUseFailure" and exit_code in (None, 0):
        exit_code = 1
    return {
        "event": event,
        "session_id": str(raw.get("session_id") or raw.get("sessionId") or "default"),
        "cwd": str(raw.get("cwd") or os.getcwd()),
        "prompt": str(raw.get("prompt") or raw.get("user_prompt") or ""),
        "tool_name": str(raw.get("tool_name") or raw.get("tool") or "").lower(),
        "file_path": str(file_path),
        "command": str(command),
        "exit_code": exit_code if type(exit_code) is int else None,
        "empty_test_run": bool(EMPTY_TEST_RE.search(response if isinstance(response, str) else
                               str(response.get("stdout") or "") + "\n" + str(response.get("stderr") or "")
                               if isinstance(response, dict) else "")),
        "assistant_reply": str(raw.get("last_assistant_message") or raw.get("assistant_message") or ""),
        "transcript_path": raw.get("transcript_path"),
        "turn_id": raw.get("turn_id"),
        "tool_use_id": raw.get("tool_use_id"),
    }


def detect_stacks(cwd: str) -> list[str]:
    root = Path(cwd)
    stacks = []
    if (root / "go.mod").is_file():
        stacks.append("backend/go")
    if (root / "composer.json").is_file():
        stacks.append("backend/php")
    if (root / "pyproject.toml").is_file() or (root / "requirements.txt").is_file():
        stacks.append("backend/python")
    if (root / "Cargo.toml").is_file():
        stacks.append("backend/rust")
    if (root / "pom.xml").is_file() or (root / "build.gradle").is_file():
        stacks.append("backend/java")
    if (root / "package.json").is_file():
        pkg = (root / "package.json").read_text(encoding="utf-8", errors="ignore").lower()
        if "vue" in pkg:
            stacks.append("frontend/vue3")
        if "react" in pkg or "next" in pkg:
            stacks.append("frontend/react")
        if "miniprogram" in pkg:
            stacks.append("frontend/miniprogram")
        if "fastify" in pkg or "nestjs" in pkg or "express" in pkg:
            stacks.append("backend/typescript")
    return stacks


def handle_session_start(ctx: dict[str, Any]) -> tuple[int, str, str]:
    stacks = detect_stacks(ctx["cwd"])
    stack_str = ",".join(stacks) if stacks else "common-only"
    out = f"[AI-Specs] root={SPEC_ROOT} | stack={stack_str} | must_read=README.md,common/rules/constitution.md,common/principles.md,common/protocol/task-boundary.md | 许愿式编程=common/rules/communication.md"
    return 0, out, ""


def handle_user_prompt(ctx: dict[str, Any], state: dict[str, Any]) -> tuple[int, str, str]:
    p = ctx["prompt"].lower()
    is_ro = "只读" in p or "不要改代码" in p or (
        any(k in p for k in READ_ONLY_KEYWORDS) and not any(k in p for k in WRITE_OVERRIDE_KEYWORDS)
    )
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
    state["verification"] = {}
    state["pending_verification"] = {}
    genre, rule_path = detect_writing_genre(ctx["prompt"])
    state["writing_genre"] = genre

    hints: list[str] = []
    if is_ro:
        hints.append("[AI-Specs] mode=READ_ONLY (COM-012: 只读审查档，禁止修改文件)")
    if genre and rule_path:
        hints.append(f"[AI-Specs] writing={genre} | load=writing/rules/core.md,{rule_path}")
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
        if isinstance(entry, dict) and isinstance(entry.get("payload"), dict):
            yield entry


def overdue_progress(ctx: dict[str, Any], entries, interval: int) -> bool:
    """Only judge silence when a supported transcript identifies the current turn."""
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


def progress_block() -> tuple[int, str, str]:
    return 2, "", "[BLOCK COM-019] 已超过进度间隔且没有进展消息 -> 先告诉用户当前结果和下一步，再继续"


def handle_pre_tool(ctx: dict[str, Any], state: dict[str, Any]) -> tuple[int, str, str]:
    tool = ctx["tool_name"]
    fp = ctx["file_path"].replace("\\", "/")
    cmd = ctx["command"]

    if state.get("mode") == "READ_ONLY":
        if tool in WRITE_TOOLS:
            return 2, "", f"[BLOCK COM-012] 当前处于 READ_ONLY 授权面，禁止写文件 {fp} -> 请仅将问题写入审查报告"
        if tool in SHELL_TOOLS and re.search(
            r"\b(?:rm|mv|cp|touch|mkdir|chmod|chown|truncate|dd|sed\s+-i|tee|git\s+(?:commit|push|checkout|restore|reset|clean|apply|merge|rebase))\b|>>?\s*[^&]|open\s*\([^)]*['\"][wa]|\.write_(?:text|bytes)\s*\(",
            cmd,
        ):
            return 2, "", "[BLOCK COM-012] 当前处于 READ_ONLY 授权面，禁止执行写磁盘命令 -> 改用只读核验命令"

    paths = PATCH_PATH_RE.findall(cmd) if tool == "apply_patch" else [fp]
    if tool in WRITE_TOOLS and any(PROTECTED_PATH_RE.search(path.replace("\\", "/")) for path in paths):
        return 2, "", "[BLOCK COM-013] 禁止直接改写受保护路径（密钥或自动生成目录）-> 改用环境变量或扩展层"

    if tool in SHELL_TOOLS and cmd:
        for pat in DANGEROUS_BASH:
            if pat.search(cmd):
                return 2, "", "[BLOCK COM-013] 拦截高危破坏性命令 -> 请改用安全可回滚操作"

    if not state["quiet_progress"] and not state["cancelled"] and overdue_progress(ctx, transcript_entries(ctx), state.get("progress_interval", PROGRESS_INTERVAL_SECONDS)):
        return progress_block()
    if tool in SHELL_TOOLS and ctx["turn_id"]:
        track_verification(ctx, state)
    return 0, "", ""


def scan_single_file(fp: str) -> list[tuple[str, str]]:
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

    if p.name.endswith(FRONTEND_EXTS):
        imp = load_script_module("check_import_path", "check-import-path.py")
        in_block = False
        for i, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if in_block:
                if "*/" in s:
                    in_block = False
                continue
            if s.startswith("/*"):
                if "*/" not in s:
                    in_block = True
                continue
            if s.startswith("//") or s.startswith("*"):
                continue
            for m in imp.RE_IMPORT.finditer(line):
                spec = m.group(2)
                if spec.startswith("."):
                    issues.append(("FE-IMPORT", f"[BLOCK FE-IMPORT] {p.name}:{i} 禁用相对导入 {spec} -> 改为 @/ 绝对路径加后缀"))
                elif not imp.at_ok(spec):
                    issues.append(("FE-IMPORT", f"[BLOCK FE-IMPORT] {p.name}:{i} @/ 缺后缀 {spec} -> 补全扩展名或 /index"))
    for i, line in enumerate(text.splitlines(), 1):
        if re.search(r"旧逻辑已删|墓碑注释", line):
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
    return wr.check_text(text, genre)


def format_block(state: dict[str, Any], target: str, issues: list[tuple[str, str]]) -> tuple[int, str, str]:
    primary_rule = issues[0][0]
    attempts = ss.record_block(state, primary_rule, target)
    top_lines = [msg for _, msg in issues[:MAX_ERRORS_PER_BLOCK]]
    if attempts >= 3:
        top_lines[0] += "。同一问题多次被拦，请更换核对方式或如实说明阻塞，勿原样重试"
    if len(issues) > MAX_ERRORS_PER_BLOCK:
        top_lines.append(f"...(+{len(issues) - MAX_ERRORS_PER_BLOCK} 处同类问题)")
    return 2, "", "\n".join(top_lines)


def track_verification(ctx: dict[str, Any], state: dict[str, Any]) -> None:
    cmd = ctx["command"].strip()
    if SHELL_CONTROL_RE.search(cmd) or NON_VERIFY_ARGS_RE.search(cmd):
        return
    check = TEST_CMD_RE.match(cmd)
    if not check and not PROBE_CMD_RE.match(cmd):
        return
    kind = "probe" if not check else "test" if TEST_RUNNER_RE.search(check[0]) else "check"
    key = hashlib.sha256(f"{ctx['cwd']}\n{cmd}".encode("utf-8")).hexdigest()
    call_id = ctx["tool_use_id"]
    code = ctx["exit_code"]
    if code is None and isinstance(call_id, str) and ctx["turn_id"]:
        state["pending_verification"][call_id] = [key, kind]
    elif ctx["event"] != "PreToolUse":
        if isinstance(call_id, str):
            state["pending_verification"].pop(call_id, None)
        state["verification"][key] = [kind, 1 if code == 0 and ctx["empty_test_run"] else code]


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
            fp = str(Path(ctx["cwd"]) / path.strip())
            issues.extend(check_written_file(fp, state))
    return format_block(state, "edit", issues) if issues else (0, "", "")


def check_written_file(fp: str, state: dict[str, Any]) -> list[tuple[str, str]]:
    genre = state.get("writing_genre")
    is_writing = genre and fp.endswith(WRITING_EXTS)
    if not is_writing and not fp.endswith(SOURCE_EXTS):
        return []

    if not is_writing:
        if fp not in state["dirty_files"]:
            state["dirty_files"].append(fp)
        state["verification"] = {}
        state["pending_verification"] = {}

    h = ss.file_sha256(fp)
    cache_key = f"{fp}::{genre}" if is_writing else fp
    if h and state["checked_hashes"].get(cache_key) == h:
        return []
    issues = scan_writing_file(fp, genre) if is_writing else scan_single_file(fp)
    if not issues and h:
        state["checked_hashes"][cache_key] = h
    return issues


def collect_verification(ctx: dict[str, Any], state: dict[str, Any], entries) -> None:
    pending = state["pending_verification"]
    for entry in entries:
        payload = entry["payload"]
        if entry.get("type") == "response_item" and payload.get("type") == "function_call_output":
            call_id = payload.get("call_id")
            output = payload.get("output")
            if not isinstance(call_id, str) or call_id not in pending or not isinstance(output, str):
                continue
            match = CODEX_EXIT_RE.match(output) or CODEX_SHELL_EXIT_RE.match(output)
            if not match:
                continue
            code = int(match[1])
        elif entry.get("type") == "event_msg" and payload.get("type") == "item_completed":
            item = payload.get("item")
            if not isinstance(item, dict) or item.get("type") != "CommandExecution" or payload.get("turn_id") != ctx["turn_id"]:
                continue
            call_id = item.get("id")
            code = item.get("exit_code")
            output = item.get("aggregated_output") or ""
            if not isinstance(call_id, str) or call_id not in pending or type(code) is not int:
                continue
        else:
            continue
        key, kind = pending.pop(call_id)
        state["verification"][key] = [kind, 1 if code == 0 and EMPTY_TEST_RE.search(output) else code]


def handle_stop(ctx: dict[str, Any], state: dict[str, Any]) -> tuple[int, str, str]:
    reply = ctx["assistant_reply"].strip()
    entries = list(transcript_entries(ctx))
    if reply and not state["quiet_progress"] and not state["cancelled"] and overdue_progress(ctx, entries, state.get("progress_interval", PROGRESS_INTERVAL_SECONDS)):
        return progress_block()
    sins = load_script_module("check_ai_sins", "check-ai-sins.py")
    dirty = state.get("dirty_files") or []
    for fp in dirty if not state["cancelled"] else ():
        digest = ss.file_sha256(fp)
        if digest and state["checked_hashes"].get(fp) != digest:
            issues = scan_single_file(fp)
            if issues:
                return format_block(state, "edit", issues)
            state["checked_hashes"][fp] = digest
            state["verification"] = {}
            state["pending_verification"] = {}

    collect_verification(ctx, state, entries)
    evidence = list(state["verification"].values())
    checks = [code for kind, code in evidence if kind != "probe"]
    tests = [code for kind, code in evidence if kind == "test"]
    checks_verified = bool(checks) and all(code == 0 for code in checks)
    tests_verified = bool(tests) and all(code == 0 for code in tests)
    verification_failed = any(code not in (None, 0) for _, code in evidence)
    unverified = verification_failed and sins.has_unverified_disclosure(reply)
    if dirty and not checks_verified and not (unverified or state["cancelled"] or sins.has_permission_handoff(reply)):
        return format_block(state, "session", [(
            "FINAL-GATE", "[BLOCK FINAL-GATE] 修改后缺少通过的验证记录 -> 单独实跑适用检查；受限时写明未验证项及恢复方式",
        )])

    genre = state.get("writing_genre")
    creative_reply = bool(genre in ("web-novel", "article", "copywriting") and not dirty and not evidence)
    if reply and genre and len(reply) >= 40 and not unverified:
        wr = load_script_module("check_writing", "check-writing.py")
        issues = wr.check_text(reply, genre)
        if issues:
            return format_block(state, "reply", issues)

    if reply:
        sin_issues = sins.scan_reply_text(
            reply,
            detail_requested=state["detail_requested"],
            verification_attempted=verification_failed,
            tests_verified=tests_verified,
            checks_verified=checks_verified,
            creative_reply=creative_reply,
        )
        if sin_issues:
            return format_block(state, "reply", sin_issues)

    if reply and not creative_reply and not state.get("detail_requested", False):
        has_code_dump = "```" in reply and len(reply) > 350
        has_process_open = bool(re.match(r"^(?:我先|首先我|第一步|我检查了|我查看了|我执行了)", reply))
        if not unverified and (has_code_dump or has_process_open):
            return format_block(state, "reply", [(
                "COM-019", "[BLOCK COM-019] 请先说结论，仅保留用户需要的结果、影响和操作",
            )])
    if checks_verified:
        state["dirty_files"] = []
    ss.clear_retries_for_file(state, "edit")
    ss.clear_retries_for_file(state, "reply")
    ss.clear_retries_for_file(state, "session")
    return 0, "", ""


def dispatch(raw: dict[str, Any], cli_event: str | None = None) -> tuple[int, str, str]:
    ctx = normalize_payload(raw, cli_event)
    sid = ctx["session_id"]
    with ss.session_lock(sid):
        state = ss.load_state(sid)
        result = handle_event(ctx, state)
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
