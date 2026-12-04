"""Architecture test: the domain core imports only the standard library and itself.

This covers every third-party library, including ones that are not installed
(LLM SDKs, Git, Kubernetes, OpenTelemetry clients), which import-linter cannot see.
import-linter (pyproject [tool.importlinter]) additionally enforces the layer rule
core -/-> adapters, api, worker; it runs in test_import_linter below.
"""
from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "core"
STDLIB = set(sys.stdlib_module_names) | {"__future__"}


def imports_of(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.lineno, node.module))
    return found


def violations(root: Path = CORE) -> list[str]:
    bad = []
    for path in sorted(root.rglob("*.py")):
        for line, module in imports_of(path):
            top = module.split(".")[0]
            if top != "core" and top not in STDLIB:
                shown = path.relative_to(root.parent)
                bad.append(f"{shown}:{line} imports '{module}'")
    return bad


def test_core_imports_only_stdlib_and_core():
    assert violations() == []


def test_checker_catches_a_violation(tmp_path):
    """Proves the test can fail: a core module importing an adapter or a framework is caught."""
    fake_core = tmp_path / "core"
    fake_core.mkdir()
    (fake_core / "bad.py").write_text("import fastapi\nfrom adapters.store.memory import MemoryStore\n")
    found = violations(fake_core)
    assert any("fastapi" in v for v in found) and any("adapters.store.memory" in v for v in found)


def test_import_linter_contracts_hold():
    exe = shutil.which("lint-imports", path=str(Path(sys.executable).parent))
    assert exe, "import-linter is not installed (uv sync --group dev)"
    result = subprocess.run([exe, "--no-cache"], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
