"""Run genuine Maven behavior tests against the hook entry, in disposable projects."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

ENTRY = Path(__file__).resolve().with_name("adapter.py")
TEST_POM = """<project><modelVersion>4.0.0</modelVersion>
<groupId>example</groupId><artifactId>{name}</artifactId><version>1</version>
<properties><maven.compiler.source>17</maven.compiler.source>
<maven.compiler.target>17</maven.compiler.target></properties>
<dependencies><dependency><groupId>junit</groupId><artifactId>junit</artifactId>
<version>4.13.2</version><scope>test</scope></dependency></dependencies>
<build><plugins><plugin><groupId>org.apache.maven.plugins</groupId>
<artifactId>maven-surefire-plugin</artifactId><version>3.5.4</version></plugin></plugins></build>
</project>
"""
CLASS = "package demo; public final class Order { public static int quantity() { return %d; } }"
ORDER_TEST = """package demo;
import org.junit.Test;
import static org.junit.Assert.assertEquals;
public class OrderTest { @Test public void retainsQuantity() { assertEquals(3, Order.quantity()); } }
"""
LABEL_TEST = """package demo;
import org.junit.Test;
import static org.junit.Assert.assertEquals;
public class LabelTest { @Test public void rendersLabel() { assertEquals("Order", String.join("", "Or", "der")); } }
"""


def write(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def acceptance(root):
    write(root, "pom.xml", """<project><modelVersion>4.0.0</modelVersion><groupId>example</groupId>
<artifactId>root</artifactId><version>1</version><packaging>pom</packaging>
<modules><module>orders</module><module>labels</module></modules></project>""")
    for name in ("orders", "labels"):
        write(root / name, "pom.xml", TEST_POM.format(name=name))
        write(root / name, "src/test/java/demo/LabelTest.java", LABEL_TEST)
    change = write(root / "orders", "src/main/java/demo/Order.java", CLASS % 2)
    write(root / "orders", "src/test/java/demo/OrderTest.java", ORDER_TEST)
    for cmd in (("init", "-q"), ("add", "."), ("-c", "user.name=Fixture", "-c",
                "user.email=fixture@example.invalid", "commit", "-qm", "case")):
        subprocess.run(("git", *cmd), cwd=root, check=True)
    tmp = root / ".git" / "hook-scratch"
    tmp.mkdir()
    env = dict(os.environ, TMPDIR=str(tmp), TMP=str(tmp), TEMP=str(tmp))
    ctx = {"cwd": str(root), "session_id": "maven-" + uuid.uuid4().hex}
    maven = shutil.which("mvn") or shutil.which("mvn.cmd")
    assert maven

    def call(cwd, command, **kw):
        return subprocess.run(command, cwd=cwd, env=env, encoding="utf-8", capture_output=True, **kw)

    def hook(event, **kw):
        return call(root, (sys.executable, str(ENTRY), "--event", event),
                    input=json.dumps(ctx | {"hook_event_name": event} | kw))

    def observe(cwd, args, command):
        tool_input = {"command": command, "workdir": str(cwd)}
        before = hook("PreToolUse", tool_name="Bash", tool_input=tool_input)
        assert before.returncode == 0, before.stderr
        r = call(cwd, args)
        hook("PostToolUse", tool_name="Bash", tool_input=tool_input,
             tool_response={"exit_code": r.returncode, "stdout": r.stdout, "stderr": r.stderr})
        return r

    for path in ("", "backend/README.md", "backend/java/README.md"):
        args = ["--load-rules", "engineering", *([path] if path else [])]
        got = observe(root, [sys.executable, str(ENTRY), *args], f'python3 "{ENTRY}" ' + " ".join(args))
        assert got.returncode == 0, got.stderr
        if path:
            assert f"--- {path} ---" in got.stdout, got.stdout
    before = hook("PreToolUse", tool_name="Edit", tool_input={"file_path": str(change)})
    assert before.returncode == 0, before.stderr

    def edit(quantity):
        # Force a real compile without relying on filesystem timestamp precision.
        shutil.rmtree(root / "orders" / "target", ignore_errors=True)
        change.write_text(CLASS % quantity, encoding="utf-8")
        hook("PostToolUse", tool_name="Write", tool_input={"file_path": str(change)})

    def test(cwd, *options):
        args = ("-B", "-ntp", "test", *options)
        result = observe(cwd, [maven, *args], "mvn " + " ".join(args))
        return result.returncode, result.stdout + result.stderr

    edit(0)
    status, out = test(root, "-pl", "labels")
    assert status == 0 and "Tests run: 1, Failures: 0" in out, out
    reactor = hook("Stop").returncode
    # Keep the previously recognized form to demonstrate the regression in the old gate.
    selected = observe(root / "orders", [maven, "test", "-Dtest=LabelTest"], "mvn test -Dtest=LabelTest")
    assert selected.returncode == 0 and "Tests run: 1, Failures: 0" in selected.stdout, selected.stdout
    partial = hook("Stop").returncode
    status, out = test(root / "orders")
    assert status != 0 and "expected:<3> but was:<0>" in out, out
    failed = hook("Stop").returncode
    edit(3)
    status, out = test(root / "orders")
    assert status == 0 and "Tests run: 2, Failures: 0" in out, out
    complete = hook("Stop").returncode
    result = (reactor, partial, failed, complete)
    print("unrelated module / narrow suite / failed suite / complete suite:", result)
    assert result == (2, 2, 2, 0)


if __name__ == "__main__":
    if not (shutil.which("mvn") or shutil.which("mvn.cmd")):
        sys.exit("BLOCKED: Maven is required for the Java acceptance test.")
    with tempfile.TemporaryDirectory(prefix="maven-scope-") as work:
        acceptance(Path(work).resolve())
