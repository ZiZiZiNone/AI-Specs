"""Fresh evidence for a committed, standalone Ruby/Minitest project profile."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from verification_inputs import fingerprint

DECLARATION = ".ai-specs-ruby.json"
PROFILE = {"profile": "ruby-minitest-lib-test"}
DRIVER = r"""
# Run the fixed, project-declared Minitest layout and record discovery and results.
require "json"
gem "minitest", "5.25.4"
require "minitest"

class AISpecsMinitestEvidence < Minitest::AbstractReporter
  def initialize(path)
    @path = path
    @rows = []
    @mutex = Thread::Mutex.new
  end

  def start
    @planned = Minitest::Runnable.runnables.flat_map do |suite|
      suite.runnable_methods.map { |name| [suite.name, name] }
    end
  end

  def record(result)
    @mutex.synchronize do
      @rows << [[result.klass, result.name], result.passed?, !!result.skipped?, result.assertions]
    end
  end

  def report
    loaded = $LOADED_FEATURES.map { |entry| File.expand_path(entry) }
    File.open(@path, "wx") { |f| f.write(JSON.generate(planned: @planned, rows: @rows, loaded: loaded)) }
  end
end

module Minitest
  def self.plugin_ai_specs_evidence_init(_options)
    reporter << AISpecsMinitestEvidence.new(ENV.fetch("AI_SPECS_RUBY_EVIDENCE"))
  end
end

Minitest.extensions << "ai_specs_evidence"
require "minitest/autorun"
Dir.glob("test/**/*_test.rb").sort.each { |path| require File.expand_path(path) }
"""


def command(args, cwd, env=None):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=120, env=env)
    if result.returncode:
        raise ValueError(f"{Path(args[0]).name} exited {result.returncode}: "
                         f"{(result.stderr + result.stdout)[-3200:]}")
    return result.stdout


def evidence(row, required):
    planned = [tuple(name) for name in row["planned"]]
    runs = row["rows"]
    actual = [tuple(item[0]) for item in runs]
    if (not planned or len(planned) != len(set(planned)) or sorted(planned) != sorted(actual)
            or any(passed is not True or skipped is not False or type(count) is not int
                   or count < 1 for _, passed, skipped, count in runs)):
        raise ValueError("expected all discovered Minitest cases to run assertions and pass without skips")
    if not {str(p) for p in required} <= set(row["loaded"]):
        raise ValueError("the executed Minitest suite did not load every changed Ruby input and declared test file")
    return len(actual)


def verify(project, changed, out):
    if any((not p.is_file() and not p.is_dir()) or p.is_symlink()
           for directory in (project / "lib", project / "test") for p in directory.rglob("*")):
        raise ValueError("expected regular files in Ruby source and test directories")
    if any(p.name in {DECLARATION, "Gemfile", "gems.rb"}
           for directory in (project / "lib", project / "test") for p in directory.rglob("*")):
        raise ValueError("nested Ruby projects need independent verification")
    libs = {p for p in (project / "lib").rglob("*.rb") if p.is_file()}
    tests = {p for p in (project / "test").rglob("*_test.rb") if p.is_file()}
    helpers = {p for p in (project / "test").rglob("*.rb") if p.is_file()} - tests
    if (not libs or not tests or not set(changed) <= libs | tests | helpers
            or any((project / name).exists() for name in ("Gemfile", "gems.rb", ".bundle"))):
        raise ValueError("only standalone Ruby lib/ and test/**/*_test.rb are covered")
    ruby = shutil.which("ruby")
    report = out / "current.json"
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("RUBY", "GEM_", "BUNDLE_", "MT_")) and k != "SEED"}
    env.update(MT_NO_PLUGINS="1", AI_SPECS_RUBY_EVIDENCE=str(report))
    if not ruby or not re.match(r"ruby 3\.4\.13\s", command([ruby, "--version"], project, env)):
        raise ValueError("expected Ruby 3.4.13 with bundled Minitest 5.25.4")
    command([ruby, "-Ilib", "-e", DRIVER], project, env)
    if not report.is_file():
        raise ValueError("Minitest did not finish and produce a fresh report")
    return evidence(json.loads(report.read_text()), set(changed) | tests)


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
    actual_project = root / args.project
    marker = actual_project / DECLARATION
    old = command(["git", "show", "HEAD:" + marker.relative_to(root).as_posix()], root)
    if marker.is_symlink() or marker.read_text() != old or json.loads(old) != PROFILE:
        raise ValueError("expected the committed Ruby test profile")
    sources = sorted(set(args.sources))
    with tempfile.TemporaryDirectory(prefix="ruby-verify ") as temp:
        out = Path(temp).resolve()
        snapshot = out / "source"
        snapshot.mkdir()
        before = fingerprint(root, snapshot=snapshot)
        project = snapshot / args.project
        changed = [snapshot / p for p in sources]
        if fingerprint(root, contents=snapshot) != before:
            raise ValueError("snapshot does not match original inputs")
        count = verify(project, changed, out)
        if fingerprint(root) != before or fingerprint(root, contents=snapshot) != before:
            raise ValueError("sources changed during Ruby verification")
    print("RUBY-RECEIPT " + json.dumps({"project": args.project, "sources": sources,
                                       "executed": count, "fingerprint": before}))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
