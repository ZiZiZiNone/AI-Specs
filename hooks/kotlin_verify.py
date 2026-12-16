"""Verify the opted-in, direct Kotlin/JVM JUnit 4 profile."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from verification_inputs import fingerprint

DECLARATION = ".ai-specs-kotlin.json"
PROFILE = {"profile": "jvm-junit4-kotlinc"}
BUNDLED = {
    "kotlin-stdlib.jar": "8836ccffd3585fadda9901244b20d42901d2f3cd581058d8434e2ffabcf3a3e7",
    "kotlinx-coroutines-core-jvm.jar": "9860906a1937490bf5f3b06d2f0e10ef451e65b95b269f22daf68a3d1f5065c5",
}
LIBRARIES = {
    "junit-4.13.2.jar": "8e495b634469d64fb8acfa3495a065cbacc8a0fff55ce1e31007be4c16dc57d3",
    "hamcrest-core-1.3.jar": "66fdef91e9739348df7a096aa384a5685f4e875584cce89386a7a47251c4d8e9",
}


def call(command, cwd):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise ValueError(f"{Path(command[0]).name} exited {result.returncode}: "
                         f"{(result.stderr + result.stdout)[-3200:]}")
    return result.stdout + result.stderr


def toolchain(workspace):
    compiler, java = shutil.which("kotlinc"), shutil.which("java")
    if not compiler or not java:
        raise ValueError("kotlinc or java is missing")
    if not re.search(r"\bkotlinc-jvm 2\.2\.20\s", call([compiler, "-version"], workspace)):
        raise ValueError("expected kotlinc-jvm 2.2.20")
    if not re.search(r'version "21[."]', call([java, "-version"], workspace)):
        raise ValueError("expected Java 21")
    libdir = Path(compiler).resolve().parent.parent / "lib"
    external = os.environ.get("AI_SPECS_KOTLIN_LIBS")
    if not external or not Path(external).is_absolute():
        raise ValueError("set AI_SPECS_KOTLIN_LIBS to the absolute path of the pinned JUnit libraries")
    libraries = []
    for folder, pins in ((libdir, BUNDLED), (Path(external), LIBRARIES)):
        for name, digest in pins.items():
            source = folder / name
            if not source.is_file():
                raise ValueError(f"missing {name}")
            data = source.read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"mismatched {name}")
            local = workspace / name
            local.write_bytes(data)
            libraries.append(local)
    return compiler, java, os.pathsep.join(map(str, libraries))


def admitted(root, project):
    declaration = project / DECLARATION
    if declaration.is_symlink() or not declaration.is_file():
        return False
    name = declaration.relative_to(root).as_posix()
    committed = subprocess.check_output(["git", "show", "HEAD:" + name], cwd=root, stderr=subprocess.DEVNULL)
    return declaration.read_bytes() == committed and json.loads(committed) == PROFILE


def source_sets(project, changed):
    source = project / "src"
    main_dir, test_dir = source / "main/kotlin", source / "test/kotlin"
    main, tests = [sorted(folder.rglob("*.kt")) for folder in (main_dir, test_dir)]
    if not main or not tests or not set(changed) <= set(main + tests):
        raise ValueError("both Kotlin source sets must exist and include all changed files")
    if (any(p.suffix.lower() in {".java", ".kts"} for p in source.rglob("*"))
            or any(p.is_file() and not p.is_relative_to(main_dir) and not p.is_relative_to(test_dir)
                   for p in source.rglob("*"))):
        raise ValueError("mixed, custom, or resource-dependent source layout is not supported")
    return main, tests


def class_names(path):
    with ZipFile(path) as jar:
        return {n for n in jar.namelist() if n.endswith(".class")}


def verify(project, changed, out):
    main, tests = source_sets(project, changed)
    compiler, java, cp = toolchain(out)
    production, test, runner = (out / f"{name}.jar" for name in ("main", "test", "runner"))
    call([compiler, *map(str, main), "-classpath", cp, "-d", str(production)], project)
    call([compiler, *map(str, tests), "-classpath", f"{production}:{cp}", "-d", str(test)], project)
    helper = Path(__file__).with_name("KotlinDirectSuite.kt")
    call([compiler, str(helper), "-classpath", cp, "-d", str(runner)], project)
    prod_classes, test_classes, runner_classes = map(class_names, (production, test, runner))
    if prod_classes & test_classes or (prod_classes | test_classes) & runner_classes:
        raise ValueError("duplicate compiled classes would shadow real project tests")
    result = call([java, "-cp", f"{runner}:{production}:{test}:{cp}", "KotlinDirectSuiteKt", str(test)], project)
    return executed_tests(result)


def executed_tests(result):
    lines = re.findall(r"(?m)^JUNIT-EVIDENCE ([1-9][0-9]*) 0 0 expected=\1 assumptions=0$", result)
    if len(lines) != 1:
        raise ValueError("no complete, fresh, unfiltered JUnit result")
    return int(lines[0])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("sources", nargs="+")
    args = parser.parse_args()
    root = args.root.resolve()
    if not sys.platform.startswith("linux") or Path(call(["git", "rev-parse", "--show-toplevel"], root).strip()) != root:
        raise ValueError("expected a Linux Git worktree root")
    for p in (args.project, *args.sources):
        if Path(p).is_absolute() or ".." in Path(p).parts or Path(p).as_posix() != p:
            raise ValueError("expected a canonical path in the Git worktree")
    project = (root / args.project).resolve()
    if not project.is_relative_to(root) or not admitted(root, project):
        raise ValueError("expected an unchanged, committed direct Kotlin test declaration")
    sources = sorted(set(args.sources))
    with tempfile.TemporaryDirectory(prefix="kotlin-verify ") as temp:
        output = Path(temp).resolve()
        snapshot = output / "source"
        snapshot.mkdir()
        before = fingerprint(root, snapshot=snapshot)
        if fingerprint(root, contents=snapshot) != before or not admitted(root, project):
            raise ValueError("snapshot or declaration changed during preparation")
        executed = verify(snapshot / args.project, [snapshot / p for p in sources], output)
        if fingerprint(root) != before or fingerprint(root, contents=snapshot) != before:
            raise ValueError("source changed during the run")
    print("KOTLIN-RECEIPT " + json.dumps({"project": args.project, "sources": sources,
                                         "executed": executed, "fingerprint": before}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
