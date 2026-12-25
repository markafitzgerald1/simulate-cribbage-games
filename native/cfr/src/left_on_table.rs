//! What a policy leaves on the table after plays another policy never makes
//! (#305), so the same number can be measured before and after a new solve.
//!
//! * The **baseline** is a fixed policy: the one being replaced. It defines
//!   both the opponent and the positions, so neither moves with the policy
//!   being judged.
//! * The **player** plays one of its legal ranks, chosen evenly, with
//!   probability 0.1, and otherwise follows the baseline.
//! * A **position** is a decision of the judged side that no deal with prior
//!   weight reaches while its opponent follows the baseline: the opponent has
//!   made a play the baseline never makes.
//! * The **loss** at a position is the best card's value minus the value of
//!   the judged policy's mix, each card valued with the judged side playing as
//!   well as possible afterwards against the player.
//! * A position is **visited** as often as the prior and the player's plays
//!   lead to it, times the judged policy's probability of its own earlier
//!   cards there.
//!
//! Losses are summed over visits and divided by the visits, both seats
//! together. `per_visit_at_baseline` uses the baseline's probabilities for the
//! judged side's own earlier cards, which weights two policies identically,
//! and `per_visit` the judged policy's. #305's bar needs both halved.
//!
//! Card values are exact integers; only the final sums are floating point,
//! added serially in menu order.

use super::solve::{Game, POLICY_UNITS, Trees};
use super::support::{Pair, support};
use super::trees::Menus;
use super::values::seat_values;
use std::ops::Add;

/// The player's probability units per decision. With `POLICY_UNITS` of 1,000,
/// 0.9 of a policy unit is 108 of these, and 0.1 shared evenly over two,
/// three or four cards is a whole number.
pub const PLAYER_UNITS: u32 = 120 * POLICY_UNITS;

/// The player's strategy in `PLAYER_UNITS`: the baseline nine times in ten,
/// otherwise a random legal rank.
pub fn player(menus: &Menus, baseline: &[u16]) -> Vec<u32> {
    let mut units = Vec::with_capacity(baseline.len());
    for menu in 0..menus.len() {
        let width = u32::from(menus.width[menu]);
        let from = menus.offset[menu] as usize;
        units.extend(
            baseline[from..from + width as usize]
                .iter()
                .map(|&unit| 108 * u32::from(unit) + PLAYER_UNITS / 10 / width),
        );
    }
    units
}

/// One seat's positions and what the judged policy leaves at them. Visits and
/// losses are per deal in which the policy holds that seat.
#[derive(Clone, Copy, Default, Debug)]
pub struct Seat {
    /// Positions the player reaches, fixed by the baseline and the prior.
    pub positions: u64,
    pub visits: f64,
    pub lost: f64,
    /// The same two, with the baseline's probabilities for the judged side's
    /// own earlier cards.
    pub visits_at_baseline: f64,
    pub lost_at_baseline: f64,
}

fn ratio(lost: f64, visits: f64) -> f64 {
    if visits == 0.0 { 0.0 } else { lost / visits }
}

impl Seat {
    /// Points left on the table per visit of the judged policy.
    pub fn per_visit(&self) -> f64 {
        ratio(self.lost, self.visits)
    }

    /// The same with the baseline's own earlier cards.
    pub fn per_visit_at_baseline(&self) -> f64 {
        ratio(self.lost_at_baseline, self.visits_at_baseline)
    }
}

impl Add for Seat {
    type Output = Seat;

    fn add(self, other: Seat) -> Seat {
        Seat {
            positions: self.positions + other.positions,
            visits: self.visits + other.visits,
            lost: self.lost + other.lost,
            visits_at_baseline: self.visits_at_baseline + other.visits_at_baseline,
            lost_at_baseline: self.lost_at_baseline + other.lost_at_baseline,
        }
    }
}

/// The probability `policy` gives its own side's earlier cards at each menu.
fn own_reach(menus: &Menus, policy: &[u16]) -> Vec<f64> {
    let mut reach = vec![1.0; menus.len()];
    for menu in 0..menus.len() {
        let parent = menus.parent[menu];
        if parent != super::menus::NIL {
            let parent = parent as usize;
            let slot = menus.offset[parent] as usize + usize::from(menus.parent_action[menu]);
            reach[menu] = reach[parent] * f64::from(policy[slot]) / f64::from(POLICY_UNITS);
        }
    }
    reach
}

/// Pone's and Dealer's measure of `judged` against `baseline`.
pub fn left_on_table(
    game: &Game,
    trees: &dyn Trees,
    baseline: &[u16],
    judged: &[u16],
) -> [Seat; 2] {
    let menus = game.menus;
    let reached = support(
        menus,
        trees,
        &[Pair {
            policy: baseline,
            prior: game.chance(),
        }],
    );
    let player = player(menus, baseline);
    let own = own_reach(menus, judged);
    let own_at_baseline = own_reach(menus, baseline);
    let per_deal = game.mass() as f64 * f64::from(PLAYER_UNITS).powi(3);
    [0, 1].map(|role| {
        let (hands, _) = seat_values(game, trees, &player, PLAYER_UNITS, role);
        let mut seat = Seat::default();
        for hand in &hands {
            for row in 0..hand.rows() {
                let menu = hand.first_menu + row;
                let (payoffs, reach, best) = hand.decision(menus, row);
                if reach == 0 || reached[menu] != 0 {
                    continue;
                }
                let from = menus.offset[menu] as usize;
                let short: f64 = payoffs
                    .iter()
                    .zip(&judged[from..])
                    .map(|(&payoff, &units)| (best - payoff) as f64 * f64::from(units))
                    .sum::<f64>()
                    / f64::from(POLICY_UNITS)
                    / per_deal;
                let visits = reach as f64 / per_deal;
                seat.positions += 1;
                seat.visits += own[menu] * visits;
                seat.lost += own[menu] * short;
                seat.visits_at_baseline += own_at_baseline[menu] * visits;
                seat.lost_at_baseline += own_at_baseline[menu] * short;
            }
        }
        seat
    })
}
