"""Scoped, offline Kotlin/JVM Gradle acceptance for a trusted Git project."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from xml.etree import ElementTree

from verification_inputs import fingerprint


def call(command, cwd):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=180, check=False)
    if result.returncode:
        raise ValueError(f"{Path(command[0]).name} exited {result.returncode}: "
                         f"{(result.stderr or result.stdout)[-3200:]}")
    return result.stdout


def executed_tests(report):
    rows = []
    for file in sorted(report.glob("TEST-*.xml")):
        suite = ElementTree.parse(file).getroot()
        cases = suite.findall("testcase")
        if (suite.tag != "testsuite" or int(suite.get("tests", "-1")) != len(cases)
                or any(int(suite.get(key, "-1")) != 0 for key in ("skipped", "failures", "errors"))):
            raise ValueError("incomplete, skipped, or failing Gradle test result")
        rows.extend(cases)
    if not rows or any(row.find(key) is not None for row in rows for key in ("skipped", "failure", "error")):
        raise ValueError("expected a complete nonempty Gradle test result")
    return len(rows)


def verify(project, changed, gradle):
    init = Path(__file__).with_name("kotlin_test.init.gradle").resolve()
    call([gradle, "--offline", "--no-daemon", "--console=plain", "--no-build-cache",
          "--no-configuration-cache", "--rerun-tasks", "--init-script", str(init), ":test"], project)
    build = project / "build"
    source_record = build / "ai-specs-kotlin-sources.json"
    if not source_record.is_file():
        raise ValueError("Gradle test task did not execute or produced no scope record")
    sources = {Path(p) for p in json.loads(source_record.read_text())}
    if not set(changed) <= sources:
        raise ValueError("changed Kotlin file is not in the main or test source set")
    return executed_tests(build / "ai-specs-test-xml")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("sources", nargs="+")
    args = parser.parse_args()
    root = args.root.resolve()
    gradle = shutil.which("gradle")
    if not gradle:
        raise ValueError("Gradle executable is missing")
    if not sys.platform.startswith("linux") or Path(call(["git", "rev-parse", "--show-toplevel"], root).strip()) != root:
        raise ValueError("expected a Linux Git worktree root")
    for p in (args.project, *args.sources):
        if Path(p).is_absolute() or ".." in Path(p).parts or Path(p).as_posix() != p:
            raise ValueError("expected a canonical path in the Git worktree")
    sources = sorted(set(args.sources))
    with tempfile.TemporaryDirectory(prefix="kotlin-verify ") as temp:
        copy = Path(temp).resolve()
        before = fingerprint(root, snapshot=copy)
        if fingerprint(root, contents=copy) != before:
            raise ValueError("snapshot does not match the source inputs")
        project = copy / args.project
        build = project / "build"
        if not (project / "build.gradle.kts").is_file() or build.exists():
            raise ValueError("expected build.gradle.kts and no pre-existing build outputs")
        changed = [(copy / p).resolve() for p in sources]
        if any(not p.is_file() or not p.is_relative_to(project) or p.suffix != ".kt" for p in changed):
            raise ValueError("expected existing Kotlin files in the selected project")
        executed = verify(project, changed, gradle)
        if fingerprint(root) != before or fingerprint(root, contents=copy) != before:
            raise ValueError("source changed during the run")
    print("KOTLIN-RECEIPT " + json.dumps({"project": args.project, "sources": sources,
                                         "executed": executed, "fingerprint": before}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, OSError, ElementTree.ParseError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
