import importlib.util
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "check_vendor_imports.py"


def _checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_vendor_imports", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(root: Path, relative: str, source: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)


def test_vendor_sdks_are_allowed_only_in_providers(tmp_path: Path) -> None:
    _write(tmp_path, "llm/providers/openai_compat.py", "import openai\n")
    _write(tmp_path, "llm/gateway.py", "from app.llm.providers import openai_compat\n")
    _write(tmp_path, "modules/hr/tools.py", "from anthropic import Anthropic\n")
    _write(tmp_path, "agent/loop.py", "import openai.types as t\n")
    found = _checker().violations(tmp_path)
    assert [line.split(": ", 1)[1] for line in found] == [
        "imports openai.types",
        "imports anthropic",
    ]


def test_similar_names_are_not_vendor_sdks(tmp_path: Path) -> None:
    _write(tmp_path, "core/x.py", "import openapi_spec\nfrom app.llm import openai_like\n")
    assert _checker().violations(tmp_path) == []


def test_the_real_code_base_is_clean() -> None:
    assert _checker().violations(SCRIPT.parents[1] / "apps" / "api" / "app") == []
