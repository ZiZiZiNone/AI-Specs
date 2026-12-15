"""Resolve engineering checks and rule routes from the same project scope."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

JS_PROJECT_MARKERS = ("package.json", "project.config.json")
JS_CONFIG_MARKERS = ("tsconfig.json",)
MARKERS = {
    "go": ("go.mod",),
    "php": ("composer.json", "phpunit.xml", "phpunit.xml.dist"),
    "python": ("pyproject.toml", "requirements.txt", "setup.cfg", "setup.py"),
    "rust": ("Cargo.toml",),
    "java": ("pom.xml", "build.gradle", "build.gradle.kts"),
    "javascript": JS_PROJECT_MARKERS + JS_CONFIG_MARKERS,
}
SUFFIXES = {
    ".go": "go", ".php": "php", ".py": "python", ".rs": "rust", ".java": "java",
    **dict.fromkeys((".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".vue",
                    ".html", ".css", ".wxml", ".wxss", ".wxs"), "javascript"),
}
PHP_RUNNERS = ("test/run.php", "tests/run.php")
JS_ROUTES = (
    ({"vue", "nuxt"}, "frontend/frameworks/vue3"),
    ({"react", "next"}, "frontend/frameworks/react"),
    ({"miniprogram-api-typings"}, "frontend/frameworks/miniprogram"),
    ({"fastify", "@nestjs/core", "express"}, "backend/typescript"),
)
LABELS = {
    "php": "PHP", "python": "Python", "go": "Go", "java": "Java",
    "rust": "Rust", "javascript": "JS/TS",
}


def language(path: Path) -> str | None:
    return SUFFIXES.get(path.suffix.lower()) or next(
        (name for name, markers in MARKERS.items() if path.name in markers), None,
    )


def nearest(folder: Path, root: Path, names: tuple[str, ...]) -> Path | None:
    for candidate in (folder, *folder.parents):
        if not candidate.is_relative_to(root):
            break
        for name in names:
            marker = candidate / name
            if marker.is_file() and marker.resolve().is_relative_to(candidate):
                return candidate
    return None


@dataclass(frozen=True)
class Project:
    language: str
    root: Path

    def receipt(self, category: str) -> str:
        return f"{category}:{self.language}:{self.root}"

    def routes(self) -> tuple[str, ...]:
        if self.language != "javascript":
            return (f"backend/{self.language}",)
        package = self.root / "package.json"
        try:
            meta = json.loads(package.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            meta = {}
        deps = set()
        if isinstance(meta, dict):
            for section in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                if isinstance(entries := meta.get(section), dict):
                    deps.update(entries)
        if (self.root / "project.config.json").is_file():
            deps.add("miniprogram-api-typings")
        return tuple(route for keys, route in JS_ROUTES if keys & deps)


def project_for(name: str, folder: Path, root: Path) -> Project:
    if name == "javascript":
        # Compiler configs often live inside one package, rather than owning a test suite.
        boundary = nearest(folder, root, JS_PROJECT_MARKERS) or nearest(folder, root, JS_CONFIG_MARKERS)
    else:
        boundary = nearest(folder, root, MARKERS[name])
    if boundary is None and name == "php":
        boundary = nearest(folder, root, PHP_RUNNERS)
    return Project(name, boundary or root)


def projects_for(root: Path, paths: tuple[str, ...]) -> tuple[Project, ...]:
    projects = {}
    for value in paths:
        path = (root / value).resolve()
        if (name := language(path)) and path.is_relative_to(root):
            projects[project_for(name, path.parent, root)] = None
    return tuple(projects)


def hinted_projects(folder: Path) -> tuple[Project, ...]:
    return tuple(Project(name, folder) for name, markers in MARKERS.items()
                 if nearest(folder, folder, markers) is not None)


def route_files(projects: tuple[Project, ...]) -> tuple[str, ...]:
    stacks = tuple(dict.fromkeys(route for project in projects for route in project.routes()))
    roots = dict.fromkeys(stack.split("/", 1)[0] for stack in stacks)
    files = [*(f"{root}/README.md" for root in roots), *(f"{stack}/README.md" for stack in stacks)]
    if any(project.language == "php" for project in projects):
        files.extend(("backend/php/style.md", "backend/php/testing.md"))
    return tuple(dict.fromkeys(files))


def selectable_files() -> tuple[str, ...]:
    roots = ("backend/README.md", "frontend/README.md")
    stacks = [*(f"backend/{name}" for name in MARKERS if name != "javascript"),
              *(route for _, route in JS_ROUTES)]
    return (*roots, *(f"{stack}/README.md" for stack in stacks),
            "backend/php/style.md", "backend/php/testing.md")
