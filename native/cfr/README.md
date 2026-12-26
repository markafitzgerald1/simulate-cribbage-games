# cfr-inputs

Generates the inputs of the six-layer CFR pegging policy (issue #203): a
fixed pegging policy, solved with CFR+, that the play-table measurement uses
for every real choice either player makes during the play.

## What it generates

- **menus:** for each of the 3,640 pairs of four-card hand and seat, every
  point in pegging where that player has a real choice of card, as the player
  sees it (own hand plus the cards played so far). These are the decisions
  the policy has to make.
- **trees:** for each of the 1,820 Pone hands, every way the pegging can go
  against every possible Dealer hand, with the final pegging margin at each
  leaf.
- **offsets:** where each menu's probabilities start in the one flat policy
  array.
- **the CFR+ mixture policy and its exact certificate.**
- **the counterfactual support bits.**
- **values:** what every card of every decision costs against the best one,
  when the opponent plays the policy and the player plays as well as possible
  afterwards.

**Why 1,820 and 3,640.** Hands are rank-only: nothing in the play scores by
suit, so suits are dropped. A four-card hand is then a multiset of ranks,
because ranks can repeat (5-5-J-K). The number of multisets of size k drawn
from n kinds is C(n + k - 1, k), so there are C(13 + 4 - 1, 4) = C(16, 4) =
1,820 hands. (C(13, 4) = 715 would count only hands with four different
ranks.) No rank can appear more than four times in four cards, so every one
of them can be dealt. Each hand can be held by Pone or by Dealer, which gives
3,640 hand-and-seat pairs.

**The six layers.** The policy makes every real choice in the hand: each
seat's first three cards, wherever more than one rank is legal. Two seats
times three cards are the six layers; a seat's fourth card is always forced.

**Forced moves.** Where only one move is possible (one legal rank, a go, or a
player's last card), the generator plays it; menus list only real choices.

## Why the output is correct

Each part of the evidence lives in this repository:

- **The pegging rules** (`game.rs`): unit tests whose expected values are
  worked out by hand from the cribbage rules, one per scoring case, and a
  check against the published Python engine, an independent implementation.
  `artifact_pipeline/pegging_golden.py` plays about 8,000 deals with
  `simulate_pegging` under a fixed choice rule and writes each deal's final
  points to `tests/pegging_golden.txt`; `tests/rules.rs` replays them with
  `State` and must match every line, and a Python test checks the file is
  current.
- **Menus and trees** (`menus.rs`, `trees.rs`): menu records are checked for
  order and parent links, and the builder asserts perfect recall (the same
  public history always implies the same earlier own decision and the same
  legal ranks). A tree survives a round trip through its file format, and a
  walk of every edge alongside a replay of the rules checks each node's menu
  and each leaf's margin. The binary's subcommands, exit codes and argument
  errors are tested on output folders small enough for a test.
- **Solve** (`solve.rs`, `driver.rs`): the solver's certificate computes, in
  exact `i128` arithmetic, each player's best-response value against the rounded
  policy. Its exposure is half the gap between them, the average of the two
  players' possible gains from deviating. The solve stops only when exposure is
  at most 0.001 points, so neither player could gain more than 0.002 points
  within the solved model: rank-only hands, a pegging-margin objective, and a
  chance prior over the two kept hands that does not condition on a player's own
  discards or the starter. On a small game, tests check the certificate's joint
  value against a replay of every deal from the rules, and both best responses
  against an expectimax replay and against a public-state recursion that sums
  each decision over every deal behind it; none of these reads the trees, so
  they also check the trees' values. Other tests cover the rounding, falling
  exposure, the iteration cap, the certificate schedule, and pause, crash and
  resume behavior, including damaged or mismatched saved state. `solve` rejects
  a prior with no weight, with weight on a deal no pair of hands can make, or
  with more mass than the certificate's exact arithmetic can carry
  (`MASS_LIMIT`, about 2^58).
- **Support** (`support.rs`): on a small game, the support bits are checked
  against a replay of each policy that walks every deal from the rules and
  never reads the trees.
- **Values** (`values.rs`): on a small game with several deals behind both
  seats' decisions, every card's cost is checked against a replay that groups
  the deals by public history and never reads the trees, including decisions
  after a card the policy never makes. A second test checks that following the
  policy afterwards would give other costs. The code shares none of the
  certificate's, and the command refuses to write unless each seat's total
  equals the certificate's exact best response.
- **Left on the table** (`left_on_table.rs`): on a small game, both seats'
  positions, visits and losses are checked against a replay that never reads
  the trees, with a judged policy that differs from the baseline.
- **Determinism:** the numerical outputs (regrets, averages and so the policy)
  do not depend on the thread count (`bytes_do_not_depend_on_thread_count`);
  only the measured seconds in certificates and `curve.jsonl` vary between
  runs. A pinned digest of a small game's arithmetic flags order changes that
  alter that game's results. Menus, trees and offsets depend on no prior: they
  are fixed by the pegging rules, the canonical hand order and the file
  format. Their digests are in `digests.json` under `reproducible`, and every
  build of this source must reproduce them. The generation workflow (#235)
  checks them before every solve; that check has not yet run on Actions.

The generator arrived in stacked pull requests: the pegging rules, then
menus, trees and offsets, then the solve, then these support bits.

## Why Rust

- **Memory safety at C++-class speed:** a compiled systems language with the
  speed and control of C++ and no garbage collector, whose compiler checks
  memory safety; `unsafe` is forbidden here.
- **Safe parallelism:** the compiler rules out data races, and the rayon
  thread-pool library spreads the work across cores. A test checks that the
  solver's numerical outputs are identical with 1 and 4 threads on a small
  game.

## Port history

This package began as a port of unpublished research code in C++. Nothing here
depends on that code: every input the project ships is generated from this
repository's source.

## Floating-point order

The solver adds its floating-point terms in a fixed order, with no fused
multiply-add, so its output bytes are reproducible. That order may change, but
a change can alter the low bits of the policy, so it needs the full-size check,
and a re-pin and fresh certificates if the bytes change.

## What each module does

| Module | Output |
|---|---|
| `game.rs` | rank-only pegging rules and the forced move |
| `menus.rs` | `menus/{k}.bin`, 3,640 files |
| `trees.rs` | `trees/{p}.bin`, 1,820 files; `offsets.bin` |
| `solve.rs` | the CFR+ iteration, the rounded policy, the exact `i128` certificate |
| `driver.rs` | checkpoints, `policy-N.bin`, `certificate-N.json`, `policy.bin` |
| `support.rs` | `support.bin` |
| `values.rs` | `values.bin`, one `u16` per action in the policy's order; `values.json` binds it to its inputs |
| `left_on_table.rs` | `left-on-table.json`, what a policy leaves on the table after plays a baseline never makes |

The solve driver's behavior:

- **Pausing never certifies.** Certificates come only at iterations 1, 8,
  32 and every multiple of 128, so a resumed solve ends on the same policy
  as an uninterrupted one.
- **A crash during certification is repaired.** A resume first certifies a
  scheduled checkpoint that has no certificate yet.
- **A finished solve is never continued.** Running `solve` again returns the
  recorded result.
- **Resume checks the saved state.** It verifies the checkpoint's SHA-256
  digests and the inputs' identity: the prior plus the menu and tree
  digests. Files are flushed to disk before each rename.

## Left on the table

The measure for #305's goal, that the bot replies well to plays it never
expects: after the new solve, at most half as much left on the table, on the
full game, as before it. The definition was fixed before that solve.

- **Baseline:** the policy published before #305, `policy.bin` of run
  45322543914 (SHA-256 `647b3830...487395d`), on that run's prior
  (`9e0a76fc...404c595`). It defines the player and the positions for both
  measurements.
- **Player:** with probability 0.1 plays one of its legal ranks chosen evenly,
  and otherwise follows the baseline.
- **Position:** a decision of the judged side that no deal with prior weight
  reaches while its opponent follows the baseline.
- **Loss:** the best card's value minus that of the judged policy's mix, each
  card valued with the judged side best-responding afterwards to the player.
- **Visits:** the prior and the player's plays, times a policy's probability
  of its own earlier cards.
- **The bar:** two numbers, each the loss summed over visits divided by the
  visits, both seats together. `per_visit_at_baseline` uses the baseline's
  own earlier cards and `per_visit` the judged policy's. The bar is met when
  twice each of the new policy's figures is at most the baseline's, compared
  unrounded: both are 0.15707857819545462 before, so at most
  0.07853928909772731 after.

Neither number is enough alone. `per_visit_at_baseline` weights two policies
identically, so visiting other positions cannot lower it, but it ignores
positions the baseline's own cards never lead to, where a new policy can reply
badly and still pass it. `per_visit` averages the positions the judged policy
really visits, but a policy can lower it without replying any better, by
making its own cards lead less often to where it replies badly. When one is
halved and the other is not, the figures disagree about the replies, and the
bar is not met.

`points_per_deal` is the judged policy's loss a deal against the player, not
against a sound opponent. None of this measures exposure; the certificate
does.

The two spike figures below differ in one way: after the player's own plays the
baseline never makes, they used the solver's last strategy, which a published
policy does not keep, so here the player follows the baseline's stored row
there too, mostly an even split.

Run it on a folder holding `menus/` and `trees/`, first with the baseline as
both policies, then with the new one:

```sh
cargo run --locked --release -- left-on-table --output cfr-work \
  --policy published/policy.bin --policy published/policy.bin \
  --prior published/prior.bin
```

## Minimum probability

While solving, every legal action is played with at least 0.0001
(`MIN_PROBABILITY` in `solve.rs`), and regret matching runs on the strategy
before that floor (#305). The floor is a tenth of one of the policy's 1,000
units, so rounding drops almost all of it from the policy, and the certificate
measures the rounded policy as before.

Without it, a play can reach zero probability. A decision behind it then gets
no further regret updates if every opponent hand that could lead there gives
that play zero, since a decision learns from deals weighted by the opponent's
earlier choices. The player's own later decisions get no further average
weight, since the average is weighted by the player's own choices. With
the floor both continue, but with far less weight than before the play was
dropped, so what was gathered earlier can still dominate: expect a partial
gain. The table shows the measured effect on replies to the opponent's
unexpected play; how much comes from which of the two has not been separated.

Measured on 2026-12-23 with a harness that is not in this repository. A small
game keeps some hands per seat, drawn from the prior without replacement in
proportion to their weight (SplitMix64 seeds 1, 2 and 3 for 40 hands, 4 for
120), with every deal between them at its prior weight. Both solvers are
judged against the same baseline, the previous solver's policy. The player
picks a random card with probability 0.1 and otherwise follows the baseline,
using the last iteration's strategy after the player's own plays the baseline
never makes. "Left on the table" is an average over the judged policy's
positions that the baseline opponent, before any random card, leads to with
probability zero. At each it is the value of the best card minus that of the
policy's row, each card valued with the judged side best-responding afterwards
to that same player, whose strategy is fixed. The average weights a position
by the deals and player's cards that reach it times the judged policy's own
earlier choices, over both seats, and divides by the total of those weights, so
each policy is averaged over the positions it visits itself. The
prior was regenerated locally, not the published bundle's.

| 128 iterations | Before | With the floor |
| --- | --- | --- |
| Left on the table, points | 0.21 to 0.26 | 0.055 to 0.072 |
| Exposure, points | 0.0011 to 0.0019 | 0.0010 to 0.0014 |

In the one game run to 512 iterations these were 0.251 to 0.099 and 0.0002 to
0.0003. Small games have far fewer opponent hands than the full game, so use
these to compare the two solvers, not to predict full-size figures.

A published policy keeps its old rows until the whole chain is run again:
solve, bundle, input pins, play-table measurement, release, then the policy
shards. The publication needs a documentation change with it, to what the
[shard contract](../../docs/policy-shards.md) says of the published bundle and
its sizes and costs. Each dispatch and publication needs the maintainer's
approval. The last solve job under version 2 took 50 minutes. The floor makes
the walk visit every branch, about four times as many nodes with 300 hands a
seat at iteration 32. The processor time ratio rose with game size: 1.1 to 1.6
times with 40 or 120 hands a seat, and 2.3 times with 300, timed on a busy
machine. Expect about one and a quarter to one and three quarter hours for 128
iterations, an extrapolation from those timings, which is within the first
job's budget. The full-size solve has not been run with the floor, so its
convergence iteration, memory and exposure are unmeasured, as is the loss after
never-made plays on the full game. A checkpoint from version 2 is refused.

## Parallelism without changing bytes

Every floating-point accumulator receives its terms in the serial order,
whatever the thread count.

- **Pone's pass** runs Pone hands in parallel.
- **Dealer's pass** keeps Pone hands sequential and runs Dealer hands in
  parallel.
- **Per-menu updates** run per file.

`solve.rs` explains why each choice preserves the order.

## Usage

```sh
cargo build --release
B=target/release/cfr-inputs
$B menus   --output OUT [--range START..END]
$B offsets --output OUT
$B trees   --output OUT [--range START..END]
$B solve   --output OUT --prior PRIOR.bin [--pause-after-seconds S]
$B support --output OUT (--policy POLICY.bin --prior PRIOR.bin)...
$B values  --output OUT --policy POLICY.bin --prior PRIOR.bin
$B digests --output OUT
```

`--range` writes only those menu files (0..3640) or tree files (0..1820),
so the work can be split across jobs. `trees` needs every menu file.

`solve` exits with:
- 0 when the 0.001-point exposure target is met;
- 3 when it pauses on its time budget (run the same command again to
  resume); `--pause-after-seconds` counts from the command's start, so reading
  and hashing the inputs comes out of it;
- 4 at the iteration cap.

`support` takes one to eight `--policy`/`--prior` pairs and sets one bit per
pair, in the order given: bit `k` of a menu's byte says whether the opponent,
following policy `k`, reaches that decision with positive weight under prior
`k`. It refuses a prior with no weight or with weight on an impossible deal, as
`solve` does (the certificate's mass limit applies to `solve` and `values`, not
here), and any policy that does not hold exactly 1,000 units in every menu. The
shipped chain passes one pair, the solved policy with the prior it was solved
on.

`values` needs the menu and tree folders. It writes each card's cost in
hundredths of a point of pegging margin, rounded half up, as a little-endian
16-bit integer, with 65535 at decisions the opponent's policy never leads to. It
stops if a cost would reach that. The
[shard contract](../../docs/policy-shards.md) says what the costs mean. Its
record holds the SHA-256 of every input, so a reader can refuse values made
from other bytes, and the certificate's two best-response totals, their
denominator and the exposure. It refuses the priors `solve` refuses, the mass
limit included. It reads the trees about ten times and checks each against its
first digest every time, so it stops if one changes.

`digests` prints the SHA-256 of the menus, trees, offsets, policy and support
in the output folder; `values.json` holds its own digests. For the menu and
tree folders it prints the SHA-256 of the per-file digests, one per line in
file order. The printed values can be compared with `digests.json`.

## Hosted run

`.github/workflows/generate-cfr-inputs.yml` runs the whole shipped chain on
GitHub's runners: the Python prior, then `menus`, `offsets`, `trees`, `solve`
and a one-bit `support`. It is manual only and publishes nothing. Each solve job
first checks its menus, trees and offsets against the `reproducible` digests in
`digests.json`, since no prior changes them. The first solve job's budget ends
45 minutes before its time limit, and it pauses at the next iteration end; a
second job resumes from the uploaded checkpoint and must converge. The converged
policy, support, certificates and per-step timings, peak memory and free disk
are kept as 30-day Actions artifacts. Dispatching it needs the maintainer's
approval and the input `generate`.

## Evidence

Measured on an Apple M2 with 8 threads, 2026-11-15: menus took 67 s (829 MB),
offsets 2 s and trees 53 s, and all three outputs matched the `reproducible`
digests in `digests.json`. The full-size solve's and support's time, memory and
convergence on the shipped prior will be measured by the first run of the
generation workflow (#235).

## Validation

```sh
cargo fmt --check
cargo clippy --locked --release --all-targets -- -D warnings
cargo test --locked --release -- --include-ignored
RAYON_NUM_THREADS=1 cargo llvm-cov nextest --locked --release --fail-under-lines 100 --show-missing-lines --run-ignored all -j 4
pmd cpd --language rust --minimum-tokens 40 --dir src --dir tests
cargo deny --locked check
```

Plain `cargo test` skips five end-to-end tests that take 13 to 45 seconds
each; they are marked `#[ignore]` with that reason and are not broken. The
rest run in about four seconds. CI always passes `--include-ignored`, or
nextest's `--run-ignored all` for coverage. Coverage runs through
cargo-nextest, which gives each test its own process:
coverage counters are shared by every thread of a process, so tests in one
process slow each other down. The repository's pre-commit hooks run
`cargo fmt --check` on commit and clippy plus the fast tests on push, only when
files here change.

The `rust-cfr-inputs` CI job runs the same gates, mirroring the Python and
TypeScript ones. A pull request into main whose Rust inputs (`native/`, its
Cargo and Git configuration, and the workflow file) are identical to main's
skips the test and coverage steps. Pushes to main, stacked pull requests, and
any run where the comparison fails, run everything. The gates:
- **Lint:** clippy's pedantic group is on in `Cargo.toml`, which explains
  each exemption, and `min_ident_chars` rejects one-letter names outside
  clippy's default short list (i, j, n, w, x, y, z).
- **Coverage:** 100% of lines.
- **Copy/paste:** PMD 7 CPD at the TypeScript threshold of 40 tokens.
- **Dependencies:** `deny.toml` fails on RustSec advisories, yanked crates,
  licenses other than MIT, Apache-2.0 or MPL-2.0, duplicate versions and
  unknown sources. Dependabot watches `Cargo.lock`.
