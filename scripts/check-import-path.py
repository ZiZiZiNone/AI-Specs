#!/usr/bin/env python3
"""用 TypeScript / Vue 的语法树校验业务源码里的字面量导入。

退出码：0 通过；1 导入不符合规范；2 未完成检查（目录、解析或工具错误）。
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

SKIP_DIRS = {".git", "node_modules", "dist", "build", "miniprogram_npm"}
SCAN_EXT = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs", ".vue")
SUFFIXES = (*SCAN_EXT, ".json", ".css", ".scss", ".less")


def raise_walk_error(error: OSError) -> None:
    raise error


def source_files(root: Path) -> list[str]:
    files = []
    for folder, dirs, names in os.walk(root, onerror=raise_walk_error):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        files.extend(
            (Path(folder) / name).relative_to(root).as_posix()
            for name in sorted(names) if name.endswith(SCAN_EXT)
        )
    return files


def syntax_specs(root: Path, files: list[str]) -> list[list[dict]]:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("缺少 Node.js，未完成导入检查")
    proc = subprocess.run(
        [node, str(Path(__file__).with_name("import-path-syntax.cjs"))],
        input=json.dumps({"root": str(root), "files": files, "tsc": shutil.which("tsc")}),
        capture_output=True, encoding="utf-8", check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "语法解析未成功完成")
    rows = json.loads(proc.stdout)
    if not isinstance(rows, list) or len(rows) != len(files):
        raise RuntimeError("语法解析未返回全部文件的结果")
    return rows


def violation(spec: str) -> str:
    if spec in (".", "..") or spec.startswith(("./", "../")):
        return f"相对导入 {spec}（须改 @/ 绝对路径）"
    if spec.startswith("@/") and not spec.endswith((*SUFFIXES, "/index")):
        return f"@/ 缺后缀 {spec}（须带文件后缀或 /index 结尾）"
    return ""


def scan_dir(target_dir: str, verbose: bool = False) -> tuple[int, list[dict]]:
    root = Path(target_dir).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(f"目标不是目录：{root}")
    files = source_files(root)
    if not files:
        return 0, []
    fails = []
    for rel, specs in zip(files, syntax_specs(root, files), strict=True):
        for entry in specs:
            spec, line = entry["spec"], entry["line"]
            reason = violation(spec)
            if reason:
                fails.append({"file": rel, "line": line, "spec": spec, "reason": reason})
            elif verbose and spec.startswith("@/"):
                print(f"{rel}:{line}: ok {spec}")
    return len(files), fails


def main() -> int:
    parser = argparse.ArgumentParser(description="检查业务源码导入路径")
    parser.add_argument("target")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        checked, fails = scan_dir(args.target, verbose=args.verbose and not args.json)
    except (OSError, RuntimeError, ValueError) as error:
        if args.json:
            print(json.dumps({"checked": 0, "failCount": 0, "fails": [],
                              "error": str(error)}, ensure_ascii=False))
        else:
            print(f"导入检查未完成：{error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"checked": checked, "failCount": len(fails), "fails": fails},
                         ensure_ascii=False, indent=2))
    else:
        print(f"共 {checked} 个文件：FAIL {len(fails)}")
        for finding in fails:
            print(f"{finding['file']}:{finding['line']}: FAIL {finding['reason']}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
