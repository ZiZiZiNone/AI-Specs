"""Optional real CMake/CTest and adapter acceptance for synthetic projects."""
from pathlib import Path
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

FIXTURE = {'Catalog/CMakeLists.txt': 'cmake_minimum_required(VERSION 3.23)\n'
                           'project(Catalog LANGUAGES CXX)\n'
                           'enable_testing()\n'
                           'add_executable(catalog catalog.cpp)\n'
                           'add_test(NAME Catalog COMMAND catalog)\n',
 'Catalog/catalog.cpp': 'int main() { return 0; }\n',
 'Orders/CMakeLists.txt': 'cmake_minimum_required(VERSION 3.23)\n'
                          'project(Orders LANGUAGES CXX)\n'
                          'option(ENABLE_ORDER_TESTS "Build order behavior suites" ON)\n'
                          'option(DISABLE_PRICE_TEST "Temporarily disable the price test" OFF)\n'
                          'add_library(orders STATIC order.cpp)\n'
                          'target_sources(orders PUBLIC FILE_SET HEADERS BASE_DIRS . FILES '
                          'order.hpp)\n'
                          'target_compile_features(orders PUBLIC cxx_std_20)\n'
                          'if(ENABLE_ORDER_TESTS)\n'
                          '  enable_testing()\n'
                          '  add_executable(price orders_test.cpp)\n'
                          '  add_executable(empty empty_test.cpp)\n'
                          '  target_link_libraries(price PRIVATE orders)\n'
                          '  target_link_libraries(empty PRIVATE orders)\n'
                          '  add_test(NAME Price COMMAND price)\n'
                          '  add_test(NAME Empty COMMAND empty)\n'
                          '  if(DISABLE_PRICE_TEST)\n'
                          '    set_tests_properties(Price PROPERTIES DISABLED TRUE)\n'
                          '  endif()\n'
                          'endif()\n',
 'Orders/empty_test.cpp': '#include "order.hpp"\nint main() { return total(0) == 0 ? 0 : 1; }\n',
 'Orders/order.cpp': '#include "order.hpp"\n'
                     'int total(int quantity) { return quantity * unit_price; }\n',
 'Orders/order.hpp': '#pragma once\n'
                     'inline constexpr int unit_price = 3;\n'
                     'int total(int quantity);\n',
 'Orders/orders_test.cpp': '#include "order.hpp"\nint main() { return total(2) == 6 ? 0 : 1; }\n'}


def acceptance(root):
    hooks = Path(__file__).resolve().parent
    entry = hooks / "adapter.py"
    for path, value in FIXTURE.items():
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(value)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@invalid",
                    "commit", "-qm", "fixture baseline"], cwd=root, check=True)
    with tempfile.TemporaryDirectory(prefix="cpp-hook-state-") as state:
        env = os.environ | {k: state for k in ("TEMP", "TMP", "TMPDIR")}
        context = {"cwd": str(root), "session_id": "cpp-" + uuid.uuid4().hex}

        def hook(event, **kw):
            return subprocess.run([sys.executable, str(entry), "--event", event], cwd=root, env=env,
                                  input=json.dumps(context | {"hook_event_name": event} | kw),
                                  text=True, capture_output=True)

        def record(args, environment=None):
            command = shlex.join(args)
            if args[1:3] == [str(entry), "--load-rules"]:
                command = f'python3 "{entry}" ' + shlex.join(args[2:])
            arguments = {"command": command, "workdir": str(root)}
            before = hook("PreToolUse", tool_name="Bash", tool_input=arguments)
            assert before.returncode == 0, (before.stdout, before.stderr)
            r = subprocess.run([sys.executable, *args[1:]], cwd=root,
                               env=environment or env, text=True, capture_output=True)
            h = hook("PostToolUse", tool_name="Bash", tool_input=arguments,
                     tool_response={"exit_code": r.returncode, "stdout": r.stdout + r.stderr})
            assert h.returncode == 0, (h.stdout, h.stderr)
            return r

        def stop(label, code):
            r = hook("Stop")
            print(label, r.returncode, r.stderr.strip(), flush=True)
            assert r.returncode == code, (label, r.stderr)

        sys.path.insert(0, str(hooks))
        import engineering
        python_scope = engineering.scope_for(root, ("worker.py",))
        assert "backend/cpp/README.md" not in engineering.route_files(python_scope)
        assert engineering.scope_for(root, ("Catalog/CMakeLists.txt",)) == {}
        for rule in (None, "backend/README.md", "backend/cpp/README.md"):
            assert record(["python3", str(entry), "--load-rules", "engineering"] + ([rule] if rule else [])).returncode == 0

        header = "Orders/order.hpp"
        path = root / header
        cmd = ["python3", str(hooks / "cpp_verify.py"), "--root", str(root), "--project", "Orders", header]
        original = path.read_text()
        pre = hook("PreToolUse", tool_name="Edit", tool_input={"file_path": header})
        assert pre.returncode == 0, pre.stderr
        path.write_text(original + "\n// changed header\n")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": header})
        stop("missing tests", 2)
        unrelated = [*cmd[:5], "Catalog", "Catalog/catalog.cpp"]
        r = record(unrelated)
        assert r.returncode == 0 and "CPP-RECEIPT" in r.stdout, (r.stdout, r.stderr)
        stop("unrelated passing suite", 2)
        no_cmake = Path(state) / "no cmake"
        no_cmake.mkdir()
        (no_cmake / "git").symlink_to(shutil.which("git"))
        r = record(cmd, env | {"PATH": str(no_cmake)})
        assert r.returncode != 0 and "CMake or CTest is missing" in r.stderr, r.stderr
        stop("missing tool", 2)
        r = record(cmd)
        assert r.returncode == 0 and '"executed": 2' in r.stdout, (r.stdout, r.stderr)
        stop("fresh build and both cases", 0)
        path.write_text(original.replace("unit_price = 3", "unit_price = 4"))
        stop("stale result", 2)
        r = record(cmd)
        assert r.returncode != 0 and "ctest exit" in r.stderr, r.stderr
        stop("broken business result", 2)
        path.write_text(original + "\n// restored behavior\n")
        manifest = root / "Orders/CMakeLists.txt"
        body = manifest.read_text()
        for old, new, expected in (
            ('price test" OFF', 'price test" ON', "test disabled"),
            ('behavior suites" ON', 'behavior suites" OFF', "no CTest tests discovered"),
            ("add_test(NAME Price COMMAND price)", "add_test(NAME Price COMMAND price)\n  set_tests_properties(Price PROPERTIES PASS_REGULAR_EXPRESSION tolerated)", "test disabled"),
        ):
            manifest.write_text(body.replace(old, new))
            r = record(cmd)
            assert r.returncode != 0 and expected in r.stderr, r.stderr
            stop(expected, 2)
        source = root / "Orders/ignored.cpp"
        source.write_text("// listed but not compiled\n")
        manifest.write_text(body + "\ntarget_sources(orders PRIVATE ignored.cpp)\n"
                            "set_source_files_properties(ignored.cpp PROPERTIES HEADER_FILE_ONLY TRUE)\n")
        not_compiled = record([*cmd, "Orders/ignored.cpp"])
        assert not_compiled.returncode != 0 and "no unique configured" in not_compiled.stderr
        source.unlink()
        manifest.write_text(body)
        r = record(cmd)
        assert r.returncode == 0, r.stderr
        stop("restored fresh result", 0)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cpp synthetic project ") as tmp:
        acceptance(Path(tmp))
