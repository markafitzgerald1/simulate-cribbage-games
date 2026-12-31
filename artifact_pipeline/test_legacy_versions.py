"""Older legacy files the policy loader accepts hold the current heuristic."""

from contextlib import chdir
import gzip
import importlib
from importlib.util import cache_from_source
from itertools import combinations, product
import json
import os
from pathlib import Path
import pickle
import py_compile
import random
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import patch

from artifact_pipeline import adapter, legacy_engine, legacy_simulator
from artifact_pipeline.legacy_engine import (
    LEGACY_BYTES,
    LEGACY_SHA256,
    LEGACY_SOURCE,
    OLDER_LEGACY_SOURCES,
    has_current_heuristic,
    heuristic_code,
    older_source,
    run_source,
)
from artifact_pipeline.pegging import rank_count
from artifact_pipeline.six_layer_policy import SixLayerPolicy
from artifact_pipeline.test_fixed_policy_fixtures import make_bundle

RANKS = range(13)
RANDOM_STATES = 60_000
CACHE = "expected_random_opponent_discard_crib_points_cache"
# The heuristic's low lead: it opens 4 from A 4 8 K, and 8 once this is edited.
LOW_LEAD = (b"card.count < 5", b"card.count < 9")
OPENING = "(0, 3, 7, 12), 0, ()"


def load_older(digest, folder):
    """Import an older file beside the current one, separately; return its names."""
    name = f"legacy_{digest[:8]}"
    module = ModuleType(name)
    with patch.dict(sys.modules, {name: module}), chdir(folder):
        run_source(module, older_source(digest), Path(f"{name}.py"))
    names = vars(module)
    names[CACHE].close()
    return names


def pegging_states():
    """Yield (legal ranks, count, cards since the last reset).

    First every sequence of up to three cards with every legal choice of one or
    two ranks, which is every pairwise preference there. Then random deals of
    both hands, for longer sequences and wider choices. These are a sample, so
    the comparison of the code itself is what covers every state.
    """
    for length in range(4):
        for sequence in product(RANKS, repeat=length):
            count = sum(map(rank_count, sequence))
            legal = [rank for rank in RANKS if count + rank_count(rank) <= 31]
            for size in (1, 2):
                for ranks in combinations(legal, size):
                    yield ranks, count, sequence
    rng = random.Random(203)
    deck = [rank for rank in RANKS for _ in range(4)]
    for _ in range(RANDOM_STATES):
        cards = rng.sample(deck, 8)
        played = rng.randrange(8)
        while sum(map(rank_count, cards[:played])) > 31:
            played -= 1
        count = sum(map(rank_count, cards[:played]))
        ranks = {rank for rank in cards[played:][:4] if count + rank_count(rank) <= 31}
        if ranks:
            yield tuple(sorted(ranks)), count, tuple(cards[:played])


def write_stale_bytecode(path, source, folder):
    """Give a file another source's bytecode, and return where Python finds it."""
    assert len(source) == path.stat().st_size
    other = folder / "edited.py"
    other.write_bytes(source)
    stamp = path.stat()
    os.utime(other, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    prefix = str(folder / "bytecode")
    with patch.object(sys, "pycache_prefix", prefix):
        py_compile.compile(
            str(other),
            cache_from_source(str(path)),
            invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP,
        )
    return prefix


class OlderLegacySourcesTest(unittest.TestCase):
    """Accept a named older file only while its heuristic is the current one."""

    def test_older_files_hold_the_current_heuristic_code(self):
        code = heuristic_code(LEGACY_BYTES)
        for digest, commit in OLDER_LEGACY_SOURCES.items():
            with self.subTest(commit=commit):
                self.assertEqual(heuristic_code(older_source(digest)), code)

    def test_the_code_comparison_sees_any_change_that_could_matter(self):
        current = LEGACY_BYTES.decode()
        code = heuristic_code(LEGACY_BYTES)
        longer = "play_run_length > best_play_run_length"
        for old, new in (
            # A tie between two six-card runs, which the sampled states miss.
            (longer, f"({longer} or play_run_length == best_play_run_length == 6)"),
            ("reversed(range(3, len(", "reversed(range(4, len("),
            ("THIRTY_ONE_COUNT: PlayCount = PlayCount(31)", "THIRTY_ONE_COUNT = 30"),
            ("MAX_CARD_COUNTING_VALUE = 10", "MAX_CARD_COUNTING_VALUE = 9"),
            ("class Card:", "class Card(object):"),
        ):
            with self.subTest(old=old):
                self.assertEqual(current.count(old), 1)
                self.assertNotEqual(
                    heuristic_code(current.replace(old, new).encode()), code
                )
        for line in (
            "play_pair = None",
            "def play_pair(*_): return None",
            "Card.count = 1",
            "from random import choice as play_run",
            "from random import *",
            "del FIFTEEN_COUNT",
            "globals()['play_run'] = None",
            "setattr(Card, 'count', 1)",
            "if __name__ != '__main__': play_run = None",
            "if __name__ == '__main__': pass\nelse: play_run = None",
            "@(play_run := print)\ndef unrelated(): pass",
            "def unrelated(x=(play_run := None)): pass",
        ):
            with self.subTest(line=line):
                self.assertNotEqual(
                    heuristic_code(f"{current}\n{line}\n".encode()), code
                )
        # The same expressions, on another function or in another role.
        helper = "\n\ndef first(x): return x\n\n\ndef second(x): return x\n"
        placed = [
            heuristic_code((current + helper.replace(old, new)).encode())
            for old, new in (
                ("def first(x)", "@cache\ndef first(x)"),
                ("def second(x)", "@cache\ndef second(x)"),
                ("def first(x)", "def first(x=cache)"),
                ("def first(x)", "def first(*, x=cache)"),
            )
        ]
        for one, other in combinations(placed[:3], 2):
            self.assertNotEqual(one, other)
        self.assertNotEqual(placed[0], placed[3])
        for one in placed:
            self.assertNotEqual(one, code)
        for line in (
            "# note",
            "def unrelated(x): return play_pair(x, x)",
            "if __name__ == '__main__': play_run = None",
        ):
            with self.subTest(line=line):
                self.assertEqual(heuristic_code(f"{current}\n{line}\n".encode()), code)

    def test_older_files_choose_the_same_cards_as_the_current_one(self):
        states = list(pegging_states())
        self.assertGreater(len(states), 200_000)
        choices = [adapter.legacy_select_play_rank(*state) for state in states]
        self.assertTrue(OLDER_LEGACY_SOURCES)
        for digest, commit in OLDER_LEGACY_SOURCES.items():
            with self.subTest(commit=commit), TemporaryDirectory() as folder:
                older = load_older(digest, folder)
                self.assertIsNot(
                    older["DEFAULT_SELECT_PLAY"], adapter.DEFAULT_SELECT_PLAY
                )
                with patch.multiple(
                    adapter,
                    Card=older["Card"],
                    DEFAULT_SELECT_PLAY=older["DEFAULT_SELECT_PLAY"],
                ):
                    for state, choice in zip(states, choices, strict=True):
                        if adapter.legacy_select_play_rank(*state) != choice:
                            self.fail(f"The choice changed at {state}")

    def test_the_code_comparison_reads_the_declared_encoding(self):
        # In this encoding the escape ends the comment, so what follows is code.
        hidden = b"MAX_CARD_COUNTING_VALUE = 10  # \\u000aMAX_CARD_COUNTING_VALUE = 9"
        edited = b"# coding: raw_unicode_escape\n" + LEGACY_BYTES.replace(
            b"MAX_CARD_COUNTING_VALUE = 10", hidden, 1
        )
        self.assertNotEqual(heuristic_code(edited), heuristic_code(LEGACY_BYTES))

    def test_an_older_bundle_is_refused_once_the_heuristic_changes(self):
        older = next(iter(OLDER_LEGACY_SOURCES))
        self.assertTrue(has_current_heuristic(older))
        unrelated = LEGACY_BYTES + b"\ndef unrelated(): return play_pair\n"
        with patch("artifact_pipeline.legacy_engine.LEGACY_BYTES", unrelated):
            self.assertTrue(has_current_heuristic(older))
        edited = LEGACY_BYTES.replace(*LOW_LEAD)
        self.assertNotEqual(edited, LEGACY_BYTES)
        with patch("artifact_pipeline.legacy_engine.LEGACY_BYTES", edited):
            self.assertFalse(has_current_heuristic(older))
            with self.assertRaisesRegex(ValueError, "source_sha256"):
                self.load({"source_sha256": older})

    def test_a_stored_older_file_must_match_its_name(self):
        older = next(iter(OLDER_LEGACY_SOURCES))
        with TemporaryDirectory() as folder:
            (Path(folder) / f"{older}.py.gz").write_bytes(gzip.compress(b"pass"))
            with patch("artifact_pipeline.legacy_engine.OLDER_FOLDER", Path(folder)):
                with self.assertRaisesRegex(ValueError, "stored legacy file"):
                    has_current_heuristic(older)

    def load(self, changes):
        """Load a bundle whose fallback has the changes, and return it."""
        with TemporaryDirectory() as folder:
            path = make_bundle(Path(folder))
            manifest = json.loads(path.read_text(encoding="utf-8"))
            manifest["fallback"].update(changes)
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with SixLayerPolicy(path) as policy:
                return policy.manifest["fallback"]

    def test_loader_accepts_the_simulator_from_the_305_bundle_build(self):
        # Check the pre-#269 source independently of the loader's registry.
        digest = "aee99331360394f417853707cd755b66642e5a29590e9cfae50f94dcadda36ed"
        self.assertEqual(self.load({"source_sha256": digest})["source_sha256"], digest)

    def test_the_loader_accepts_only_the_current_and_named_files(self):
        for digest in (LEGACY_SHA256, *OLDER_LEGACY_SOURCES):
            last = "0" if digest[-1] != "0" else "1"
            with self.subTest(digest=digest):
                fallback = self.load({"source_sha256": digest})
                self.assertEqual(fallback["source_sha256"], digest)
            for field, value in (
                ("identity", "legacy-heuristic-v2"),
                ("fingerprint", "0" * 64),
                ("source_sha256", digest[:-1] + last),
            ):
                with self.subTest(digest=digest, field=field):
                    with self.assertRaisesRegex(ValueError, f"engine: {field}$"):
                        self.load({"source_sha256": digest, field: value})
            for wrong in (digest[:8], digest[:-1], digest + "0", digest.upper()):
                with self.subTest(wrong=wrong):
                    with self.assertRaisesRegex(ValueError, "engine: source_sha256$"):
                        self.load({"source_sha256": wrong})
        for digest in ("0" * 64, "72eb8a5", "", None, []):
            with self.subTest(digest=digest):
                with self.assertRaisesRegex(ValueError, "engine: source_sha256$"):
                    self.load({"source_sha256": digest})


class OneReadingTest(unittest.TestCase):
    """Run the bytes that were hashed, whatever an ordinary import would find."""

    def output(self, script, folder, **environment):
        """Return what a fresh interpreter in the folder prints."""
        return subprocess.run(
            [sys.executable, "-c", script],
            cwd=folder,
            env={
                **os.environ,
                "PYTHONPATH": str(LEGACY_SOURCE.parent),
                # Optimized bytecode has another file name.
                "PYTHONOPTIMIZE": str(sys.flags.optimize),
                **environment,
            },
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def choices(self, folder, **environment):
        """Return the opening an ordinary import and the adapter each choose."""
        script = (
            "import simulate_cribbage_games as found\n"
            "from artifact_pipeline import adapter\n"
            f"print(adapter.legacy_select_play_rank({OPENING}))\n"
            "adapter.Card = found.Card\n"
            "adapter.DEFAULT_SELECT_PLAY = found.DEFAULT_SELECT_PLAY\n"
            f"print(adapter.legacy_select_play_rank({OPENING}))\n"
        )
        ours, ordinary = map(int, self.output(script, folder, **environment).split())
        return ordinary, ours

    def test_neither_a_shadowing_copy_nor_stale_bytecode_is_run(self):
        edited = LEGACY_BYTES.replace(*LOW_LEAD)
        with TemporaryDirectory() as folder:
            self.assertEqual(self.choices(folder), (3, 3))
            prefix = write_stale_bytecode(LEGACY_SOURCE, edited, Path(folder))
            stale = self.choices(folder, PYTHONPYCACHEPREFIX=prefix)
            self.assertEqual(stale, (7, 3))
        with TemporaryDirectory() as folder:
            (Path(folder) / LEGACY_SOURCE.name).write_bytes(edited)
            self.assertEqual(self.choices(folder), (7, 3))

    def test_an_edit_before_the_first_use_is_not_run(self):
        # A bundle can be checked long before the first card needs the module,
        # so edit a real copy of the project in between.
        with TemporaryDirectory() as folder:
            simulator = Path(folder) / LEGACY_SOURCE.name
            simulator.write_bytes(LEGACY_BYTES)
            shutil.copytree(
                Path(adapter.__file__).parent,
                Path(folder) / "artifact_pipeline",
                ignore=shutil.ignore_patterns("test_*", "fixtures", "__pycache__"),
            )
            script = (
                "from pathlib import Path\n"
                "from artifact_pipeline import legacy_engine\n"
                f"path = Path({simulator.name!r})\n"
                f"path.write_bytes(path.read_bytes().replace(*{LOW_LEAD!r}))\n"
                "from artifact_pipeline import adapter\n"
                f"print(adapter.legacy_select_play_rank({OPENING}))\n"
            )
            self.assertEqual(self.output(script, folder, PYTHONPATH=folder), "3\n")
            self.assertNotEqual(simulator.read_bytes(), LEGACY_BYTES)

    def test_neither_legacy_module_can_be_reloaded(self):
        card = adapter.Card(3, 0)
        # A refused reload must also leave the bytes and their hash in step.
        with patch.object(legacy_engine, "LEGACY_BYTES", b"first"):
            for module in (legacy_engine, legacy_simulator):
                with self.subTest(module=module.__name__):
                    with self.assertRaisesRegex(ImportError, "Restart Python"):
                        importlib.reload(module)
            self.assertEqual(legacy_engine.LEGACY_BYTES, b"first")
        self.assertIs(type(pickle.loads(pickle.dumps(card))), adapter.Card)

    def test_another_process_can_read_a_pickled_card(self):
        card = pickle.dumps(adapter.Card(3, 0))
        with TemporaryDirectory() as folder:
            script = f"import pickle; print(pickle.loads({card!r}).index)"
            self.assertEqual(self.output(script, folder), "3\n")

    def test_the_module_keeps_the_simulators_file_for_coverage(self):
        code = vars(legacy_simulator)["index_count"].__code__
        self.assertEqual(code.co_filename, str(LEGACY_SOURCE))
        loader = legacy_engine.BytesLoader(LEGACY_BYTES, LEGACY_SOURCE)
        self.assertEqual(loader.get_source("any"), LEGACY_BYTES.decode())


if __name__ == "__main__":
    unittest.main()
