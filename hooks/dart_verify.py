"""Accept the complete package:test VM suite in a fresh offline Git snapshot."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urljoin, urlparse

from verification_inputs import fingerprint

DECLARATION = ".ai-specs-dart.json"
PROFILE = {"profile": "dart-vm-package-test"}


def command(args, cwd, env=None):
    result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True, timeout=120)
    if result.returncode:
        raise ValueError(f"{Path(args[0]).name} exited {result.returncode}: "
                         f"{(result.stderr + result.stdout)[-3600:]}")
    return result.stdout


def events(output, expected):
    rows = [json.loads(line) for line in output.splitlines() if line.strip()]
    def of(kind):
        return [row for row in rows if row["type"] == kind]
    start, = of("start")
    done, = of("done")
    total, = of("allSuites")
    suite_rows = [row["suite"] for row in of("suite")]
    suites = {row["id"]: row["path"] for row in suite_rows}
    if (start.get("protocolVersion") != "0.1.2" or start.get("runnerVersion") != "1.34.0"
            or done.get("success") is not True or of("error") or total["count"] != len(expected)
            or len(suites) != len(suite_rows) or sorted(suites.values()) != sorted(expected)
            or any(row.get("platform") != "vm" for row in suite_rows)):
        raise ValueError("expected the complete package:test VM suite for every declared test file")
    started = [row["test"] for row in of("testStart")]
    ended = of("testDone")
    owners = {row["id"]: row["suiteID"] for row in started}
    if (len(owners) != len(started) or sorted(owners) != sorted(row["testID"] for row in ended)
            or any(row.get("result") != "success" or row.get("skipped") is not False
                   or row.get("retried") is not False for row in ended)):
        raise ValueError("Dart tests must finish successfully without skipping or retrying")
    visible = [row for row in ended if row.get("hidden") is False]
    if not visible or {owners[row["testID"]] for row in visible} != set(suites):
        raise ValueError("expected real executed Dart tests in every test file")
    return len(visible)


def validate_config(project, cache):
    conf = project / ".dart_tool/package_config.json"
    packages = json.loads(conf.read_text())["packages"]
    roots = {}
    for pkg in packages:
        uri = urlparse(urljoin(conf.as_uri(), pkg["rootUri"]))
        if uri.scheme != "file" or uri.netloc:
            raise ValueError("expected local resolved Dart package inputs")
        folder = Path(unquote(uri.path)).resolve()
        hosted = (cache / "hosted/pub.dev").resolve()
        if folder != project and (folder.parent != hosted or not folder.is_dir()):
            raise ValueError("path, Git, workspace and Flutter SDK dependency profiles are unsupported")
        if (folder / "hook").exists():
            raise ValueError("Dart build-hook packages are outside this test profile")
        roots[pkg["name"]] = folder
    if roots.get("test") != (cache / "hosted/pub.dev/test-1.34.0").resolve():
        raise ValueError("expected the locked package:test 1.34.0 from the offline cache")


def verify(project, changed, out):
    if (any((project / name).exists() for name in ("dart_test.yaml", "pubspec_overrides.yaml", ".dart_tool"))
            or not (project / "pubspec.yaml").is_file() or not (project / "pubspec.lock").is_file()):
        raise ValueError("expected a standalone locked Dart package without test or dependency overrides")
    lock = (project / "pubspec.lock").read_text()
    sources = re.findall(r"(?m)^    source: ([a-z]+)$", lock)
    urls = re.findall(r'(?m)^      url: "([^"]+)"$', lock)
    if not sources or set(sources) != {"hosted"} or len(sources) != len(urls) or set(urls) != {"https://pub.dev"}:
        raise ValueError("expected only packages locked to hosted pub.dev artifacts")
    tests = {p.relative_to(project).as_posix() for p in (project / "test").rglob("*_test.dart") if p.is_file()}
    if (not tests or any(not p.is_file() or not p.is_relative_to(project) or
                        p.relative_to(project).parts[0] not in {"lib", "test"} or p.suffix != ".dart"
                        for p in changed)):
        raise ValueError("Dart inputs must be in lib/ or test/, with a nonempty VM suite")
    dart = shutil.which("dart")
    cache = Path(os.environ.get("PUB_CACHE", str(Path.home() / ".pub-cache"))).resolve()
    home = out / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in {"PUB_HOSTED_URL", "DART_VM_OPTIONS"}}
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home), PUB_CACHE=str(cache), DART_SUPPRESS_ANALYTICS="true")
    if not dart or not re.search(r"\bDart SDK version: 3\.14\.4 \(stable\)",
                                 command([dart, "--version"], project, env)):
        raise ValueError("expected Dart SDK 3.14.4")
    try:
        command([dart, "pub", "get", "--offline", "--enforce-lockfile"], project, env)
    except ValueError as exc:
        raise ValueError(f"offline dependency preparation failed: {exc}") from exc
    validate_config(project, cache)
    report = command([dart, "run", "--offline", "test:test", "--platform", "vm", "--reporter", "json", "test"],
                     project, env)
    return events(report, tests)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--project", required=True)
    parser.add_argument("sources", nargs="+")
    args = parser.parse_args()
    root = args.root.resolve()
    if not sys.platform.startswith("linux") or Path(command(["git", "rev-parse", "--show-toplevel"], root).strip()) != root:
        raise ValueError("expected a Linux Git worktree root")
    for value in (args.project, *args.sources):
        path = Path(value)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != value:
            raise ValueError("expected canonical paths relative to the Git root")
    marker = root / args.project / DECLARATION
    original = command(["git", "show", "HEAD:" + marker.relative_to(root).as_posix()], root)
    if marker.is_symlink() or marker.read_text() != original or json.loads(original) != PROFILE:
        raise ValueError("expected the committed Dart test profile")
    sources = sorted(set(args.sources))
    with tempfile.TemporaryDirectory(prefix="dart-verify ") as temp:
        out = Path(temp).resolve()
        snapshot = out / "source"
        snapshot.mkdir()
        before = fingerprint(root, snapshot=snapshot)
        if fingerprint(root, contents=snapshot) != before:
            raise ValueError("snapshot does not match original inputs")
        count = verify(snapshot / args.project, [snapshot / p for p in sources], out)
        if fingerprint(root) != before or fingerprint(root, contents=snapshot) != before:
            raise ValueError("sources changed during Dart verification")
    print("DART-RECEIPT " + json.dumps({"project": args.project, "sources": sources,
                                       "executed": count, "fingerprint": before}))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
