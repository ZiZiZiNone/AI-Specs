#!/usr/bin/env python3
"""AI-Specs v3.2 全栈统一质量门禁总入口（覆盖 Python / TS / Node / Vue 3 / React / 小程序 / Go / PHP / Java / Rust）。

用法：python3 scripts/check-all.py [<SPEC_ROOT>] [--stack STACK ...]
退出码：0 全部通过；1 任一项失败或缺少工具。
"""
import argparse
import os
import shlex
import shutil
import subprocess
import sys
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from pathlib import Path

STACK_TOOLS = {
    "python": (),
    "vue3": ("node", "tsc"),
    "miniprogram": ("node", "tsc"),
    "react": ("node", "tsc"),
    "typescript": ("node", "tsc"),
    "go": ("go", "gofmt"),
    "php": ("php",),
    "java": ("javac", "java"),
    "rust": ("rustc",),
}


def parse_args():
    parser = argparse.ArgumentParser(description="运行规范库参考工程的检查。")
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--stack", action="append", choices=STACK_TOOLS, help="只检查所选参考工程，可重复")
    return parser.parse_args()


def run_step(name: str, cmd: list[str], extra_env: dict[str, str] | None, root: Path) -> bool:
    print(f"\n=== [{name}] ===")
    print("$ " + " ".join(cmd))
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    try:
        res = subprocess.run(cmd, cwd=root, env=env)
    except OSError as error:
        print(f"=> {name}: FAIL ({error})")
        return False
    ok = res.returncode == 0
    print(f"=> {name}: {'PASS' if ok else f'FAIL (exit {res.returncode})'}")
    return ok


def main() -> int:
    args = parse_args()
    with ExitStack() as resources:
        return run_checks(args, resources)


def run_checks(args: argparse.Namespace, resources: ExitStack) -> int:
    root = args.root.resolve()
    selected = set(args.stack or STACK_TOOLS)
    missing = {
        stack: [tool for tool in STACK_TOOLS[stack] if not shutil.which(tool)]
        for stack in STACK_TOOLS if stack in selected
    }
    py = sys.executable
    loader = (root / "scripts/node-alias-loader.mjs").as_uri()
    cache_bin = ""
    if any(not missing.get(stack, True) for stack in ("java", "rust")):
        try:
            cache_bin = Path(resources.enter_context(TemporaryDirectory(prefix="ai-specs-bin-"))).as_posix()
        except OSError as error:
            print(f"无法创建 Java/Rust 编译输出目录：{error}", file=sys.stderr)
            return 1

    steps: list[tuple[str, list[str], dict[str, str] | None]] = [
        ("COM-011 v3 引用/断链/章节/行内引文严格校验", [py, str(root / "scripts/check-citations.py"), str(root), "--strict"], None),
        ("规范库结构与编号一致性校验", [py, str(root / "scripts/check-spec-integrity.py"), str(root)], None),
        ("规范库狗食自检 (FE-005/<=50L/<=4参/路径基准)", [py, str(root / "scripts/check-dogfood.py"), str(root)], None),
        ("门禁脚本自身单元测试", [py, str(root / "scripts/test-scripts.py")], None),
        ("通用低 Token Hooks 适配器测试", [py, str(root / "hooks/test_hooks.py")], None),
        ("Antigravity 原生 Hooks 适配器测试", [py, str(root / "hooks/test_antigravity.py")], None),
        ("COM-020 自我对抗性门禁实测 (100轮变异+真实CLI)", [py, str(root / "scripts/adversarial-fuzz.py"), "--iterations", "100"], None),
        ("写作规范示例与反 AI 味自检", [py, str(root / "scripts/check-writing.py"), str(root / "writing"), "--genre", "auto"], None),
        ("独立建议 Skill 库与三源兜底校验", [py, str(root / "scripts/check-skills.py"), str(root)], None),
        ("AI 七大罪代码门禁扫描 (backend 全部参考切片)", [py, str(root / "scripts/check-ai-sins.py"), str(root / "backend")], None),
        ("AI 七大罪代码门禁扫描 (frontend 全部参考切片)", [py, str(root / "scripts/check-ai-sins.py"), str(root / "frontend/frameworks")], None),
        ("AI 七大罪代码门禁扫描 (scripts)", [py, str(root / "scripts/check-ai-sins.py"), str(root / "scripts")], None),
        ("AI 七大罪代码门禁扫描 (hooks)", [py, str(root / "scripts/check-ai-sins.py"), str(root / "hooks")], None),
        ("AI 七大罪代码门禁扫描 (.agents/skills/ai-specs/scripts)", [py, str(root / "scripts/check-ai-sins.py"), str(root / ".agents/skills/ai-specs/scripts")], None),
        ("安全基线扫描 (scripts)", [py, str(root / "scripts/check-security-hygiene.py"), str(root / "scripts")], None),
        ("安全基线扫描 (hooks)", [py, str(root / "scripts/check-security-hygiene.py"), str(root / "hooks")], None),
        ("安全基线扫描 (.agents/skills/ai-specs/scripts)", [py, str(root / "scripts/check-security-hygiene.py"), str(root / ".agents/skills/ai-specs/scripts")], None),
        ("安全基线扫描 (backend 全部参考切片)", [py, str(root / "scripts/check-security-hygiene.py"), str(root / "backend")], None),
        ("安全基线扫描 (frontend 全部参考切片)", [py, str(root / "scripts/check-security-hygiene.py"), str(root / "frontend/frameworks")], None),
    ] if args.stack is None else []

    if "vue3" in selected:
        steps.append(("前端导入路径校验 (vue3/test)", [py, str(root / "scripts/check-import-path.py"), str(root / "frontend/frameworks/vue3/test")], None))

    if "miniprogram" in selected:
        steps.append(("前端导入路径校验 (miniprogram/test)", [py, str(root / "scripts/check-import-path.py"), str(root / "frontend/frameworks/miniprogram/test")], None))

    if "react" in selected:
        steps.append(("前端导入路径校验 (react/test)", [py, str(root / "scripts/check-import-path.py"), str(root / "frontend/frameworks/react/test")], None))

    if "python" in selected:
        steps.append(("Python 后端参考切片测试", [py, str(Path(__file__).with_name("check-python-reference.py")), str(root / "backend/python/test/tests")], None))

    tsc_bin = shutil.which("tsc")
    if tsc_bin:
        for stack, label, rel in [
            ("vue3", "TS 类型检查 (vue3/test)", "frontend/frameworks/vue3/test/tsconfig.json"),
            ("miniprogram", "TS 类型检查 (miniprogram/test)", "frontend/frameworks/miniprogram/test/tsconfig.json"),
            ("react", "TS 类型检查 (react/test)", "frontend/frameworks/react/test/tsconfig.json"),
            ("typescript", "TS 类型检查 (backend/typescript/test)", "backend/typescript/test/tsconfig.json"),
        ]:
            if stack in selected:
                steps.append((label, [tsc_bin, "-p", str(root / rel), "--noEmit"], None))

    node_bin = shutil.which("node")
    node_tests = [node_bin, "--test", "--test-reporter", Path(__file__).with_name("node-reference-reporter.mjs").as_uri()]
    if node_bin and "vue3" in selected:
        steps.append(("Vue 3 参考切片测试 (@/ loader)", [*node_tests, "--no-warnings", "--loader", loader, str(root / "frontend/frameworks/vue3/test/tests/vue3-slice.test.mjs")], {"AI_SPEC_ALIAS_ROOT": str(root / "frontend/frameworks/vue3/test/src")}))
    if node_bin and "miniprogram" in selected:
        steps.append(("小程序参考切片测试 (@/ loader)", [*node_tests, "--no-warnings", "--loader", loader, str(root / "frontend/frameworks/miniprogram/test/tests/miniprogram-slice.test.mjs")], {"AI_SPEC_ALIAS_ROOT": str(root / "frontend/frameworks/miniprogram/test/miniprogram")}))
    if node_bin and "react" in selected:
        steps.append(("React/Next.js 参考切片测试 (@/ loader)", [*node_tests, "--no-warnings", "--loader", loader, str(root / "frontend/frameworks/react/test/tests/react-slice.test.mjs")], {"AI_SPEC_ALIAS_ROOT": str(root / "frontend/frameworks/react/test/src")}))
    if node_bin and "typescript" in selected:
        steps.append(("Node/TS 后端参考切片测试", [*node_tests, str(root / "backend/typescript/test/tests/order.test.mjs")], None))

    bash = ["bash", "-c"]
    if os.name == "nt":
        candidates = []
        if git := shutil.which("git"):
            candidates.extend(parent / "bin/bash.exe" for parent in Path(git).resolve().parents)
        candidates.append(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe")
        if git_bash := next((cand for cand in candidates if cand.is_file()), None):
            bash = [str(git_bash), "-lc"]
    go_project = shlex.quote((root / "backend/go/test").as_posix())
    php_project = shlex.quote((root / "backend/php/test").as_posix())
    java_test = shlex.quote((root / "backend/java/test/OrderSliceTest.java").as_posix())
    rust_test = shlex.quote((root / "backend/rust/test/src/lib.rs").as_posix())
    rust_bin = shlex.quote(f"{cache_bin}/rust_order_test")
    java_cache = shlex.quote(cache_bin)
    if "go" in selected and not missing["go"]:
        steps.append(("Go 后端格式化/vet/竞态测试", [*bash, f'cd {go_project} && test -z "$(gofmt -l .)" && go vet ./... && go test -count=1 -race -v ./...'], None))
    if "php" in selected and not missing["php"]:
        steps.append(("PHP 后端语法与单元测试", [*bash, f"set -o pipefail && cd {php_project} && find src test -name '*.php' -print0 | xargs -0 -n1 php -l && php test/run.php"], None))
    if "java" in selected and not missing["java"]:
        steps.append(("Java 17+ 后端编译与单元测试", [*bash, f"javac -Xlint:all -Werror -d {java_cache} {java_test} && java -cp {java_cache} OrderSliceTest"], None))
    if "rust" in selected and not missing["rust"]:
        steps.append(("Rust 后端编译与单元测试", [*bash, f"rustc -D warnings --test {rust_test} -o {rust_bin} && {rust_bin}"], None))

    results = [(name, run_step(name, cmd, env, root)) for name, cmd, env in steps]
    blocked = {stack: tools for stack, tools in missing.items() if tools}
    for stack, tools in blocked.items():
        print(f"  [BLOCKED] {stack}: 缺少工具 {', '.join(tools)}")
    passed = sum(1 for _, ok in results if ok)
    failed = len(results) - passed
    print("\n================ 门禁汇总 ================")
    for name, ok in results:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"总计：{passed}/{len(results)} 通过，{failed} 失败，{len(blocked)} 栈阻塞")
    return 0 if not failed and not blocked else 1


if __name__ == "__main__":
    sys.exit(main())
