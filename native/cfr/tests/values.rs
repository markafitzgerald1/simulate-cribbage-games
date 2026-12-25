//! Every card's cost against an oracle that replays the hands from `State`,
//! grouped by what the deciding seat has seen, and never reads a tree.

mod common;

use cfr_inputs::game::State;
use cfr_inputs::solve::{POLICY_UNITS, certificate};
use cfr_inputs::support::{Pair, support};
use cfr_inputs::values::{NO_VALUE, PlayValues, play_values};
use common::{Small, SmallTrees, build_game, decides, info_of, solve};
use std::collections::{BTreeMap, HashMap};

/// A deal the deciding seat cannot tell from its neighbors: its state, its
/// Pone and Dealer hands, and its weight times the opponent's probabilities.
type Deal = (State, [usize; 2], i128);

/// Six factors of `POLICY_UNITS`, one for each choice of either seat, so every
/// division below is exact.
const SCALE: i128 = (POLICY_UNITS as i128).pow(6);

/// What the deciding seat does after the card being valued.
#[derive(Clone, Copy, PartialEq)]
enum After {
    BestResponse,
    Policy,
}

/// A decision as the oracle met it: each action's payoff, the weight reaching
/// it, and whether the policy never makes one of the seat's earlier cards.
struct Seen {
    payoffs: Vec<i128>,
    reach: i128,
    after_never_made: bool,
}

/// One seat's view of the game, valued by expectimax over public histories.
struct Oracle<'a> {
    small_game: &'a Small,
    policy: &'a [u16],
    seat: usize,
    after: After,
    seen: HashMap<usize, Seen>,
}

impl Oracle<'_> {
    fn units(&self, state: &State, hands: [usize; 2]) -> (usize, Vec<i128>) {
        let info = info_of(self.small_game, state, hands[0], hands[1]);
        let off = self.small_game.menus.offset[info] as usize;
        let units = &self.policy[off..off + state.legal().len()];
        (info, units.iter().map(|&unit| i128::from(unit)).collect())
    }

    /// The seat's payoff over `group`, whose deals share one public history
    /// and one own hand.
    fn value(&mut self, group: Vec<Deal>, never_made: bool) -> i128 {
        let (first, hands, _) = &group[0];
        if first.cards_left[0] <= 1 && first.cards_left[1] <= 1 {
            let margins = group.into_iter().map(|(mut state, _, weight)| {
                state.finish();
                weight * i128::from(state.points[self.seat] - state.points[1 - self.seat])
            });
            return margins.sum();
        }
        if first.next == self.seat && decides(first) {
            let (info, units) = self.units(first, *hands);
            let legal = first.legal();
            let mut payoffs = Vec::new();
            for (&rank, &unit) in legal.iter().zip(&units) {
                let mut next = group.clone();
                for (state, _, _) in &mut next {
                    state.play(Some(rank));
                }
                payoffs.push(self.value(next, never_made || unit == 0));
            }
            let value = match self.after {
                After::BestResponse => *payoffs.iter().max().unwrap(),
                After::Policy => {
                    let mixed = payoffs.iter().zip(&units).map(|(payoff, unit)| {
                        assert_eq!(payoff % i128::from(POLICY_UNITS), 0);
                        payoff / i128::from(POLICY_UNITS) * unit
                    });
                    mixed.sum()
                }
            };
            let seen = Seen {
                payoffs,
                reach: group.iter().map(|(_, _, weight)| weight).sum(),
                after_never_made: never_made,
            };
            assert!(
                self.seen.insert(info, seen).is_none(),
                "one visit a history"
            );
            return value;
        }
        // The opponent's move, or a forced one: split the deals by what the
        // seat sees happen, which keeps each group on one public history.
        let mut groups = BTreeMap::<Option<u8>, Vec<Deal>>::new();
        for (state, hands, weight) in group {
            let mut add = |action, weight| {
                let mut next = state.clone();
                next.play(action);
                groups
                    .entry(action)
                    .or_default()
                    .push((next, hands, weight));
            };
            if decides(&state) {
                let (_, units) = self.units(&state, hands);
                for (&rank, unit) in state.legal().iter().zip(units) {
                    if unit != 0 {
                        add(Some(rank), weight / i128::from(POLICY_UNITS) * unit);
                    }
                }
            } else {
                add(state.forced(), weight);
            }
        }
        let values = groups
            .into_values()
            .map(|group| self.value(group, never_made));
        values.sum()
    }
}

/// Every decision of both seats, by menu, and each seat's total, in units of
/// `1 / SCALE` of the prior's.
fn replayed(small_game: &Small, policy: &[u16], after: After) -> (HashMap<usize, Seen>, [i128; 2]) {
    let mut all = HashMap::new();
    let totals = [0, 1].map(|seat| {
        let mut oracle = Oracle {
            small_game,
            policy,
            seat,
            after,
            seen: HashMap::new(),
        };
        let mut total = 0;
        for own in 0..1820 {
            let deals = (0..1820).filter_map(|other| {
                let hands = if seat == 0 {
                    [own, other]
                } else {
                    [other, own]
                };
                let weight = small_game.chance[hands[0] * 1820 + hands[1]];
                let state = State::new(small_game.hands[hands[0]], small_game.hands[hands[1]]);
                (weight != 0).then_some((state, hands, i128::from(weight) * SCALE))
            });
            let group: Vec<Deal> = deals.collect();
            if !group.is_empty() {
                total += oracle.value(group, false);
            }
        }
        all.extend(oracle.seen);
        total
    });
    (all, totals)
}

/// Two Pone and two Dealer hands that share a rank, so each seat has decisions
/// with several deals behind them, and a four of a kind for each seat, which
/// never has a decision. The weights all differ.
fn game() -> Small {
    build_game(
        &[[0, 4, 9, 12], [0, 3, 6, 10], [7, 7, 7, 7]],
        &[[1, 4, 7, 11], [1, 5, 5, 9], [12, 12, 12, 12]],
        |i, j| (3 + i + 5 * j) as u64,
    )
}

/// Whether `cost` is `shortfall / reach` points in hundredths, rounded half up,
/// checked by where it lies rather than by repeating the division.
fn holds(cost: u16, shortfall: i128, reach: i128) -> bool {
    let twice = 200 * shortfall;
    let from = (2 * i128::from(cost) - 1) * reach;
    from <= twice && twice < from + 2 * reach && cost != NO_VALUE
}

/// How many decisions' costs differ from the oracle's, and how many of those
/// compared follow a card the policy never makes. A decision the oracle never
/// met must have no value.
fn compare(small_game: &Small, values: &PlayValues, seen: &HashMap<usize, Seen>) -> (usize, usize) {
    let menus = &small_game.menus;
    let (mut wrong, mut after_never_made) = (0, 0);
    for info in 0..menus.len() {
        let off = menus.offset[info] as usize;
        let costs = &values.costs[off..off + usize::from(menus.width[info])];
        let Some(Seen {
            payoffs,
            reach,
            after_never_made: after,
        }) = seen.get(&info)
        else {
            assert!(costs.iter().all(|&cost| cost == NO_VALUE), "menu {info}");
            continue;
        };
        let best = payoffs.iter().max().unwrap();
        let right = costs
            .iter()
            .zip(payoffs)
            .all(|(&cost, payoff)| holds(cost, best - payoff, *reach));
        wrong += usize::from(!right);
        after_never_made += usize::from(*after);
    }
    (wrong, after_never_made)
}

#[test]
fn every_cards_cost_matches_a_replay() {
    let small_game = game();
    let (game, trees) = (small_game.game(), SmallTrees(&small_game.trees));
    let policy = solve(&small_game, 2, 8).rounded(&game);
    let values = play_values(&game, &trees, &policy);
    assert_eq!(values.costs.len(), policy.len());

    let (seen, totals) = replayed(&small_game, &policy, After::BestResponse);
    let (wrong, after_never_made) = compare(&small_game, &values, &seen);
    assert_eq!(wrong, 0, "of {} decisions", seen.len());
    assert!(after_never_made > 100, "only {after_never_made}");
    // Some costs need the second byte.
    assert!((256..NO_VALUE).any(|cost| values.costs.contains(&cost)));
    // The totals, the four of a kind hands' deals included, are the replay's
    // and the certificate's, whose Dealer bound is from Pone's side.
    let extra = SCALE / i128::from(POLICY_UNITS).pow(3);
    assert_eq!(values.totals.map(|total| total * extra), totals);
    let exact = certificate(&game, &trees, &policy);
    assert_eq!(values.totals, [exact.upper, -exact.lower]);

    // Decisions with values are exactly the supported ones, and each has a
    // card that costs nothing. Some reached decision's payoffs are all zero,
    // so a payoff cannot stand in for reach.
    let pair = Pair {
        policy: &policy,
        prior: &small_game.chance,
    };
    let flags = support(&small_game.menus, &trees, &[pair]);
    for (info, &flag) in flags.iter().enumerate() {
        assert_eq!(flag == 1, seen.contains_key(&info), "menu {info}");
    }
    assert!(flags.contains(&0) && flags.contains(&1));
    assert!(
        seen.values()
            .any(|decision| decision.payoffs.iter().all(|&payoff| payoff == 0))
    );
}

/// The costs are not those of following the policy after the card, the method
/// first agreed in #260, so a change to that would fail the test above.
#[test]
fn costs_differ_from_following_the_policy_afterwards() {
    let small_game = game();
    let game = small_game.game();
    let policy = solve(&small_game, 2, 8).rounded(&game);
    let values = play_values(&game, &SmallTrees(&small_game.trees), &policy);
    let (seen, _) = replayed(&small_game, &policy, After::Policy);
    let (wrong, _) = compare(&small_game, &values, &seen);
    // 29 of 404 differ. Before the solver's probability floor the policy's
    // later replies were worse, so at least 50 did.
    assert!(wrong >= 20, "only {wrong} of {}", seen.len());
}
