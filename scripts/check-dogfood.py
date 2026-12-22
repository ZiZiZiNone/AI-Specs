#!/usr/bin/env python3
"""规范库自身合规性（Dogfooding）校验器（v2.2 新增）。

确保规范库自身严格遵守自己制定的核心工程纪律：
1. FE-005：参考源码中禁止残留墓碑注释或审计过程痕迹（如“修复 P0-1”“旧逻辑”）；
2. 函数规模红线（backend/go/style.md、backend/php/style.md）：非测试参考代码单函数 <= 50 行、参数 <= 4 个；
3. TODO 追踪纪律（common/rules/comment.md）：代码中不得存在无负责人/无单号的裸 TODO/FIXME；
4. 路径基准全覆盖：common/、frontend/、backend/、scripts/ 下全部 .md 文件均须声明「路径基准」。

用法：python3 scripts/check-dogfood.py [<SPEC_ROOT>]
退出码：0 通过；1 有 FAIL。
"""
import io
import os
import re
import sys
import tokenize
from pathlib import Path

_ARGS = [a for a in sys.argv[1:] if not a.startswith("-")]
ROOT = Path(_ARGS[0]).resolve() if _ARGS else Path(__file__).resolve().parent.parent

SKIP_DIRS = {".git", "__pycache__", "node_modules", "vendor", "target"}
REF_DIRS = [
    "backend/go/test",
    "backend/php/test",
    "frontend/frameworks/vue3/test",
    "frontend/frameworks/miniprogram/test",
    "frontend/frameworks/react/test",
    "backend/python/test",
    "backend/typescript/test",
    "backend/java/test",
    "backend/rust/test",
]
TOOL_DIRS = ("hooks", "scripts")
COMMENT_SCAN_EXTS = (".py", ".go", ".php", ".mjs", ".cjs", ".ts", ".java", ".rs", ".kt", ".sh")
REF_COMMENT_EXTS = (".go", ".php", ".mjs", ".py", ".java", ".rs", ".ts")
STYLE_EXTS = (".go", ".php", ".mjs")
RE_TOMBSTONE = re.compile(r"修复\s*P[0-2]|P0-\d|旧逻辑已删|墓碑")
RE_BARE_TODO_BODY = re.compile(r"^\s*(?:TODO|FIXME|HACK)(?!\(\s*\S[^)]*\))(?:\(\s*\)|\s*:|\s|$)", re.I)
RE_FN_SIG = re.compile(r"^\s*(?:public |private |protected |export )?(?:async )?(?:func|function)\s+([^(]*)\(([^)]*)\)")


def _iter_python_comments(text: str) -> list[tuple[int, str]]:
    comments: list[tuple[int, str]] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                comments.append((tok.start[0], tok.string.lstrip("#")))
    except (tokenize.TokenError, IndentationError) as err:
        err_line = err.args[1][0] if len(err.args) > 1 and isinstance(err.args[1], tuple) else 1
        for lineno, line in enumerate(text.splitlines()[max(0, err_line - 1):], max(1, err_line)):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                comments.append((lineno, stripped.lstrip("#")))
    return comments


def _iter_sh_comments(text: str) -> list[tuple[int, str]]:
    comments: list[tuple[int, str]] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        in_sq = False
        in_dq = False
        escaped = False
        for idx, ch in enumerate(line):
            if escaped:
                escaped = False
                continue
            if ch == "\\" and not in_sq:
                escaped = True
                continue
            if ch == "'" and not in_dq:
                in_sq = not in_sq
            elif ch == '"' and not in_sq:
                in_dq = not in_dq
            elif ch == "#" and not in_sq and not in_dq and (idx == 0 or line[idx - 1].isspace()):
                comments.append((lineno, line[idx + 1:]))
                break
    return comments


def _iter_clike_comments(text: str, suffix: str) -> list[tuple[int, str]]:
    comments: list[tuple[int, str]] = []
    n = len(text)
    i = 0
    line = 1
    in_str: str | None = None
    allow_hash = suffix == ".php"
    is_rust = suffix == ".rs"
    while i < n:
        ch = text[i]
        if ch == "\n":
            line += 1
            i += 1
            continue
        if in_str is not None:
            if ch == "\\" and in_str != "`":
                if i + 1 < n and text[i + 1] == "\n":
                    line += 1
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch == '"' or (ch == "`" and suffix in (".go", ".mjs", ".cjs", ".ts", ".js")):
            in_str = ch
            i += 1
            continue
        if ch == "'":
            if is_rust:
                if i + 2 < n and text[i + 2] == "'":
                    i += 3
                    continue
                if i + 3 < n and text[i + 1] == "\\" and text[i + 3] == "'":
                    i += 4
                    continue
                i += 1
                continue
            in_str = ch
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            end = text.find("\n", i + 2)
            end = n if end == -1 else end
            comments.append((line, text[i + 2:end]))
            i = end
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            end = n if end == -1 else end
            chunk = text[i + 2:end]
            for offset, part in enumerate(chunk.splitlines()):
                cleaned = re.sub(r"^\s*\*\s?", "", part) if offset > 0 else part
                comments.append((line + offset, cleaned))
            line += chunk.count("\n")
            i = end + 2 if end != -1 else n
            continue
        if allow_hash and ch == "#":
            end = text.find("\n", i + 1)
            end = n if end == -1 else end
            comments.append((line, text[i + 1:end]))
            i = end
            continue
        i += 1
    return comments


def _iter_comments(path: Path, text: str) -> list[tuple[int, str]]:
    if path.suffix == ".py":
        return _iter_python_comments(text)
    if path.suffix == ".sh":
        return _iter_sh_comments(text)
    return _iter_clike_comments(text, path.suffix)


def _split_top_level_params(raw: str) -> list[str]:
    """Split function parameters on top-level commas, keeping destructured/generic groups intact."""
    params: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in raw:
        if ch in "{[(<":
            depth += 1
        elif ch in "}])>" and depth > 0:
            depth -= 1
        if ch == "," and depth == 0:
            item = "".join(buf).strip()
            if item:
                params.append(item)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        params.append(tail)
    return params


def _check_comments_file(root: Path, path: Path, text: str, fails: list[str]) -> None:
    rel = path.relative_to(root)
    for lineno, comment in _iter_comments(path, text):
        if RE_TOMBSTONE.search(comment):
            fails.append(f"{rel}:{lineno}: FAIL 违反 FE-005（残留审计/墓碑注释）：{comment.strip()[:60]}")
        if RE_BARE_TODO_BODY.search(comment):
            fails.append(f"{rel}:{lineno}: FAIL 违反 comment.md（无主裸 TODO）：{comment.strip()[:60]}")


def check_dogfood(root: Path) -> list[str]:
    fails: list[str] = []

    # 1. 100% 路径基准覆盖
    for top in ("common", "frontend", "backend", "writing", "skills", "scripts"):
        top_dir = root / top
        if not top_dir.is_dir():
            continue
        for p in sorted(top_dir.rglob("*.md")):
            if "路径基准" not in p.read_text(encoding="utf-8"):
                fails.append(f"{p.relative_to(root)}: FAIL 缺少「路径基准」声明")

    # 2. 参考代码 FE-005 / 无裸 TODO（含 .py/.java/.rs/.ts）与函数规模（.go/.php/.mjs）
    for sub in REF_DIRS:
        sub_dir = root / sub
        if not sub_dir.is_dir():
            continue
        for p in sorted(sub_dir.rglob("*")):
            if not p.is_file() or any(part in SKIP_DIRS for part in p.parts):
                continue
            if p.suffix not in REF_COMMENT_EXTS:
                continue
            text = p.read_text(encoding="utf-8")
            _check_comments_file(root, p, text, fails)
            if p.suffix not in STYLE_EXTS or "test" in p.name or p.name == "run.php":
                continue
            rel = p.relative_to(root)
            lines = text.splitlines()
            in_fn = None
            depth = 0
            start = 0
            for i, line in enumerate(lines, 1):
                m = RE_FN_SIG.match(line)
                if m:
                    params = _split_top_level_params(m.group(2))
                    if len(params) > 4:
                        fails.append(f"{rel}:{i}: FAIL 参数个数 {len(params)} > 4（须封装 DTO）：{line.strip()[:60]}")
                if in_fn is None and m:
                    in_fn = line.strip()[:50]
                    start = i
                    depth = line.count("{") - line.count("}")
                    if depth <= 0 and "{" in line:
                        in_fn = None
                elif in_fn is not None:
                    depth += line.count("{") - line.count("}")
                    if depth <= 0:
                        length = i - start + 1
                        if length > 50:
                            fails.append(f"{rel}:{start}-{i}: FAIL 函数长度 {length} 行 > 50 行：{in_fn}")
                        in_fn = None

    # 3. hooks/ 与 scripts/ 注释级 FE-005 / 无裸 TODO 自检（不误报字符串夹具与正则）
    for tool_dir in TOOL_DIRS:
        sub_dir = root / tool_dir
        if not sub_dir.is_dir():
            continue
        for p in sorted(sub_dir.rglob("*")):
            if not p.is_file() or any(part in SKIP_DIRS for part in p.parts):
                continue
            if p.suffix not in COMMENT_SCAN_EXTS:
                continue
            _check_comments_file(root, p, p.read_text(encoding="utf-8"), fails)

    # 4. 零孤立文档检查（每个非入口 .md 至少被一个 README/INDEX/AGENTS/INTEGRATION 索引）
    index_corpus = "\n".join(
        p.read_text(encoding="utf-8")
        for p in root.rglob("*.md")
        if p.name in ("README.md", "INDEX.md", "AGENTS.md", "INTEGRATION.md")
    )
    for top in ("common", "frontend", "backend", "writing", "skills", "scripts"):
        for p in sorted((root / top).rglob("*.md")):
            if p.name == "README.md":
                continue
            rel = str(p.relative_to(root)).replace("\\", "/")
            if rel not in index_corpus and p.name not in index_corpus:
                fails.append(f"{rel}: FAIL 孤立文档（未被任何 README.md 或 INDEX.md 索引）")
    return fails


def main() -> int:
    fails = check_dogfood(ROOT)
    for f in fails:
        print(f)
    print(f"狗食原则自检（FE-005 / <=50行 / <=4参 / 100%路径基准）：FAIL {len(fails)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
