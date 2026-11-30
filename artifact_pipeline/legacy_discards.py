"""Discard rules the simulator used before its tables (issue #263).

These wrap the immutable legacy simulator's own keep functions, so a rung is
the rule the simulator actually played, quirks included:

- pre-cut keeps the four ranks that score most before the starter is cut.
- legacy-default keeps the four ranks with the most hand points over the 46
  unseen starters, plus the crib's expected points when dealing or minus them
  when not, against an opponent who discards two uniformly random cards.
  That crib draws its starter from the 50 cards other than the two discards
  and the opponent's pair from the remaining 49, so the player's own kept
  cards stay eligible for both. Both rules ignore suits; legacy-default was
  the simulator's default discard rule.

Each legacy function settles the kept ranks first, scanning keeps in a fixed
order of ranks, and then takes the first dealt card of each kept rank. The
seat's discard stream shuffles the dealt cards first, so which card of a
kept rank is kept favours no suit.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import random

from artifact_pipeline.adapter import (
    Card,
    DEFAULT_SELECT_DEALER_KEPT_CARDS,
    DEFAULT_SELECT_PONE_KEPT_CARDS,
    keep_max_pre_cut_hand_points_ignoring_suit,
)
from artifact_pipeline.ladder_game import PhysicalCard, Split
from artifact_pipeline.pegging import DEALER

KeepFunction = Callable[[Sequence[Card]], Sequence[Card]]


@dataclass(frozen=True)
class LegacyDiscardRule:  # pylint: disable=too-few-public-methods
    """Keep what a legacy keep function chooses, per seat."""

    pone: KeepFunction
    dealer: KeepFunction

    def select_discard(
        self, role: str, dealt: Sequence[PhysicalCard], rng: random.Random
    ) -> Split:
        """Return the legacy keep for a shuffled copy of the dealt cards."""
        shuffled = sorted(dealt)
        rng.shuffle(shuffled)
        choose = self.dealer if role == DEALER else self.pone
        kept = sorted(
            (card.index, card.suit)
            for card in choose([Card(rank, suit) for rank, suit in shuffled])
        )
        return tuple(kept), tuple(card for card in sorted(dealt) if card not in kept)


LEGACY_RULES = {
    "pre-cut": LegacyDiscardRule(
        keep_max_pre_cut_hand_points_ignoring_suit,
        keep_max_pre_cut_hand_points_ignoring_suit,
    ),
    "legacy-default": LegacyDiscardRule(
        DEFAULT_SELECT_PONE_KEPT_CARDS, DEFAULT_SELECT_DEALER_KEPT_CARDS
    ),
}
