"""Fingerprint the Git worktree inputs used by scoped verification."""
import hashlib
import os
import subprocess


def fingerprint(root, snapshot=None, *, contents=None):
    h = hashlib.sha256()
    listing = subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'], cwd=root)
    source = root if contents is None else contents
    for raw in sorted(set(listing.split(b'\0')) - {b''}):
        p = source / os.fsdecode(raw)
        h.update(raw+b'\0')
        if p.is_symlink():
            raise ValueError('symlink in verification inputs')
        if not p.exists():
            h.update(b'missing\0')
            continue
        if not p.is_file() or not p.resolve().is_relative_to(source) or p.stat().st_size > 10_000_000:
            raise ValueError('unverifiable workspace input')
        data = p.read_bytes()
        if snapshot is not None:
            target = snapshot / os.fsdecode(raw)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(p.stat().st_mode & 0o777)
        h.update(f"{p.stat().st_mode & 0o111}:".encode() + hashlib.sha256(data).digest() + b'\0')
    return h.hexdigest()
