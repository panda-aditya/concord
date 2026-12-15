"""No float anywhere in the money-handling packages: not in annotations, literals or calls.

`concord.synth` and `concord.eval` are excluded on purpose: the generator draws from continuous
distributions before converting to paise, and metrics such as precision are ratios. Both convert
to int paise before anything reaches a model.
"""

import ast
import inspect
import typing
from pathlib import Path

import pytest
from pydantic import BaseModel

import concord.models as models_pkg

PACKAGE = Path(__file__).resolve().parents[2] / "concord"
CHECKED = ["models", "ingest", "match", "audit", "store", "api"]
CHECKED_MODULES = ["fees.py"]


def _python_files() -> list[Path]:
    files = [p for sub in CHECKED for p in (PACKAGE / sub).rglob("*.py")]
    return sorted([*files, *(PACKAGE / name for name in CHECKED_MODULES)])


@pytest.mark.parametrize("path", _python_files(), ids=lambda p: str(p.relative_to(PACKAGE)))
def test_no_float_in_source(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    problems: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            problems.append(f"line {node.lineno}: float literal {node.value!r}")
        if isinstance(node, ast.Name) and node.id in {"float", "Decimal"}:
            problems.append(f"line {node.lineno}: use of {node.id}")
        if isinstance(node, ast.Attribute) and node.attr == "timestamp":
            problems.append(f"line {node.lineno}: datetime.timestamp() returns a float")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            problems.append(f"line {node.lineno}: true division yields a float; use //")
    assert problems == []


def _models() -> list[type[BaseModel]]:
    found: list[type[BaseModel]] = []
    for _, obj in inspect.getmembers(models_pkg, inspect.isclass):
        if issubclass(obj, BaseModel) and obj.__module__.startswith("concord.models"):
            found.append(obj)
    return found


def _mentions_float(annotation: object) -> bool:
    if annotation is float:
        return True
    return any(_mentions_float(arg) for arg in typing.get_args(annotation))


@pytest.mark.parametrize("model", _models(), ids=lambda m: m.__name__)
def test_no_float_fields(model: type[BaseModel]) -> None:
    floats = [n for n, f in model.model_fields.items() if _mentions_float(f.annotation)]
    assert floats == []
