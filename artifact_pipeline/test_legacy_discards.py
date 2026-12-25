"""Tests for the older discard rules on the strength ladder (#263).

The oracles enumerate physical cards: every unseen starter, and for the crib
every opponent discard pair, scored by the legacy rank scorer. The legacy
keep functions instead weight rank counts, so a counting slip there or in the
wrapper shows up as a keep that is not the oracle's best.
"""

from __future__ import annotations

from collections import Counter
from functools import cache
import itertools
import random
import unittest

from artifact_pipeline.adapter import (
    DEFAULT_SELECT_DEALER_KEPT_CARDS,
    DEFAULT_SELECT_PONE_KEPT_CARDS,
    Card,
    cached_pairs_runs_and_fifteens_points,
    keep_max_pre_cut_hand_points_ignoring_suit,
)
from artifact_pipeline.generate_play_table import PHYSICAL_DECK
from artifact_pipeline.ladder_game import score_cards
from artifact_pipeline.legacy_discards import LEGACY_RULES, LegacyDiscardRule
from artifact_pipeline.pegging import DEALER, PONE, ROLES
from artifact_pipeline.table_discards import TableDiscardRule, load_crib_table
from artifact_pipeline.test_table_discards import crib_json

ALL_ZERO = [(2, 1), (3, 2), (6, 0), (8, 1), (10, 0), (12, 3)]


def ranks_points(cards):
    return cached_pairs_runs_and_fifteens_points(tuple(sorted(r for r, _ in cards)))


@cache
def random_opponent_crib(low, high):
    """Mean crib points, suits ignored, over every starter and opponent pair."""
    discards = [(low, 0), (high, 1)]
    rest = [card for card in PHYSICAL_DECK if card not in discards]
    total = count = 0
    for starter in rest:
        others = [card for card in rest if card != starter]
        for pair in itertools.combinations(others, 2):
            total += ranks_points([*discards, *pair, starter])
            count += 1
    return total / count


def default_value(role, kept, dealt):
    starters = [card for card in PHYSICAL_DECK if card not in dealt]
    hand = sum(ranks_points([*kept, s]) for s in starters) / len(starters)
    low, high = sorted(rank for rank, _ in dealt if (rank, _) not in kept)
    crib = random_opponent_crib(low, high)
    return hand + (crib if role == DEALER else -crib)


def keeps(dealt):
    return [tuple(kept) for kept in itertools.combinations(sorted(dealt), 4)]


def deals(count, seed):
    rng = random.Random(seed)
    return [sorted(rng.sample(PHYSICAL_DECK, 6)) for _ in range(count)]


class TestLegacyKeepFunctions(unittest.TestCase):
    """Cover the legacy functions the rules call, line for line."""

    def test_pre_cut_keeps_the_best_four_ranks(self):
        for dealt in [*deals(80, 1), ALL_ZERO]:
            kept = keep_max_pre_cut_hand_points_ignoring_suit(
                [Card(rank, suit) for rank, suit in dealt]
            )
            kept = [(card.index, card.suit) for card in kept]
            self.assertEqual(
                ranks_points(kept), max(ranks_points(k) for k in keeps(dealt))
            )

    def test_the_default_maximizes_hand_plus_or_minus_random_crib(self):
        for dealt in deals(12, 2):
            cards = [Card(rank, suit) for rank, suit in dealt]
            for role, choose in (
                (DEALER, DEFAULT_SELECT_DEALER_KEPT_CARDS),
                (PONE, DEFAULT_SELECT_PONE_KEPT_CARDS),
            ):
                kept = [(card.index, card.suit) for card in choose(cards)]
                best = max(default_value(role, k, dealt) for k in keeps(dealt))
                self.assertAlmostEqual(
                    default_value(role, kept, dealt), best, places=12
                )

    def test_seat_changes_the_default_keep(self):
        # Pone throws the Fives away from its own hand less readily than a
        # dealer, who gains them in the crib.
        dealt = [(4, 0), (4, 1), (9, 2), (10, 3), (11, 0), (12, 1)]
        rule = LEGACY_RULES["legacy-default"]
        dealer = rule.select_discard(DEALER, dealt, random.Random(0))
        pone = rule.select_discard(PONE, dealt, random.Random(0))
        self.assertNotEqual(sorted(dealer[0]), sorted(pone[0]))
        for role, (kept, _) in ((DEALER, dealer), (PONE, pone)):
            best = max(default_value(role, k, dealt) for k in keeps(dealt))
            self.assertAlmostEqual(default_value(role, kept, dealt), best, places=12)


class TestLegacyDiscardRule(unittest.TestCase):
    def test_returns_the_cards_the_function_chose_and_the_rest(self):
        seen = []

        def first_four(cards):
            seen.append([(card.index, card.suit) for card in cards])
            return cards[:4]

        rule = LegacyDiscardRule(first_four, first_four)
        dealt = deals(1, 3)[0]
        kept, discarded = rule.select_discard(PONE, dealt, random.Random(5))
        self.assertEqual(kept, tuple(sorted(seen[0][:4])))
        self.assertEqual(discarded, tuple(sorted(seen[0][4:])))
        self.assertEqual(sorted(seen[0]), sorted(dealt))

    def test_routes_each_seat_to_its_function(self):
        calls = []
        rule = LegacyDiscardRule(
            lambda cards: calls.append("pone") or cards[:4],
            lambda cards: calls.append("dealer") or cards[:4],
        )
        dealt = deals(1, 4)[0]
        rule.select_discard(DEALER, dealt, random.Random(0))
        rule.select_discard(PONE, dealt, random.Random(0))
        self.assertEqual(calls, ["dealer", "pone"])

    def test_the_stream_shuffles_so_no_suit_is_favoured(self):
        # Pre-cut keeps 2-6-7-8 (7 points); which Two depends only on order.
        dealt = [(1, 0), (1, 2), (5, 0), (6, 1), (7, 1), (12, 0)]
        rule = LEGACY_RULES["pre-cut"]
        twos = Counter()
        for seed in range(400):
            kept, _ = rule.select_discard(DEALER, dealt, random.Random(seed))
            self.assertEqual([card[0] for card in kept], [1, 5, 6, 7])
            twos[kept[0]] += 1
        # Each Two is kept about 200 times (sd 10).
        self.assertEqual(set(twos), {(1, 0), (1, 2)})
        self.assertTrue(all(150 < n < 250 for n in twos.values()), twos)

    def test_each_named_rule_keeps_its_own_best(self):
        for dealt in deals(40, 8):
            kept, _ = LEGACY_RULES["pre-cut"].select_discard(
                PONE, dealt, random.Random(1)
            )
            self.assertEqual(
                ranks_points(kept), max(ranks_points(k) for k in keeps(dealt))
            )
        for dealt in deals(6, 9):
            for role in ROLES:
                kept, _ = LEGACY_RULES["legacy-default"].select_discard(
                    role, dealt, random.Random(1)
                )
                best = max(default_value(role, k, dealt) for k in keeps(dealt))
                self.assertAlmostEqual(
                    default_value(role, kept, dealt), best, places=12
                )

    def test_rules_are_deterministic_per_stream(self):
        dealt = deals(1, 6)[0]
        for rule in LEGACY_RULES.values():
            for role in ROLES:
                self.assertEqual(
                    rule.select_discard(role, dealt, random.Random(9)),
                    rule.select_discard(role, dealt, random.Random(9)),
                )


class TestHandOver48Starters(unittest.TestCase):
    def test_counts_the_players_own_discards_as_starters(self):
        rule = TableDiscardRule(hand_starters=48)
        for dealt in deals(30, 7):
            for kept in keeps(dealt):
                starters = [card for card in PHYSICAL_DECK if card not in kept]
                expected = sum(score_cards(kept, s, False) for s in starters) / 48
                for role in ROLES:
                    self.assertAlmostEqual(
                        rule.keep_value(role, kept, dealt), expected, places=12
                    )

    def test_the_crib_still_counts_only_unseen_starters(self):
        crib = load_crib_table(crib_json())
        for dealt in deals(10, 10):
            for kept in keeps(dealt):
                for role in ROLES:
                    self.assertAlmostEqual(
                        TableDiscardRule(crib, hand_starters=48).keep_value(
                            role, kept, dealt
                        )
                        - TableDiscardRule(hand_starters=48).keep_value(
                            role, kept, dealt
                        ),
                        TableDiscardRule(crib).keep_value(role, kept, dealt)
                        - TableDiscardRule().keep_value(role, kept, dealt),
                        places=12,
                    )

    def test_rejects_other_starter_counts(self):
        with self.assertRaisesRegex(ValueError, "46 or 48"):
            TableDiscardRule(hand_starters=47)


class TestWhichSimulatorRuns(unittest.TestCase):
    def test_the_rules_run_the_simulator_that_was_hashed(self):
        functions = [
            function
            for name in ("pre-cut", "legacy-default")
            for function in (LEGACY_RULES[name].pone, LEGACY_RULES[name].dealer)
        ]
        self.assertEqual(
            [function.__module__ for function in functions],
            ["artifact_pipeline.legacy_simulator"] * 4,
        )


if __name__ == "__main__":
    unittest.main()
