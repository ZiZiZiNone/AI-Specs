"""Restricted CMake/CTest proof for trusted, network-independent C or C++ projects."""
import argparse
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET

from verification_inputs import fingerprint


def command(args, root):
    result = subprocess.run(args, cwd=root, check=False, text=True, capture_output=True, timeout=120)
    if result.returncode:
        raise ValueError(f"{Path(args[0]).name} exit {result.returncode}: {(result.stderr or result.stdout)[-2500:]}")
    return result.stdout

def owns_source(project, target, path, language="CXX"):
    if language == "C" and path.suffix != ".c":
        return False
    for source in target.get("sources", []):
        if source.get("isGenerated") or (project / source["path"]).resolve() != path:
            continue
        if language == "CXX" and path.suffix.lower() in {".hpp", ".hh", ".hxx"}:
            return True
        index = source.get("compileGroupIndex")
        groups = target.get("compileGroups", [])
        return type(index) is int and 0 <= index < len(groups) and groups[index].get("language") == language
    return False


def validate(root, build, paths, language="CXX"):
    cmake, ctest = shutil.which("cmake"), shutil.which("ctest")
    if not cmake or not ctest:
        raise ValueError("CMake or CTest is missing")
    if not (root/"CMakeLists.txt").is_file():
        raise ValueError("CMake root not found")
    sources={(root/p).resolve() for p in paths}
    if any(not p.is_file() or not p.is_relative_to(root) for p in sources):
        raise ValueError("missing or external changed source")
    query=build/".cmake/api/v1/query"
    query.mkdir(parents=True)
    (query/"codemodel-v2").touch()
    command([cmake,"-S",str(root),"-B",str(build),"-G","Unix Makefiles","-DCMAKE_BUILD_TYPE=Debug"],root)
    command([cmake,"--build",str(build),"--parallel","2"],root)
    reply=build/".cmake/api/v1/reply"
    indices=list(reply.glob("codemodel-v2-*.json"))
    if len(indices)!=1:
        raise ValueError("ambiguous codemodel")
    model=json.loads(indices[0].read_text())
    configurations=model["configurations"]
    if len(configurations)!=1 or configurations[0]["name"]!="Debug" or Path(model["paths"]["source"]).resolve()!=root:
        raise ValueError("unsupported codemodel configuration")
    graph={t["id"]:json.loads((reply/t["jsonFile"]).read_text()) for t in configurations[0]["targets"]}
    touched=set()
    for path in sources:
        owning = {tid for tid, target in graph.items() if owns_source(root, target, path, language)}
        if len(owning)!=1:
            raise ValueError("no unique configured source/header owner")
        touched.update(owning)
    tests=json.loads(command([ctest,"--test-dir",str(build),"--show-only=json-v1"],root))["tests"]
    if not tests:
        raise ValueError("no CTest tests discovered")
    expected=set()
    exercised=set()
    for test in tests:
        name,args=test["name"],test.get("command",[])
        props={x["name"]:x["value"] for x in test.get("properties",[])}
        if name in expected or any(k in props for k in ("DISABLED","WILL_FAIL","SKIP_RETURN_CODE","SKIP_REGULAR_EXPRESSION","PASS_REGULAR_EXPRESSION")):
            raise ValueError("test disabled, inverted, skippable, or ambiguous")
        if not args:
            raise ValueError("missing test executable")
        cmd=Path(args[0]).resolve()
        owners=[tid for tid,target in graph.items() if target["type"]=="EXECUTABLE" and cmd in
                {(build/a["path"]).resolve() for a in target.get("artifacts",[])}]
        if len(owners)!=1 or not cmd.is_relative_to(build):
            raise ValueError("test does not directly run a configured executable")
        expected.add(name)
        owner=owners[0]
        exercised.add(owner)
        executable=graph[owner]
        link_dir=(build/executable["paths"]["build"]).resolve()
        tokens={token for fragment in executable.get("link",{}).get("commandFragments",[])
                if fragment.get("role")=="libraries" for token in shlex.split(fragment["fragment"])}
        linked={(link_dir/token).resolve() for token in tokens if not token.startswith("-")}
        for tid,target in graph.items():
            if (target["type"]=="STATIC_LIBRARY" and
                    linked & {(build/a["path"]).resolve() for a in target.get("artifacts",[])}):
                exercised.add(tid)
    if not touched<=exercised:
        raise ValueError("no direct CTest executable or static link covers an affected target")
    report=build/"fresh.xml"
    command([ctest,"--test-dir",str(build),"--output-on-failure","--no-tests=error","--output-junit",str(report)],root)
    rows=ET.parse(report).findall(".//testcase")
    if (len(rows)!=len(expected) or {n.get("name") for n in rows}!=expected or
            any(n.get("status")!="run" or n.find("skipped") is not None or n.find("failure") is not None for n in rows)):
        raise ValueError("JUnit does not report all discovered tests actually passed")
    return len(expected)


def main(language="CXX"):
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
            raise ValueError("expected a relative path in canonical form")
    project = Path(args.project)
    sources = sorted(set(args.sources))
    scoped = [Path(p).relative_to(project) for p in sources]
    with tempfile.TemporaryDirectory(prefix="cpp-acceptance ") as temp:
        workspace = Path(temp) / "source"
        workspace.mkdir()
        before = fingerprint(root, snapshot=workspace)
        if before != fingerprint(root, contents=workspace):
            raise ValueError("inputs changed during snapshot")
        executed = validate(workspace / project, Path(temp) / "build", scoped, language)
        if fingerprint(root) != before or fingerprint(root, contents=workspace) != before:
            raise ValueError("source changed during the run")
    prefix = "C" if language == "C" else "CPP"
    print(f"{prefix}-RECEIPT " + json.dumps({"project": args.project, "sources": sources,
                                       "executed": executed, "fingerprint": before}))


def run(language="CXX"):
    try:
        main(language)
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError, ET.ParseError) as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None


if __name__ == "__main__":
    run()
