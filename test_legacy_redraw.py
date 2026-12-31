"""A redrawn deal keeps its discard choice, and leftover replay ends it early."""

import contextlib
import io
import itertools
import random
import sys
import threading
import time
import unittest
from typing import Any
from unittest.mock import patch

import simulate_cribbage_games as sim
from test_legacy_go_replay import NO_STORE


class TestRedraw(unittest.TestCase):
    def test_pone_keeps_after_dealer_discards_required_card(self):
        self.check_keeps(1, pone_deal="AC,2D,3H,4S,5C,6D", dealer_keep="9H")

    def test_dealer_keeps_after_winning_cut_before_lead(self):
        self.check_keeps(
            0,
            dealer_deal="5S,6D,7H,8C,9S,TC",
            pone_keep="2C,3D,4H,5C",
            dealer_score=119,
            replay="2C",
        )

    def check_keeps(
        self,
        seed,
        pone_deal="",
        dealer_deal="",
        pone_keep="",
        dealer_keep="",
        dealer_score=0,
        replay="",
    ):
        statistics: Any = {}
        with contextlib.redirect_stdout(io.StringIO()), patch.object(
            sim, "random", random.Random(seed)
        ):
            sim.simulate_games(
                15,
                15,
                1,
                sim.Points(0),
                sim.Points(dealer_score),
                sim.parse_cards(pone_deal),
                sim.parse_cards(dealer_deal),
                sim.parse_cards(pone_keep),
                sim.parse_cards(dealer_keep),
                None,
                list(sim.parse_cards(replay)),
                statistics,
                threading.Lock(),
                sim.DEFAULT_SELECT_PONE_KEPT_CARDS,
                None,
                bool(pone_deal),
                sim.DEFAULT_SELECT_DEALER_KEPT_CARDS,
                None,
                bool(dealer_deal),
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
        self.assertEqual(len(statistics), 15)
        for stats in statistics.values():
            self.assertEqual(
                len(stats["first_pone_minus_first_dealer_total_points"]), 1
            )

    def test_trailing_go_rejects_before_scoring_or_dealing_again(self):
        self.check_leftover("2C,3D,4H,5S,6C,7D,Go,Go,8H,9S,Go", None)

    def test_an_unplayed_candidate_rejects_before_scoring(self):
        self.check_leftover("2C,3D,4H,5S,6C,7D,Go,Go,8H,9S", sim.Card.from_string("2C"))

    def check_leftover(self, plays, candidate):
        pone = sim.parse_cards("2C,4H,6C,8H")
        dealer = sim.parse_cards("3D,5S,7D,9S")
        starter = sim.Card.from_string("AH")
        deck = [c for c in sim.DECK_LIST if c not in pone + dealer + [starter]]
        history = sim.parse_play_actions(plays)
        with patch.object(
            sim, "score_hand_and_starter", wraps=sim.score_hand_and_starter
        ) as score:
            result = sim.simulate_game(
                [],
                [],
                deck,
                pone,
                dealer,
                starter,
                2,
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
                NO_STORE,
                True,
                True,
                itertools.cycle(()),
                itertools.cycle(()),
                set(),
                sim.Points(0),
                sim.Points(0),
                candidate,
                history,
                True,
            )
        self.assertIsNone(result)
        score.assert_not_called()

    def test_a_dropped_pone_keep_is_not_chosen_again(self):
        self.check_dropped("5C,5D,5H,JS,2C,9D", "")

    def test_a_dropped_dealer_keep_is_not_chosen_again(self):
        self.check_dropped("", "5C,5D,5H,JS,2C,9D")

    def check_dropped(self, pone_deal, dealer_deal):
        statistics: Any = {}
        with contextlib.redirect_stdout(io.StringIO()) as output, patch.object(
            sim, "random", random.Random(0)
        ):
            sim.simulate_games(
                1500,
                1500,
                1,
                sim.Points(0),
                sim.Points(0),
                sim.parse_cards(pone_deal),
                sim.parse_cards(dealer_deal),
                sim.parse_cards(""),
                sim.parse_cards(""),
                None,
                [],
                statistics,
                threading.Lock(),
                sim.DEFAULT_SELECT_PONE_KEPT_CARDS,
                None,
                bool(pone_deal),
                sim.DEFAULT_SELECT_DEALER_KEPT_CARDS,
                None,
                bool(dealer_deal),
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
                500,
                True,
                99.9,
                time.time_ns(),
                False,
            )
        counts = [
            len(stats["first_pone_minus_first_dealer_total_points"])
            for stats in statistics.values()
        ]
        self.assertEqual(sum(counts), 1500)
        # Dropped keeps stop early and the rest take their share.
        self.assertLess(min(counts), 100, output.getvalue()[-200:])
        self.assertGreater(max(counts), 100)
