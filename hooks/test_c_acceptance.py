"""Real CMake/CTest and adapter acceptance for the C source profile."""
from pathlib import Path
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

FIXTURE = {
    "Buffer/buffer.h": "#pragma once\n#include <stdbool.h>\n#include <stddef.h>\nstruct buffer {\n    int *items;\n    size_t capacity;\n};\n\ntypedef void *(*resize_fn)(void *, size_t);\n\nbool reserve(struct buffer *b, size_t count, resize_fn resize);\n",
    "Buffer/reserve.c": "#include <stdint.h>\n#include \"buffer.h\"\n\nbool reserve(struct buffer *b, size_t count, resize_fn resize) {\n    if (count <= b->capacity) return true;\n    if (count > SIZE_MAX / sizeof(*b->items)) return false;\n#ifdef DIRECT_ASSIGN\n    b->items = resize(b->items, count * sizeof(*b->items));\n    if (!b->items) return false;\n#else\n    int *grown = resize(b->items, count * sizeof(*b->items));\n    if (!grown) return false;\n    b->items = grown;\n#endif\n    b->capacity = count;\n    return true;\n}\n\n",
    "Buffer/test_reserve.c": "#include <assert.h>\n#include <stdbool.h>\n#include <stdint.h>\n#include <stdio.h>\n#include <stdlib.h>\n\n#include \"buffer.h\"\n\nstatic unsigned calls;\nstatic void *fail_resize(void *ptr, size_t bytes) {\n    (void)ptr;\n    (void)bytes;\n    calls++;\n    return NULL;\n}\n\nint main(void) {\n    struct buffer b = {NULL, 0};\n    assert(reserve(&b, 0, fail_resize) && calls == 0);\n    assert(reserve(&b, 2, realloc));\n    b.items[0] = 41;\n    assert(reserve(&b, 5, realloc));\n    assert(b.capacity == 5 && b.items[0] == 41);\n    assert(reserve(&b, 3, fail_resize) && calls == 0);\n    assert(!reserve(&b, SIZE_MAX, fail_resize) && calls == 0);\n    int *original = b.items;\n    assert(!reserve(&b, 8, fail_resize) && calls == 1);\n    bool intact = b.items == original && b.capacity == 5 && original[0] == 41;\n    free(original);\n    printf(\"allocation failure preserves pointer, value and capacity: %s\\n\", intact ? \"yes\" : \"no\");\n    return intact ? 0 : 1;\n}\n",
    "Buffer/CMakeLists.txt": "cmake_minimum_required(VERSION 3.23)\nproject(Buffer LANGUAGES C)\nenable_testing()\nadd_library(buffer STATIC reserve.c)\ntarget_compile_features(buffer PRIVATE c_std_17)\ntarget_compile_options(buffer PRIVATE -Wall -Wextra -Werror -pedantic)\nadd_executable(buffer_cases test_reserve.c)\ntarget_link_libraries(buffer_cases PRIVATE buffer)\nadd_test(NAME buffer_reserve COMMAND buffer_cases)\n"
}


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
    with tempfile.TemporaryDirectory(prefix="c-hook-state-") as state:
        env = os.environ | {k: state for k in ("TEMP", "TMP", "TMPDIR")}
        context = {"cwd": str(root), "session_id": "c-" + uuid.uuid4().hex}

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

        for rule in (None, "backend/README.md", "backend/c/README.md"):
            args = ["python3", str(entry), "--load-rules", "engineering"] + ([rule] if rule else [])
            assert record(args).returncode == 0
        source = "Buffer/reserve.c"
        file = root / source
        body = file.read_text()
        cmd = ["python3", str(hooks / "c_verify.py"), "--root", str(root), "--project", "Buffer", source]
        pre = hook("PreToolUse", tool_name="Edit", tool_input={"file_path": source})
        assert pre.returncode == 0, pre.stderr
        file.write_text(body + "\n/* current source */\n")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": source})
        stop("missing C result", 2)
        wrong = [cmd[0], str(hooks / "cpp_verify.py"), *cmd[2:]]
        r = record(wrong)
        assert r.returncode and "no unique configured source" in r.stderr, r.stderr
        stop("C++ cannot verify C", 2)
        tools = Path(state) / "no cmake"
        tools.mkdir()
        (tools / "git").symlink_to(shutil.which("git"))
        r = record(cmd, env | {"PATH": str(tools)})
        assert r.returncode and "CMake or CTest is missing" in r.stderr, r.stderr
        stop("missing tools", 2)
        r = record(cmd)
        assert r.returncode == 0 and '"executed": 1' in r.stdout, (r.stdout, r.stderr)
        stop("fresh C test", 0)
        file.write_text("#define DIRECT_ASSIGN\n" + body)
        stop("past receipt is stale", 2)
        r = record(cmd)
        assert r.returncode and "ctest exit" in r.stderr, r.stderr
        stop("failed allocation preservation", 2)
        file.write_text(body + "\n/* restore correct behavior */\n")
        manifest = root / "Buffer/CMakeLists.txt"
        configured = manifest.read_text()
        manifest.write_text(configured.replace("add_test(NAME buffer_reserve COMMAND buffer_cases)", ""))
        r = record(cmd)
        assert r.returncode and "no CTest tests discovered" in r.stderr, r.stderr
        stop("no tests", 2)
        manifest.write_text(configured.replace("target_link_libraries(buffer_cases PRIVATE buffer)",
                                              "add_dependencies(buffer_cases buffer)"))
        test = root / "Buffer/test_reserve.c"
        test.write_text("int main(void) { return 0; }\n")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": "Buffer/test_reserve.c"})
        r = record([*cmd, "Buffer/test_reserve.c"])
        assert r.returncode and "no direct CTest executable or static link" in r.stderr, r.stderr
        stop("unrelated passing executable", 2)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="c synthetic project ") as tmp:
        acceptance(Path(tmp))
