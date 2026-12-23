"""Older legacy files the policy loader accepts choose the current file's cards."""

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
from artifact_pipeline.six_layer_policy import OLDER_LEGACY_SOURCES, SixLayerPolicy
from artifact_pipeline.test_fixed_policy_fixtures import make_bundle

FIXTURES = Path(__file__).parent / "fixtures" / "legacy"
RANKS = range(13)
RANDOM_STATES = 60_000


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
    with patch.dict(sys.modules, {name: module}), chdir(folder):
        spec.loader.exec_module(module)
    module.expected_random_opponent_discard_crib_points_cache.close()
    return module


def pegging_states():
    """Yield (legal ranks, count, cards since the last reset).

    First every sequence of up to three cards with every legal choice of one or
    two ranks, which is every pairwise preference there. Then random deals of
    both hands, for longer sequences and wider choices.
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
    """Accept a named older file only while its heuristic plays the same cards."""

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
