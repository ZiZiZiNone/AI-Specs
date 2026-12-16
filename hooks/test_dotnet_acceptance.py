"""Optional external Hook acceptance using a synthetic .NET 10 / VSTest project."""
from pathlib import Path
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid

FIXTURE = {'.ai-specs-checks.json': '{"dotnet":{"Orders/Orders.csproj":"Orders.Tests/Orders.Tests.csproj"}}\n', '.gitignore': 'bin/\nobj/\nTestResults/\n', 'Catalog.Tests/Catalog.Tests.csproj': '<Project Sdk="Microsoft.NET.Sdk">\n<PropertyGroup><TargetFramework>net10.0</TargetFramework><IsTestProject>true</IsTestProject></PropertyGroup>\n<ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk" Version="18.0.1"/><PackageReference Include="MSTest.TestAdapter" Version="4.0.2"/><PackageReference Include="MSTest.TestFramework" Version="4.0.2"/></ItemGroup>\n\n</Project>\n', 'Orders.Tests/Orders.Tests.csproj': '<Project Sdk="Microsoft.NET.Sdk">\n<PropertyGroup><TargetFramework>net10.0</TargetFramework><IsTestProject>true</IsTestProject></PropertyGroup>\n<ItemGroup><PackageReference Include="Microsoft.NET.Test.Sdk" Version="18.0.1"/><PackageReference Include="MSTest.TestAdapter" Version="4.0.2"/><PackageReference Include="MSTest.TestFramework" Version="4.0.2"/></ItemGroup>\n<ItemGroup><ProjectReference Include="../Orders/Orders.csproj"/></ItemGroup>\n</Project>\n', 'Orders.Tests/Tests.cs': 'using Microsoft.VisualStudio.TestTools.UnitTesting;\n[TestClass] public class OrderTests {\n [TestMethod] public void UsesQuantity() => Assert.AreEqual(6,Order.Total(2));\n [TestMethod] public void Empty() => Assert.AreEqual(0,Order.Total(0));\n}\n', 'Orders/Order.cs': 'public static class Order { public static int Total(int n) => n * 3; }\n', 'Orders/Orders.csproj': '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>\n'}


def acceptance(root):
    repo = Path(__file__).resolve().parents[1]
    for name, body in FIXTURE.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@invalid",
                    "commit", "-qm", "fixture baseline"], cwd=root, check=True)
    entry=Path(repo)/'hooks/adapter.py'; verify=Path(repo)/'hooks/dotnet_verify.py'
    p=root/'Orders/Order.cs'; original=p.read_text()
    test=root/'Orders.Tests/Tests.cs'; test_original=test.read_text()
    manifest=root/'.ai-specs-checks.json'; manifest_original=manifest.read_text()
    with tempfile.TemporaryDirectory(prefix='dn-hook-') as state:
        env=os.environ | dict(TEMP=state,TMP=state,TMPDIR=state)
        ctx={'cwd':str(root),'session_id':'net-'+uuid.uuid4().hex}
        def hook(event,**kw):
            return subprocess.run([sys.executable,str(entry),'--event',event],cwd=root,
                input=json.dumps(ctx|{'hook_event_name':event}|kw),
                text=True,capture_output=True,env=env)
        def record(args, environment=None):
            r=subprocess.run(args,cwd=root,capture_output=True,text=True,env=environment or env)
            command=shlex.join(args)
            h=hook('PostToolUse',tool_name='Bash',tool_input={'command':command,'workdir':str(root)},
                   tool_response={'exit_code':r.returncode,'stdout':r.stdout+r.stderr})
            assert h.returncode==0,(h.stderr,h.stdout)
            return r
        def stop(n, expected):
            r=hook('Stop')
            print(n,r.returncode,r.stderr.strip(),flush=True)
            assert r.returncode==expected,(n,r.stderr)
        def load_rules():
            for rule in (None,'backend/README.md','backend/dotnet/README.md'):
                args=['python3',str(entry),'--load-rules','engineering']+([rule] if rule else [])
                r=record(args)
                assert r.returncode==0,(r.stdout,r.stderr)
        load_rules()
        path='Orders/Order.cs'
        args=['python3',str(verify),'--root',str(root),'--owner','Orders/Orders.csproj','--suite','Orders.Tests/Orders.Tests.csproj',path]
        try:
            r=hook('PreToolUse',tool_name='Edit',tool_input={'file_path':path})
            assert r.returncode==0, r.stderr
            p.write_text(original+'\n// tracked change\n')
            hook('PostToolUse',tool_name='Write',tool_input={'file_path':path})
            stop('no evidence',2)
            raw=record(['dotnet','test','Orders.Tests/Orders.Tests.csproj'])
            assert raw.returncode==0,(raw.stdout,raw.stderr)
            stop('raw test',2)
            wrong=args.copy();wrong[7]='Catalog.Tests/Catalog.Tests.csproj'
            r=record(wrong); assert r.returncode!=0 and 'does not uniquely' in r.stderr,r.stderr
            stop('unrelated',2)
            r=record(args, env|{'PATH':'/usr/bin:/bin'})
            assert r.returncode!=0 and '.NET SDK not found' in r.stderr,r.stderr
            stop('missing sdk',2)
            r=record(args)
            assert r.returncode==0 and 'DOTNET-RECEIPT' in r.stdout,(r.stdout,r.stderr)
            stop('verified',0)
            p.write_text(original.replace('* 3','* 4'))
            stop('changed since receipt',2)
            r=record(args); assert r.returncode!=0,r.stdout
            stop('business failure',2)
            p.write_text(original)
            ctx['session_id']='net-'+uuid.uuid4().hex
            load_rules()
            assert hook('PreToolUse',tool_name='Edit',tool_input={'file_path':'Orders.Tests/Tests.cs'}).returncode==0
            test.write_text(test_original+'\n// independent test change\n')
            hook('PostToolUse',tool_name='Write',tool_input={'file_path':'Orders.Tests/Tests.cs'})
            suite_args=args[:-1]+['Orders.Tests/Tests.cs']
            stop('test-only without pair evidence',2)
            r=record(suite_args)
            assert r.returncode==0,(r.stdout,r.stderr)
            stop('test-only accepted',0)
            test.write_text(test_original+'\n// paired test change\n')
            hook('PostToolUse',tool_name='Write',tool_input={'file_path':'Orders.Tests/Tests.cs'})
            p.write_text(original+'\n// paired change\n')
            hook('PostToolUse',tool_name='Write',tool_input={'file_path':path})
            r=record(suite_args)
            assert r.returncode==0,(r.stdout,r.stderr)
            stop('incomplete pair rejected',2)
            manifest.write_text(manifest_original+'\n')
            stop('changed declaration rejected',2)
            manifest.write_text(manifest_original)
            stop("restored declaration still requires fresh evidence",2)
            full=args+['Orders.Tests/Tests.cs']
            r=record(full)
            assert r.returncode==0,(r.stdout,r.stderr)
            stop('complete pair accepted',0)
            test.write_text(test_original.replace('[TestMethod] public void Empty()', '[TestMethod, Ignore] public void Empty()'))
            hook('PostToolUse',tool_name='Write',tool_input={'file_path':'Orders.Tests/Tests.cs'})
            r=record(suite_args)
            assert r.returncode!=0 and 'incomplete' in r.stderr,(r.stdout,r.stderr)
            stop('skipped test rejected',2)
        finally:
            p.write_text(original)
            test.write_text(test_original)
            manifest.write_text(manifest_original)


if __name__ == "__main__":
    if not shutil.which("dotnet"):
        sys.exit("BLOCKED: .NET SDK is required for external acceptance")
    with tempfile.TemporaryDirectory(prefix="dotnet hook fixture ") as directory:
        acceptance(Path(directory))
