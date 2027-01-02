# Simulate Cribbage Games

Simulate and analyze the play of hands and games of cribbage between two
opponents.

## Agent Governance

Repository-wide agent and developer instructions live in `AGENTS.md`, with
local skill guidance in `skills/SKILLS.md`. Read both before making complex
changes.

All AI agents and human developers must work on feature branches and submit code
exclusively through pull requests. Direct pushes to `main` are strictly
forbidden.

Issues here are tracked on a project board shared with
`markafitzgerald1/cribbage-trainer`, so filing one takes an extra step beyond
`gh issue create` and every open issue needs a Status and a milestone on that
board. See `AGENTS.md`, "Issue Tracking And The Shared Project Board".

The simulator's governing technical principle is objective mathematical
simulation over subjective heuristics. Scoring, discard, play, and expected
value logic must be justified by cribbage rules, enumeration, probability,
sampling, or measured simulation results.

`simulate_cribbage_games.py` is a legacy, immutable external dependency. Agents
must never attempt to format, lint, refactor, reorganize, or mechanically clean
up that file unless a human maintainer explicitly requests a direct edit.

The opt-in v4 production layout is specified in
[the eight-shard design](docs/v4-production-layout.md). Its implementation and
shadow execution are staged separately from production activation. The
[shadow implementation guide](docs/v4-shadow.md) describes its data boundary
and bounded local checks.

## License And AI Provenance

This project uses AI coding assistants in its development. All AI-generated
code, documentation, and repository changes are rigorously reviewed, tested
where applicable, and modified as needed by human maintainers before merge.

The compiled repository and all of its contents are distributed under the
Mozilla Public License 2.0. See `LICENSE` for details.

## Setup

### Common

- Install [PMD](https://pmd.github.io/) ~= 6.54.0

### Python simulator

- Install [Python](https://www.python.org/downloads/) ~= 3.14.10
- Install dependencies: `pip install -r requirements.txt` _(may require local admin to install black globally... or use a [virtualenv](https://virtualenv.pypa.io/en/latest/) instead!)_
- Install Node.js 24 or newer and npm dependencies for spellcheck:
  `npm ci --ignore-scripts`
- Install pre-commit hooks: `pre-commit install`
- Bootstrap the tally shelf (required once per working directory before any
  simulation will run — the shelf is a runtime artifact, not a tracked file):
  `python -c "import shelve; shelve.open('start_of_hand_position_results_tallies_shelf', flag='c').close()"`.
  This creates an empty shelf so simulations can run; the optional build step
  below later fills it with meaningful data.
- Run pre-commit hooks: `pre-commit run --all-files` (the Rust hooks need the
  toolchain from `native/cfr/README.md`)
- Check for type errors: `mypy simulate_cribbage_games.py`
- Run unit tests, generate machine parseable test coverage info (can be used in the Visual Studio Code Coverage Gutters extension, for example) and ensure that the unit test code coverage percentage has not dropped below its floor: `coverage run && coverage xml && coverage report`. Pre-push and CI also hold `simulate_cribbage_games.py` alone to its own floor, set in `.coveragerc-legacy`: `coverage report --rcfile=.coveragerc-legacy`
- Run exact analytical artifact-pipeline integration tests when changing
  analytical discard-policy math: `coverage run -m unittest discover
  artifact_pipeline && coverage run --append
  scripts/run_slow_analytical_tests.py && coverage run --append -m unittest
  test_check_legacy_pylint_ratchet && coverage report --fail-under=100 -m
  --include='artifact_pipeline/*,scripts/check_legacy_pylint_ratchet.py'`. CI
  shards those exact tests into named
  groups and combines coverage data before enforcing the same 100% artifact
  coverage gate.
- Check spelling in Python, scripts, Markdown, and repository instructions:
  `npm run spellcheck`. Add real repo-specific domain words to `cspell.json`;
  prefer renaming opaque abbreviations or unpronounceable identifiers instead of
  adding them to the dictionary.
- Check the Rust CFR input generator in `native/cfr/` with formatting,
  pedantic clippy, 100% line coverage, PMD copy/paste detection and
  `cargo deny`; `AGENTS.md` lists the commands and its README gives the
  full-size digest check.
- New code that imports or relies on parts of `simulate_cribbage_games.py` must
  first prove the used legacy surface with 100% unit test coverage and related
  automated acceptance test coverage.
- Before handing work to the maintainer as ready for review, complete an
  independent adversarial review, address findings and review fixes again.
  Record the reviewed commit, practical checks and remaining limits in the PR;
  see `AGENTS.md`, "Pull Request Readiness". Passing CI and self-review alone
  do not satisfy this gate.
- Before code changes are pushed or marked ready for review, run at least one
  smoke test or usage example from this README and sanity-check the output.
  Automate that acceptance test when practical.
- Check for pylint flagged code issues in the legacy simulator via the ratchet
  gate: `python scripts/check_legacy_pylint_ratchet.py`. This gate fails in
  pre-push and CI if `simulate_cribbage_games.py` reports any notices beyond the
  committed baseline (`.pylint-legacy-baseline.json`). Plain
  `pylint simulate_cribbage_games.py` remains advisory until notices are cleared
  under #37. If an approved tooling upgrade changes reported notices, refresh
  the baseline with `python scripts/check_legacy_pylint_ratchet.py --refresh` and
  state the reason in the pull request description.
- Run the pre-push duplicate-code gate for the immutable legacy simulator:
  `pylint --persistent=n --disable=all --enable=duplicate-code simulate_cribbage_games.py`
- Check for pylint flagged code issues and similarities in the artifact pipeline:
  `pylint --persistent=n artifact_pipeline`
- Check for flake8 flagged code issues: `flake8`
- _Optional:_ Build the start of hand position + current dealer wins, losses and game points database to improve positional play of simulation-based play and discard strategies' (takes about 30 minutes on my laptop): `python simulate_cribbage_games.py --unlimited-hands-per-game --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --games-per-update 2000 --tally-start-of-hand-position-results --game-count 1000000 --show-calc-cache-usage-stats`. Can be run longer (`--infinite-game-count` then Control+C to stop) for likely better results - exact point of diminishing returns currently hard to measure for performance and open bug reasons and not yet established.

  Rebuild from an empty shelf if a run from before pull request #270 combined
  tallying with simulation-based discards. Those runs could mix discard rollouts
  with actual game results in the same counters. The build command above uses the
  default discard strategy.

### Node.js

- Install [Node.js](https://nodejs.org/en/) 24 or newer. The spellcheck
  validation uses cspell 10; CI also runs on Node.js 24.
- Install dependencies without running package scripts for validation and
  pre-commit spellcheck: `npm ci --ignore-scripts`
- Optionally audit for known dependency vulnerabilities and report on any out of
  date dependencies: `npm install && npm outdated`

#### Simulator

- Generate CSS module type declarations, lint, build, test, ensure no test coverage regressions and ensure no excessive code duplication: `npm run clean && npm run tcm-build && npm run eslint && npm run tsc-build && npm run coverage && npm run cpd`
- Simulate 1 hand from deal to end of play: `npm run simulate`
- Simulate 100,000 hands, each from deal to end of play: `npm run simulate -- --hand-count 100000`

#### Web Application

- `npm start`
- Browser acceptance against the production build (Node.js 24 or newer):
  `npm ci`, `npm run e2e:install` (downloads the Chromium build this
  Playwright version expects), then `npm run e2e`.
  This builds with Parcel, serves `dist/` on `127.0.0.1:4173`, and plays ten
  random hands in headless Chromium, logging each deal. Keep that port free.
  On failure, inspect `playwright-report/` with `npx playwright show-report`;
  screenshots and traces are in `test-results/`. CI uploads both directories
  on failure in the existing frontend job.

## Use

- Simulate one hand from deal to end of hand counting: `python simulate_cribbage_games.py`
- Play against static (not simulation-based) discard and play strategies as first pone: `python simulate_cribbage_games.py --first-pone-keep-user-selected --first-pone-play-user-entered --hide-first-dealer-hand --unlimited-hands-per-game`
- Play against static (not simulation-based) discard and play strategies as first dealer: `python simulate_cribbage_games.py --first-dealer-keep-user-selected --first-dealer-play-user-entered --hide-first-pone-hand --unlimited-hands-per-game`
- Play one game as first pone with post-decision coach analysis against a first dealer using dynamic (simulation-based) discard and play strategies assisted by end of dynamic player simulation position game points estimates: `python simulate_cribbage_games.py --first-pone-keep-user-selected --coach-discard-simulated-hand-count 160 --first-pone-play-user-entered --coach-play-simulated-hand-count 900 --first-dealer-discard-based-on-simulations 160 --first-dealer-play-based-on-simulations 900 --hide-first-dealer-hand --unlimited-hands-per-game --estimate-first-pone-incomplete-game-wins-and-game-points --estimate-first-dealer-incomplete-game-wins-and-game-points`
- Play one game as first dealer with post-decision coach analysis against a first pone using dynamic (simulation-based) discard and play strategies assisted by end of dynamic player simulation position game points estimates: `python simulate_cribbage_games.py --first-dealer-keep-user-selected --coach-discard-simulated-hand-count 160 --first-dealer-play-user-entered --coach-play-simulated-hand-count 900 --first-pone-discard-based-on-simulations 160 --first-pone-play-based-on-simulations 900 --hide-first-pone-hand --unlimited-hands-per-game --estimate-first-pone-incomplete-game-wins-and-game-points --estimate-first-dealer-incomplete-game-wins-and-game-points`
- Help on additional simulation options: `python simulate_cribbage_games.py --help`

## Artifact Pipeline

Expected-play generation writes a compact
[first-exchange lines companion](docs/pegging-lines.md) paired to the exact play
means bytes. The original filename carries v1 with the modal Dealer reply.
Both the play generation and fixed-policy measurement workflows also stage
`expected_play_points.lines-v2.json` with every observed reply count. Both
schemas retain counts for thin leads with null conditional mean and SE. The
exporter reports minified and deterministic gzip sizes. The generation workflow
publishes v1 beside the means in one verified play snapshot. The lines contract
documents the offline re-export and what v2 publication still needs.

The experimental shared-rank crib decomposition is isolated in
`artifact_pipeline/crib_decomposition.py`. It is an opt-in library for the
version-4 producer work under issue #135; the scheduled `generate_table.py`
command still uses its existing version-3 estimator. The library takes a fixed
opponent-policy scorer as an input, samples separate baseline, rank-residual,
and joint suit-component streams, and evaluates every remaining physical
starter for each sampled opponent hand. It does not train a policy, manage a
checkpoint, export a sidecar, or publish a table.

`artifact_pipeline/test_crib_decomposition.py` compares its exact rational
component averages against direct enumeration of ordered opponent hands and
legal starters in a reduced deck. That proves the estimator identities for the
fixture policy, including conditional starter relations, a negative residual,
flushes, and opponent-contributed nobs. It does not establish the sign of every
production bucket, the achieved precision or runtime on the full deck, or
calibration under a learned opponent policy. Those need the later #135 work.
An additional full-deck rule test checks every canonical own rank pair, legal
starter, and two-card crib completion for flush possibility without imposing a
per-cut sign requirement on the estimator.

The opt-in version-4 producer joins this decomposition to resumable, joint
integer moments. For a bounded trial, select one complete rank group and a
separate output path (omitting the selection runs all 91 groups):

```sh
python -c 'from artifact_pipeline.generate_table import main; main(["3_8_Suited", "3_8_Unsuited"])' \
  --estimator-v4 --samples 2 --seed 42 \
  --output /tmp/expected-crib-points-v4.json
```

The ordinary command below still selects version 3, including in the manual
v3 artifact workflow. Version 4 processes both physical suit variants of each
distinct-rank pair together. Its `--samples=N` means N independent, complete
vector rows in each of three streams (`base`, `residual`, `suit`) for every rank
group and role; same-rank groups have only `base` and `suit`. The row-local seed
comes from the user seed or a persisted random nonce, generation, frozen-policy
hash, rank group, role, stream, and zero-based row index. A resumed fixed-policy
run can raise N, but cannot lower it; iterative-policy runs pin N and their
transition settings. Version-4 checkpoints cannot resume version-3 artifacts
or client-only files. `--no-resume` explicitly starts a new experiment.

The full version-4 file keeps the exact centering constants and unit-weight
joint first and cross moments in `__metadata__.estimator_state`. Every stream
row enumerates the eligible remaining physical starters. Its bucket means and
covariance-aware standard errors are projections of those moments, with the
shared rank baseline, paired residual, relation correction, flush, and nobs
accounted separately. The lean client file excludes the moment state, policy
snapshot, nonce, and producer-only identifiers; it retains the existing mean
and starter-relation shape. This split does not export a new uncertainty
sidecar, survey full-table signs, regenerate production assets, or authorize
a version-4 production run. The [bounded pilot report](docs/v4-pilot.md) records
measured cost and precision. The separate [manual diagnostic workflow](docs/v4-diagnostic.md)
declares the N=4,000 first shard, pins historical inputs and reserves time
for graceful checkpoint/upload. Dispatch and any wider survey need separate
approval. The [four-shard survey](docs/v4-survey.md) records the separately
approved N=22,000 budget and the merge-before-dispatch boundary.

Generate the Monte Carlo expected crib points table from the repository root:

```sh
python artifact_pipeline/generate_table.py --samples 1000 --seed 42
```

The command writes `expected_crib_points.json` in the current working
directory. Use a larger `--samples` value for less noisy estimates; `--seed` is
optional and makes runs reproducible.

Alongside the full table it also writes a lean client artifact,
`expected_crib_points.client.json` (override with `--client-output`, or skip with
`--no-client-output`). This carries only what the web client (cribbage-trainer)
reads — each bucket's `mu` and the per-category point `mu`, plus
`starter_suit_relation` buckets only for suited or Jack discards, where the
starter suit actually affects crib EV via flushes or his-nobs. It omits the
generation-time `n`/`se`/`sum_w2` statistics, the redundant `points.total`, the
`__metadata__.generation_accumulators`, and the suit-relation buckets for
unsuited non-Jack discards (which are sampling noise), shrinking the payload by
~94%. The full table remains the source of truth for convergence analysis.

To expose existing marginal statistics without generation, use the standalone
[uncertainty exporter](docs/uncertainty-sidecars.md). It reads a full artifact
and its matching client means, writing a separate JSON sidecar with
`reported_marginal_se` and count semantics. It leaves both inputs unchanged,
preserves the measured/policy distinction, and does not publish a release
itself. The crib v4 release path prepares matched assets before a separate
publication dispatch. See the [activation and restore runbook](docs/crib-v4-activation.md).
The sampler requires explicit confirmation on a first-attempt manual main run;
only publish and restore share the release writer lock.
The play generation workflow publishes its sidecar with its table and client
means. The manual uncertainty backfill workflow applies to play.
Crib weighted marginal errors are not established as calibrated comparison
uncertainty. The contract documents missing capabilities, future category
groups, the measured JSON/binary size choice, and separate trainer integration.

Generation resumes from an existing `expected_crib_points.json` by default and
periodically rewrites that file atomically after each discard pair and player
role chunk. The `--samples` value is a cumulative target per discard pair and
player role, not the number of additional samples to add. Use
`--checkpoint-frequency` to control how many samples per pair and role are added
between checkpoints:

```sh
python artifact_pipeline/generate_table.py --samples 5000 --checkpoint-frequency 100
```

For open-ended table building, run with `--infinite` and interrupt with
Control-C when the table is precise enough. The interrupt handler writes the
latest checkpoint before exiting:

```sh
python artifact_pipeline/generate_table.py --infinite --checkpoint-frequency 100
```

Ignore an existing output file with `--no-resume`, or write to another path with
`--output`. The output file records whether the original run used `--seed` and,
if so, the seed value. Resumed runs must use the same seed options as the
existing output. Seeded runs are deterministic by cumulative sample index, so a
seeded resumed run produces the same table as a fresh seeded run to the same
sample target. If the original run did not specify `--seed`, resume without
`--seed`; use `--no-resume` to start a new seeded table.

Generate the analytical rank/suit-free expected crib points table:

```sh
python artifact_pipeline/analytical_solver.py --output expected_crib_points.analytical.json
```

The analytical solver uses deterministic enumeration inside its stated
rank/suit-free model. It is not a Monte Carlo run, but it still uses iterative
best response to converge a two-sided discard policy table and can take minutes
locally. Use `--no-true-nobs` only for Hessel-compatible historical comparisons;
the default `--true-nobs` mode applies rank-conditional Jack/Nobs expected value
with card-removal effects.

Use an analytical table as an explicit generation-zero bootstrap for Monte
Carlo table generation. This finite command samples one Monte Carlo generation
from the analytical bootstrap policy; it does not run a convergence loop unless
`--convergence-threshold` is also supplied:

```sh
python artifact_pipeline/generate_table.py \
  --bootstrap expected_crib_points.analytical.json \
  --samples 1000 \
  --seed 42 \
  --output expected_crib_points.json
```

Run a bounded convergence loop by adding both a convergence threshold and a
generation cap:

```sh
python artifact_pipeline/generate_table.py \
  --bootstrap expected_crib_points.analytical.json \
  --samples 1000 \
  --seed 42 \
  --output expected_crib_points.json \
  --convergence-threshold 0.01 \
  --max-generations 5
```

Convergence is measured between policy generations. Generation 0 uses the
bootstrap policy to drive opponent discards, so the first finite convergence
check can only occur after generation 1 has been sampled and compared with the
next dampened policy table.

The generator records honest measured statistics as `n`, `mu`, and `se`.
Dampened policy values are stored separately as `policy_mu` and `policy_se` and
are used for the next generation's discard policy. Reporting and table
summaries should prefer the measured statistics unless they are intentionally
inspecting policy-transition state.

The Monte Carlo table preserves the 169 canonical top-level discard keys. Each
discard key contains `Dealer` and `Pone` role entries, and each role contains
starter-rank buckets keyed by `A,2,3,4,5,6,7,8,9,T,J,Q,K`. The root of each
starter-rank bucket continues to expose `mu`, `se`, `n`, and optional support
fields so existing consumers can keep reading
`table[pairKey][role][starterRank].mu`.

Newer generated tables also include a `points` object in each starter bucket.
The point categories are `total`, `fifteens`, `pairs`, `runs`, `flushes`, and
`nobs`; each category uses the same statistics shape as the root bucket. The
root `mu` remains the total crib EV, and `points.total.mu` is the same value
recorded explicitly for consumers that render point-type breakdowns.

For any discard key, starter buckets may also include `starter_suit_relation`.
For suited different-rank keys, the possible relations are `matching_discard_suit`
and `non_matching_discard_suit`. For unsuited different-rank keys, the possible
relations are `matching_rank_1_suit`, `matching_rank_2_suit`, and
`non_matching_discard_suit`. Same-rank pairs always emit `matching_discard_suit`
(if the starter matches either card's suit) and `non_matching_discard_suit`.
Each relation contains the same total and point-type statistics shape. These
buckets split starters of the same rank by whether the starter's suit matches
the discard suit(s). Same-rank `Suited` keys remain impossible.

The v3 Monte Carlo artifact format intentionally rejects resuming v1 or v2
generator checkpoints, because older checkpoints do not contain the expanded
starter-suit relation accumulators. Start v3 production runs with `--no-resume`,
optionally using an analytical bootstrap as the policy baseline.

### Expected pegging points artifact

Generate a bounded rank-only expected pegging table:

```sh
python artifact_pipeline/generate_play_table.py \
  --analytical-max-iterations=2 \
  --full-hand-policy-max-iterations=1 \
  --outer-iterations=1 \
  --ibr-iterations=1 \
  --ibr-samples=25 \
  --rollouts-per-action=1 \
  --policy-table-samples=10 \
  --samples=25 \
  --hand-limit=4 \
  --no-resume \
  --seed=42
```

The generator starts from the analytical `E(h +/- c)` discard policy, improves
the rank-only pegging policy through rollout-based iterative best response, and
then refines discards on `E(h +/- c +/- deltaP)`. The full artifact records
paired `n`, `mu`, and `se` values for the keyed player's pegging delta and for
absolute Pone and Dealer totals broken down into fifteens, thirty-ones, pairs,
runs, go, and last-card points. The lean client artifact retains only those
means.

After the final training pass and before the final measurement, the generator
runs a promotion gate that compares the trained pegging policies with the
legacy heuristic they started from. Each of `--promotion-gate-deals` deals
(default 200,000; minimum 1,000 when enabled) gives each seat a uniformly random
rank-only four-card hand, not the hands the discard policy keeps; that is the
design approved in #187, which judges play strength across all hands, so the
gate's population differs from the published table's. Each deal is played three
times with the same play seed: heuristic against heuristic, trained Pone
against the heuristic Dealer, and the heuristic Pone against the trained Dealer.
The report gives each seat's advantage in points per hand and the both-seat
average, whose standard error is taken over per-deal averages; it passes when
that average is positive and at least three standard errors.
`--promotion-gate=report`, the default, logs the report and stores it under
`__metadata__.promotion_gate` in the full table without changing any measured
value; `--promotion-gate=off` skips it and drops any gate report a resumed table
carried.

`--promotion-gate=enforce` acts on the result. When the trained policies pass,
it measures exactly what report mode measures and adds the labels described
below. When they fail, the
generator rebuilds the opponent discard policy from the analytical starting
point, refining it with play tables measured under the legacy heuristic in
both seats, and then measures E(deltaP) with the heuristic in both seats, so
the discards and the measurement use one pegging model. The rebuild's passes
are recorded under `__metadata__.promotion_gate.discard_refinement`, and
`joint_policy_converged` and `--fail-on-non-convergence` then refer to it;
the top-level `outer_iterations` still record the trained passes that the
gate rejected, and the top-level `measured_discard_refinement` names which of
the two records produced the measured keeps. Enforced tables carry a top-level
`measured_policy` (`trained` or `legacy-heuristic`), which the opening-lines
and uncertainty-sidecar provenance repeat and their readers check against
`policy_fingerprint` (`legacy-heuristic` exactly when both seats carry the
heuristic's fingerprint), and a `discard_policy_fingerprint` of the measured
keeps that a resumed run must match. A report or off run that resumes an
enforced table drops all of these labels.

A production run of `generate-play-artifact.yml` uses
`--promotion-gate=enforce`, so its table is measured with whichever pegging
player passed: the trained policies, or the legacy heuristic when they lose to
it. A manual dispatch from main with `replace_release` publishes a snapshot
under `expected-play-points-snapshot-<id>`. Read the JSON release body at
`expected-play-points-current` once, then fetch all files from its `tag` and
verify their digests in `assets`. The trainer's current updater still reads
the legacy `expected-play-points` downloads. New release tags use the current
tip of main. Snapshot notes record the generation commit and state the gate
outcome, the measured policy and
the trained-minus-heuristic advantages per seat and for both seats. The bounded
pull-request run stays in report mode and writes the same summary, so every
pull request exercises it.

Production runs resume from `expected_play_points.json` by default. Each sample
is seeded independently by hand, role, and cumulative sample index, so a resumed
seeded run produces the same estimates as an uninterrupted run. Pass
`--no-resume` for a fresh run.

The artifact workflow corroborates the generated table against a small,
attributed sample of Cribbage Pro's published (empirical human-play) pegging
values. Run it manually with:

```sh
python artifact_pipeline/compare_play_table.py \
  expected_play_points.json \
  --write-metadata
```

This compares the generated totals against the vendored sample in
`artifact_pipeline/cribbage_pro_reference.py` (no network access) and records
aggregate regression metrics in the artifact metadata. CI also passes
`--fail-on-regression`, which fails the build if the role-relative deltas
diverge grossly from the reference. Only a small representative sample is kept,
re-expressed in this project's keys with a no-copyright-claim note on the
underlying averages.

### CFR solver chance prior

Issue #203's Rust CFR+ solve (`native/cfr`) reads its chance prior as a
1,820 x 1,820 matrix of little-endian u64 weights. Two Python stages make it.
The first runs the play generator's analytical start and seeded
heuristic-refined discards (the enforced promotion gate's fallback) and writes
the discard population without timing fields, so equal inputs give equal
bytes:

```sh
python artifact_pipeline/cfr_prior.py population \
  --output=discard-population.json
```

The second turns that population into the exact 50/50 mixture of uniform
four-card deals and the population's physical twelve-card deals:

```sh
python artifact_pipeline/cfr_prior.py prior \
  --population=discard-population.json \
  --output=prior.bin \
  --production-output=keep_matrix.bin \
  --report=prior.json
```

The defaults (analytical 40 and 2 iterations, two outer refinements of 200
samples, seed 42) are the production play-table workflow's settings for these
stages. The prior stage takes about ten seconds on an M2 and does no sampling.
The population stage runs seeded sampling and takes several minutes. The
population's bytes repeat on the same interpreter; its refinement report
carries floating-point shift statistics.

The manual workflow `.github/workflows/generate-cfr-inputs.yml` runs both
stages and the Rust chain on a hosted runner without publishing anything; see
`native/cfr/README.md`. Dispatching it needs the maintainer's approval.
`.github/workflows/bundle-cfr-inputs.yml` then bundles one finished run's
outputs for the fixed-policy measurement, given that run's id, again only
with the maintainer's approval.

### Expected opponent hand points research

Issue #75's research command compares exact suitless conditional opponent hand
values with a suit-aware physical-card sampling pilot:

```sh
python artifact_pipeline/analyze_opponent_hand_points.py \
  --physical-samples=10000 \
  --seed=42 \
  --output=opponent_hand_points_analysis.json
```

See
[docs/expected-opponent-hand-points-spike.md](docs/expected-opponent-hand-points-spike.md)
for the model, measurements, artifact-size analysis, and recommendation. This
command emits research data only; it does not publish a browser artifact.

Summarize a generated table:

```sh
python artifact_pipeline/summarize_table.py expected_crib_points.json --role Dealer
python artifact_pipeline/summarize_table.py expected_crib_points.json --role Pone --show-se
python artifact_pipeline/summarize_table.py expected_crib_points.json --role both
```

Compare a generated table against Hessel's averages:

```sh
python artifact_pipeline/compare_hessel.py expected_crib_points.json --role both
python artifact_pipeline/compare_hessel.py expected_crib_points.json --role Dealer --view table
```

## Smoke Tests and Usage Examples

All of the following should exit with status code 0 and no raised exception
(the tally shelf must exist in the working directory first — see Python Setup
above):

`test_legacy_golden_outputs.py` runs most of these in CI at small, seeded game
counts and compares their normalized output (timing figures and trailing
newlines) exactly with `tests/golden/legacy/`. Commands with `--process-count 2` run with one
process there, and infinite runs use a small count. It does not run the
multi-hand command with incomplete-game estimates or the two interactive
play-against commands. The golden files record current behavior, not correct
behavior.

- Simulate play of 10 reasonably well discarded and played hands of cribbage: `python simulate_cribbage_games.py --game-count 10`;
- Simulate play of 10 reasonably well discarded and played games of cribbage: `python simulate_cribbage_games.py --game-count 10 --unlimited-hands-per-game`;
- Simulate and summarize play of 5,000 reasonably well discarded and played hand pairs: `python simulate_cribbage_games.py --game-count 5000 --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions`;
- Simulate and summarize play of 2,500 reasonably well discarded and played games: `python simulate_cribbage_games.py --game-count 2500 --games-per-update 500 --unlimited-hands-per-game --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions`;
- Simulate and summarize play of 1,000 games with random first pone play against reasonably good first dealer play: `python simulate_cribbage_games.py --game-count 1000 --games-per-update 500 --unlimited-hands-per-game --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --first-pone-keep-random --first-pone-play-random`;
- Simulate and summarize play of 1,000 games with reasonably good first pone play against random first dealer play: `python simulate_cribbage_games.py --game-count 1000 --games-per-update 500 --unlimited-hands-per-game --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --first-dealer-keep-random --first-dealer-play-random`;
- Simulate a fixed pone hand and discard against random reasonably well discarded and played dealer hands: `python simulate_cribbage_games.py --first-pone-dealt-cards AC,2D,3H,4S,5C,6D --first-pone-kept-cards 2D,3H,4S,5C --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 5000`;
- Simulate a fixed pone hand and discard against random reasonably discarded and played dealer hands with two parallel processes: `python simulate_cribbage_games.py --first-pone-dealt-cards AC,2D,3H,4S,5C,6D --first-pone-kept-cards 2D,3H,4S,5C --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 5000 --process-count 2`;
- Simulate to the end of single hand play a fixed dealer hand and discard against random pone hands: `python simulate_cribbage_games.py --first-dealer-dealt-cards AC,2D,3H,4S,5C,6D --first-dealer-kept-cards AC,2D,3H,4S --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 5000`;
- Simulate all possible discards from a fixed pone hand against random dealer hands: `python simulate_cribbage_games.py --first-pone-dealt-cards AC,2D,3H,4S,5C,6D --first-pone-select-each-possible-kept-hand --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --games-per-update 1000 --game-count 10000`;
- Simulate all possible discards from a fixed dealer hand against random pone hands: `python simulate_cribbage_games.py --first-dealer-dealt-cards AC,2D,3H,4S,5C,6D --first-dealer-select-each-possible-kept-hand --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --games-per-update 1000 --game-count 10000`;
- Simulate all possible discards from a fixed dealer hand against random pone hands at a greater than 0-0 game score: `python simulate_cribbage_games.py --first-dealer-dealt-cards JH,TS,6S,6C,4C,AD --first-dealer-select-each-possible-kept-hand --initial-pone-score 105 --initial-dealer-score 117 --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 20000 --games-per-update 2000`;
- Simulate all possible leads from a fixed pone hand and discard with known starter against random dealer hands: `python simulate_cribbage_games.py --first-pone-dealt-cards JH,TS,6S,6C,4C,AD --first-pone-kept-cards TS,6S,4C,AD --initial-starter 2S --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 30000 --games-per-update 3000`;
- Simulate all possible leads from a fixed pone hand and discard against random dealer hands: `python simulate_cribbage_games.py --first-pone-dealt-cards JH,TS,6S,6C,4C,AD --first-pone-kept-cards TS,6S,4C,AD --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 30000 --games-per-update 3000`;
- Simulate all possible leads from a fixed pone kept hand against random dealer hands: `python simulate_cribbage_games.py --first-pone-kept-cards TS,6S,4C,AD --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 30000 --games-per-update 3000`, `python simulate_cribbage_games.py --first-pone-kept-cards 6c,7d,8h,9s --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 30000 --games-per-update 3000`;
- Simulate all possible leads from a partially known pone kept hand against random dealer hands: `python simulate_cribbage_games.py --first-pone-kept-cards 4C,AD --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 30000 --games-per-update 3000`;
- Simulate all possible pone plays with known pone discard from a mid-play position (dealer hand now partially known): `python simulate_cribbage_games.py --first-pone-dealt-cards KC,QD,TC,8S,4D,AH --first-pone-kept-cards QD,TC,4D,AH --initial-play-actions 4D,8H --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 20000 --games-per-update 2000`;
- Simulate all possible pone plays with an unknown discard from a mid-play position (pone hand now partially known): `python simulate_cribbage_games.py --first-pone-kept-cards QD,TC,4D,AH --initial-play-actions 4D,8H --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 20000 --games-per-update 2000`;
- Simulate all possible pone plays from a mid-play position late in the game to end of game: `python simulate_cribbage_games.py --first-pone-kept-cards 6s,6h,7c,ks --select-each-post-initial-play --infinite-game-count --games-per-update 1000 --unlimited-hands-per-game --initial-pone-score 106 --initial-dealer-score 106 --initial-play-actions 6s,ts --hide-play-actions --hide-first-pone-hands --hide-first-dealer-hands`;
- Simulate all possible dealer plays from a mid-play position against partly known pone kept and fully known dealer dealt and kept hands: `python simulate_cribbage_games.py --first-dealer-dealt-cards 8C,4D,TH,9S,KC,KD --first-dealer-kept-cards 8C,4D,TH,9S --initial-play-actions 4C --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 20000 --games-per-update 2000`;
- Simulate all possible dealer plays from a mid-play position with unknown discard against partly known pone and fully known dealer kept hands: `python simulate_cribbage_games.py --first-dealer-kept-cards 8C,4D,TH,9S --initial-play-actions 4C --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 20000 --games-per-update 2000`;
- Simulate all possible pone plays from a mid-play position against partly known dealer hands where the already executed pone play is not what the play strategy in use would have selected: `python simulate_cribbage_games.py --first-pone-dealt-cards 2s,4h,9s,9c,7c,qh --first-pone-kept-cards 2s,4h,9s,9c --initial-play-actions 9c,qs --select-each-post-initial-play --infinite-game-count --hide-play-actions --hide-first-pone-hands --hide-first-dealer-hands`, `python simulate_cribbage_games.py --first-pone-dealt-cards 2s,4h,9s,9c,7c,qh --first-pone-kept-cards 2s,4h,9s,9c --initial-play-actions 9c,qs --select-each-post-initial-play --infinite-game-count --hide-play-actions --hide-first-pone-hands --hide-first-dealer-hands --process-count 2`;
- Simulate all possible dealer plays from a mid-play position where the already executed dealer discard is not what the dealer discard strategy would have discarded: `python simulate_cribbage_games.py --first-dealer-dealt-cards 2d,3h,6h,8d,9d,qc --first-dealer-kept-cards 2d,3h,8d,qc --initial-play-actions 4c,8d,kd --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 20000 --games-per-update 1000`;
- Simulate all possible dealer plays from start of the second play where dealer has two more cards than pone: `python simulate_cribbage_games.py --first-dealer-kept-cards tc,3s,8c,9h --initial-play-actions th,tc,td,go,ac,go,go --select-each-post-initial-play --game-count 20000 --games-per-update 2000 --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions`;
- Simulate from late in the third leg all possible dealer discards to end of game against reasonable opponent play: `python simulate_cribbage_games.py --first-dealer-dealt-cards AC,2S,6C,TD,JD,KC --first-dealer-select-each-possible-kept-hand --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --unlimited-hands-per-game --game-count 20000 --initial-pone-score 87 --initial-dealer-score 85 --games-per-update 1000`;
- Simulate one hand from deal to end of hand counting using dynamic (simulation-based) pone and dealer discarding: `python simulate_cribbage_games.py --process-count 1 --game-count 1 --first-pone-discard-based-on-simulations 320 --first-dealer-discard-based-on-simulations 320`;
- Simulate one hand from deal to end of hand counting using dynamic (simulation-based) pone and dealer discarding and playing: `python simulate_cribbage_games.py --process-count 1 --game-count 1 --first-pone-discard-based-on-simulations 320 --first-dealer-discard-based-on-simulations 320 --first-pone-play-based-on-simulations 1800 --first-dealer-play-based-on-simulations 1800`;
- Simulate one game of cribbage with both players using dynamic discard and play strategies assisted by end of dynamic player simulation position game points estimates: `python simulate_cribbage_games.py --first-pone-discard-based-on-simulations 320 --first-pone-play-based-on-simulations 1800 --first-dealer-discard-based-on-simulations 320 --first-dealer-play-based-on-simulations 1800 --unlimited-hands-per-game --estimate-first-pone-incomplete-game-wins-and-game-points --estimate-first-dealer-incomplete-game-wins-and-game-points`;
- Play one game as first pone against a first dealer using dynamic discard and play strategies: `python simulate_cribbage_games.py --first-pone-keep-user-selected --first-pone-play-user-entered --first-dealer-discard-based-on-simulations 320 --first-dealer-play-based-on-simulations 1800 --hide-first-dealer-hands --unlimited-hands-per-game`; and
- Play one game as first dealer against a first pone using dynamic discard and play strategies: `python simulate_cribbage_games.py --first-pone-discard-based-on-simulations 320 --first-pone-play-based-on-simulations 1800 --hide-first-pone-hands --first-dealer-keep-user-selected --first-dealer-play-user-entered --unlimited-hands-per-game`.

## Current longer term product goals

- Provide no install, web graphical interface, cheap to host analytical and play access to the implemented automated discard and play discard strategies so that more users can benefit from the implemented Cribbage analysis and play tools.
- Extend the above product to 3+ player cribbage in both teamed and all individual players play configurations.

## Current overall engineering goal

- Keeping Python linting and unit testing at least as good as those of the Node.js simulation and web UI implementations as the latter improve from a product perspective.

## Previous, achieved long term product goal

- Provide efficient, user-friendly discard and play analysis factoring in the expected game points differential (and play points differential if no game points differential) to end of hand(s) or game above opponent for different possible discards or plays.
  - Provide an automated opponent against which to play and practice if the above analyses are good enough to provide an opponent from which the user may directly or indirectly (via thought-provoking plays) learn.

## Short to medium term and lower level product goals

- Testing and code quality automation:
  - resolve existing code quality shortcomings:
    - increase unit test coverage to 100%,
    - reduce `flake8` and `pylint` maximum line lengths to 88,
    - restore `C0302` (too-many-lines) `pylint` rule,
    - restore `W0511` (fixme) `pylint` rule,
    - reduce the maximum code duplication size allowed by pylint's similarities checker to the lowest amount that maximizes overall code quality,
    - add code type annotations everywhere they can be added and update the corresponding pre-commit hook;
  - add missing pre-commit hooks:
    - Markdown lint;
  - add missing GitHub WorkFlow checks:
    - Markdown lint;
  - factor out the duplication checker between `README.md` and `.pre-commit-config.yaml` using native Python lints; and
  - update all third party dependencies:
    - `python` -> ~= 3.14.10
    - everything in `requirements.txt` (e.g. `mypy`).
- Web UI/UX _and_ Node.js command-line simulation improvements:
  - add parameterized test (e.g. `parameterized` decorator library with `unittest`?) and invalid argument tests to existing Python tests,
  - add a discard strategy which keeps the maximum possible pre-cut hand points, and
  - add a play strategy which plays to score the maximum possible play points in the immediately upcoming play action, disregarding future play actions of opponent or self.
- Web UI/UX improvements:
  - Use global CSS properly in CSS modules - e.g. `:global(.myclass)`?
  - Establish a TSX UI component Jest testing pattern.
  - Introduce Jest Snapshot tests to ensure no unexpected UI regressions.
  - Improve human player play against implemented computer discard and play strategies:
    - add cut phase (including 2 nibs points for dealer on Jack starter) to web UI and Node.js simulation (reify GameState across web UI and Node simulation here? Presence factors deal then discard then cut then play then pone count then dealer count order out of web UI and Node simulation);
    - add pone hand, dealer hand and crib counting phases (reify GameState across web UI and Node simulation here? Presence factors deal then discard then cut then play then pone count then dealer count order out of web UI and Node simulation);
    - allow human player to discard and play as first pone, first dealer, both or neither;
    - display 'Go' play actions in grey or otherwise less attention grabbing style;
    - show play points scored on card which scored the points; and
    - add play of multiple hands of play to end of game with deal alternating between the two players.
  - Allow discard and play algorithm designers to analyze their algorithms and allow players to analyze and practice parts of or their entire games by improving game, play or discard algorithm and human play analysis and training tooling in web UI:
    - Show completed hand (and eventually game) statistics.
    - Add options to automatically:
      - play cards using a selectable play algorithm,
      - discard cards using a selectable discard algorithm,
      - play the one legally playable card when only one legal play exists,
      - say "Go" when legally required to do so,
      - cut the deck (if and when a web UI option to manually cut exists),
      - start another hand (and eventually game) when the current hand (game) ends, and
      - use browser worker threads in UI when all discard, cut and play actions are automated, only updating stats in the web UI.
    - Add options to:
      - set the maximum number of hands (and eventually games) to play;
      - set the initial game score to something other than 0-0; or
      - set the initial game state to:
        - post-deal,
        - post-discard,
        - post-cut or
        - somewhere after the beginning and before the end of the play.
- Eliminate (via new `--first-(pone|dealer)-discarded-cards` flag) or reduce (via replace of `--first(pone|dealer)-kept-cards` with `--first-(pone|dealer)-discarded-cards`) double data entry between dealt and kept cards on `--select-each-post-initial-play` analysis.
- Identify whether current pone or current dealer is discarding in discard coach and simulation-based discard output.
- Replace non-ASCII plus or minus symbol with +/- so that it renders correctly by default in Windows Git (MSYS) bash.
- Measure point of diminishing returns on build of expected wins, losses and game points per start of hand position and current dealer database. (Currently difficult to measure due to slow execution times and the open issue with long runs using the position and current score end game result database hanging.)
- Improve current best non-simulation-based play strategy:
  - consider improving default play algorithm to lead from high (> 5) pair (e.g. 9 from T-9-9-6) when low lead not possible (1.2 points better than T lead based on simulations); and
  - consider preferring responding to low (< 5) lead with non-ten-count cards over ten-count cards.
- Add support for time-limited discard simulations and simulation-based discard strategies.
- Improve play simulation and play simulation based play accuracy:
  - Factor the minimum possible count value of all remaining opponent cards implied by saying Go into play simulations and play simulation based play.
- Improve current best non-simulation-based play strategy:
  - reconsider adding a cheap (most recent card within 1 or 2 avoid) run setup avoidance to default play strategy;
  - evaluate lead from low pair before lead from highest low card; and
  - consider dealer respond with higher card of pair adding to 11 in response to pone 10 count lead to set up more 31-2's for self - e.g. dealer play 7 from 7-4 or 8 from 8-3 in response to pone 10 count lead.
- Improve development speed and quality:
  - Resolve existing pylint issues; and
  - Automate execution and verification of above smoke tests.
- Improve simulation-based discard and play strategies:
  - Implement simulation-based discard and play where immediate opponent response is also simulation-based but based on fewer simulated games; then
  - Implement simulation-based discard and play where multiple subsequent opponent or self play or discard actions are also simulation-based but based on fewer simulated games. (Keys to success: tuning of decay factor; determining whether the positional evaluation benefits of low (< 32 for discard, for example) simulation counts outweigh their higher error rate costs.)
- Further improve current best discard strategy:
  - reconsider not ignoring suit by default and not ignoring suit in simulation-based discard strategy; and
  - tally and optionally use a suitless pre-cut kept hand expected play points database during discard.
- UI/UX improvements:
  - add support for --(pone|dealer)-(dealt|kept)-cards and --initial-play-actions lacking suit information.
- Improve development speed and quality:
  - Increase confidence in implementation by adding further type hints (Python), type checking and unit tests.
- Improve simulation-based play and discard speed and strength:
  - Increase performance and simulation-based play strategy strengths via performance improvements in Python or other programming languages.
- Add support for recording of partial or complete played games.
- Add support for analysis of partial or complete played games.
- Add support for starting simulation, analysis or against computer play at the end state of a recorded partial game.
- Add support for starting simulation, analysis or against computer play at any non-end state of a recorded partial or complete game.

## Current known shortcomings

- None not already in above post-first version or release short to medium term goals.

## Current known bugs

- Long program executions using the current position and dealer to end of game results database tend to hang after 1-4 hours of execution. This occurs even then winpty is not used to run python. This also occurs when the tally database is opened in read-only mode by multiple processes ([which is safe](https://docs.python.org/3/library/shelve.html#restrictions)). This does _not_ happen if the current position and dealer to end of game results database is _not_ in use. Perhaps it does _not_ happen when only _one_ process is accessing the dealer-position-results shelf?

## Current possible bugs

- Coach reported expected game points can be misleading - sign seemed to reflect current pone minus current pone expected end of game points during discard coaching but first pone minus first dealer expected game points during play coaching.

## Past product goals

- Node.js simulation and web UI/UX improvements:
  - Improve human player play against implemented computer discard and play strategies:
    - add discard phase to web UI and Node.js simulation.
- Simulation improvements:
  - Add option to show first pone and first dealer dealt hands to Node.js simulator.
- Python UI/UX improvements:
  - Made coach mode executed discard and play simulation counts command-line configurable.
- UI/UX improvements:
  - Improve user interface via which human players can play against implemented computer discard and play strategies:
    - Determine whether execution of existing Python as-is or transpiled to JavaScript is feasible in-browser (status: not feasible);
    - create web UI;
    - add fixed cards;
    - add Deal button to change fixed cards;
    - update Deal button to deal random cards;
    - add play first card (as pone) support;
    - add play first computer (as dealer) card support;
    - add subsequent human and computer hands cards play support;
    - add limit count to 31 support;
    - add Go support;
    - add count reset after two Go's support;
    - add all plays to 31 support;
    - add one point for Last Card support;
    - show unplayable cards in a disabled state even when mouse not hovering over them; and
    - show human and computer played cards vertically offset from one another.
- Add best pre-cut, post-cut discard coaches so that human players can learn where expected cut and crib values may affect discard decisions.
- Make coach usage and output optional - may want to play blind sometimes to train differently. (Also constant coaching of what the computer thinks is optimal against a static player may or may not be useful depending on whether the human player's goal is to play better than they currently play or whether it is to play better than the dynamic computer player.)
- Automatically compare dynamic player actions against best static player actions and output when significantly different in order to highlight weaknesses in the best static player that could possibly be improved without simulation.
- Add support for specification of current pone and dealer as something other than first pone and first dealer, respectively at start of simulations starting at not 0-0 scores for ease of usage when manually interfacing with non-simulate-cribbage-hands opponents.
- Formally tag, version and release a specific commit of this source code repository, perhaps adding release notes and/or moving the below informal change log to a separate file. (Resolution: current Python implementation versioned via `setup.py`. Move of completed items into release notes, possibly in a separate file will likely get done on split of the current all-in-one program into separate play against, simulate and analyze programs.)
- Consider giving project a name reflecting that you can simulate cribbage games with it, analyze cribbage decisions (not games yet) with it and play games against it. (Resolution: not going to do right now - will likely and naturally get done on split of the current all-in-one program into separate play against, simulate and analyze programs.)
- Review license usage - is MPL 2.0 most suitable for project goals going forward from here now that a likely good computer player has been created? (Answer: MPL 2.0 is still the most suitable project license as of 2021-03-22. Rationale: MPL 2.0 is [LGPL 2.1+, GPL 2.0+ and AGPL 3+ compatible](https://www.mozilla.org/en-US/MPL/2.0/FAQ/#copyleft-scope). [MPL 2.0's per-file scope copyleft](https://www.mozilla.org/en-US/MPL/2.0/FAQ/#copyleft-scope) allows for non-MPL 2.0 or even proprietary separate file extensions as per project intent which LGPL (library-scope copyleft) and GPL (software-scope copyleft) do not. Conclusion: MPL 2.0 most suitable server-side. Client-side [MPL 2.0 is BSD and Apache compatible](https://www.mozilla.org/en-US/MPL/2.0/FAQ/#mpl-bsd-and-apache) which should make most presently foreseeable browser-based projects buildable without blocking licensing issues.)
- Improve simulation-based discard and play strategies:
  - Simulate to end of game not end of hand to avoid making positional errors near or in the fourth leg (91-120 points) of play... or horizon effect errors prioritizing moves ending the game in player's favour over possibly superior plays which do not end the play in this hand. (Too slow in 2021-02-20 Python implementation - requires one or more of more caching (cache win %, E(gamePoints) stats at all end of hand firstPone-firstDealer scores), better algorithms and a faster programming language.) (Status: Implemented via cache.)
  - Add positional awareness / mitigate or eliminate search horizon effect: Discard or play based on simulation at a score where the game _may_ end in the current hand prioritizes discards or plays that _may_ end the game in the simulation in favour of the player to play over discards or plays that do not end the game this hand regardless of quality of move - e.g. pone discard from T♣,9♥,9♣,5♠,2♦,2♣ at 94(pone)-79(dealer), dealer response to 3h lead holding kh,qh,td,5c with 9d,4h discarded and kc starter. (Status: FIXED! Former scenario: +0.708 +/- 0.005 game points favoring 9-2 discard simulating to 1 hand ahead; +0.727 +/- 0.002 game points favoring 9-9 (or even 2-2) discard with end of player hand simulation expected game points estimates factored into discard decision.)
- Further improve current best play strategy:
  - add simulation-based pone and dealer play strategies.
- UI/UX improvements:
  - add a 'coach mode': show the user computer recommended action after user has taken a play (including discard) action.
  - add `--first-(pone|dealer)-keep-user-entered` discard strategy allow for complete human play against this program (status: implemented);
  - accept card instead of hand index entry on play select (status: implemented);
  - allow user to press enter when they have only one play option or must say Go (status: implemented);
  - show score after every score change (status: implemented);
  - replace `--(pone|dealer)-play-user-entered` with `--first-(pone|dealer)-play-user-entered` and do same for all other possible play algorithm selections so that a human can play against a consistent computer opponent and so that two different computer opponents can be compared in multi-hand games - likely necessary to improve play when a small but greater than 1 number of hands remain - i.e. in a positional play position.
- Further improve current best play strategy:
  - avoid 10 count lead (status: perhaps 0.01 +/- 0.01 points better for either pone or dealer, but at 400kHands simulated confidence never much above and sometimes below 95%);
  - evaluate whether _any_ card in the 16-20 range, as currently implemented, is worse than the _highest_ card in the 16-20 range (result: about 0.06 +/- 0.024 points worse for pone, 0.018 +/- 0.023 worse for dealer);
  - evaluate whether playing the highest count card is better than keeping the count in the 16-20 range on average (result: about 0.035 +/- 0.023 points worse for pone, 0.025 +/- 0.023 worse for dealer);
  - add support for --initial-starter specification to slightly improve simulation-based play accuracy;
  - consider improving default play algorithm to lead A from A-4 (e.g. A-4-T-T), which seems to be about 0.08 points better than a 4 lead according to current simulations with two Tens (status: rejected - 4 and A about equal leads holding both; similar for lead from 2-3 - about equal leads as pone); and
  - consider improving default play algorithm to lead 3 from 3-9 (e.g. 3-4-8-9) which seems better than a 4 lead if only because a dealer 3 response can be 15-2'ed to even the play score. Similar lead 4 from 4-7 should also be considered here (status: rejected - 0.005 +/- 0.014 points worse for pone in simulations).
- Add play decision analysis support by allowing the set of the initial simulation state to all post-discard, post-initial play states and then simulating all possible next plays to the end of the hand (or multiple hands):
  - add support for play simulations without specifying player not under simulation dealt or kept cards - can be inferred from --initial-play-actions (status: implemented),
  - add support for play simulations without specifying player under simulation dealt but not kept (discarded) cards - often not known, remembered or all that relevant (status: implemented);
  - add support for --initial-play-actions containing a Go (status: implemented),
  - add support for --initial-play-actions containing two consecutive Gos - i.e. a count reset (status: implemented);
- Stop discard/play simulation and simulation-based discard when only one non-dropped option remains.
- In single all possible discards simulations and simulation-based discard strategy drop possible discards 2 standard deviations worse beyond the current selected confidence level than the current best discard as simulation proceeds save time and get better answers faster.
- Discard based on expected hand value ignoring suit when neither flush nor nobs is possible in both maximize hand points and maximize hand +/- crib points discard strategies. This allows suit to be factored into discard decisions more often as discard maximizing hand value was sped up 75% while discard maximizing hand +/- crib points was sped up about 33%.
- Evaluate faster way of factoring expected crib points into discard factoring in suit post-cut discard strategies. (Approach using disk cache increased discard strategy speed from unusable on my laptop 6 seconds per hand discard pair to 60 discard pairs per second, an approximately 375x speed improvement. Play strength gains are small - about 0.10 +/- 0.07 points per hand (95% confidence interval) for pone and 0.043 +/- 0.041 points per hand for dealer - thus not using this as the default discard strategy at present.
- Evaluate faster way of factoring expected crib points into discard ignoring suit post-cut discard strategies. (Approach was included as default discard strategy - about as effective as factoring in held cards but only about 20% slower than not factoring in crib value at all.)
- Incorporate expected post-cut value of held Jack into discard algorithms otherwise ignoring suit - should be a cheap to compute discard improvement. (Abandoned as benefit to pone did not show with statistical significance over more hands than anyone would play in a lifetime (about 5 million) and was if anything a slight loss for dealer.)
- Add simulation-based pone discard strategy.
- Add multiple played hands or played hands to end of game simulation support.
- Add play decision analysis support by allowing the set of the initial simulation state to a post-discard, start or middle of first play to 31 state and then simulating all possible initial plays to the end of the hand (or multiple hands).
- Provide efficient discard and play analysis factoring
  in the expected play points differential - to end of hand - above opponent
  for different possible discards or plays. (Extended to multi-hand or end of game with _game_ points differential also added as ultimate goal is winning - scored hand/play points is just a proxy for ultimately scored _game_ points.)
- Add endgame analysis support by allowing the initial simulation score to be set to non-zero and recording win percentages to end of hand (or multiple hands);
- Improve realism and usefulness/credibility of simulated discards by adding higher-scoring discard and play strategy options; and
- Select best language with which to implement this
  given the longer term goal of providing discard and play analysis factoring
  in the expected play points differential - to end of hand - above opponent
  for different possible discards or plays. (_Result:_ decided to go with Python to start then reimplement in Node.js when and/or if reimplementation cost is less than the time spent waiting for Python-based simulations to complete.)

## Fixed past product bugs

- 2026-11-27: Runs with `--process-count` greater than 1 crashed with `TypeError: 'in <string>' requires string as left operand, not tuple` and then never exited when the tally shelf was empty, which is the state the setup step above creates. The `__main__` block located the open shelf in the tuple of worker arguments with its `.index()` method, which compares by equality, and an empty shelf equals the empty statistics dictionary that comes before it, so the statistics dictionary was replaced by the shelf's path. The first worker to report its statistics raised while holding the statistics lock, leaving the other workers blocked and the parent waiting for them. The shelf is now located by identity, and `test_legacy_multiprocess.py` runs two workers against an empty shelf ([#278](https://github.com/markafitzgerald1/simulate-cribbage-games/issues/278)).
- 2023-02-12T17:37-05: `python simulate_cribbage_games.py --first-dealer-dealt-cards 9♦,T♠,7♦,5♥,J♥,A♥ --first-dealer-kept-cards T♠,5♥,J♥,A♥ --initial-play-actions K♥ --select-each-post-initial-play --hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions --game-count 20000 --games-per-update 2000 --initial-pone-score 118 --initial-dealer-score 119` was reported as rating 5♥, an immediate first-dealer win, the worst play at -1.00000 ± 0.00000 game points. That output was correct: the coach prints first pone minus first dealer and lists the deciding seat's best option last, so -1 is first dealer's best result. The report led to a real bug, fixed in [#267](https://github.com/markafitzgerald1/simulate-cribbage-games/issues/267): simulation-based play and discard passed swapped scores to their nested simulations in odd hands.
- 2021-07-08T00:08-04: Runs with `--process-count` greater than 1 crashed with `TypeError: cannot pickle '_gdbm.gdbm' object`, because the open tally shelf was passed to the worker processes. Workers now receive the shelf's path and open it themselves ([#153](https://github.com/markafitzgerald1/simulate-cribbage-games/pull/153), 2026-09-24).
- 'Go' `PlayActionComponents`s render with a `false` class where no class should be in the HTML Element.
- 'Go' `VisibleHandCard`s render lower than non-'Go' `VisibleHandCard`s in Firefox 89.0.2 but not in Safari 14.1.1 or Chrome 91.0.4472.114 (arm).
- `python simulate_cribbage_games.py --initial-dealer-score 7 --initial-pone-score 12 --first-dealer-dealt-cards 3c,5c,6h,6s,8s,jc --first-dealer-select-each-possible-kept-hand --infinite-game-count --hide-first-pone-hand --hide-first-dealer-hand --hide-play-actions --games-per-update 1000 --process-count 4 --estimate-first-dealer-incomplete-game-wins-and-game-points` is not using the position result estimate database in its discard calculations, but _is_ using it if `--estimate-first-pone-incomplete-game-wins-and-game-points` was added. I've confirmed this is not an issue for simulation-based players, is not an issue for `--first-pone-select-each-possible-kept-hand`, is not an issue for `--select-each-post-initial-play` (play analysis iteration over possibilities is implemented differently) but is an issue for `--first-dealer-select-each-possible-kept-hand`.
- First pone and first dealer win percentages do not always exactly add up to 1 and standard deviations do not equal in 10,000+ game simulations. (They do add up to 1 and have equal standard deviations in <= 5,000 game simulations.) Perhaps just a rounding error in runstats/Statistics, but perhaps a bug? (Turned out to be caused by not clearing the child Statistics object when adding to the parent overall tally Statistics object, resulting in multiple-counting of results when more than one add to the global tally in a single run was done.)
- All cards in crib having same suit but starter not having same suit was scoring 4 points in crib when it should have been scoring 0.
- All cards in hand having same suit and starter having same suit was scoring 0 points in hand when it should have been scoring 5.
- `--initial-play-actions` 9-4-9 with 4,4,8 in dealer hand not simulatable because current best play algorithm would have played 8 on first played card. Same is true of simulation of --initial-play-actions 9-Q with 9-4-2 in pone hand. (Fix requires possibly not assuming that future plays would match that of the best non-simulation-based play algorithm. Separate TODO to not respond to 9 lead with 8 setting up two possible opponent run plays below.)
- `--initial-play-actions` 4-8 with A,T,Q in pone hand considers T and Q to be equal plays as the current best non-simulation-based play algorithm would have played 9 on its first play as dealer if it held it thus the simulation does not consider a run off of 4-8-T to be possible for dealer.
- simulation of all possible plays over just one game fails to complete on a ZeroDivisionError during variance calculation.

## Technology stacks

### Currently tested product toolchain versions

#### Main implementation

- Python 3.14.10

#### Backup, partial implementation

- Node.js 14.7.0

#### Prototype benchmarking implementations

- Java OpenJDK 14.0.1,
- GCC 8.1.0 (non-parallel),
- GCC 10.2.0 (parallel),
- C#.NET Core 3.1.302.

### Fixed CFR policy measurement

A supplied six-layer mixed policy can be measured in both seats through the
Python v3 sampler without training or refining discards:

```sh
python -m artifact_pipeline.measure_fixed_play_table \
  --policy-manifest inputs/policy.json \
  --policy-manifest-sha256 <approved-manifest-sha256> \
  --samples 13000 --seed 42 --workers 4 --hand-limit 4 \
  --generated-at 2026-10-12T16:00:00Z --checkpoint-dir dist/fixed-cells \
  --promotion-gate report
```

See [the fixed-policy input contract](docs/fixed-pegging-policy.md) for digest
binding, complete frozen keeps, resources, counters and honest lack of convergence
provenance. Each key/role cell has one worker owner, with canonical parent
reduction and atomic complete-cell resume. Keep the same timestamp, pinned
inputs, seed, sample count and cell set on resume. A killed incomplete cell
restarts at sample zero; completed statistics are reused without reconstruction.
Inputs are not fetched by the CLI. Published schemas and
`generate_play_table.py` retain their contracts.

Exercise the bounded parallel CLI and all five exports offline:

```sh
python -m scripts.run_fixed_play_smoke --output-dir dist/fixed-play-smoke
```

Artifact discovery replaces the default suite's coverage data. After the
artifact and slow suites, append the root acceptance and ratchet coverage before
the combined 100% gate, matching CI's combined data:

```sh
coverage run --append -m unittest test_fixed_play_release test_check_legacy_pylint_ratchet
coverage report --fail-under=100 -m --include='artifact_pipeline/*,scripts/check_legacy_pylint_ratchet.py'
```

The play workflow also runs this synthetic fixture on applicable pull requests.
The manual workflow `.github/workflows/measure-fixed-play.yml` measures the
table from the committed input pins and publishes nothing; dispatching it needs
the maintainer's approval. Select `input_source: archive` to read the pinned
bundle from its retained release after the Actions artifact expires.
See [the fixed-play archive runbook](docs/fixed-play-archives.md) for the
separately approved bundle and CFR solve archives.
The manual workflow `.github/workflows/publish-fixed-play.yml` publishes one
finished measurement run, named in the workflow, without measuring again. It
attaches only the bytes pinned in
[the release digests](examples/fixed-play-release.sha256), after the maintainer
approves the `play-release` environment. See the fixed-policy
contract for both workflows.

The manual `publish-policy-shards.yml` workflow uses the same protected
environment to publish the pinned pegging policy export. It verifies the
uploaded ZIP before switching the current link in the release notes. See the
[policy shard release and format](docs/policy-shards.md).
