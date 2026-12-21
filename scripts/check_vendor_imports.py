#!/usr/bin/env python3
"""Fail if an LLM vendor SDK is imported outside app/llm/providers/ (spec rule 7).

Usage: python scripts/check_vendor_imports.py [ROOT]   (default: apps/api/app)
"""

import ast
import sys
from pathlib import Path

VENDOR_PACKAGES = frozenset(
    {
        "anthropic",
        "cohere",
        "google.genai",
        "google.generativeai",
        "groq",
        "litellm",
        "mistralai",
        "ollama",
        "openai",
        "together",
    }
)
ALLOWED_DIR = Path("llm") / "providers"


def _is_vendor(module: str) -> bool:
    return any(module == v or module.startswith(v + ".") for v in VENDOR_PACKAGES)


def violations(root: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        if relative.parts[: len(ALLOWED_DIR.parts)] == ALLOWED_DIR.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                modules = [node.module]
            for module in modules:
                if _is_vendor(module):
                    found.append(f"{path}:{node.lineno}: imports {module}")
    return found


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path("apps/api/app")
    problems = violations(root)
    for line in problems:
        print(line)
    if problems:
        print(f"{len(problems)} vendor SDK import(s) outside {ALLOWED_DIR}/", file=sys.stderr)
        return 1
    print(f"OK: no vendor SDK imports outside {ALLOWED_DIR}/")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
