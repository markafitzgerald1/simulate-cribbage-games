"""A replayed "Go" must come from a hand that has no playable card."""

import contextlib
import io
import itertools
import random
import sys
import threading
import time
import unittest
from typing import Any, List, cast
from unittest.mock import patch

import simulate_cribbage_games as sim

# Pone leads a king, dealer a king, pone a queen: the count is 30.
HISTORY: List[sim.PlayAction] = [*sim.parse_cards("KS,KD,QS"), sim.Go()]
# Neither call reads the tally shelf or shares statistics between processes.
NO_STORE = cast(Any, {})
PONE_KEPT = sim.parse_cards("KS,QS,AH,AC")


def _simulate(
    dealer_kept: str,
    cut="2H",
    dealer_score=0,
    history=HISTORY,
    candidate=None,
    simulations=None,
):
    fixed = PONE_KEPT + sim.parse_cards(dealer_kept)
    starter = sim.Card.from_string(cut)
    with contextlib.redirect_stdout(io.StringIO()):
        return sim.simulate_game(
            [],
            [],
            [card for card in sim.DECK_LIST if card not in fixed + [starter]],
            list(PONE_KEPT),
            sim.parse_cards(dealer_kept),
            starter,
            1,
            sim.DEFAULT_SELECT_PONE_KEPT_CARDS,
            None,
            False,
            sim.DEFAULT_SELECT_DEALER_KEPT_CARDS,
            None,
            False,
            sim.DEFAULT_SELECT_PLAY,
            simulations,
            sim.DEFAULT_SELECT_PLAY,
            simulations,
            None,
            None,
            False,
            False,
            False,
            NO_STORE,
            True,
            True,
            itertools.cycle(()),
            itertools.cycle(()),
            set(),
            sim.Points(0),
            sim.Points(dealer_score),
            candidate,
            list(history),
            True,
        )


class TestReplayedGo(unittest.TestCase):
    def test_deal_that_could_have_played_is_rejected(self) -> None:
        self.assertIsNone(_simulate("KD,AD,7C,8C"))

    def test_deal_that_could_not_play_is_accepted(self) -> None:
        self.assertIsNotNone(_simulate("KD,5D,7C,8C"))

    def test_winning_cut_cannot_supply_a_replay_sample(self) -> None:
        self.assertIsNone(_simulate("KD,5D,7C,8C", "JH", 119))
        self.assertIsNotNone(_simulate("KD,5D,7C,8C", "JH", 119, []))

    def test_winning_pair_must_leave_no_actions_pending(self) -> None:
        pair = HISTORY[:2]
        self.assertIsNone(_simulate("KD,5D,7C,8C", dealer_score=119))
        self.assertIsNone(
            _simulate("KD,5D,7C,8C", "2H", 119, pair, sim.Card.from_string("QS"))
        )
        self.assertIsNotNone(_simulate("KD,5D,7C,8C", "2H", 119, pair))

    def test_winning_candidate_precedes_a_fresh_rollout(self) -> None:
        with patch.object(sim, "play_based_on_simulation", side_effect=AssertionError):
            result = _simulate("KD,5D,7C,8C", "2H", 119, HISTORY[:1], HISTORY[1], 1)
        self.assertEqual(result.score.first_dealer_play, 2)

    def test_over_count_candidate_is_skipped_without_redrawing(self) -> None:
        result = _simulate(
            "KD,5D,7C,8C", history=HISTORY[:3], candidate=sim.Card.from_string("5D")
        )
        self.assertTrue(
            result.non_kept_card_kept_or_non_kept_initial_played_card_played
        )

    def test_history_no_deal_can_fit_stops_with_an_error(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, "Go"):
                sim.simulate_games(
                    1,
                    1,
                    1,
                    sim.Points(0),
                    sim.Points(0),
                    [],
                    [],
                    list(PONE_KEPT),
                    sim.parse_cards("KD,AD,7C,8C"),
                    sim.Card.from_string("2H"),
                    list(HISTORY),
                    NO_STORE,
                    threading.Lock(),
                    sim.DEFAULT_SELECT_PONE_KEPT_CARDS,
                    None,
                    False,
                    sim.DEFAULT_SELECT_DEALER_KEPT_CARDS,
                    None,
                    False,
                    sim.DEFAULT_SELECT_PLAY,
                    None,
                    sim.DEFAULT_SELECT_PLAY,
                    None,
                    None,
                    None,
                    False,
                    False,
                    False,
                    False,
                    NO_STORE,
                    True,
                    True,
                    True,
                    True,
                    sys.maxsize,
                    False,
                    95,
                    time.time_ns(),
                    False,
                )


class TestRedrawKeepsThePostInitialPlay(unittest.TestCase):
    def test_mixed_rejections_keep_both_plays(self) -> None:
        with patch.object(sim, "random", random.Random(1)):
            self.check_samples("", sim.Card.from_string("6D"))

    def test_each_possible_play_is_simulated_as_often_as_asked(self) -> None:
        simulate_game = sim.simulate_game
        calls = itertools.count()

        def reject_every_other_deal(*args):
            return simulate_game(*args) if next(calls) % 2 else None

        with patch.object(sim, "simulate_game", reject_every_other_deal):
            self.check_samples("2C,TD,JD,KC", None)

    def check_samples(self, dealer, starter):
        dealt = sim.parse_cards("KS,QS,AH,9C")
        statistics: Any = {}
        with contextlib.redirect_stdout(io.StringIO()):
            sim.simulate_games(
                2,
                2,
                1,
                sim.Points(0),
                sim.Points(0),
                list(dealt),
                [],
                list(dealt),
                sim.parse_cards(dealer) if dealer else [],
                starter,
                [*sim.parse_cards("KS,2C,QS"), sim.Go()],
                statistics,
                threading.Lock(),
                sim.DEFAULT_SELECT_PONE_KEPT_CARDS,
                None,
                False,
                sim.DEFAULT_SELECT_DEALER_KEPT_CARDS,
                None,
                False,
                sim.DEFAULT_SELECT_PLAY,
                None,
                sim.DEFAULT_SELECT_PLAY,
                None,
                None,
                None,
                False,
                False,
                False,
                False,
                NO_STORE,
                True,
                True,
                True,
                True,
                sys.maxsize,
                False,
                95,
                time.time_ns(),
                False,
            )

        samples = {
            key[1]: len(value["first_pone_minus_first_dealer_total_points"])
            for key, value in statistics.items()
        }
        self.assertEqual(samples, {card: 1 for card in sim.parse_cards("AH,9C")})


class TestRareHistoryIsNotGivenUpOn(unittest.TestCase):
    def test_last_allowed_attempt_and_reset(self) -> None:
        self.run_attempts(2, 200_000)

    def test_stops_on_rejection_two_hundred_thousand(self) -> None:
        with self.assertRaisesRegex(ValueError, "200000"):
            self.run_attempts(1, 200_001)

    def run_attempts(self, games, accept_every):
        simulate_game = sim.simulate_game
        calls = itertools.count(1)

        def accept_after_many(*args):
            return simulate_game(*args) if next(calls) % accept_every == 0 else None

        statistics: Any = {}
        self.addCleanup(lambda: self.assertEqual(next(calls) - 1, games * 200_000))
        with contextlib.redirect_stdout(io.StringIO()), patch.object(
            sim, "simulate_game", accept_after_many
        ):
            sim.simulate_games(
                games,
                games,
                1,
                sim.Points(0),
                sim.Points(0),
                [],
                [],
                list(PONE_KEPT),
                sim.parse_cards("KD,5D,7C,8C"),
                sim.Card.from_string("2H"),
                list(HISTORY),
                statistics,
                threading.Lock(),
                sim.DEFAULT_SELECT_PONE_KEPT_CARDS,
                None,
                False,
                sim.DEFAULT_SELECT_DEALER_KEPT_CARDS,
                None,
                False,
                sim.DEFAULT_SELECT_PLAY,
                None,
                sim.DEFAULT_SELECT_PLAY,
                None,
                None,
                None,
                False,
                False,
                False,
                False,
                NO_STORE,
                False,
                True,
                True,
                True,
                sys.maxsize,
                False,
                95,
                time.time_ns(),
                False,
            )

        self.assertEqual(len(statistics), 1)


if __name__ == "__main__":
    unittest.main()
