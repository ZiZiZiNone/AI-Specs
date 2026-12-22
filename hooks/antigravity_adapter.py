#!/usr/bin/env python3
"""Antigravity 原生 Hooks 适配器（严格遵循 camelCase protojson 契约）。

输出一律退出码 0，避免触发宿主 fail-open：
- SessionStart / PreInvocation: {"injectSteps": [...], "terminationBehavior": ""}
- PreToolUse: {"decision": "allow"} 或 {"decision": "deny", "reason": "..."}
- PostToolUse / PostInvocation: {}
- Stop: {"decision": "allow"} 或 {"decision": "continue", "reason": "..."}
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import session_state as ss

AG_WRITE_TOOLS = {"write_file", "edit_file", "write_to_file", "replace_file_content"}
AG_SHELL_TOOLS = {"run_command"}
AG_READ_TOOLS = {"read_file", "view_file"}
MANDATORY_FOUR = (
    "README.md",
    "common/rules/constitution.md",
    "common/principles.md",
    "common/protocol/task-boundary.md",
)
STOP_BYPASS_REASONS = frozenset({
    "USER_CANCELED",
    "ERROR",
    "MAX_FORCED_INVOCATIONS",
    "MAX_INVOCATIONS",
    "MAX_TOKEN_BUDGET_EXCEEDED",
    "TERMINAL_CUSTOM_HOOK",
    "INJECTED_RESPONSE",
})


def _turn_id(raw: dict[str, Any]) -> str:
    prompt = str(raw.get("lastUserInput") or "").strip()
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]
    return f"ag-{digest}"


def _workspace_cwd(raw: dict[str, Any]) -> str:
    cwd = raw.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return cwd
    paths = raw.get("workspacePaths")
    if isinstance(paths, list) and paths and isinstance(paths[0], str):
        return paths[0]
    return ""


def _tool_target_path(args: dict[str, Any]) -> str:
    for key in ("Path", "TargetFile", "file_path", "path"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _to_ctx(adapter: Any, raw: dict[str, Any], event: str) -> dict[str, Any]:
    call = raw.get("toolCall") if isinstance(raw.get("toolCall"), dict) else {}
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    cwd = _workspace_cwd(raw)
    resolved_cwd = cwd or os.getcwd()
    cmd = str(args.get("CommandLine") or args.get("command") or "")
    error_val = raw.get("error")
    has_error = isinstance(error_val, str) and bool(error_val.strip())
    return {
        "event": event,
        "host_event": False,
        "session_id": f"ag:{raw.get('conversationId') or 'default'}",
        "cwd": resolved_cwd,
        "has_workspace": bool(cwd),
        "command_cwd": resolved_cwd,
        "prompt": str(raw.get("lastUserInput") or ""),
        "tool_name": str(call.get("name") or "").lower(),
        "file_path": _tool_target_path(args),
        "command": cmd,
        "exit_code": 1 if has_error else (0 if event == "PostToolUse" else None),
        "tool_output": "",
        "verification_output": "",
        "assistant_reply": "",
        "transcript_path": None,
        "turn_id": _turn_id(raw),
        "claude": False,
        "tool_use_id": call.get("id"),
        "invocation_num": raw.get("invocationNum"),
        "continuation_active": bool(raw.get("continuationActive")),
        "execution_num": int(raw.get("executionNum") or 0),
        "fully_idle": raw.get("fullyIdle") is not False,
        "termination_reason": str(raw.get("terminationReason") or ""),
    }


def _sys_steps(message: str) -> dict[str, Any]:
    return {
        "injectSteps": [{"systemMessage": {"systemMessage": message}}],
        "terminationBehavior": "",
    }


def _reset_if_new_turn(ctx: dict[str, Any], state: dict[str, Any]) -> bool:
    if ctx["turn_id"] == state.get("turn_id"):
        return False
    state.update(
        turn_id=ctx["turn_id"],
        workspace=None,
        verification={},
        pending_verification={},
        entry_times={},
        require_engineering=False,
        ag_pending_blocks=[],
        ag_stop_sig="",
        ag_injected_turn="",
    )
    return True


def _record_rule_read(adapter: Any, state: dict[str, Any], fp: str, cwd: str = "") -> None:
    try:
        path = Path(fp)
        if not path.is_absolute():
            if not cwd:
                return
            path = Path(cwd) / path
        resolved = path.resolve()
    except OSError:
        return
    if not resolved.is_relative_to(adapter.SPEC_ROOT):
        return
    rel = resolved.relative_to(adapter.SPEC_ROOT).as_posix()
    seen = state.setdefault("ag_read_rules", [])
    if rel not in seen:
        seen.append(rel)


def _missing_entry_rules(state: dict[str, Any]) -> list[str]:
    read_set = set(state.get("ag_read_rules") or [])
    return [rel for rel in MANDATORY_FOUR if rel not in read_set]


def _on_session_start(adapter: Any, ctx: dict[str, Any]) -> dict[str, Any]:
    if not ctx["has_workspace"]:
        msg = (
            f"[AI-Specs] root={adapter.SPEC_ROOT} | "
            f"开发任务先读：{','.join(MANDATORY_FOUR)}"
        )
    else:
        _, msg, _ = adapter.handle_session_start(ctx)
    return {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}


def _on_pre_invocation(adapter: Any, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    pending = state.get("ag_pending_blocks") or []
    if pending:
        state["ag_pending_blocks"] = []
        return _sys_steps("\n".join(pending))
    if ctx["invocation_num"] not in (None, 0):
        return {}
    _reset_if_new_turn(ctx, state)
    if state.get("ag_injected_turn") == ctx["turn_id"]:
        return {}
    state["ag_injected_turn"] = ctx["turn_id"]
    _, hints, _ = adapter.handle_user_prompt(ctx, state)
    lines = [line for line in hints.splitlines() if line.strip()]
    if state.get("require_engineering") and _missing_entry_rules(state):
        missing = ", ".join(_missing_entry_rules(state))
        lines.append(
            f"[AI-Specs] 改代码或规范前先读必读四件（{missing}）"
            f"或运行 {adapter.entry_command('engineering')}"
        )
    if not lines:
        return {}
    return _sys_steps("\n".join(lines))


def _check_pre_write_gate(adapter: Any, ctx: dict[str, Any], state: dict[str, Any]) -> str:
    fp = ctx["file_path"].replace("\\", "/")
    if state["cancelled"]:
        return "[BLOCK] 用户已要求停止，等待明确恢复后再执行"
    if state.get("mode") == "READ_ONLY":
        return f"[BLOCK COM-012] 当前处于 READ_ONLY 授权面，禁止写文件 {fp}"
    if fp and adapter.PROTECTED_PATH_RE.search(fp):
        return "[BLOCK COM-013] 禁止直接改写受保护路径（密钥或自动生成目录）"
    abs_fp = str((Path(ctx["cwd"]) / fp).resolve()) if fp else ""
    if abs_fp and (adapter.is_source(abs_fp) or adapter.is_spec_file(abs_fp)):
        state["require_engineering"] = True
        missing = _missing_entry_rules(state)
        if missing:
            return (
                "[BLOCK RULES-ENTRY] 写源码或规范前请先 read_file 读取 "
                + ", ".join(str((adapter.SPEC_ROOT / rel).as_posix()) for rel in missing)
            )
    return ""


def _check_pre_shell_gate(adapter: Any, ctx: dict[str, Any], state: dict[str, Any]) -> str:
    cmd = ctx["command"]
    mutating = bool(cmd.strip()) and not adapter.is_read_only_shell(cmd)
    kind = adapter.verification_kind(ctx, state)
    is_loader = kind is not None and kind.startswith("rules:")
    if state["cancelled"] and mutating:
        return "[BLOCK] 用户已要求停止，等待明确恢复后再执行"
    if state.get("mode") == "READ_ONLY" and mutating and not is_loader:
        return "[BLOCK COM-012] 当前处于 READ_ONLY 授权面，禁止执行写磁盘命令"
    for pat in adapter.DANGEROUS_BASH:
        if pat.search(cmd):
            return "[BLOCK COM-013] 拦截高危破坏性命令 -> 请改用安全可回滚操作"
    if mutating and not is_loader:
        missing = _missing_entry_rules(state)
        if missing:
            return (
                "[BLOCK RULES-ENTRY] 执行写磁盘或非只读命令前请先 read_file 读取 "
                + ", ".join(str((adapter.SPEC_ROOT / rel).as_posix()) for rel in missing)
            )
    return ""


def _on_pre_tool(adapter: Any, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    _reset_if_new_turn(ctx, state)
    tool = ctx["tool_name"]
    if tool in AG_WRITE_TOOLS:
        reason = _check_pre_write_gate(adapter, ctx, state)
        if reason:
            return {"decision": "deny", "reason": reason}
        adapter.watch_workspace(ctx, state)
    elif tool in AG_SHELL_TOOLS:
        reason = _check_pre_shell_gate(adapter, ctx, state)
        if reason:
            return {"decision": "deny", "reason": reason}
        adapter.watch_workspace(ctx, state)
    return {"decision": "allow"}


def _track_ag_command(adapter: Any, ctx: dict[str, Any], state: dict[str, Any]) -> None:
    kind = adapter.verification_kind(ctx, state)
    if not kind:
        return
    key = adapter.verification_key(ctx)
    code = ctx["exit_code"]
    if kind.startswith("rules:"):
        if code == 0:
            _, _, paths = kind.split(":", 2)
            base_cwd = ctx["cwd"] if ctx["has_workspace"] else ""
            for rel in paths.split(","):
                _record_rule_read(adapter, state, str(adapter.SPEC_ROOT / rel), base_cwd)
        return
    if kind == "no-check":
        code = 1
    state["verification"][key] = [kind, code if code is not None else 1]


def _on_post_tool(adapter: Any, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    tool = ctx["tool_name"]
    if tool in AG_READ_TOOLS and ctx["exit_code"] == 0 and ctx["file_path"]:
        _record_rule_read(adapter, state, ctx["file_path"], ctx["cwd"] if ctx["has_workspace"] else "")
        return {}
    if tool in AG_SHELL_TOOLS:
        _track_ag_command(adapter, ctx, state)
        return {}
    if tool in AG_WRITE_TOOLS and ctx["exit_code"] == 0 and ctx["file_path"]:
        fp = str((Path(ctx["cwd"]) / ctx["file_path"]).resolve())
        root = adapter.workspace_root(ctx, state)
        issues = adapter.check_written_file(fp, state, root)
        if issues:
            pending = state.setdefault("ag_pending_blocks", [])
            for _, msg in issues[:adapter.MAX_ERRORS_PER_BLOCK]:
                if msg not in pending:
                    pending.append(msg)
    return {}


def _collect_stop_issues(adapter: Any, ctx: dict[str, Any], state: dict[str, Any]) -> list[str]:
    issues = list(state.get("ag_pending_blocks") or [])
    if state.get("cancelled"):
        return []
    for fp, genre in (state.get("writing_files") or {}).items():
        issues.extend(msg for _, msg in adapter.scan_writing_file(fp, genre)[:adapter.MAX_ERRORS_PER_BLOCK])
    dirty = state.get("dirty_files") or []
    root = adapter.workspace_root(ctx, state)
    for fp in dirty:
        if adapter.is_source(fp):
            imports = adapter.needs_import_gate(fp, root)
            issues.extend(msg for _, msg in adapter.scan_single_file(fp, root, imports)[:3])
    issues = list(dict.fromkeys(issues))
    if not dirty:
        return issues
    evidence = [row for row in state["verification"].values() if not row[0].startswith("rules:")]
    passed = {kind for kind, code in evidence if code == 0}
    if "spec" in passed and (
        Path(ctx["cwd"]).resolve() == adapter.SPEC_ROOT
        or all(adapter.is_spec_file(fp) for fp in dirty)
    ):
        return issues
    required = adapter.required_checks(ctx, state)
    missing = [label for kind, label in required.items() if kind not in passed]
    if missing:
        issues.append(
            f"[BLOCK FINAL-GATE] 修改后缺少通过的验证：{'、'.join(missing)} "
            "-> 请实跑适用检查或在回复中按未验证项声明模板披露受限原因"
        )
    return issues


def _on_stop(adapter: Any, ctx: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    if not ctx["fully_idle"]:
        return {"decision": "allow"}
    if ctx["termination_reason"] in STOP_BYPASS_REASONS:
        state["ag_injected_turn"] = ""
        return {"decision": "allow"}
    issues = _collect_stop_issues(adapter, ctx, state)
    if not issues:
        state["dirty_files"] = []
        state["writing_files"] = {}
        state["ag_pending_blocks"] = []
        state["ag_stop_sig"] = ""
        state["ag_injected_turn"] = ""
        return {"decision": "allow"}
    sig = hashlib.sha256("\n".join(issues).encode("utf-8")).hexdigest()[:12]
    if (ctx["continuation_active"] or ctx["execution_num"] > 0) and state.get("ag_stop_sig") == sig:
        state["ag_injected_turn"] = ""
        return {"decision": "allow"}
    state["ag_stop_sig"] = sig
    return {"decision": "continue", "reason": "\n".join(issues[:adapter.MAX_ERRORS_PER_BLOCK])}


def handle_payload(adapter: Any, raw: dict[str, Any], cli_event: str | None) -> dict[str, Any]:
    event = cli_event or str(raw.get("hookEventName") or raw.get("hook_event_name") or "")
    ctx = _to_ctx(adapter, raw, event)
    if event == "SessionStart":
        return _on_session_start(adapter, ctx)
    if event == "PostInvocation":
        return {}
    sid = ctx["session_id"]
    with ss.session_lock(sid):
        state = ss.load_state(sid)
        if event == "PreInvocation":
            out = _on_pre_invocation(adapter, ctx, state)
        elif event == "PreToolUse":
            out = _on_pre_tool(adapter, ctx, state)
        elif event == "PostToolUse":
            out = _on_post_tool(adapter, ctx, state)
        elif event == "Stop":
            out = _on_stop(adapter, ctx, state)
        else:
            out = {}
        ss.save_state(sid, state)
        return out


def run_cli(adapter: Any, raw: dict[str, Any], cli_event: str | None) -> int:
    result = handle_payload(adapter, raw, cli_event)
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    return 0
