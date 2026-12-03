# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp>=1.26,<2"]
# ///
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import urlopen

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

PUBLIC_ROOT = "https://raw.githubusercontent.com/ZiZiZiNone/AI-Specs/HEAD/"
SERVER = FastMCP("ai-specs")


def local_root(project: str | None) -> Path | None:
    workspace = Path(project).resolve() if project else Path.cwd()
    if not workspace.is_dir():
        raise ValueError("项目目录不存在")
    for folder in (workspace, *workspace.parents):
        candidate = folder / ".ai-spec"
        if (candidate / "README.md").is_file():
            return candidate.resolve()
    configured = os.environ.get("AI_SPEC_ROOT")
    if configured:
        candidate = Path(configured).resolve()
        if not (candidate / "README.md").is_file():
            raise ValueError("AI_SPEC_ROOT 中没有 README.md")
        return candidate
    for checkout in Path(__file__).resolve().parents:
        if (checkout / "README.md").is_file() and (checkout / "hooks" / "adapter.py").is_file():
            return checkout
    return None


@SERVER.tool(annotations=ToolAnnotations(readOnlyHint=True))
def read_spec(path: str = "README.md", project: str | None = None) -> dict[str, str]:
    """读取现行规范。先读 README.md，再按入口读取命中的相对 Markdown 路径。"""
    relative = PurePosixPath(path.replace("\\", "/"))
    if relative.is_absolute() or ".." in relative.parts or ":" in path or relative.suffix != ".md":
        raise ValueError("使用规范库内的相对 Markdown 路径")
    root = local_root(project)
    if root:
        target = (root / relative).resolve()
        if not target.is_relative_to(root) or target.suffix != ".md" or not target.is_file():
            raise ValueError(f"规范库内找不到 {relative}")
        return {"root": str(root), "path": relative.as_posix(), "text": target.read_text(encoding="utf-8-sig")}
    url = PUBLIC_ROOT + quote(relative.as_posix())
    try:
        with urlopen(url, timeout=10) as response:
            content = response.read().decode("utf-8-sig")
    except (URLError, UnicodeError) as error:
        raise ValueError(f"读取公开规范失败。可指定本地 AI_SPEC_ROOT。{error}") from error
    return {"root": PUBLIC_ROOT, "path": relative.as_posix(), "text": content}


if __name__ == "__main__":
    SERVER.run(transport="stdio")
