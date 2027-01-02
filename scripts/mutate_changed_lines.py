"""Report the mutations of a change's Python lines that no test catches.

Each mutant breaks one thing on a changed line, or undoes one changed hunk,
in a temporary copy of the checkout. The test modules that ran those lines are
then run against it; a mutant they all pass is reported. The report never fails
the build (issue #301): only a broken run exits nonzero.
"""

import argparse
import ast
import copy
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import coverage

SWAPS = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.In: ast.NotIn,  # codespell:ignore
    ast.NotIn: ast.In,  # codespell:ignore
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.FloorDiv,
    ast.Div: ast.Mult,
    ast.FloorDiv: ast.Mult,
    ast.Mod: ast.Mult,
    ast.And: ast.Or,
    ast.Or: ast.And,
}
# Appended to a changed file to find tests that fail on any edit at all, such
# as one that compares the source with a saved copy.
CONTROL = "\n_MUTATION_CONTROL = 0\n"
NO_TESTS_RAN = 5


class Mutant(NamedTuple):
    path: str
    line: int
    description: str
    source: str
    lines: frozenset


def is_source(path):
    parts = Path(path).parts
    return (
        path.endswith(".py")
        and parts[0] != "scratch"
        and not parts[-1].startswith("test_")
    )


def own_environment():
    """The environment without Git's repository variables.

    A hook exports GIT_DIR, which would point the Git commands here, and those
    of the tests this runs, at the real repository instead of the one named.
    """
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(root, *arguments):
    command = ["git", "-c", "core.quotePath=false", *arguments]
    return subprocess.run(
        command,
        cwd=root,
        env=own_environment(),
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout


def changed_files(root, base):
    """Map each changed source file to its new line numbers and diff hunks.

    A hunk is (first new line, number of new lines, old lines). A new file has
    no hunks, since undoing it would only delete it.
    """
    start = git(root, "merge-base", base, "HEAD").strip()
    diff = git(
        root,
        "diff",
        "--unified=0",
        "--no-color",
        "--no-ext-diff",
        "--src-prefix=a/",
        "--dst-prefix=b/",
        start,
    )
    changes = {}
    path = old_path = hunk = None
    for line in diff.splitlines(keepends=True):
        if line.startswith("diff --git "):
            path = hunk = None
        elif hunk is None and line.startswith("--- "):
            old_path = line[4:].strip()
        elif hunk is None and line.startswith("+++ "):
            name = line[4:].strip()
            path = name[2:] if name.startswith("b/") and is_source(name[2:]) else None
        elif line.startswith("@@") and path:
            new = line.split()[2][1:].split(",")
            first, count = int(new[0]), int(new[1]) if len(new) > 1 else 1
            lines, hunks = changes.setdefault(path, (set(), []))
            lines.update(range(first, first + count))
            hunk = []
            if old_path != "/dev/null":
                hunks.append((first, count, hunk))
        elif hunk is not None and line.startswith("-"):
            hunk.append(line[1:])
    for name in git(root, "ls-files", "--others", "--exclude-standard").splitlines():
        if is_source(name):
            count = len((Path(root) / name).read_bytes().splitlines())
            changes[name] = (set(range(1, count + 1)), [])
    return changes


def statement_lines(tree, first, last):
    """The lines a tracer may report when any of first..last runs."""
    lines = set(range(first, last + 1))
    for node in ast.walk(tree):
        if not isinstance(node, ast.stmt):
            continue
        body = getattr(node, "body", None)
        end = max(node.lineno, body[0].lineno - 1) if body else node.end_lineno
        if node.lineno <= last and end >= first:
            lines.update(range(node.lineno, end + 1))
    return frozenset(lines)


def skipped_nodes(tree):
    """Annotations and the script guard: mutating them tests nothing."""
    roots = []
    for node in ast.walk(tree):
        roots += [getattr(node, name, None) for name in ("annotation", "returns")]
        if isinstance(node, ast.If) and "__name__" in ast.dump(node.test):
            roots.append(node.test)
    return {
        child for root in roots if isinstance(root, ast.AST) for child in ast.walk(root)
    }


def variants(node):
    """Yield (node to replace, replacement) pairs for one syntax node."""
    if isinstance(node, ast.Compare):
        for index, operator in enumerate(node.ops):
            changed = copy.deepcopy(node)
            changed.ops[index] = SWAPS[type(operator)]()
            yield node, changed
    elif isinstance(node, (ast.BinOp, ast.BoolOp)) and type(node.op) in SWAPS:
        changed = copy.deepcopy(node)
        changed.op = SWAPS[type(node.op)]()
        yield node, changed
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        yield node, node.operand
    elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
        yield node, ast.Constant(not node.value)
    elif isinstance(node, ast.Constant) and isinstance(node.value, int):
        yield node, ast.Constant(node.value + 1)
    elif isinstance(node, ast.Return) and node.value is not None:
        yield node.value, ast.Constant(None)
    elif isinstance(node, ast.Call):
        yield from call_variants(node)


def call_variants(node):
    """Reorder neighboring arguments, or drop a keyword to get its default."""
    for index in range(len(node.args) - 1):
        changed = copy.deepcopy(node)
        changed.args[index : index + 2] = changed.args[index : index + 2][::-1]
        yield node, changed
    for index in range(len(node.keywords)):
        changed = copy.deepcopy(node)
        del changed.keywords[index]
        yield node, changed
        if index + 1 < len(node.keywords):
            changed = copy.deepcopy(node)
            first, second = changed.keywords[index : index + 2]
            first.value, second.value = second.value, first.value
            yield node, changed


def replaced(source, node, replacement):
    """Source with one node's text replaced; columns count UTF-8 bytes."""
    lines = source.encode().splitlines(keepends=True)
    start = sum(map(len, lines[: node.lineno - 1])) + node.col_offset
    end = sum(map(len, lines[: node.end_lineno - 1])) + node.end_col_offset
    text = ast.unparse(replacement)
    if isinstance(replacement, ast.expr) and not isinstance(
        replacement, (ast.Call, ast.Constant, ast.Name)
    ):
        text = f"({text})"
    data = source.encode()
    return (data[:start] + text.encode() + data[end:]).decode()


def parsed(source):
    try:
        return ast.dump(ast.parse(source))
    except SyntaxError:
        return None


def mutants_for(path, source, changed, hunks):
    tree = ast.parse(source)
    original = ast.dump(tree)
    seen = {original, None}
    mutants = []

    def add(first, last, description, mutated):
        shape = parsed(mutated)
        if shape not in seen:
            seen.add(shape)
            mutants.append(
                Mutant(
                    path,
                    first,
                    description,
                    mutated,
                    statement_lines(tree, first, last),
                )
            )

    lines = source.splitlines(keepends=True)
    for first, count, old in hunks:
        # With no new lines, the hunk sits after line `first`.
        index = first - 1 if count else first
        mutated = "".join(lines[:index] + old + lines[index + count :])
        add(
            max(first, 1),
            max(first, 1) + max(count - 1, 0),
            "undo this hunk of the change",
            mutated,
        )

    skipped = skipped_nodes(tree)
    for node in ast.walk(tree):
        if node in skipped:
            continue
        for target, replacement in variants(node):
            if changed.isdisjoint(range(target.lineno, target.end_lineno + 1)):
                continue
            prefix = "return " if isinstance(node, ast.Return) else ""
            description = (
                f"{prefix}{ast.unparse(target)} -> {prefix}{ast.unparse(replacement)}"
            )
            add(
                target.lineno,
                target.end_lineno,
                " ".join(description.split())[:120],
                replaced(source, target, replacement),
            )
    return mutants


def test_modules(root):
    paths = [
        *Path(root).glob("test_*.py"),
        *Path(root).glob("artifact_pipeline/test_*.py"),
    ]
    return sorted(
        ".".join(path.relative_to(root).with_suffix("").parts) for path in paths
    )


def run_module(root, module, timeout, prefix=("-m",), options=("--failfast",)):
    """Run one test module and return its exit status, None on timeout."""
    environment = {**own_environment(), "PYTHONDONTWRITEBYTECODE": "1"}
    # The run's own summary is this tool's; tests must not append to it.
    environment.pop("GITHUB_STEP_SUMMARY", None)
    with subprocess.Popen(
        [sys.executable, *prefix, "unittest", *options, module],
        cwd=root,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as process:
        try:
            return process.wait(timeout)
        except subprocess.TimeoutExpired:
            return None
        finally:
            # Also reaps workers a test left behind.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def measure(root, module, scratch, timeout):
    """Run one module, nothing mutated, under coverage: (status, seconds, lines)."""
    data = scratch / f"{module}.coverage"
    settings = scratch / f"{module}.coveragerc"
    settings.write_text(
        f"[run]\ndata_file = {data}\nsource = {root}\npatch = subprocess\nparallel = true\n",
        encoding="utf-8",
    )
    started = time.monotonic()
    # Without --failfast, so that one failure does not lose the lines the
    # later tests run.
    status = run_module(
        root,
        module,
        timeout,
        ("-m", "coverage", "run", f"--rcfile={settings}", "-m"),
        (),
    )
    seconds = time.monotonic() - started
    lines = {}
    for part in scratch.glob(f"{module}.coverage.*"):
        results = coverage.CoverageData(basename=str(part))
        results.read()
        for name in results.measured_files():
            relative = os.path.relpath(name, root)
            lines.setdefault(relative, set()).update(results.lines(name) or ())
    if status not in (0, NO_TESTS_RAN):
        # Some child processes break under coverage alone (the legacy golden
        # suite's do), so the verdict comes from a run without it.
        started = time.monotonic()
        status = run_module(root, module, timeout)
        seconds = time.monotonic() - started
    return status, seconds, lines


def copy_checkout(root, destination):
    for name in git(
        root, "ls-files", "--cached", "--others", "--exclude-standard"
    ).splitlines():
        source = Path(root) / name
        if source.is_file():
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def run_mutants(arguments, changes, scratch):
    deadline = time.monotonic() + arguments.budget_minutes * 60
    copies = queue.Queue()
    for number in range(arguments.workers):
        destination = scratch / f"copy{number}"
        copy_checkout(arguments.root, destination)
        copies.put(destination)

    def in_copy(function):
        def run(item):
            root = copies.get()
            try:
                return function(root, item)
            finally:
                copies.put(root)

        return run

    sources = {
        path: (Path(arguments.root) / path).read_text(encoding="utf-8")
        for path in changes
    }
    mutants = [
        mutant
        for path, change in changes.items()
        for mutant in mutants_for(path, sources[path], *change)
    ]
    # Undone hunks first, so that a run out of time has checked them.
    mutants.sort(key=lambda mutant: not mutant.description.startswith("undo"))

    with ThreadPoolExecutor(arguments.workers) as pool:
        modules = test_modules(arguments.root)
        measured = dict(
            zip(
                modules,
                pool.map(
                    in_copy(
                        lambda root, module: measure(
                            root, module, scratch, arguments.baseline_timeout
                        )
                    ),
                    modules,
                ),
            )
        )
        notes = [
            f"{module} fails without any mutation, so it catches nothing here"
            for module, result in measured.items()
            if result[0] not in (0, NO_TESTS_RAN)
        ]
        seconds = {
            module: result[1] for module, result in measured.items() if result[0] == 0
        }
        covered = {module: measured[module][2] for module in seconds}

        def attempt(root, path, source, module):
            (root / path).write_text(source, encoding="utf-8")
            try:
                return run_module(
                    root, module, max(arguments.minimum_timeout, seconds[module] * 4)
                )
            finally:
                (root / path).write_text(sources[path], encoding="utf-8")

        controls = [
            (path, module)
            for path in changes
            for module in seconds
            if path in covered[module]
        ]
        controlled = pool.map(
            in_copy(
                lambda root, item: attempt(
                    root, item[0], sources[item[0]] + CONTROL, item[1]
                )
            ),
            controls,
        )
        identity = {item for item, status in zip(controls, controlled) if status != 0}
        notes += [
            f"{module} fails on any edit of {path}, so it does not count for that file"
            for path, module in sorted(identity)
        ]

        def judge(root, mutant):
            modules = sorted(
                (
                    module
                    for module in seconds
                    if (mutant.path, module) not in identity
                    and covered[module].get(mutant.path, set()) & mutant.lines
                ),
                key=seconds.get,
            )
            if not modules:
                return "survived", "no test runs this line"
            for module in modules:
                if time.monotonic() > deadline:
                    return "not run", ""
                status = attempt(root, mutant.path, mutant.source, module)
                if status != 0:
                    return "killed", "timed out" if status is None else module
            return "survived", f"{len(modules)} test module(s) ran it and passed"

        results = list(zip(mutants, pool.map(in_copy(judge), mutants)))
    return results, notes


def report(results, notes, elapsed):
    counts = {
        outcome: sum(result[0] == outcome for _, result in results)
        for outcome in ("killed", "survived", "not run")
    }
    timeouts = sum(result == ("killed", "timed out") for _, result in results)
    survivors = sorted(
        (mutant.path, mutant.line, mutant.description, result[1])
        for mutant, result in results
        if result[0] == "survived"
    )
    text = [
        "## Mutation testing of changed lines",
        "",
        f"{counts['killed']} killed ({timeouts} timed out), {counts['survived']} survived, {counts['not run']} not run, in {elapsed / 60:.1f} minutes.",
        "A survivor is a deliberate break that no test caught. Some cannot change behavior; this report never fails the build.",
    ]
    if survivors:
        text += ["", "| File and line | Mutation | Tests |", "| --- | --- | --- |"]
        for path, line, description, why in survivors:
            cell = description.replace("|", "\\|")
            text.append(f"| {path}:{line} | `{cell}` | {why} |")
    if notes:
        text += ["", *(f"- {note}" for note in notes)]
    return "\n".join(text) + "\n", survivors


def publish(text):
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as output:
            output.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--base",
        default="origin/main",
        help="compare the checkout with its merge base with this ref",
    )
    parser.add_argument("--root", default=".", help="repository to check")
    parser.add_argument("--workers", type=int, default=os.cpu_count())
    parser.add_argument(
        "--budget-minutes",
        type=float,
        default=20,
        help="stop starting test runs after this long",
    )
    parser.add_argument(
        "--minimum-timeout",
        type=float,
        default=30,
        help="seconds; otherwise four times a module's own run",
    )
    parser.add_argument("--baseline-timeout", type=float, default=600)
    arguments = parser.parse_args(argv)
    started = time.monotonic()
    changes = changed_files(arguments.root, arguments.base)
    if not changes:
        publish(
            "## Mutation testing of changed lines\n\nNo changed Python source lines.\n"
        )
        return 0
    with tempfile.TemporaryDirectory() as directory:
        results, notes = run_mutants(arguments, changes, Path(directory).resolve())
    text, survivors = report(results, notes, time.monotonic() - started)
    publish(text)
    for path, line, description, why in survivors:
        message = f"{description} ({why})".replace("%", "%25")
        print(f"::warning file={path},line={line},title=Surviving mutant::{message}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
