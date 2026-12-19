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
import tempfile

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


def project_boundary(path: Path) -> Path:
    stop = {Path(path.anchor), Path.home().resolve(), Path(tempfile.gettempdir()).resolve()}
    parents = []
    for parent in (path, *path.parents):
        if parent in stop:
            break
        parents.append(parent)
    for parent in parents:
        if (parent / ".git").exists():
            return parent
    for parent in parents:
        if (parent / "package.json").is_file():
            return parent
    return path


def host_tool(name: str, scope: Path) -> Path | None:
    for entry in os.get_exec_path():
        if not Path(entry).is_absolute():
            continue
        candidate = shutil.which(name, path=entry)
        if not candidate:
            continue
        command = Path(candidate)
        resolved = command.resolve()
        if not command.is_relative_to(scope) and not resolved.is_relative_to(scope):
            return resolved
    return None


def parser_files(scope: Path, needs_vue: bool) -> tuple[Path, Path, Path | None]:
    node = host_tool("node", scope)
    if node is None:
        raise RuntimeError("缺少工作区外的 Node.js，未完成导入检查")
    tsc = host_tool("tsc", scope)
    if tsc is None:
        raise RuntimeError("缺少工作区外的 npm TypeScript 工具链")
    bin_dir = tsc.parent
    candidates = (bin_dir.parent, bin_dir / "node_modules" / "typescript", bin_dir.parent / "typescript")
    for package in candidates:
        ts_api = (package / "lib" / "typescript.js").resolve()
        if ts_api.is_relative_to(scope) or not ts_api.is_file():
            continue
        vue_api = (package.parent / "@vue" / "compiler-sfc" / "dist" / "compiler-sfc.cjs.js").resolve()
        if needs_vue and (vue_api.is_relative_to(scope) or not vue_api.is_file()):
            raise RuntimeError("缺少与宿主 TypeScript 同一安装位置的 Vue SFC 编译器")
        return node, ts_api, vue_api if needs_vue else None
    raise RuntimeError("未在工作区外的 tsc 安装位置找到 TypeScript 解析器")


def syntax_specs(root: Path, files: list[str], scope: Path) -> list[list[dict]]:
    node, ts_api, vue_api = parser_files(scope, any(name.endswith(".vue") for name in files))
    script = Path(__file__).resolve().with_name("import-path-syntax.cjs")
    request = {"root": str(root), "files": files, "typescript": str(ts_api),
               "vue": str(vue_api) if vue_api else None}
    env = {name: value for name, value in os.environ.items()
           if name not in {"NODE_OPTIONS", "NODE_PATH"}}
    try:
        proc = subprocess.run([str(node), str(script)], input=json.dumps(request),
                              cwd=script.parent, env=env, timeout=30,
                              capture_output=True, encoding="utf-8", check=False)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("导入语法检查超时，未完成") from error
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


def scan_paths(root: Path, files: list[str], scope: Path, verbose: bool = False) -> list[dict]:
    if not files:
        return []
    fails = []
    for rel, specs in zip(files, syntax_specs(root, files, scope), strict=True):
        for entry in specs:
            spec, line = entry["spec"], entry["line"]
            reason = violation(spec)
            if reason:
                fails.append({"file": rel, "line": line, "spec": spec, "reason": reason})
            elif verbose and spec.startswith("@/"):
                print(f"{rel}:{line}: ok {spec}")
    return fails


def scan_file(file: Path, workspace: Path | None = None) -> list[dict]:
    if not file.name.endswith(SCAN_EXT):
        return []
    file = file.absolute()
    scope = project_boundary(file.parent.resolve())
    if workspace is not None:
        workspace = workspace.resolve()
        if scope.is_relative_to(workspace):
            scope = workspace
    return scan_paths(file.parent, [file.name], scope)


def scan_dir(target_dir: str, verbose: bool = False) -> tuple[int, list[dict]]:
    root = Path(target_dir).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(f"目标不是目录：{root}")
    files = source_files(root)
    return len(files), scan_paths(root, files, project_boundary(root), verbose)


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
