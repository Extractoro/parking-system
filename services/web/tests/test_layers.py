"""The dependency rule of the layers of parking_web, checked on the import statements (no stand needed).

  domain       pure rules: only the standard library and other domain modules
  repo         only SQL: psycopg, the standard library, parking_common
  api          routes: never imports repo or messaging (it calls application)
  nobody imports api except the composition roots main.py and gateway/app.py
"""

import ast
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "parking_web"
STDLIB = set(sys.stdlib_module_names)


def imports(path: Path) -> list[str]:
    """Absolute names of the modules imported by `path` (relative imports resolved inside parking_web)."""
    parts = ["parking_web", *path.relative_to(PACKAGE).with_suffix("").parts]
    names = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = parts[: len(parts) - node.level]
                mod = ".".join(base + ([node.module] if node.module else []))
                names += [mod] if node.module else [f"{mod}.{a.name}" for a in node.names]
            else:
                names.append(node.module)
    return names


def layer(name: str) -> str | None:
    bits = name.split(".")
    return bits[1] if bits[0] == "parking_web" and len(bits) > 1 else None


def modules(sub: str) -> list[Path]:
    return sorted((PACKAGE / sub).glob("*.py"))


def test_domain_imports_only_stdlib_and_domain():
    for path in modules("domain"):
        for name in imports(path):
            top = name.split(".")[0]
            assert top in STDLIB or layer(name) == "domain", f"{path.name} imports {name}"


def test_repo_imports_only_sql_and_common():
    for path in modules("repo"):
        for name in imports(path):
            top = name.split(".")[0]
            assert top in STDLIB or top in ("psycopg", "parking_common"), f"{path.name} imports {name}"


def test_api_calls_application_not_repo():
    for path in modules("api"):
        for name in imports(path):
            assert layer(name) not in ("repo", "messaging"), f"api/{path.name} imports {name}"


def test_nobody_imports_api():
    roots = {PACKAGE / "main.py", PACKAGE / "gateway" / "app.py"}
    for path in PACKAGE.rglob("*.py"):
        if path in roots or path.parent.name == "api":
            continue
        for name in imports(path):
            assert layer(name) != "api", f"{path.relative_to(PACKAGE)} imports {name}"
