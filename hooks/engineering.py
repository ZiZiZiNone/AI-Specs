"""Resolve engineering checks and rule routes from the same project scope."""
from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

CHECKS_DECLARATION = ".ai-specs-checks.json"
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
CPP_SUFFIXES = (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx")
JS_SCRIPT_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs", ".vue")
SUFFIXES = {
    ".kt": "kotlin", ".rb": "ruby", ".dart": "dart", ".zig": "zig",
    ".go": "go", ".php": "php", ".py": "python", ".rs": "rust", ".java": "java", ".cs": "dotnet", ".csproj": "dotnet",
    **dict.fromkeys(CPP_SUFFIXES, "cpp"),
    **dict.fromkeys((*JS_SCRIPT_SUFFIXES, ".html", ".css", ".wxml", ".wxss", ".wxs"), "javascript"),
}
PHP_RUNNERS = ("test/run.php", "tests/run.php")
VUE = "frontend/frameworks/vue3"
REACT = "frontend/frameworks/react"
MINIPROGRAM = "frontend/frameworks/miniprogram"
MOBILE = "frontend/frameworks/mobile-cross-platform"
TYPESCRIPT_BACKEND = "backend/typescript"
FLUTTER_DEP_RE = re.compile(r"(?m)^[ \t]+flutter[ \t]*:")
JS_FILE_ROUTES = {
    ".vue": VUE, ".wxml": MINIPROGRAM, ".wxss": MINIPROGRAM, ".wxs": MINIPROGRAM,
    ".sql": TYPESCRIPT_BACKEND,
}
JSX_SOURCE_ROUTES = {"vue": VUE, "react": REACT}
JSX_PRAGMA = re.compile(r"\A\s*/\*\*\s*@jsxImportSource[ \t]+(vue|react)\s*\*/")
JS_ROUTES = (
    ({"vue", "nuxt"}, VUE),
    ({"react", "next"}, REACT),
    ({"miniprogram-api-typings"}, MINIPROGRAM),
    ({"react-native", "expo"}, MOBILE),
    ({"fastify", "@nestjs/core", "express"}, TYPESCRIPT_BACKEND),
)
LABELS = {
    "php": "PHP", "python": "Python", "go": "Go", "java": "Java",
    "rust": "Rust", "javascript": "JS/TS", "dotnet": "C#/.NET", "cpp": "C++", "c": "C", "swift": "Swift", "kotlin": "Kotlin/JVM", "ruby": "Ruby", "dart": "Dart", "zig": "Zig",
}


def language(path: Path) -> str | None:
    if path.suffix == ".swift" and path.name != "Package.swift":
        return "swift"
    if path.suffix == ".c":
        return "c"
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

    def routes(self, paths: tuple[Path, ...] = ()) -> tuple[str, ...]:
        if self.language == "dart" and _is_flutter_dir(self.root):
            return (MOBILE,)
        if self.language != "javascript":
            return (f"backend/{self.language}",)
        evidence = tuple(file_route(path) for path in paths)
        if evidence and all(evidence):
            return tuple(dict.fromkeys(route for route in evidence if route))
        # A package can host more than one framework. Without stronger evidence,
        # keep the supported candidates instead of pretending one was identified.
        return tuple(dict.fromkeys((*(route for route in evidence if route), *self.js_candidates())))

    def js_candidates(self) -> tuple[str, ...]:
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


def file_route(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if known := JS_FILE_ROUTES.get(suffix):
        return known
    if suffix in {".jsx", ".tsx"}:
        try:
            with path.open(encoding="utf-8-sig") as file:
                prefix = file.read(4096)
        except (OSError, UnicodeError):
            return None
        if pragma := JSX_PRAGMA.match(prefix):
            return JSX_SOURCE_ROUTES[pragma[1]]
    return None


def project_boundary(name: str, folder: Path, root: Path) -> Path | None:
    if name == "kotlin":
        return nearest(folder, root, (".ai-specs-kotlin.json", "build.gradle.kts", "build.gradle"))
    if name == "zig":
        return nearest(folder, root, (".ai-specs-zig.json", "build.zig", "build.zig.zon"))
    if name == "dart":
        return nearest(folder, root, ("pubspec.yaml",))
    if name == "ruby":
        return nearest(folder, root, (".ai-specs-ruby.json", "Gemfile", "gems.rb"))
    if name == "swift":
        return nearest(folder, root, ("Package.swift",))
    if name in {"c", "cpp"}:
        return nearest(folder, root, ("CMakeLists.txt",))
    if name == "javascript":
        # Compiler configs often live inside one package, rather than owning a test suite.
        boundary = nearest(folder, root, JS_PROJECT_MARKERS) or nearest(folder, root, JS_CONFIG_MARKERS)
    else:
        boundary = nearest(folder, root, MARKERS[name])
    if boundary is None and name == "php":
        boundary = nearest(folder, root, PHP_RUNNERS)
    return boundary


def project_for(name: str, folder: Path, root: Path) -> Project:
    return Project(name, project_boundary(name, folder, root) or root)


def migration_owner(folder: Path, root: Path) -> Project | None:
    owners = []
    for name in MARKERS:
        boundary = project_boundary(name, folder, root)
        if boundary is None:
            continue
        project = Project(name, boundary)
        if name != "javascript" or TYPESCRIPT_BACKEND in project.js_candidates():
            owners.append(project)
    if not owners:
        return None
    depth = max(len(project.root.parts) for project in owners)
    nearest_owners = [project for project in owners if len(project.root.parts) == depth]
    return nearest_owners[0] if len(nearest_owners) == 1 else None


def dotnet_project(path: Path, root: Path) -> Project:
    """Passive candidate only. Compile membership is checked by the verifier."""
    if path.suffix.casefold() == ".csproj" and path.is_file():
        return Project("dotnet", path)
    if path.is_file():
        for folder in (path.parent, *path.parent.parents):
            if not folder.is_relative_to(root):
                break
            try:
                candidates = [p for p in folder.iterdir()
                              if p.suffix.casefold() == ".csproj" and p.is_file() and not p.is_symlink()]
            except OSError:
                return Project("dotnet", root)
            if candidates:
                return Project("dotnet", candidates[0] if len(candidates) == 1 else root)
    return Project("dotnet", root)


def owner_for(path: Path, root: Path) -> Project | None:
    if not path.is_relative_to(root):
        return None
    if name := language(path):
        if name == "dotnet":
            return dotnet_project(path, root)
        return project_for(name, path.parent, root)
    if path.suffix.lower() == ".sql":
        return migration_owner(path.parent, root)
    return None


def scope_for(root: Path, paths: tuple[str, ...]) -> dict[Project, tuple[Path, ...]]:
    projects: dict[Project, list[Path]] = {}
    for value in paths:
        path = (root / value).resolve()
        if project := owner_for(path, root):
            projects.setdefault(project, []).append(path)
    return {project: tuple(files) for project, files in projects.items()}


def projects_for(root: Path, paths: tuple[str, ...]) -> tuple[Project, ...]:
    return tuple(scope_for(root, paths))


def _is_flutter_dir(folder: Path) -> bool:
    pubspec = folder / "pubspec.yaml"
    if not pubspec.is_file():
        return False
    try:
        return bool(FLUTTER_DEP_RE.search(pubspec.read_text(encoding="utf-8-sig")))
    except (OSError, UnicodeError):
        return False


def hinted_projects(folder: Path) -> tuple[Project, ...]:
    projects = tuple(Project(name, folder) for name, markers in MARKERS.items()
                     if nearest(folder, folder, markers) is not None) + tuple(
                         project for f in sorted(folder.glob("*.csproj"))
                         if f.is_file() and not f.is_symlink()
                         for project in (Project("dotnet", f),))
    if _is_flutter_dir(folder):
        projects = (*projects, Project("dart", folder))
    return projects


def route_files(scope: dict[Project, tuple[Path, ...]]) -> tuple[str, ...]:
    stacks = tuple(dict.fromkeys(route for project, paths in scope.items() for route in project.routes(paths)))
    roots = dict.fromkeys(stack.split("/", 1)[0] for stack in stacks)
    files = [*(f"{root}/README.md" for root in roots), *(f"{stack}/README.md" for stack in stacks)]
    if any(project.language == "php" for project in scope):
        files.extend(("backend/php/style.md", "backend/php/testing.md"))
    return tuple(dict.fromkeys(files))


def selectable_files() -> tuple[str, ...]:
    roots = ("backend/README.md", "frontend/README.md")
    stacks = ["backend/dotnet", "backend/cpp", "backend/c", "backend/kotlin", "backend/swift", "backend/ruby", "backend/dart", "backend/zig", *(f"backend/{name}" for name in MARKERS if name != "javascript"),
              *(route for _, route in JS_ROUTES)]
    return (*roots, *(f"{stack}/README.md" for stack in stacks),
            "backend/php/style.md", "backend/php/testing.md")


def suite_arguments(value: str) -> list[str] | None:
    lexer = shlex.shlex(value, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    # Preserve paths from Windows command lines; only ordinary quoted arguments are supported.
    lexer.escape = ""
    try:
        return list(lexer)
    except ValueError:
        return None


MAVEN_RUNNERS = {"mvn", "mvn.cmd", "./mvnw", ".\\mvnw", ".\\mvnw.cmd", "./mvnw.cmd"}
MAVEN_PRESENTATION = {"-B", "--batch-mode", "-e", "--errors", "-ntp", "--no-transfer-progress"}


def maven_test_scope(command: str) -> bool | None:
    """None is not a Maven test, False is not proven project-wide."""
    args = suite_arguments(command)
    if not args or args[0] not in MAVEN_RUNNERS or "test" not in args[1:]:
        return None
    return [arg for arg in args[1:] if arg not in MAVEN_PRESENTATION] in (["test"], ["clean", "test"])


def declared_unittest_start(project: Project, value: bytes) -> Path | None:
    try:
        data = json.loads(value)
        path = Path(data["unittest"]["start_directory"])
        if path.is_absolute() or ".." in path.parts:
            return None
        resolved = (project.root / path).resolve()
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        return None
    if (resolved.is_relative_to(project.root) and resolved.is_dir()
            and project_for("python", resolved, project.root) == project):
        return resolved
    return None


def whole_discovery(args: list[str], project: Project, expected: Path | None) -> bool:
    """Match the project's complete unittest entry, never a suite selected ad hoc."""
    if expected is None:
        return False
    verbosity = {"-v", "--verbose", "-q", "--quiet", "-b", "--buffer"}
    if "discover" not in args:
        return expected == project.root and all(arg in verbosity for arg in args)
    index = args.index("discover")
    args = args[:index] + args[index + 1:]
    start = project.root
    while args:
        arg = args.pop(0)
        if arg in verbosity:
            continue
        option, equal, value = arg.partition("=")
        if option not in {"-s", "--start-directory", "-t", "--top-level-directory"}:
            return False
        if not equal:
            value = args.pop(0) if args else ""
        if not value:
            return False
        resolved = (project.root / value).resolve()
        if option in {"-s", "--start-directory"}:
            start = resolved
        elif resolved != project.root:
            return False
    return start == expected


def whole_go_suite(args: list[str], project: Project, changed_paths: tuple[str, ...]) -> bool:
    """A recursive run covers the module; a local run covers only its root package."""
    selectors = []
    for arg in args:
        if arg in {"-v", "-race", "-cover"}:
            continue
        name, equal, value = arg.partition("=")
        if equal and ((name == "-count" and value.isdecimal() and int(value) > 0) or (name == "-timeout" and value)):
            continue
        if arg.startswith("-"):
            return False
        selectors.append(arg)
    if selectors == ["./..."]:
        return True
    if selectors not in ([], ["."]):
        return False
    return not any(
        (path := (project.root / raw).resolve()).parent != project.root
        and path.suffix == ".go"
        and path.is_relative_to(project.root)
        and project_for("go", path.parent, project.root) == project
        for raw in changed_paths
    )


RUST_WHOLE_SUITE_OPTIONS = {
    "-v", "--verbose", "-q", "--quiet", "--locked", "--offline", "--frozen",
    "--workspace", "--all", "--no-fail-fast",
}


def whole_cargo_suite(args: list[str]) -> bool:
    """Accept ordinary Cargo runs with no package, target, or test selectors."""
    options = iter(args)
    for option in options:
        if option in RUST_WHOLE_SUITE_OPTIONS:
            continue
        name, equal, value = option.partition("=")
        if name not in {"--color", "--jobs", "-j"}:
            return False
        if not equal:
            value = next(options, "")
        if name == "--color" and value in {"always", "auto", "never"}:
            continue
        if name in {"--jobs", "-j"} and value.isdecimal() and int(value) > 0:
            continue
        return False
    return True


def whole_suite(
    project: Project, runner: str, raw_args: str, changed_paths: tuple[str, ...],
    *, unittest_start: Path | None,
) -> bool:
    args = suite_arguments(raw_args)
    if args is None:
        return False
    if runner.casefold().endswith(" -m unittest"):
        return whole_discovery(args, project, unittest_start)
    if project.language == "go":
        return whole_go_suite(args, project, changed_paths)
    if project.language == "rust":
        return whole_cargo_suite(args)
    return True
