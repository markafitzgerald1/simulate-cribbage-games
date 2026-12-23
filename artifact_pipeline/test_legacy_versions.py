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


def bound_names(statement):
    """Return the module names a top-level statement defines or changes."""
    if isinstance(statement, (ast.FunctionDef, ast.ClassDef)):
        return {statement.name}
    names = set()
    for node in ast.walk(statement):
        if isinstance(node, ast.alias):
            names.add(node.asname or node.name.split(".")[0])
        elif isinstance(getattr(node, "ctx", None), (ast.Store, ast.Del)):
            while isinstance(node, (ast.Attribute, ast.Subscript, ast.Starred)):
                node = node.value
            if isinstance(node, ast.Name):
                names.add(node.id)
    return names


def heuristic_code(source):
    """Return every top-level statement the pegging heuristic can depend on.

    It follows names from DEFAULT_SELECT_PLAY through whole statements, so it
    can take in too much but not too little: a local variable that shares a
    module name brings that name's statements along. Comments and positions do
    not count. The `__main__` block never runs on import.
    """
    statements = [
        statement
        for statement in ast.parse(source).body
        if not (
            isinstance(statement, ast.If)
            and "__name__" in {getattr(n, "id", None) for n in ast.walk(statement.test)}
        )
    ]
    bound = [bound_names(statement) for statement in statements]
    reached, wanted, seen = set(), ["DEFAULT_SELECT_PLAY"], set()
    while wanted:
        name = wanted.pop()
        if name in seen:
            continue
        seen.add(name)
        for index, names in enumerate(bound):
            if name in names and index not in reached:
                reached.add(index)
                wanted += [
                    node.id
                    for node in ast.walk(statements[index])
                    if isinstance(node, ast.Name)
                ]
    return [ast.dump(statements[index]) for index in sorted(reached)]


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

    def test_the_code_comparison_reaches_what_the_heuristic_uses(self):
        # A change in any rule, helper, constant or card type must count, and
        # so must rebinding or changing one later in the file. The long-run tie
        # is a change the choice test's sample misses.
        current = LEGACY_SOURCE.read_text(encoding="utf-8")
        code = heuristic_code(current)
        for old, new in (
            ("play_run_length > best_play_run_length", "play_run_length >= 6"),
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
            "Card.count = 1",
            "from random import choice as play_run",
            "del FIFTEEN_COUNT",
        ):
            with self.subTest(line=line):
                self.assertNotEqual(heuristic_code(f"{current}\n{line}\n"), code)
        self.assertEqual(heuristic_code(f"{current}\nunrelated = 1  # note\n"), code)
        self.assertLess(len(code), 60)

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
