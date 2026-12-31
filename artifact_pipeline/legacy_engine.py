"""One reading of the legacy simulator, for running it and for identifying it.

A policy bundle and a measurement checkpoint both have to name the simulator
whose heuristic plays. An ordinary import can run other code than the file a
hash was taken of: another copy found first on the module search path, stale
bytecode, or an edit between the two. So this module reads the file once, and
the process runs, hashes and compares only those bytes. `legacy_simulator.py`
is where they run.
"""

from __future__ import annotations

import ast
import gzip
import hashlib
from importlib.abc import InspectLoader
from importlib.util import decode_source
from pathlib import Path
from types import CodeType, ModuleType
from typing import Iterable

# A reload would hash the file again while the modules that already took their
# functions from the first reading went on playing it.
if "LEGACY_SHA256" in globals():
    raise ImportError("Restart Python to read the legacy simulator again")

LEGACY_SOURCE = Path(__file__).resolve().parent.parent / "simulate_cribbage_games.py"
LEGACY_BYTES = LEGACY_SOURCE.read_bytes()
LEGACY_SHA256 = hashlib.sha256(LEGACY_BYTES).hexdigest()
# Older bytes of that file that an approved bundle still pins, with the commit
# each is from. A bundle pins the file it was made with, so without its hash
# here a later edit elsewhere in the file would block it. A name here is not
# enough: has_current_heuristic must also find the heuristic unchanged.
OLDER_LEGACY_SOURCES = {
    "046dfdf8e30aface453db07da9be3eb95505d875f4e6eb4fec5a78587eddeeb1": "72eb8a5",
    "aee99331360394f417853707cd755b66642e5a29590e9cfae50f94dcadda36ed": "46a520d",
}
OLDER_FOLDER = Path(__file__).parent / "legacy_sources"
MAIN_TEST = ast.dump(ast.parse('__name__ == "__main__"', mode="eval").body)


class BytesLoader(InspectLoader):
    """Run the given bytes, never a file found by search or cached bytecode."""

    def __init__(self, source: bytes, path: Path):
        self.source = source
        self.path = str(path)

    def get_source(self, fullname: str) -> str:
        """Return the text of the same bytes."""
        del fullname
        return decode_source(self.source)

    def get_code(self, fullname: str) -> CodeType:
        """Compile the bytes themselves, so a declared encoding counts."""
        del fullname
        return self.source_to_code(self.source, self.path)


def run_source(module: ModuleType, source: bytes, path: Path) -> None:
    """Define source bytes in a module; path is for tracebacks and coverage."""
    BytesLoader(source, path).exec_module(module)


def older_source(digest: str) -> bytes:
    """Return a stored older file's bytes, checked against its hash."""
    source = gzip.decompress((OLDER_FOLDER / f"{digest}.py.gz").read_bytes())
    if hashlib.sha256(source).hexdigest() != digest:
        raise ValueError(f"The stored legacy file is not {digest}")
    return source


def _names_in(nodes: Iterable[ast.AST]) -> set[str]:
    """Return every plain name the nodes mention."""
    return {
        node.id
        for root in nodes
        for node in ast.walk(root)
        if isinstance(node, ast.Name)
    }


def _import_time(statement: ast.stmt) -> list[ast.AST]:
    """Return the parts of a top-level statement that an import runs.

    A function's are two groups, its decorators and then its defaults, so one
    expression cannot stand in for the other.
    """
    if isinstance(statement, ast.FunctionDef):
        defaults = [*statement.args.defaults, *filter(None, statement.args.kw_defaults)]
        groups = (statement.decorator_list, defaults)
        return [ast.Tuple(group) for group in groups] if any(groups) else []
    if isinstance(statement, ast.If) and ast.dump(statement.test) == MAIN_TEST:
        return list(statement.orelse)
    return [statement]


def heuristic_code(source: bytes) -> list[tuple[str | None, str]]:
    """Return, in order, all the code that could decide the heuristic's plays.

    That is everything an import runs, and every function reachable by name
    from there, which includes DEFAULT_SELECT_PLAY. Only the bodies and plain
    parameters of the other functions are left out, and the `__main__` block,
    which an import never runs. Positions and comments do not count. A function
    looked up by a string would not be followed; the file has none today, and
    adding one to the heuristic is itself a difference. The source is bytes, as
    an import reads it, because a declared encoding can change what is code.
    """
    statements = ast.parse(source).body
    wanted = _names_in(node for each in statements for node in _import_time(each))
    reached: set[str] = set()
    while wanted:
        name = wanted.pop()
        bodies = [
            each
            for each in statements
            if isinstance(each, ast.FunctionDef) and each.name == name
        ]
        if bodies and name not in reached:
            reached.add(name)
            wanted |= _names_in(bodies)
    return [
        (getattr(each, "name", None), ast.dump(node))
        for each in statements
        for node in (
            [each] if getattr(each, "name", None) in reached else _import_time(each)
        )
    ]


def has_current_heuristic(digest: str) -> bool:
    """Say whether a file with this hash plays as this process's simulator does.

    True for the running file itself. For an older named file it compares the
    code, here rather than only in a test, so an edit to the heuristic refuses
    an older bundle even where the tests have not run.
    """
    if digest not in OLDER_LEGACY_SOURCES:
        return digest == LEGACY_SHA256
    return heuristic_code(older_source(digest)) == heuristic_code(LEGACY_BYTES)
