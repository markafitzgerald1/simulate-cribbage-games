//! What every card of every decision costs against the best one (#300), when
//! the opponent plays the rounded policy and the deciding seat plays as well
//! as possible afterwards.
//!
//! Following the policy afterwards would be wrong: after a card the policy
//! never makes, its stored rows are mostly even splits, so the card would be
//! charged for coin-flip play later in the hand.
//!
//! Everything is an exact integer until the last rounding, so the results do
//! not depend on the order of additions or the thread count. This is a second
//! computation of what `certificate` bounds, sharing none of its code: each
//! seat's total must equal the certificate's exact best response.

use super::solve::{Game, POLICY_UNITS, Trees, root};
use super::trees::{Menus, Node, TAG, Tree, leaf};
use rayon::prelude::*;

/// Stands for a card with no value: the opponent's policy never leads to its
/// decision.
pub const NO_VALUE: u16 = u16::MAX;

/// `shortfall / reach` points in hundredths, rounded half up. `shortfall` must
/// not be negative, and `reach` must be positive. A cost that would reach
/// `NO_VALUE` is an error, never capped.
pub fn cost(shortfall: i128, reach: i128) -> u16 {
    let hundredths = (200 * shortfall + reach) / (2 * reach);
    assert!(hundredths < NO_VALUE.into(), "a cost needs over two bytes");
    u16::try_from(hundredths).expect("a cost is not negative")
}

/// The decisions of one seat's own hand: one menu file.
pub(super) struct Hand {
    /// The file's first menu and first action slot.
    pub(super) first_menu: usize,
    first_slot: usize,
    /// Each action's payoff summed over the deals and opponent plays that lead
    /// to its decision, by action slot from `first_slot`.
    payoffs: Vec<i128>,
    /// The weight of those deals and plays, by menu from `first_menu`, on the
    /// same scale, so `payoffs / reach` is in points. A decision that is
    /// reached can have payoffs of zero, so only this says whether it is.
    reach: Vec<i128>,
    /// The best action found so far, by menu from `first_menu`.
    best: Vec<usize>,
}

impl Hand {
    fn new(menus: &Menus, file: usize) -> Hand {
        let rows = menus.starts[file] as usize..menus.starts[file + 1] as usize;
        let actions = menus.width[rows.clone()]
            .iter()
            .map(|&width| usize::from(width))
            .sum();
        Hand {
            first_menu: rows.start,
            // A hand with no choice has no menu, and may be the last file.
            first_slot: menus.offset.get(rows.start).map_or(0, |&at| at as usize),
            payoffs: vec![0; actions],
            reach: vec![0; rows.len()],
            best: vec![0; rows.len()],
        }
    }

    pub(super) fn rows(&self) -> usize {
        self.best.len()
    }

    /// The menu `row`'s payoffs, the weight reaching it and its best payoff.
    pub(super) fn decision(&self, menus: &Menus, row: usize) -> (&[i128], i128, i128) {
        let payoffs = &self.payoffs[self.slots(menus, row)];
        (payoffs, self.reach[row], payoffs[self.best[row]])
    }

    /// The action slots of the hand's menu `row`, from `first_slot`.
    fn slots(&self, menus: &Menus, row: usize) -> std::ops::Range<usize> {
        let menu = self.first_menu + row;
        let start = menus.offset[menu] as usize - self.first_slot;
        start..start + usize::from(menus.width[menu])
    }

    /// Settle the best action of every decision about `card`.
    fn choose(&mut self, menus: &Menus, card: u8) {
        for row in 0..self.best.len() {
            if menus.stage[self.first_menu + row] / 2 == card {
                let payoffs = &self.payoffs[self.slots(menus, row)];
                self.best[row] = (0..payoffs.len())
                    .max_by_key(|&action| payoffs[action])
                    .expect("a menu has actions");
            }
        }
    }
}

/// One pass over the deals, valuing `role`'s decisions about its card `card`.
/// Its later cards must already be settled.
struct Pass<'a> {
    menus: &'a Menus,
    /// The opponent's strategy, `units` to a decision.
    policy: &'a [u32],
    units: u32,
    role: u8,
    card: u8,
}

impl Pass<'_> {
    /// Adds the payoffs below `id` to `hand` at `role`'s decision about `card`,
    /// and returns those that meet no decision about it or an earlier card.
    fn walk(&self, tree: &Tree, id: u32, weight: i128, hand: &mut Hand) -> i128 {
        if id & TAG != 0 {
            let margin = i128::from(leaf(id));
            return weight * if self.role == 1 { -margin } else { margin };
        }
        let Node {
            info,
            first,
            off,
            actor,
            width,
        } = tree.node(self.menus, id);
        let children = &tree.edges[first..first + width];
        if actor != self.role {
            // Each deal starts with a factor of `units` for each of the
            // opponent's three choices, so this division is exact.
            let unit = weight / i128::from(self.units);
            assert!(unit * i128::from(self.units) == weight, "Inexact weight");
            return children
                .iter()
                .zip(&self.policy[off..])
                .filter(|&(_, &units)| units != 0)
                .map(|(&child, &units)| self.walk(tree, child, unit * i128::from(units), hand))
                .sum();
        }
        let row = info - hand.first_menu;
        let card = self.menus.stage[info] / 2;
        if card > self.card {
            return self.walk(tree, children[hand.best[row]], weight, hand);
        }
        // Earlier own cards are all explored, whatever the policy makes of
        // them: that is how the decisions after a never-made card get values.
        for (action, &child) in children.iter().enumerate() {
            let payoff = self.walk(tree, child, weight, hand);
            if card == self.card {
                hand.payoffs[off - hand.first_slot + action] += payoff;
            }
        }
        if card == self.card {
            hand.reach[row] += weight;
        }
        0
    }

    /// Walk every weighted deal; the sum of what the walks return. A Dealer
    /// decision has deals from many Pone hands behind it, so for Dealer the
    /// trees are read one at a time and its hands split the work.
    fn run(&self, game: &Game, trees: &dyn Trees, hands: &mut [Hand]) -> i128 {
        let deal = |tree: &Tree, pone_hand: usize, dealer_hand: usize, hand: &mut Hand| {
            let weight = i128::from(game.weight(pone_hand, dealer_hand));
            if weight == 0 {
                return 0;
            }
            let scaled = weight * i128::from(self.units).pow(3);
            self.walk(tree, root(tree, dealer_hand), scaled, hand)
        };
        if self.role == 0 {
            let pones = hands.par_iter_mut().enumerate();
            return pones
                .map(|(pone_hand, hand)| {
                    let tree = trees.tree(pone_hand);
                    let deals = (0..1820).map(|dealer| deal(&tree, pone_hand, dealer, hand));
                    deals.sum::<i128>()
                })
                .sum();
        }
        (0..1820)
            .map(|pone_hand| {
                let tree = trees.tree(pone_hand);
                let dealers = hands.par_iter_mut().enumerate();
                dealers
                    .map(|(dealer_hand, hand)| deal(&tree, pone_hand, dealer_hand, hand))
                    .sum::<i128>()
            })
            .sum()
    }
}

/// Every card's cost, and what the values behind them add up to.
pub struct PlayValues {
    /// By action slot, in the policy's order: the card's cost in hundredths of
    /// a point, or `NO_VALUE`.
    pub costs: Vec<u16>,
    /// Pone's and Dealer's best-response totals, each from its own side, in
    /// units of `1 / Certificate::denominator` points: the best first card of
    /// every deal, and the payoff of the hands that never have a choice (four
    /// of a kind), which no cost shows. They must equal the certificate's
    /// `upper` and `-lower`.
    pub totals: [i128; 2],
}

/// One seat's decisions valued against an opponent playing `opponent`, whose
/// strategy has `units` to a decision, on a scale of `units` cubed to a unit
/// of prior weight; and what the first card's pass returns, to which
/// `play_values` adds each first decision's best payoff for the seat's
/// best-response total. A
/// prior's mass is at most `MASS_LIMIT`, so no sum overflows while `units` is
/// at most a million.
pub(super) fn seat_values(
    game: &Game,
    trees: &dyn Trees,
    opponent: &[u32],
    units: u32,
    role: u8,
) -> (Vec<Hand>, i128) {
    let menus = game.menus;
    let first = usize::from(role) * 1820;
    let mut hands: Vec<Hand> = (first..first + 1820)
        .map(|file| Hand::new(menus, file))
        .collect();
    let mut total = 0;
    for card in (0..3).rev() {
        let pass = Pass {
            menus,
            policy: opponent,
            units,
            role,
            card,
        };
        // Only the first card's pass returns whole deals: the others also
        // return part of the payoff of deals with an earlier choice.
        total = pass.run(game, trees, &mut hands);
        hands
            .par_iter_mut()
            .for_each(|hand| hand.choose(menus, card));
    }
    (hands, total)
}

/// The cost of every card of every decision against `policy`.
pub fn play_values(game: &Game, trees: &dyn Trees, policy: &[u16]) -> PlayValues {
    let menus = game.menus;
    let mut costs = Vec::with_capacity(policy.len());
    let opponent: Vec<u32> = policy.iter().map(|&units| units.into()).collect();
    let totals = [0u8, 1].map(|role| {
        let (hands, mut total) = seat_values(game, trees, &opponent, POLICY_UNITS, role);
        for hand in &hands {
            for (row, &reach) in hand.reach.iter().enumerate() {
                let payoffs = &hand.payoffs[hand.slots(menus, row)];
                let best = payoffs[hand.best[row]];
                if menus.stage[hand.first_menu + row] / 2 == 0 {
                    total += best;
                }
                costs.extend(payoffs.iter().map(|payoff| {
                    if reach == 0 {
                        NO_VALUE
                    } else {
                        cost(best - payoff, reach)
                    }
                }));
            }
        }
        total
    });
    PlayValues { costs, totals }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The numbers are the file format, so they are written out here.
    #[test]
    fn costs_round_half_up_without_a_cap() {
        for (shortfall, reach, hundredths) in [
            (0, 7, 0),
            // 0.005 points is half of one unit; just under it is none.
            (1, 200, 1),
            (4_999, 1_000_000, 0),
            (3, 200, 2),
            (1, 1, 100),
            // Costs that one byte could not hold: 255 used to mean no value.
            (509, 200, 255),
            (2_555_000, 1_000_000, 256),
            (20_596_143, 1_000_000, 2_060),
            // The last cost before the one that means no value.
            (655_344_999, 1_000_000, 65_534),
        ] {
            assert_eq!(cost(shortfall, reach), hundredths, "{shortfall}/{reach}");
        }
        assert_eq!(NO_VALUE, 65_535);
        // The largest inputs the prior's mass limit allows: no overflow, and
        // a difference far below what f64 could hold still decides the cost.
        let reach = i128::from(super::super::solve::MASS_LIMIT) * 1_000_000_000;
        assert_eq!(cost(121 * reach, reach), 12_100);
        assert_eq!(cost(reach / 200, reach), 1);
        assert_eq!(cost(reach / 200 - 1, reach), 0);
    }

    #[test]
    #[should_panic(expected = "a cost needs over two bytes")]
    fn a_cost_never_becomes_no_value() {
        cost(655_345, 1_000);
    }
}
