"""Controlled in-process MSTest check for an explicitly authorised, disposable project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from xml.etree import ElementTree

def call(cmd, root):
    return subprocess.run(cmd, cwd=root, text=True, capture_output=True, timeout=120, check=True).stdout

def scoped(root, value, suffix):
    p = root / value
    if p.is_symlink() or not p.is_file() or not p.resolve().is_relative_to(root) or p.suffix.casefold() != suffix:
        raise ValueError(f'invalid {suffix} path')
    return p.resolve()

def fingerprint(root):
    h = hashlib.sha256()
    listing = subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'], cwd=root)
    for raw in sorted(set(listing.split(b'\0')) - {b''}):
        p = root / os.fsdecode(raw)
        h.update(raw+b'\0')
        if p.is_symlink():
            raise ValueError('symlink in verification inputs')
        if not p.exists():
            h.update(b'missing\0')
            continue
        if not p.is_file() or not p.resolve().is_relative_to(root) or p.stat().st_size > 10_000_000:
            raise ValueError('unverifiable workspace input')
        h.update(hashlib.sha256(p.read_bytes()).digest()+b'\0')
    return h.hexdigest()

def inspect(dotnet, root, path):
    props = 'TargetFramework,TargetFrameworks,IsTestProject,EnableMSTestRunner,OutputType,TargetPath'
    return json.loads(call([dotnet,'msbuild',str(path),'-nologo','-p:Configuration=Debug',
                            f'-getProperty:{props}','-getItem:Compile,ProjectReference'],root))

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    ap.add_argument('--owner', required=True)
    ap.add_argument('--suite', required=True)
    ap.add_argument('sources', nargs='+')
    args=ap.parse_args()
    root=Path(args.root).resolve()
    dotnet = shutil.which('dotnet')
    if not dotnet:
        raise ValueError('.NET SDK not found')
    if Path(call(['git','rev-parse','--show-toplevel'],root).strip()) != root:
        raise ValueError('expected Git root')
    if any((p/'global.json').exists() for p in [root,*root.parents]):
        raise ValueError('global.json runner selection not yet supported')
    owner=scoped(root,args.owner,'.csproj')
    suite=scoped(root,args.suite,'.csproj')
    sources={scoped(root,v,Path(v).suffix.lower()) for v in args.sources}
    if any(p.suffix.lower() != '.cs' and p not in (owner, suite) for p in sources):
        raise ValueError('unsupported changed file')
    current=fingerprint(root)
    # Evaluate imports only after the declared suite's dependency graph is restored.
    call([dotnet, 'restore', str(suite), '-p:Configuration=Debug'], root)
    o,t=(inspect(dotnet,root,p) for p in (owner,suite))
    op,tp=o['Properties'],t['Properties']
    if op['TargetFramework'] != tp['TargetFramework'] or tp['TargetFramework']!='net10.0' or op['TargetFrameworks'] or tp['TargetFrameworks']:
        raise ValueError('only one matching net10.0 target supported')
    if (tp['EnableMSTestRunner'].lower() != 'true' or tp['OutputType'].lower() != 'exe'
            or op['EnableMSTestRunner'].lower() == 'true' or op['IsTestProject'].lower() == 'true'):
        raise ValueError('only the in-process MSTest application with a non-test owner is supported')
    target = Path(tp['TargetPath'])
    if (not target.is_absolute() or target.suffix.lower() != '.dll'
            or target.resolve().parent != (suite.parent / 'bin' / 'Debug' / 'net10.0').resolve()):
        raise ValueError('unsupported test assembly output path')
    if {Path(item['FullPath']).resolve() for item in t['Items']['ProjectReference']} != {owner}:
        raise ValueError('suite does not uniquely reference owner')
    owner_compile = {Path(item['FullPath']).resolve() for item in o['Items']['Compile']}
    suite_compile = {Path(item['FullPath']).resolve() for item in t['Items']['Compile']}
    changed_cs = sources - {owner, suite}
    if not changed_cs <= (owner_compile ^ suite_compile):
        raise ValueError('source has no unique evaluated Compile membership in owner/test pair')
    with tempfile.TemporaryDirectory(prefix='dotnet-receipt-') as evidence:
        call([dotnet, 'build', str(suite), '--configuration', 'Debug', '--no-restore', '--no-incremental'], root)
        assembly = scoped(root, target, '.dll')
        call([dotnet, str(assembly), '--report-trx', '--report-trx-filename', 'executed.trx',
              '--results-directory', evidence], root)
        report=ElementTree.parse(Path(evidence)/'executed.trx')
        rows=report.findall('.//{*}UnitTestResult')
        counts=report.find('.//{*}Counters')
        if counts is None:
            raise ValueError('missing test counters')
        executed = int(counts.get('executed', '0'))
        passed = sum(row.get('outcome') == 'Passed' for row in rows)
        if (executed < 1 or passed != executed or int(counts.get('passed', '0')) != executed
                or int(counts.get('total', '0')) != executed):
            raise ValueError('suite is empty, incomplete, or not entirely passed')
    if fingerprint(root)!=current:
        raise ValueError('verification inputs changed while the suite ran')
    print('DOTNET-RECEIPT ' + json.dumps({'fingerprint':current,'owner':owner.relative_to(root).as_posix(),
                      'suite':suite.relative_to(root).as_posix(),'sources':sorted(p.relative_to(root).as_posix() for p in sources),
                      'executed':int(counts.get('executed'))},sort_keys=True))

if __name__=='__main__':
    try:
        main()
    except (ValueError,OSError,KeyError,subprocess.SubprocessError,ElementTree.ParseError) as exc:
        raise SystemExit(f'BLOCKED: {exc}') from None
