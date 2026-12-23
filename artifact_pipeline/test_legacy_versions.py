"""Older legacy files the policy loader accepts hold the current heuristic."""

import ast
from contextlib import chdir
import gzip
import hashlib
import importlib.util
from itertools import combinations, product
import json
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from artifact_pipeline import adapter
from artifact_pipeline.pegging import rank_count
from artifact_pipeline.six_layer_policy import (
    LEGACY_SOURCE,
    OLDER_LEGACY_SOURCES,
    SixLayerPolicy,
)
from artifact_pipeline.test_fixed_policy_fixtures import make_bundle

FIXTURES = Path(__file__).parent / "fixtures" / "legacy"
RANKS = range(13)
RANDOM_STATES = 60_000
CACHE = "expected_random_opponent_discard_crib_points_cache"


def older_source(digest):
    """Return an accepted older file's bytes, checked against its hash."""
    source = gzip.decompress((FIXTURES / f"{digest}.py.gz").read_bytes())
    if hashlib.sha256(source).hexdigest() != digest:
        raise ValueError(f"The stored legacy file is not {digest}")
    return source


def load_older(digest, folder):
    """Import an older file beside the current one, as a separate module."""
    name = f"legacy_{digest[:8]}"
    path = Path(folder) / f"{name}.py"
    path.write_bytes(older_source(digest))
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    # Its dataclasses look their module up, and it opens a cache in the working
    # directory on import.
    try:
        with patch.dict(sys.modules, {name: module}), chdir(folder):
            spec.loader.exec_module(module)
    finally:
        cache = getattr(module, CACHE, None)
        if cache is not None:
            cache.close()
    return module


MAIN_TEST = ast.dump(ast.parse('__name__ == "__main__"', mode="eval").body)


def names_in(nodes):
    """Return every plain name the nodes mention."""
    return {
        node.id
        for root in nodes
        for node in ast.walk(root)
        if isinstance(node, ast.Name)
    }


def import_time(statement):
    """Return the parts of a top-level statement that an import runs.

    A function's are two groups, its decorators and then its defaults, so one
    expression cannot stand in for the other.
    """
    if isinstance(statement, ast.FunctionDef):
        defaults = [*statement.args.defaults, *filter(None, statement.args.kw_defaults)]
        groups = (statement.decorator_list, defaults)
        return [ast.Tuple(group) for group in groups] if any(groups) else []
    if isinstance(statement, ast.If) and ast.dump(statement.test) == MAIN_TEST:
        return statement.orelse
    return [statement]


def heuristic_code(source):
    """Return, in order, all the code that could decide the heuristic's plays.

    That is everything an import runs, and every function reachable by name
    from there, which includes DEFAULT_SELECT_PLAY. Only the bodies and plain
    parameters of the other functions are left out, and the `__main__` block,
    which an import never runs. Positions and comments do not count. A function
    looked up by a string would not be followed; the file has none today, and
    adding one to the heuristic is itself a difference.
    """
    statements = ast.parse(source).body
    wanted = names_in(node for each in statements for node in import_time(each))
    reached = set()
    while wanted:
        name = wanted.pop()
        bodies = [
            each
            for each in statements
            if isinstance(each, ast.FunctionDef) and each.name == name
        ]
        if bodies and name not in reached:
            reached.add(name)
            wanted |= names_in(bodies)
    return [
        (getattr(each, "name", None), ast.dump(node))
        for each in statements
        for node in (
            [each] if getattr(each, "name", None) in reached else import_time(each)
        )
    ]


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


class OlderLegacySourcesTest(unittest.TestCase):
    """Accept a named older file only while its heuristic is the current one."""

    def test_older_files_hold_the_current_heuristic_code(self):
        current = LEGACY_SOURCE.read_text(encoding="utf-8")
        code = heuristic_code(current)
        for digest, commit in OLDER_LEGACY_SOURCES.items():
            with self.subTest(commit=commit):
                self.assertEqual(heuristic_code(older_source(digest)), code)

    def test_the_code_comparison_sees_any_change_that_could_matter(self):
        current = LEGACY_SOURCE.read_text(encoding="utf-8")
        code = heuristic_code(current)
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
                self.assertNotEqual(heuristic_code(current.replace(old, new)), code)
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
                self.assertNotEqual(heuristic_code(f"{current}\n{line}\n"), code)
        # The same expressions, on another function or in another role.
        helper = "\n\ndef first(x): return x\n\n\ndef second(x): return x\n"
        placed = [
            heuristic_code(current + helper.replace(old, new))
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
                self.assertEqual(heuristic_code(f"{current}\n{line}\n"), code)

    def test_older_files_choose_the_same_cards_as_the_current_one(self):
        states = list(pegging_states())
        self.assertGreater(len(states), 200_000)
        choices = [adapter.legacy_select_play_rank(*state) for state in states]
        self.assertTrue(OLDER_LEGACY_SOURCES)
        for digest, commit in OLDER_LEGACY_SOURCES.items():
            with self.subTest(commit=commit), TemporaryDirectory() as folder:
                older = load_older(digest, folder)
                self.assertIsNot(older.DEFAULT_SELECT_PLAY, adapter.DEFAULT_SELECT_PLAY)
                with patch.multiple(
                    adapter,
                    Card=older.Card,
                    DEFAULT_SELECT_PLAY=older.DEFAULT_SELECT_PLAY,
                ):
                    for state, choice in zip(states, choices, strict=True):
                        if adapter.legacy_select_play_rank(*state) != choice:
                            self.fail(f"The choice changed at {state}")

    def test_the_loader_accepts_only_the_current_and_named_files(self):
        with TemporaryDirectory() as folder:
            path = make_bundle(Path(folder))
            manifest = json.loads(path.read_text(encoding="utf-8"))
            for digest in (
                manifest["fallback"]["source_sha256"],
                *OLDER_LEGACY_SOURCES,
            ):
                manifest["fallback"]["source_sha256"] = digest
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.subTest(digest=digest), SixLayerPolicy(path) as policy:
                    self.assertEqual(
                        policy.manifest["fallback"]["source_sha256"], digest
                    )
            for digest in ("0" * 64, "72eb8a5", None):
                manifest["fallback"]["source_sha256"] = digest
                path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.subTest(digest=digest), self.assertRaisesRegex(
                    ValueError, "Fallback identity"
                ):
                    SixLayerPolicy(path)
