"""Fresh, dependency-free SwiftPM and Swift Testing acceptance on Linux."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from xml.etree import ElementTree

from verification_inputs import fingerprint


def command(args, cwd, env=None):
    result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True, timeout=150)
    if result.returncode:
        raise ValueError(f"{Path(args[0]).name} exited {result.returncode}: "
                         f"{(result.stderr + result.stdout)[-3200:]}")
    return result.stdout


def graph(swift, root, env):
    definition = json.loads(command([swift, "package", "dump-package"], root, env))
    if definition["dependencies"] or any(t["type"] not in {"regular", "test"} or
                                          any(t.get(key) for key in ("resources", "settings", "pluginUsages"))
                                          for t in definition["targets"]):
        raise ValueError("only dependency-free library and test targets with default settings are supported")
    described = json.loads(command([swift, "package", "describe", "--type", "json"], root, env))
    targets = described.get("targets", [])
    if not targets or any(t["module_type"] != "SwiftTarget" for t in targets):
        raise ValueError("unsupported SwiftPM target graph")
    return targets


def executed(xml):
    if not xml.is_file():
        raise ValueError("Swift Testing did not produce a fresh xUnit result")
    suites = ElementTree.parse(xml).getroot().findall("testsuite")
    rows = []
    for suite in suites:
        cases = suite.findall("testcase")
        if (int(suite.get("tests", "-1")) != len(cases)
                or any(int(suite.get(key, "-1")) != 0 for key in ("skipped", "failures", "errors"))):
            raise ValueError("incomplete, skipped, or failing Swift test results")
        rows.extend(cases)
    names = [f'{r.attrib["classname"]}.{r.attrib["name"]}' for r in rows]
    if not names or len(set(names)) != len(names) or any(r.find(key) is not None for r in rows
                                                        for key in ("skipped", "failure", "error")):
        raise ValueError("expected complete, unambiguous and nonempty test results")
    return set(names)


def check_events(path):
    if not path.is_file():
        raise ValueError("Swift Testing did not produce a fresh event stream")
    kinds = []
    for line in path.read_text().splitlines():
        record = json.loads(line)
        if record.get("version") != 0:
            raise ValueError("unsupported Swift Testing event stream version")
        if record["kind"] != "event":
            continue
        payload = record["payload"]
        kind = payload["kind"]
        if kind in {"issueRecorded", "testSkipped"} or payload.get("issue") is not None or any(
                m.get("symbol") == "passWithKnownIssue" for m in payload.get("messages", [])):
            raise ValueError("Swift Testing recorded an issue or skipped a test")
        kinds.append(kind)
    if kinds.count("runStarted") != 1 or kinds.count("runEnded") != 1:
        raise ValueError("Swift Testing event stream is incomplete")


def scope(root, changed, targets, tests):
    by_module = {item["c99name"] for item in targets if item["type"] == "test"}
    executed_modules = {name.split(".", 1)[0] for name in tests}
    if executed_modules != by_module:
        raise ValueError("each SwiftPM test target must have an executed suite")
    for file in changed:
        owners = [item for item in targets if file in
                  {(root / item["path"] / p).resolve() for p in item["sources"]}]
        if len(owners) != 1:
            raise ValueError("changed Swift file is outside a uniquely owned SwiftPM source set")
        owner, = owners
        if owner["type"] != "test" and not any(t["type"] == "test" and
                owner["name"] in t.get("target_dependencies", []) for t in targets):
            raise ValueError("no executed test target directly depends on the changed library")


def verify(root, changed, out):
    swift = shutil.which("swift")
    if not swift or not re.search(r"\bSwift version 6\.4\.4\s", command([swift, "--version"], root)):
        raise ValueError("expected Swift 6.4.4")
    env = os.environ | {"XDG_CACHE_HOME": str(out / "cache"), "XDG_CONFIG_HOME": str(out / "config"),
                        "CLANG_MODULE_CACHE_PATH": str(out / "cache" / "clang")}
    targets = graph(swift, root, env)
    # Version-pinned SwiftPM compatibility path; do not disable sandboxing or retry failed suites.
    base = [swift, "test", "--build-system", "native", "--scratch-path", str(out / "build"), "--jobs", "2"]
    listed = command([*base, "list"], root, env).splitlines()
    planned = {line.strip() for line in listed if line.strip()}
    events = out / "current.events"
    command([*base, "--event-stream-output-path", str(events), "--event-stream-version", "0",
             "--xunit-output", str(out / "full.xml")], root, env)
    check_events(events)
    actual = executed(out / "full-swift-testing.xml")
    if actual != planned or (out / "full.xml").exists():
        raise ValueError("discovery and executed suites differ, or XCTest is present")
    scope(root, changed, targets, actual)
    return len(actual)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("sources", nargs="+")
    args = parser.parse_args()
    root = args.root.resolve()
    if not sys.platform.startswith("linux") or Path(command(["git", "rev-parse", "--show-toplevel"], root).strip()) != root:
        raise ValueError("expected a Linux Git worktree root")
    for path in (args.project, *args.sources):
        if Path(path).is_absolute() or ".." in Path(path).parts or Path(path).as_posix() != path:
            raise ValueError("expected a canonical path in the Git worktree")
    sources = sorted(set(args.sources))
    with tempfile.TemporaryDirectory(prefix="swift-verify ") as temp:
        out = Path(temp).resolve()
        snapshot = out / "source"
        snapshot.mkdir()
        before = fingerprint(root, snapshot=snapshot)
        project = snapshot / args.project
        changed = [snapshot / p for p in sources]
        if (not (project / "Package.swift").is_file() or any(
                not p.is_file() or not p.is_relative_to(project) or p.suffix != ".swift" for p in changed)):
            raise ValueError("expected a SwiftPM project and its existing Swift inputs")
        if fingerprint(root, contents=snapshot) != before:
            raise ValueError("snapshot does not match the original sources")
        if (project / ".build").exists():
            raise ValueError("tracked SwiftPM build outputs are not supported; verify from source inputs")
        count = verify(project, changed, out)
        if fingerprint(root) != before or fingerprint(root, contents=snapshot) != before:
            raise ValueError("sources changed during verification")
    print("SWIFT-RECEIPT " + json.dumps({"project": args.project, "sources": sources,
                                        "executed": count, "fingerprint": before}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError, ElementTree.ParseError) as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
