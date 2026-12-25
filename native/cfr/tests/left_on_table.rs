//! The left-on-table measure (#305) against an oracle that replays the hands
//! from `State` in floating point, grouped by what the judged seat has seen,
//! and never reads a tree.

mod common;

use cfr_inputs::game::State;
use cfr_inputs::left_on_table::{Seat, left_on_table};
use common::{Small, SmallTrees, decides, info_of, shared, two_policies};
use std::collections::BTreeMap;

/// A deal as one seat sees it, weighted by chance and the player's plays, and
/// whether the baseline could have made every one of those plays.
#[derive(Clone)]
struct Line {
    state: State,
    hands: [usize; 2],
    chance: f64,
    baseline_could: bool,
}

/// The judged seat's own earlier plays: how often the judged policy and the
/// baseline make them.
#[derive(Clone, Copy)]
struct Own {
    judged: f64,
    baseline: f64,
}

struct Oracle<'a> {
    small_game: &'a Small,
    baseline: &'a [u16],
    judged: &'a [u16],
    bot: usize,
    found: Seat,
}

impl Oracle<'_> {
    fn shares(&self, policy: &[u16], line: &Line) -> (usize, Vec<f64>) {
        let [pone, dealer] = line.hands;
        let info = info_of(self.small_game, &line.state, pone, dealer);
        let from = self.small_game.menus.offset[info] as usize;
        let units = &policy[from..from + line.state.legal().len()];
        (
            info,
            units.iter().map(|&unit| f64::from(unit) / 1000.0).collect(),
        )
    }

    /// The bot's expected margin over `lines`, one public history, playing as
    /// well as it can; every measured position below is added to `found`.
    fn best(&mut self, lines: &[Line], own: Own) -> f64 {
        let first = &lines[0].state;
        if first.cards_left[0] <= 1 && first.cards_left[1] <= 1 {
            return lines
                .iter()
                .map(|line| {
                    let mut end = line.state.clone();
                    end.finish();
                    line.chance * f64::from(end.points[self.bot] - end.points[1 - self.bot])
                })
                .sum();
        }
        if first.next == self.bot && decides(first) {
            return self.choose(lines, own);
        }
        let mut seen = BTreeMap::<Option<u8>, Vec<Line>>::new();
        for line in lines {
            let moves: Vec<(Option<u8>, f64, bool)> = if decides(&line.state) {
                let legal = line.state.legal();
                let even = 1.0 / legal.len() as f64;
                let (_, shares) = self.shares(self.baseline, line);
                legal
                    .iter()
                    .zip(shares)
                    .map(|(&rank, share)| (Some(rank), 0.9 * share + 0.1 * even, share > 0.0))
                    .collect()
            } else {
                vec![(line.state.forced(), 1.0, true)]
            };
            for (action, probability, made) in moves {
                let mut next = line.clone();
                next.state.play(action);
                next.chance *= probability;
                next.baseline_could &= made;
                seen.entry(action).or_default().push(next);
            }
        }
        seen.into_values().map(|group| self.best(&group, own)).sum()
    }

    fn choose(&mut self, lines: &[Line], own: Own) -> f64 {
        let (info, judged) = self.shares(self.judged, &lines[0]);
        let (_, baseline) = self.shares(self.baseline, &lines[0]);
        assert!(info < self.small_game.menus.len());
        let ranks = lines[0].state.legal();
        let payoffs: Vec<f64> = ranks
            .iter()
            .enumerate()
            .map(|(action, &rank)| {
                let mut after = lines.to_vec();
                for line in &mut after {
                    line.state.play(Some(rank));
                }
                let then = Own {
                    judged: own.judged * judged[action],
                    baseline: own.baseline * baseline[action],
                };
                self.best(&after, then)
            })
            .collect();
        let best = payoffs.iter().copied().fold(f64::MIN, f64::max);
        if lines.iter().all(|line| !line.baseline_could) {
            let reach: f64 = lines.iter().map(|line| line.chance).sum();
            let short: f64 = payoffs
                .iter()
                .zip(&judged)
                .map(|(payoff, share)| share * (best - payoff))
                .sum();
            self.found.positions += 1;
            self.found.visits += own.judged * reach;
            self.found.lost += own.judged * short;
            self.found.visits_at_baseline += own.baseline * reach;
            self.found.lost_at_baseline += own.baseline * short;
        }
        best
    }
}

fn replayed(small_game: &Small, baseline: &[u16], judged: &[u16]) -> [Seat; 2] {
    let mass: u64 = small_game.chance.iter().sum();
    [0, 1].map(|bot| {
        let mut oracle = Oracle {
            small_game,
            baseline,
            judged,
            bot,
            found: Seat::default(),
        };
        let mut by_hand = BTreeMap::<usize, Vec<Line>>::new();
        for (pair, &weight) in small_game.chance.iter().enumerate() {
            if weight != 0 {
                let hands = [pair / 1820, pair % 1820];
                by_hand.entry(hands[bot]).or_default().push(Line {
                    state: State::new(small_game.hands[hands[0]], small_game.hands[hands[1]]),
                    hands,
                    chance: weight as f64 / mass as f64,
                    baseline_could: true,
                });
            }
        }
        for lines in by_hand.values() {
            let own = Own {
                judged: 1.0,
                baseline: 1.0,
            };
            oracle.best(lines, own);
        }
        oracle.found
    })
}

fn close(found: f64, expected: f64) {
    assert!(
        (found - expected).abs() <= 1e-9 * expected.abs().max(1.0),
        "{found} is not {expected}"
    );
}

/// The baseline and the judged policy differ, so positions, the player's
/// plays and the two kinds of own weight cannot stand in for each other.
#[test]
fn what_is_left_matches_a_replay() {
    let small_game = shared();
    let game = small_game.game();
    let trees = SmallTrees(&small_game.trees);
    let (baseline, judged) = two_policies(&small_game);
    assert_ne!(baseline, judged);
    for judged in [&baseline, &judged] {
        let found = left_on_table(&game, &trees, &baseline, judged);
        let expected = replayed(&small_game, &baseline, judged);
        assert!(expected[0].lost + expected[1].lost > 0.0);
        let [pone, dealer] = expected;
        let both = found[0] + found[1];
        close(
            both.per_visit(),
            (pone.lost + dealer.lost) / (pone.visits + dealer.visits),
        );
        close(
            both.per_visit_at_baseline(),
            (pone.lost_at_baseline + dealer.lost_at_baseline)
                / (pone.visits_at_baseline + dealer.visits_at_baseline),
        );
        for (seat, oracle) in found.iter().zip(&expected) {
            assert_eq!(seat.positions, oracle.positions);
            assert!(seat.positions > 0 && seat.visits > 0.0, "{seat:?}");
            close(seat.visits, oracle.visits);
            close(seat.lost, oracle.lost);
            close(seat.visits_at_baseline, oracle.visits_at_baseline);
            close(seat.lost_at_baseline, oracle.lost_at_baseline);
        }
    }

    // The positions are the baseline's, whatever policy is judged, and a
    // seat that never visits one has nothing left there.
    let [before, after] =
        [&baseline, &judged].map(|judged| left_on_table(&game, &trees, &baseline, judged));
    assert_eq!(
        before.map(|seat| seat.positions),
        after.map(|seat| seat.positions)
    );
    close(before[0].per_visit(), before[0].lost / before[0].visits);
    close(
        before[0].per_visit_at_baseline(),
        before[0].lost_at_baseline / before[0].visits_at_baseline,
    );
    let none = Seat::default();
    assert_eq!(none.per_visit().to_bits(), 0f64.to_bits());
    assert_eq!(none.per_visit_at_baseline().to_bits(), 0f64.to_bits());
    let both = before[0] + before[1];
    let [pone, dealer] = before;
    assert_eq!(both.positions, pone.positions + dealer.positions);
    close(both.visits, pone.visits + dealer.visits);
    close(both.lost, pone.lost + dealer.lost);
    close(
        both.visits_at_baseline,
        pone.visits_at_baseline + dealer.visits_at_baseline,
    );
    close(
        both.lost_at_baseline,
        pone.lost_at_baseline + dealer.lost_at_baseline,
    );
}
