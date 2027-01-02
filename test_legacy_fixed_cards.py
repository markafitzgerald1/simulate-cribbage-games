"""Cards specified for the first hand stay in the deck for later hands."""

import contextlib
import io
import itertools
import random
import unittest
from typing import Any, List, Set, Tuple, cast
from unittest.mock import patch

import simulate_cribbage_games as sim

PONE_DEALT = sim.parse_cards("KS,5S,AH,4H,7C,8C")


class TestLaterHandsUseTheWholeDeck(unittest.TestCase):
    def test_every_later_hand_is_dealt_and_cut_from_the_whole_deck(self) -> None:
        starter = sim.Card.from_string("2H")
        fixed = PONE_DEALT + [starter]
        draws: List[Tuple[int, int]] = []
        populations: List[Set[Any]] = []
        samples: List[List[Any]] = []
        sample = random.sample

        def recording_sample(population, k):
            draws.append((len(population), k))
            populations.append(set(population))
            samples.append(sample(population, k))
            return samples[-1]

        with patch.object(random, "sample", recording_sample):
            with contextlib.redirect_stdout(io.StringIO()):
                sim.simulate_game(
                    list(PONE_DEALT),
                    [],
                    [card for card in sim.DECK_LIST if card not in fixed],
                    [],
                    [],
                    starter,
                    3,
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
                    cast(Any, {}),
                    True,
                    True,
                    itertools.cycle(()),
                    itertools.cycle(()),
                    set(),
                    sim.Points(0),
                    sim.Points(0),
                    None,
                    [],
                    True,
                )

        # Hand 1 deals the unspecified six; each later hand deals twelve and cuts.
        self.assertEqual(draws, [(45, 6), (52, 12), (40, 1), (52, 12), (40, 1)])
        # The sizes alone would pass a deck of the wrong cards.
        for deal in (1, 3):
            self.assertEqual(populations[deal], sim.DECK_SET)
            self.assertEqual(
                populations[deal + 1], sim.DECK_SET.difference(samples[deal])
            )


if __name__ == "__main__":
    unittest.main()
