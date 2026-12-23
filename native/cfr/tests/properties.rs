mod common;

use cfr_inputs::game::{Cards, State};
use cfr_inputs::menus::NIL;
use cfr_inputs::solve::{POLICY_UNITS, Solver};
use cfr_inputs::trees::Menus;
use common::{SmallTrees, build_game};
use proptest::prelude::*;
use proptest::test_runner::{Config, RngSeed, TestCaseResult, TestRunner};

fn runner(cases: u32, seed: u64) -> TestRunner {
    TestRunner::new(Config {
        cases,
        rng_seed: RngSeed::Fixed(seed),
        // The fixed seed already reproduces failures without writing into the repo.
        failure_persistence: None,
        ..Config::default()
    })
}

fn hands<const N: usize>() -> impl Strategy<Value = [Cards; N]> {
    proptest::sample::subsequence((0u8..52).collect::<Vec<_>>(), 4 * N)
        .prop_shuffle()
        .prop_map(|cards| {
            std::array::from_fn(|seat| {
                let mut hand = std::array::from_fn(|i| cards[seat * 4 + i] / 4);
                hand.sort_unstable();
                hand
            })
        })
}

// Each row contains at most four probabilities. This absolute tolerance is
// well above their rounding error and well below one unit of the saved policy.
const TOLERANCE: f64 = 1e-12;

fn distribution(row: &[f64]) -> TestCaseResult {
    prop_assert!(row.iter().all(|&entry| entry.is_finite() && entry >= 0.0));
    let sum: f64 = row.iter().sum();
    prop_assert!((sum - 1.0).abs() <= TOLERANCE, "probabilities sum to {sum}");
    Ok(())
}

// Sum the expected mass contributed to each row. Parent menus precede their
// children, so a forward pass gives each child's reach from its parent's reach
// and chosen action. Every strategy has unit mass before reach weighting.
fn add_average_mass(menus: &Menus, sigma: &[f64], weight: f64, mass: &mut [f64]) {
    let mut reach = vec![1.0; menus.len()];
    for (menu, &parent) in menus.parent.iter().enumerate() {
        if parent != NIL {
            let parent = parent as usize;
            let action = menus.offset[parent] as usize + usize::from(menus.parent_action[menu]);
            reach[menu] = reach[parent] * sigma[action];
        }
        mass[menu] += weight * reach[menu];
    }
}

fn current_strategy(menus: &Menus, sigma: &[f64]) -> TestCaseResult {
    for (&offset, &width) in menus.offset.iter().zip(&menus.width) {
        let start = offset as usize;
        distribution(&sigma[start..start + usize::from(width)])?;
    }
    Ok(())
}

fn averages(menus: &Menus, solver: &Solver, mass: &[f64], rounded: &[u16]) -> TestCaseResult {
    for (menu, &total) in mass.iter().enumerate() {
        let start = menus.offset[menu] as usize;
        let width = usize::from(menus.width[menu]);
        let slots = start..start + width;
        let weights = &solver.average[slots.clone()];
        let probabilities = if total == 0.0 {
            prop_assert!(weights.iter().all(|&weight| weight == 0.0));
            vec![1.0 / width as f64; width]
        } else {
            weights.iter().map(|&weight| weight / total).collect()
        };
        distribution(&probabilities)?;

        // The saved row must keep all its units. If two rounding errors
        // differ by more than one unit, moving a unit from the most
        // over-rounded entry to the most under-rounded one reduces error.
        let units = &rounded[slots];
        prop_assert_eq!(
            units.iter().copied().map(u32::from).sum::<u32>(),
            POLICY_UNITS,
            "rounded units in menu {}",
            menu
        );
        let mut lowest_error = f64::INFINITY;
        let mut highest_error = f64::NEG_INFINITY;
        for (&probability, &entry) in probabilities.iter().zip(units) {
            let error = f64::from(entry) - probability * f64::from(POLICY_UNITS);
            lowest_error = lowest_error.min(error);
            highest_error = highest_error.max(error);
        }
        prop_assert!(
            highest_error - lowest_error <= 1.0 + TOLERANCE,
            "rounding errors in menu {menu} range from {lowest_error} to {highest_error}"
        );
    }
    Ok(())
}

#[test]
fn generated_cfr_menus_have_distributions() {
    let single_thread = rayon::ThreadPoolBuilder::new().num_threads(1);
    let pool = single_thread.build().unwrap();
    let check = |(deal @ [pone, first, second], weights): ([Cards; 3], [u64; 2])| {
        let small = build_game(&[pone], &[first, second], |_, dealer| weights[dealer]);
        let game = small.game();
        let menus = game.menus;
        // Each seat can choose between all its ranks on its first turn.
        let forced_only = deal.iter().all(|hand| hand[0] == hand[3]);
        prop_assert_eq!(menus.is_empty(), forced_only);
        let zeros = vec![0.0; usize::try_from(menus.actions).unwrap()];
        let mut solver = Solver::new(&game, zeros.clone(), zeros);
        current_strategy(menus, &solver.sigma)?;
        let mut mass = vec![0.0; menus.len()];
        let trees = SmallTrees(&small.trees);
        for iteration in 1..=3 {
            pool.install(|| solver.update(&game, &trees, 0, iteration));
            current_strategy(menus, &solver.sigma)?;
            // Dealer has yet to update, so this is the strategy for both
            // seats that contributes to the average in this iteration.
            add_average_mass(menus, &solver.sigma, f64::from(iteration), &mut mass);
            pool.install(|| solver.update(&game, &trees, 1, iteration));
            current_strategy(menus, &solver.sigma)?;
            averages(menus, &solver, &mass, &solver.rounded(&game))?;
        }
        Ok(())
    };
    check(([[0; 4], [1; 4], [2; 4]], [1, 2])).unwrap();
    runner(8, 248)
        .run(&(hands::<3>(), prop::array::uniform2(1u64..20)), check)
        .unwrap();
}

fn card_value(rank: u8) -> u32 {
    (1 + u32::from(rank)).min(10)
}

fn run_points(segment: &[u8]) -> i32 {
    let length = (3..=segment.len()).rev().find(|&length| {
        let mut suffix = segment[segment.len() - length..].to_vec();
        suffix.sort_unstable();
        suffix.windows(2).all(|pair| pair[0] + 1 == pair[1])
    });
    i32::try_from(length.unwrap_or(0)).unwrap()
}

fn check_pegging(deal: [Cards; 2], choices: [u8; 8]) -> TestCaseResult {
    let mut state = State::new(deal[0], deal[1]);
    let mut held = deal.map(Vec::from);
    let mut segment = Vec::new();
    let mut last = None;
    let mut passer = None;
    let mut played = 0;
    prop_assert_eq!(state.count, 0);
    prop_assert_eq!(state.next, 0);
    // Eight card plays and at most two goes between successive card plays.
    for _ in 0..24 {
        let seat = state.next;
        let other = 1 - seat;
        let count = state.count;
        let mut legal: Vec<_> = held[seat]
            .iter()
            .copied()
            .filter(|&rank| count + card_value(rank) <= 31)
            .collect();
        legal.dedup();
        prop_assert_eq!(state.legal(), legal.as_slice());
        let mut points = state.points;
        let mut next = other;
        let mut finished = false;
        let action = if legal.is_empty() {
            if passer == Some(other) {
                let owner = last.expect("a go pair follows a card");
                points[owner] += 1;
                next = 1 - owner;
                segment.clear();
                passer = None;
            } else {
                passer = Some(seat);
            }
            None
        } else {
            let rank = legal[usize::from(choices[played]) % legal.len()];
            played += 1;
            let position = held[seat].iter().position(|&card| card == rank).unwrap();
            held[seat].remove(position);
            segment.push(rank);
            last = Some(seat);
            let same_rank = |&&card: &&u8| card == rank;
            let matching = segment.iter().rev().take_while(same_rank).count();
            let pairs = i32::try_from(matching * (matching - 1)).unwrap();
            let new_count = count + card_value(rank);
            finished = played == 8;
            points[seat] += pairs
                + run_points(&segment)
                + 2 * i32::from(matches!(new_count, 15 | 31))
                + i32::from(finished && new_count != 31);
            if new_count == 31 && !finished {
                segment.clear();
                passer = None;
            }
            Some(rank)
        };
        prop_assert_eq!(state.play(action), finished);
        prop_assert_eq!(state.points, points, "seat {}, action {:?}", seat, action);
        prop_assert!(state.count <= 31);
        let expected_count: u32 = segment.iter().copied().map(card_value).sum();
        prop_assert_eq!(state.count, expected_count);
        for (seat, hand) in held.iter().enumerate() {
            prop_assert_eq!(state.cards_left[seat], hand.len());
            prop_assert_eq!(&state.hands[seat][..hand.len()], hand.as_slice());
        }
        if finished {
            break;
        }
        prop_assert_eq!(state.next, next);
    }
    prop_assert_eq!(played, 8, "pegging did not finish within 24 transitions");
    Ok(())
}

#[test]
fn generated_pegging_plays_preserve_state() {
    let plays = (hands::<2>(), any::<[u8; 8]>());
    runner(256, 249)
        .run(&plays, |(deal, choices)| check_pegging(deal, choices))
        .unwrap();
}
