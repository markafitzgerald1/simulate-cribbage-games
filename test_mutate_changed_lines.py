"""Tests for the changed-line mutation report."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

from scripts import mutate_changed_lines as mutate

BASE = """\
def larger(first, second):
    if first > second:
        return first
    return second


def untested(value):
    return value
"""

CHANGED = """\
def larger(first, second):
    if first >= second:
        return first
    return second + 0


def untested(value):
    return value + 1
"""

TESTS = """\
import unittest

import subject


class TestSubject(unittest.TestCase):
    def test_larger(self):
        self.assertEqual(subject.larger(2, 1), 2)
        self.assertEqual(subject.larger(1, 2), 2)
"""


def git(root, *args):
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=root,
        # A hook's GIT_DIR would point these at this repository, and the
        # user's own configuration could run their hooks on these commits.
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull},
        check=True,
        capture_output=True,
    )


def repository(root, base, changed):
    for name, text in base.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    git(root, "init", "--quiet")
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "--message", "base")
    for name, text in changed.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def mutants(source, lines=None, hunks=()):
    changed = set(range(1, source.count("\n") + 1)) if lines is None else lines
    return mutate.mutants_for("subject.py", source, changed, list(hunks))


def described(source, **kwargs):
    return {mutant.description for mutant in mutants(source, **kwargs)}


class TestMutants(unittest.TestCase):
    def test_operators(self):
        cases = {
            "a < b": "a <= b",
            "a >= b": "a > b",
            "a == b": "a != b",
            "a is None": "a is not None",
            "a not in b": "a in b",
            "a + b": "a - b",
            "a // b": "a * b",
            "a and b": "a or b",
            "not a": "a",
            "True": "False",
            "7": "8",
        }
        for before, after in cases.items():
            with self.subTest(before):
                found = mutants(f"value = {before}\n")
                self.assertTrue(
                    f"value = {after}\n"
                    in {m.source.replace("(", "").replace(")", "") for m in found},
                    {m.source.replace("(", "").replace(")", "") for m in found},
                )

    def test_call_arguments_are_swapped_and_keywords_dropped(self):
        found = {
            m.source for m in mutants("play(dealer, pone, go=flag, score=total)\n")
        }
        self.assertTrue("play(pone, dealer, go=flag, score=total)\n" in found, found)
        self.assertTrue("play(dealer, pone, go=total, score=flag)\n" in found, found)
        self.assertTrue("play(dealer, pone, score=total)\n" in found, found)

    def test_return_value_is_dropped(self):
        self.assertTrue(
            "def f(a):\n    return None\n"
            in {m.source for m in mutants("def f(a):\n    return a\n")},
            {m.source for m in mutants("def f(a):\n    return a\n")},
        )

    def test_only_changed_lines_are_mutated(self):
        found = mutants("a = 1\nb = 2\n", lines={2})
        self.assertEqual({m.line for m in found}, {2})

    def test_annotations_main_guard_and_strings_are_left_alone(self):
        source = 'def f(a: int | None = None) -> int | None:\n    """Doc."""\n    b: int | str = a\n    return b\n\n\nif __name__ == "__main__":\n    pass\n'
        self.assertEqual(described(source), {"return b -> return None"})

    def test_a_changed_hunk_is_undone(self):
        found = mutants("a = 1\nb = two\n", lines={2}, hunks=[(2, 1, ["b = one\n"])])
        self.assertTrue(
            "a = 1\nb = one\n" in {m.source for m in found}, {m.source for m in found}
        )

    def test_a_deletion_is_undone(self):
        found = mutants("a = 1\nc = 3\n", lines=set(), hunks=[(1, 0, ["b = 2\n"])])
        self.assertEqual([m.source for m in found], ["a = 1\nb = 2\nc = 3\n"])

    def test_undoing_that_changes_nothing_or_does_not_parse_is_skipped(self):
        self.assertEqual(
            mutants("a = b\n", hunks=[(1, 1, ["a = b  # old\n"]), (1, 1, ["a = (\n"])]),
            [],
        )

    def test_columns_are_bytes(self):
        self.assertTrue(
            "print('é', b, a)\n" in {m.source for m in mutants('print("é", a, b)\n')},
            {m.source for m in mutants('print("é", a, b)\n')},
        )


class TestReviewFindings(unittest.TestCase):
    def test_a_deletion_is_run_by_tests_of_the_line_after_it(self):
        source = "def f(x):\n    if x:\n        return 1\n    return 2\n"
        (mutant,) = mutants(source, lines=set(), hunks=[(3, 0, ["    return 9\n"])])
        self.assertTrue(4 in mutant.lines, mutant.lines)

    def test_only_edited_arguments_of_a_long_call_are_mutated(self):
        source = "v = f(\n    a,\n    b,\n    c,\n    new,\n)\n"
        found = {m.source for m in mutants(source, lines={5})}
        self.assertEqual(len(found), 1)
        self.assertTrue("f(a, b, new, c)" in found.pop())

    def test_a_mutant_that_does_not_compile_is_dropped(self):
        source = "if True:\n    x = 1\n"
        self.assertEqual(
            [
                m
                for m in mutants(source, lines={2}, hunks=[(2, 1, ["    return 1\n"])])
                if "return" in m.source
            ],
            [],
        )

    def test_changed_lines_without_a_mutation_are_named(self):
        text = mutate.missed_lines("a.py", 'MODE = "fast"\n# note\n\n', {1, 2, 3}, [])
        self.assertEqual(text, "a.py: no mutation covers changed line(s) 1")

    @unittest.skipUnless(os.name == "posix", "needs process groups")
    def test_a_timeout_also_kills_processes_in_their_own_session(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "test_detached.py").write_text(
                textwrap.dedent(
                    """\
                    import pathlib, subprocess, sys, time, unittest


                    class T(unittest.TestCase):
                        def test_hang(self):
                            child = subprocess.Popen(
                                [sys.executable, "-c", "import time; time.sleep(60)"],
                                start_new_session=True,
                            )
                            pathlib.Path("pid").write_text(str(child.pid))
                            time.sleep(60)
                    """
                ),
                encoding="utf-8",
            )
            self.assertEqual(mutate.run_module(root, "test_detached", 5), None)
            pid = int((root / "pid").read_text())
            for _ in range(50):
                state = subprocess.run(
                    ["ps", "-o", "stat=", "-p", str(pid)],
                    capture_output=True,
                    text=True,
                ).stdout.strip()
                if not state or state.startswith("Z"):
                    break
                time.sleep(0.1)
            self.assertTrue(not state or state.startswith("Z"), state)


class TestHookEnvironment(unittest.TestCase):
    def test_a_hooks_git_variables_do_not_reach_the_named_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            decoy, root = Path(directory) / "decoy", Path(directory) / "repo"
            decoy.mkdir()
            root.mkdir()
            git(decoy, "init", "--quiet")
            before = sorted(path.name for path in (decoy / ".git").rglob("*"))
            module = (
                "import os\nimport unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_env(self):\n        self.assertFalse('GIT_DIR' in os.environ)\n"
            )
            with mock.patch.dict(os.environ, {"GIT_DIR": str(decoy / ".git")}):
                repository(
                    root,
                    {"subject.py": BASE, "test_env.py": module},
                    {"subject.py": CHANGED},
                )
                self.assertTrue("subject.py" in mutate.changed_files(root, "HEAD"))
                self.assertEqual(mutate.run_module(root, "test_env", 60), 0)
            self.assertEqual(
                sorted(path.name for path in (decoy / ".git").rglob("*")), before
            )


class TestChangedLines(unittest.TestCase):
    def test_modified_new_untracked_and_excluded_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository(
                root,
                {"subject.py": BASE, "test_subject.py": TESTS, "gone.py": "a = 1\n"},
                {
                    "subject.py": CHANGED,
                    "test_subject.py": TESTS + "\n",
                    "new.py": "a = 1\n",
                    "scratch/x.py": "a = 1\n",
                },
            )
            (root / "gone.py").unlink()
            changes = mutate.changed_files(root, "HEAD")
            self.assertEqual(sorted(changes), ["new.py", "subject.py"])
            self.assertEqual(changes["subject.py"][0], {2, 4, 8})
            self.assertEqual(
                changes["subject.py"][1][0], (2, 1, ["    if first > second:\n"])
            )
            self.assertEqual(changes["new.py"], ({1}, []))


class TestReport(unittest.TestCase):
    def run_tool(self, base, changed, *arguments):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "repo"
            root.mkdir()
            repository(root, base, changed)
            summary = Path(directory) / "summary.md"
            output = io.StringIO()
            with mock.patch.dict(
                os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}
            ), contextlib.redirect_stdout(output):
                status = mutate.main(
                    [
                        "--base",
                        "HEAD",
                        "--root",
                        str(root),
                        "--workers",
                        "2",
                        *arguments,
                    ]
                )
            # The checkout being tested is never written to.
            for name, text in changed.items():
                self.assertEqual((root / name).read_text(encoding="utf-8"), text)
            return (
                status,
                output.getvalue(),
                summary.read_text(encoding="utf-8") if summary.exists() else "",
            )

    def test_untested_changes_are_reported_without_failing(self):
        status, output, summary = self.run_tool(
            {"subject.py": BASE, "test_subject.py": TESTS}, {"subject.py": CHANGED}
        )
        self.assertEqual(status, 0)
        self.assertEqual(summary.strip(), output.split("::warning", 1)[0].strip())
        # Equal inputs return the same value either way.
        self.assertTrue(
            "subject.py:2 | `undo this hunk of the change`" in summary, summary
        )
        self.assertTrue("second + 0 -> second - 0" in summary, summary)
        self.assertTrue("no test runs this line" in summary, summary)
        self.assertTrue("::warning file=subject.py,line=8," in output, output)
        # A mutant the tests catch is not listed.
        self.assertFalse("return second + 0 -> return None" in summary, summary)
        self.assertRegex(summary, r"\b\d+ killed")

    def test_a_test_that_reads_the_source_does_not_count(self):
        identity = textwrap.dedent(
            """\
            import pathlib
            import unittest

            import subject


            class TestIdentity(unittest.TestCase):
                def test_bytes(self):
                    subject.larger(1, 2)
                    text = pathlib.Path(subject.__file__).read_text()
                    self.assertEqual(text, %r)
            """
        )
        status, _, summary = self.run_tool(
            {
                "subject.py": BASE,
                "test_identity.py": identity % CHANGED,
                "test_subject.py": TESTS,
            },
            {"subject.py": CHANGED},
        )
        self.assertEqual(status, 0)
        self.assertTrue(
            "subject.py:2 | `undo this hunk of the change`" in summary, summary
        )
        self.assertTrue("test_identity fails on any edit" in summary, summary)

    def test_a_failing_baseline_module_is_named_and_ignored(self):
        broken = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_no(self):\n        self.fail()\n"
        status, _, summary = self.run_tool(
            {
                "subject.py": BASE,
                "test_broken.py": broken,
                "test_empty.py": "",
                "test_subject.py": TESTS,
            },
            {"subject.py": CHANGED},
        )
        self.assertEqual(status, 0)
        self.assertTrue("test_broken fails without any mutation" in summary, summary)
        self.assertFalse("test_empty" in summary, summary)

    def test_a_test_that_only_fails_under_coverage_still_counts(self):
        tests = (
            TESTS.replace("import unittest\n", "import os\nimport unittest\n")
            + "\n    def test_untraced(self):\n        self.assertNotIn('COVERAGE_PROCESS_CONFIG', os.environ)\n"
        )
        with mock.patch.dict(os.environ):
            os.environ.pop("COVERAGE_PROCESS_CONFIG", None)
            status, _, summary = self.run_tool(
                {"subject.py": BASE, "test_subject.py": tests}, {"subject.py": CHANGED}
            )
        self.assertEqual(status, 0)
        self.assertFalse("fails without any mutation" in summary, summary)
        self.assertFalse("return second + 0 -> return None" in summary, summary)

    def test_a_mutant_that_hangs_is_caught(self):
        source = "def count(value):\n    while value > 0:\n        value = value - 1\n    return value\n"
        tests = "import unittest\nimport subject\n\n\nclass T(unittest.TestCase):\n    def test_count(self):\n        self.assertEqual(subject.count(2), 0)\n"
        status, _, summary = self.run_tool(
            {"subject.py": "", "test_subject.py": tests},
            {"subject.py": source},
            "--minimum-timeout",
            "3",
        )
        self.assertEqual(status, 0)
        self.assertTrue("timed out" in summary, summary)

    def test_a_test_that_dies_early_under_coverage_still_judges_its_lines(self):
        tests = TESTS.replace(
            "import unittest\n", "import os\nimport unittest\n"
        ).replace(
            "    def test_larger(self):\n",
            "    def test_larger(self):\n        assert 'COVERAGE_PROCESS_CONFIG' not in os.environ\n",
        )
        with mock.patch.dict(os.environ):
            os.environ.pop("COVERAGE_PROCESS_CONFIG", None)
            status, _, summary = self.run_tool(
                {"subject.py": BASE, "test_subject.py": tests}, {"subject.py": CHANGED}
            )
        self.assertEqual(status, 0)
        self.assertFalse("return second + 0 -> return None" in summary, summary)
        self.assertTrue("may run lines coverage missed" in summary, summary)

    def test_mutants_over_the_budget_are_counted_not_hidden(self):
        status, _, summary = self.run_tool(
            {"subject.py": BASE, "test_subject.py": TESTS},
            {"subject.py": CHANGED},
            "--budget-minutes",
            "0",
        )
        self.assertEqual(status, 0)
        self.assertRegex(summary, r"[1-9]\d* not run")

    def test_nothing_to_mutate_runs_no_tests(self):
        with mock.patch.object(mutate, "measure") as measure:
            status, output, _ = self.run_tool({"subject.py": BASE}, {"notes.md": "a\n"})
        self.assertEqual(status, 0)
        self.assertTrue("No changed Python source lines" in output, output)
        measure.assert_not_called()

    def test_a_bad_base_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            repository(Path(directory), {"subject.py": BASE}, {})
            with self.assertRaises(subprocess.CalledProcessError):
                mutate.main(["--base", "no-such-ref", "--root", directory])

    def test_command_line_help(self):
        script = Path(mutate.__file__)
        result = subprocess.run(
            [sys.executable, str(script), "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertTrue("--base" in result.stdout, result.stdout)


if __name__ == "__main__":
    unittest.main()
