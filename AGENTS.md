# AGENTS.md

## Project Overview

This repository simulates and analyzes two-player cribbage hands and games. The
primary implementation is the Python backend simulator, with historical
implementations in TypeScript, Java, C++, and C# retained for comparison and
experimentation.

Agents from Google Jules, OpenAI Codex, Anthropic Claude, and any other AI
ecosystem should treat this file as the shared repository contract. Follow plain
Markdown instructions, existing project conventions, and local tool output over
provider-specific assumptions.

The core product principle is objective mathematical simulation over subjective
heuristics. Scoring, discard selection, play selection, and expected value
analysis must be derived from enumeration, probability, sampling, or explicit
cribbage rules. Agents must preserve this principle when changing algorithms,
tests, documentation, or examples.

Near the end of this section, observe these boundaries: do not introduce hidden
subjective weights, expert rules of thumb, unexplained "AI intuition", or
preference tables that are not mathematically justified. Do not port frontend,
React, Vite, Storybook, Playwright, or UI component rules from other
repositories unless the task explicitly targets this repository's browser UI.

## License And AI Provenance

This project uses AI coding assistants in its development. All AI-generated
code, documentation, and repository changes must be rigorously reviewed, tested
where applicable, and modified as needed by human maintainers before merge.

The compiled repository and all of its contents are distributed under the
Mozilla Public License 2.0. See `LICENSE` for details.

Near the end of this section, observe these boundaries: do not present
AI-generated work as a substitute for human review, do not merge unreviewed
AI-generated code, and do not add code or content whose provenance or licensing
is unclear.

## Version Control Workflow

All AI agents and human developers must work on feature branches and submit code
exclusively through pull requests. Direct pushes to `main` are strictly
forbidden.

Use small, focused commits that explain the reason for the change. Commit
messages must follow the 50/72 convention: keep the subject line at or below 50
characters, add a blank line before the body when a body is needed, and wrap
body text at 72 characters.

Prefer semantic commit prefixes when they clarify the change, such as `docs`,
`fix`, `test`, `refactor`, `ci`, `build`, or `chore`.

Near the end of this section, observe these boundaries: do not commit directly
on `main`, do not push directly to `main`, do not combine unrelated changes into
one commit, and do not bypass review by treating local validation as a
substitute for a pull request. AI agents are permitted to commit using the
`--no-gpg-sign` flag when committing in sandboxed environments where local GPG
private keys are unavailable.

## Issue Tracking And The Shared Project Board

Issues in this repository are tracked on a project board shared with
`markafitzgerald1/cribbage-trainer`: project 1 under `markafitzgerald1`, titled
`Cribbage Trainer`. The board is how the state of play is read across both
repositories, so an issue that is missing from it, or present without a Status,
is invisible to planning even though it is open here.

Two consequences follow from the board being shared. Every open issue in this
repository needs a milestone and a Status on the board, the same as an issue in
the sibling repository. And issue numbers are scoped to their own repository, so
two unrelated issues can carry the same number and meet on the board: #22, #23,
#101 and #102 each exist in both repositories. Anything that audits or reports
on the board must therefore key each item on the repository and the number
together, never on the number alone, which silently merges them.

The board is named for the sibling repository while tracking both, which reads
as a filing error from here and is not one. Nearly everything open in this
repository exists to serve that app: the client artifacts published from the
pipeline, the table-quality validation behind them, and a frontend now
scheduled to port there (#129). Both repositories describe a mission broader
than that name, so the board's name can widen or change as the app does;
revisit it when it stops matching what the two build together. Until then the
mismatch is a known intermediate state rather than a sign you are on the wrong
board.

Project commands need a token scope an ordinary `gh` login does not carry. The
minimum is `project`; without it the filing command below fails rather than
creating the issue, so a working `gh auth status` is not by itself evidence that
this workflow will run. Check the scope list it prints, and add the scope with
`gh auth refresh -s project` if it is absent.

The milestones here mirror the sibling repository's: `MLP` is the active one
and `Beyond MLP` is deferred. Those are the literal titles `--milestone` takes.
`MLP` abbreviates Minimum Lovable Product, and passing the expansion fails the
command rather than filing the issue, so use the short title. Choose between
the two when filing, rather than defaulting to the active one, because a
deferred issue filed as active misreports what is left to do in the milestone
the board is planned from.

File an issue with both the project and the milestone, because `--project` does
not supply one and an issue filed without a milestone violates the invariant
above:

```bash
gh issue create --repo markafitzgerald1/simulate-cribbage-games \
  --title "..." --body-file body.md \
  --project "Cribbage Trainer" --milestone "<one of the two above>"
```

A bare `gh issue create` does not reach the board at all. Filing with
`--project` does, but leaves Status empty, so the item appears in no column and
is invisible to anyone reading the board. Setting Status is a second command
that needs four identifiers, none of which the filing step reports: the item,
the project, the Status field, and the option on that field. The board number in
these commands is not the project identifier `item-edit` wants, which is a node
id. Read the project, the field, and the field's options once, since all three
are stable:

```bash
gh project view 1 --owner markafitzgerald1 --format json --jq .id
gh project field-list 1 --owner markafitzgerald1 --format json
```

Then find the new item's identifier and set the value. The item listing needs an
explicit `--limit`, because the default hides most of the items on a board this
size. A limit below the board's size drops items without any error: the board
passed 400 items in November 2026, and a new item went missing from a
`--limit 400` listing. The JSON output reports the board's `totalCount` beside
its `items`; check that the number of items equals it, and raise the limit if
not:

```bash
gh project item-list 1 --owner markafitzgerald1 --limit 1000 --format json
gh project item-edit --id <item-id> --project-id <project-id> \
  --field-id <status-field-id> --single-select-option-id <option-id>
```

`gh issue list` defaults to thirty and needs its own `--limit` for the same
reason. It reports no total, so treat a listing that returns exactly the limit
as possibly cut off.

These project commands share one secondary rate limit with every other GraphQL
call, and it is easy to exhaust: a board audit that re-runs the item listing
after each change will hit it. Two things make that confusing rather than
merely slow. The limit is invisible in `gh api rate_limit`, which keeps
reporting the documented quota as fully available. And while it is in force,
`gh project` reports `unknown owner type` rather than naming a rate limit,
which is indistinguishable from a genuine failure and reads as a broken
command. REST calls keep working throughout, so replying to a review thread
succeeds while resolving one — which is GraphQL only, with no REST equivalent
— does not. List the board once and reuse the result rather than re-listing
after each mutation, and treat `unknown owner type` as a suspected rate limit
before believing anything it seems to say about the command.

The meanings of the Status column are agreed across both repositories and are
recorded in the sibling repository's `skills/working-an-issue/SKILL.md`, along
with the board invariants that follow from them. Read that file rather than
inferring the meanings from the column names, which do not say, for example,
that Todo means eligible to start now and therefore excludes anything deferred
or blocked.

`README.md` and `skills/SKILLS.md` point at this section rather than restating
it, for the same reason it does not restate the Status meanings: one description
that drifts is worse than one hop to the description that is maintained.

Near the end of this section, observe these boundaries: do not file an issue
without placing it on the board and setting its Status and milestone, do not
report a board audit that keyed on issue numbers alone, and do not restate the
Status meanings here, because a second copy of them will drift from the one the
sibling repository maintains.

## Agent Skills And Repository Instructions

Before performing complex work, read this file, `skills/SKILLS.md`, and the
relevant parts of `README.md`. If additional skills are later added under
`skills/`, read the skill that matches the task before editing files.

For each task, identify whether it affects Python simulator behavior, packaging,
tests, documentation, historical non-Python implementations, or the browser UI.
Use the narrowest applicable instructions and avoid carrying rules from one area
into another without a repository-specific reason.

Near the end of this section, observe these boundaries: do not use proprietary
XML tags, hidden prompt syntax, or model-specific system prompt jargon in
repository documentation. Do not assume another agent has activated or followed
skills unless the work product shows it.

## Python Setup

Use Python 3.14.10 unless a task updates the supported version.
`.python-version` is the source of truth for that version: pyenv reads it
locally, every single-interpreter workflow passes it to `actions/setup-python`
as `python-version-file`, and the v4 diagnostic runner compares the running
interpreter with it. The matrix jobs in `python-install-and-test.yml` keep a
literal version, because a `strategy` block is evaluated before checkout and
can read neither that file nor the `env` context; that list is also where a
second supported version would be added.

A version bump therefore edits `.python-version`, those matrices, this line,
and the versions named in `README.md`. It also re-pins the approved activation
runtime in `shadow-crib-v4.yml`, a SHA-256 of `.python-version` and
`requirements.txt` checked before v4 activation preparation; re-pinning
re-approves the activation runtime and needs the maintainer's go. A test fails
until the `.python-version` digest is re-pinned. Dependency bumps deliberately
skip that test so Dependabot stays automatic: a stale `requirements.txt`
digest fails activation at its first step, before sampling, and is re-pinned
then. Run
`scratch/verify_upgrade.py` as described under Required Validation.
Checkpoints from crib v4 record the interpreter version and will not resume
under a different one. Pre-commit keys its hook environments on the minor
version only, so after a patch bump run `pre-commit clean` and then
`pre-commit install-hooks`; otherwise local hooks keep running on the old
interpreter.

setup-python only installs versions prebuilt for the runner image. Before
pinning a version or an image, check that the setup-python
`versions-manifest.json` has that version for that image: when
`ubuntu-latest` moved to Ubuntu 26.04, every 3.14 release before 3.14.6
stopped installing.

Install dependencies with:

```sh
pip install -r requirements.txt
```

Install Node.js 24 or newer and npm development dependencies before installing
pre-commit hooks, because the local cspell hook runs through npm:

```sh
npm ci --ignore-scripts
```

Install pre-commit hooks for local development:

```sh
pre-commit install
```

Bootstrap the tally shelf once per working directory so the simulator can run.
The shelf is a runtime artifact, not a tracked file, and the simulator opens it
read-only unless tallying is active. An empty shelf satisfies the initial read;
the optional build step described in `README.md` later fills it with meaningful
data:

```sh
python -c "import shelve; shelve.open('start_of_hand_position_results_tallies_shelf', flag='c').close()"
```

The Python simulator is currently packaged by `setup.py` and tested through
`coverage run`, which discovers the existing unittest suite.

Near the end of this section, observe these boundaries: do not silently upgrade
the Python version, dependency pins, or packaging approach as part of unrelated
work. Do not add new runtime dependencies when the standard library or existing
dependencies are sufficient.

## Required Validation

For Python changes, run the smallest useful checks while developing and the full
Python validation set before marking work ready for review:

```sh
coverage run
coverage xml
coverage report
coverage report --rcfile=.coveragerc-legacy
coverage run -m unittest discover artifact_pipeline
coverage run --append scripts/run_slow_analytical_tests.py
coverage run --append -m unittest test_fixed_play_release test_check_legacy_pylint_ratchet
coverage report --fail-under=100 -m --include='artifact_pipeline/*,scripts/check_legacy_pylint_ratchet.py'
mypy simulate_cribbage_games.py artifact_pipeline
npm run spellcheck
python scripts/check_legacy_pylint_ratchet.py
pylint --persistent=n --disable=all --enable=duplicate-code simulate_cribbage_games.py
pylint --persistent=n artifact_pipeline
flake8
```

The default unittest discovery path intentionally skips exact analytical
integration tests that solve full discard-policy equilibria. Those tests are
required before marking artifact-pipeline math changes ready and in CI, but they
are too slow for the local pre-push hook. Run them explicitly with
`coverage run --append scripts/run_slow_analytical_tests.py` as shown above.
CI may shard these exact tests by passing group names such as `hessel-compat`,
`zero-weights-coverage`, `support-dynamic-hessel`, `historical-true-nobs`, and
`historical-flat-nobs`, then combine coverage data before enforcing 100%
artifact-pipeline coverage.

Exact analytical tests do not always need to prove full production-artifact
convergence. For test coverage, prefer the smallest deterministic or
statistically justified check that proves the changed behavior. If a test
asserts that one table or strategy beats another by simulation, use paired
comparisons where practical, require a meaningful minimum sample count before
early stopping, and make the confidence criterion explicit. Reserve full
long-running convergence for published artifact generation or CI gates that are
clearly documented as expensive.

Maintain or improve test coverage for changed Python behavior. Bug fixes require
a regression test unless the fix is documentation-only or the behavior is
impractical to exercise in the current test harness. New simulator options,
branching rules, scoring behavior, or probability-sensitive logic require tests
that cover representative and edge-case inputs.

New code that imports or otherwise relies on parts of
`simulate_cribbage_games.py` must first establish 100% unit test coverage and
automated related acceptance test coverage for the used functions, classes,
constants, and execution paths. This requirement applies to the legacy code
surface actually being used by the new code, not to unrelated portions of the
legacy file.

Before code changes are pushed or marked ready for review, run at least one
README smoke test or usage example that exercises the program end to end. Prefer
automating the selected acceptance test when practical, and perform a quick
sanity check of the output for plausible cribbage behavior and no exceptions.
For Python or core dependency upgrades, run the regression checking script
[scratch/verify_upgrade.py](scratch/verify_upgrade.py)
(passing the old and new Python binaries as arguments) to verify that simulated
game outputs and generated tables match 100% identically. (Note: Once full test
automation is complete under issue #37, this script may be retired.)
This also validates `requirements.txt` bumps (for example grouped Dependabot
pip PRs) even when the interpreter version is unchanged: install the old and
new requirement sets into two virtualenvs and pass each venv's `bin/python`
as the two binaries. The unit and artifact-pipeline suites do not exercise
all legacy `simulate_cribbage_games.py` paths, so a green CI run on a
dependency bump is not by itself proof that legacy simulation behavior is
unchanged.

When validating upgrades or writing regression checkers, observe these rules:
- **Isolate execution environments:** Run checks in isolated temporary directories
  (configuring `cwd` and version-specific `PYTHONPATH`) to prevent SQLite cache
  databases (`diskcache`) or tallies database files (`shelve`/`dbm` shelves) from
  cross-contaminating runs or causing file access collisions.
- **Initialize DB shelves:** Ensure empty tally shelves are created/opened with
  write permissions (`flag="c"`) before running simulator checks, as read-only
  opens (`flag="r"`) will fail on clean checkouts where shelf files do not
  exist or are in an incompatible platform format.
- **Normalize stdout/stderr:** Strip or normalize elapsed times, speed metrics,
  or other runtime-dependent performance lines (using regex) before diffing.
- **Compare stderr and file outputs:** Always check `stderr` as well as stdout
  to capture deprecation warnings or diagnostics, and compare generated files
  directly rather than relying solely on CLI print logs.

For changes under `native/cfr/`, the Rust CFR input generator, run these from
that directory: `cargo fmt --check`, `cargo clippy --locked --release
--all-targets -- -D warnings` (clippy's pedantic group is on in `Cargo.toml`),
`cargo test --locked --release -- --include-ignored`, `RAYON_NUM_THREADS=1 cargo
llvm-cov nextest --locked --release --fail-under-lines 100 --run-ignored all -j
4`, `pmd cpd --language rust --minimum-tokens 40 --dir src --dir tests` and
`cargo deny --locked check`. These mirror the Python and TypeScript gates: lint,
full line coverage, copy/paste detection, and dependency advisories, licenses
and sources.
The `rust-cfr-inputs` CI job runs all of them under `ci-passed`, except that a
pull request into main whose Rust inputs are identical to main's skips the test
and coverage steps. The job itself must always run, because `ci-passed` fails on
a skipped job. The package reads nothing outside `native/`; a file it starts to
read elsewhere, or a local action the job starts to use, must join that step's
path list. Its paths need `:(top)`, because the job runs in `native/cfr` and a
relative path there matches nothing, which would skip every time. Stacked pull
requests never skip, because changing a pull request's base to main starts no
new run.
`native/cfr/rust-toolchain.toml` pins the toolchain, and the workflow pins the
cargo-llvm-cov, cargo-nextest and cargo-deny versions, which Dependabot does not
bump; pin a nextest version that the pinned install-action lists in its
manifest, which holds the checksums. Coverage counters are shared by every
thread of a process, so the coverage run gives each test its own process through
cargo-nextest, and one rayon thread by default: a parallel instrumented solve
was over ten times slower. Splitting work over child processes avoids the
contention too, which is why the menus test runs four. Keep nextest configured
by its command only, because a `.config/nextest.toml` default filter narrows a
run whose command looks complete. Line coverage counts a line that holds only a
`?` error branch as missed, so keep each `?` on a line that also runs when the call succeeds. A generic function is
compiled separately for each set of concrete types, and every closure has its
own type. The gate passes only if one of those copies runs every line, so keep
a generic function's branches in plain functions that it calls. The generator's outputs are pinned by
digest, so a change that reorders a floating-point sum, or lets a sum cross
threads, is a behavior change even when every test passes: it can alter the
policy's low bits, so it needs the full-size check, and a re-pin and fresh
certificates if the bytes change. Re-run the full-size digest check in
`native/cfr/README.md` before claiming equivalence. A change to what an
iteration adds to the saved regrets or averages must also raise
`SOLVER_VERSION` in `native/cfr/src/driver.rs`, which binds every checkpoint,
so a paused solve is never resumed under different arithmetic. The average
follows Tammelin's alternating CFR+ schedule: Pone averages its strategy after
its own update and Dealer its strategy from before its own, each being the
strategy the opponent's pass just played against. Explain the generator in its
own terms, by the tests, oracles and certificates in this repository; the
unpublished research C++ it was ported from belongs only in a short port
history, never in the correctness argument. The spelling hook reads Rust's
root-module path keyword as a misspelling of "create", so module paths use
`super::` rather than an ignore-list change to the hook. Five end-to-end tests
take 13 to 45 seconds each and carry `#[ignore]` with a reason saying so, the
Rust book's idiom for expensive rather than broken tests; plain `cargo test`
skips them, so CI passes `--include-ignored` to the test step and
`--run-ignored all` to the coverage step, and `test_workflow_gates.py` fails if
either flag goes. Local pre-commit hooks run only when `native/cfr/` changes:
`cargo fmt --check` on commit, and clippy plus the fast tests (about 4 seconds
of tests) on push, through `scripts/cargo_hook.sh`, which adds `$CARGO_HOME/bin` (by default
`~/.cargo/bin`) to `PATH` because a hook's environment may lack it, and
ignores an exported `CDPATH`. A hook's `stages` only chooses when it runs; it
does not install the Git hook. `default_install_hook_types` in
`.pre-commit-config.yaml` makes plain `pre-commit install` install the pre-push
hook too, without which every push-stage gate silently never ran on a fresh
clone. Installing the pre-push hook also runs every hook without its own
`stages` on push, so `default_stages: [pre-commit]` keeps them on commit, and
upstream hooks whose own manifest names push (four from `pre-commit-hooks`)
are scoped in the config; `test_workflow_gates.py` checks both. The Rust
pegging rules are checked against the published Python engine
through `native/cfr/tests/pegging_golden.txt`: after any change to the Python
pegging rules, regenerate it with `python artifact_pipeline/pegging_golden.py`
(its test fails until you do), and the Rust test `tests/rules.rs` must still
pass.

For browser UI changes, run `npm run tcm-build`, `npm run eslint`,
`npm run tsc-build`, `npm run coverage`, `npm run spellcheck`, and the README
browser acceptance command: install Chromium with `npm run e2e:install`,
then run `npm run e2e`.
The browser check builds the production web app and serves `dist/`; keep it
in the existing `frontend-tests-and-build` CI job with all existing gates.
Record build or browser sandbox restrictions as blocked validation, never as
passing browser evidence. Keep browser tests under `e2e/*.e2e.ts`, separate
from Jest's `.spec.ts` discovery and the simulator TypeScript emit.

For documentation-only changes, run a targeted review of the changed Markdown
and skip expensive code validation when no executable behavior changed. State
which checks were run in the pull request notes.

Near the end of this section, observe these boundaries: do not reduce coverage,
loosen quality gates, delete tests, or mark code work ready when required checks
are failing. Do not use ignore comments or configuration changes to hide
duplication, type, lint, formatting, or acceptance-test problems unless the pull
request clearly justifies the exception. Do not rely on untested legacy code
paths from `simulate_cribbage_games.py` in new code. Agents must never modify,
bypass, or disable local pre-commit hooks, CI configuration gates, or coverage
validation rules without explicit human maintainer consent.

## Immutable External Dependency

`simulate_cribbage_games.py` is a legacy, immutable external dependency. Treat
it as behaviorally and textually stable unless a human maintainer explicitly
asks for a direct change to that file.

When work requires new Python behavior, prefer tests, adapters, wrappers,
documentation, or new modules around the legacy file. If a direct edit is
explicitly requested, keep it minimal, explain why no safer boundary exists, and
run the full Python validation set.

Nested simulations started by `play_based_on_simulation` and
`player_select_kept_cards_based_on_simulation` seat the current hand's pone as
nested first pone. Pass the parent's scores in current-hand order using
`pone_is_parent_game_first_pone`. Before the seat-flip fix, odd hands received
swapped scores.

A play rollout replays the cut and the plays so far, so pass it the scores
from the start of the hand. The live score counts those points twice, which can
end a rollout before it tries its candidate and so rank an illegal card.

`test_legacy_golden_outputs.py` compares normalized output exactly for any
legacy edit. Its golden files record current behavior, known bugs included, so a
golden is never evidence of correctness: assert correct cribbage behavior in
unit tests, and never write a unit test that expects a known bug. Its seeded,
single-process cases run in a temporary working directory with an empty tally
shelf. Regenerate only with `--regenerate <case>` for cases the edit is
expected to change, after showing that every other case still matches. The two
README commands with `--process-count 2` run with one process in this suite,
which leaves multi-process paths uncovered.

Inserting lines into the legacy file shifts the pylint ratchet's line-keyed
baseline. Confirm that the message multiset (symbol, object, column) is
unchanged, report any increase in an `(actual/limit)` count, and get the
maintainer's approval before running `--refresh`.

The default suite has two coverage floors, both ratchets: the total in
`.coveragerc` and the legacy file's own in `.coveragerc-legacy`, which pre-push
and the `legacy-tests` CI job report with `--rcfile`. Coverage.py holds one
`fail_under` per configuration file, hence the second file. A pull request that
adds legacy tests raises both floors to the measured value, rounded down.
Coverage.py compares each floor with the run's combined line and branch
percentage rounded to a whole number. Much legacy coverage is incidental: tests
that play whole hands execute code they never assert. Read the floor as code
executed, not code tested, and use per-test coverage contexts or mutation
testing to tell them apart.

Near the end of this section, observe these boundaries: agents must never
attempt to format, lint, refactor, reorganize, modernize, or mechanically clean
up `simulate_cribbage_games.py`. Do not run auto-formatters or bulk lint fixes
over that file.

A pinned CFR bundle names the SHA-256 of the legacy file it was made with, so
every edit to that file, however unrelated, would stop the bundle from loading.
Name the replaced version in `OLDER_LEGACY_SOURCES` in
`artifact_pipeline/legacy_engine.py` if an approved bundle still pins it, and
store its bytes under `artifact_pipeline/legacy_sources/` as `<sha256>.py.gz`.
The loader then requires the parsed code an import runs, and every function the
pegging heuristic reaches by name, to be the same in both files. Parse bytes,
not decoded text, because a declared encoding can turn a comment into code.
Running both on sampled states is not enough by itself: a changed tie between
long runs got past 200,000 of them. If the code differs, the bundle needs
rebuilding and a new approval; never drop the check. A bundle's hash can name
an older file, so anything that must notice a change in the running heuristic,
such as a checkpoint, has to identify the code that runs. A hash of the file on
disk does not: an import can find another copy first or use stale bytecode, and
the file can change after the import. So pipeline code gets the simulator only
from `legacy_engine.py`, which reads the file once and runs, hashes and
compares those bytes. The pipeline's own modules are still imported in the
ordinary way, so a digest of their files must also check that their cached
bytecode is what the source compiles to. A shell with bytecode writing turned
off hides such bugs, so a test of one must write the bytecode itself.

When artifact-pipeline comparisons call into `simulate_cribbage_games.py`, first
add focused coverage for every legacy function, class, constant, and execution
path used by that comparison. Do not use full-game comparison harnesses as a
shortcut around the immutable-dependency coverage requirement.

Multi-process runs hand workers a copy of `simulate_games_args` with the open
tally shelf swapped for its path. In its `__main__` block, locate the shelf by
identity, never with the tuple's `.index()`, which compares by equality: an empty shelf is a
`Mapping` and equals the empty `Manager().dict()` statistics proxy earlier in
the tuple (#278). Test multi-process runs by invariants of the final summary, such as the
game count, not by golden snapshots, because spawned workers do not inherit the
parent's random seed and their output interleaves. Run such a test in its own
session and kill the process group on timeout or interrupt: a worker that raises
while holding the statistics lock leaves the others blocked and the parent
waiting forever. A plain timeout kills only the parent. Set `PYTHONUNBUFFERED`
so that workers' summaries reach a pipe in lock order; `-u` does not reach
spawned workers. Verify that both workers actually read a populated shelf,
since they can still finish every game with an empty mapping.

## Code Style And Documentation

Follow existing project style. Keep Markdown plain, model-agnostic, and readable
in GitHub, local editors, and AI coding tools. Hard-wrap Markdown prose to 80
characters when practical.

Use clear names and tests to document behavior. Add comments only when they
explain why the code does something non-obvious. Prefer long-form command flags
in documentation when readability improves.

Run `npm run spellcheck` after changing Python code, scripts, Markdown, or
repository instructions. The cspell dictionary in `cspell.json` is intentionally
repo-specific: add domain words only after confirming they are real cribbage,
statistical, historical-table, tool, or project terms. Do not add opaque
abbreviations merely to silence the checker; rename short or unpronounceable
identifiers instead.

When changing workflows, commands, validation expectations, or development
policy, update `README.md`, `AGENTS.md`, and `skills/SKILLS.md` together when
the change affects all three.

Near the end of this section, observe these boundaries: do not add redundant
comments that restate code, do not add non-ASCII characters unless the file
already needs them, and do not import rules from frontend-only projects into
Python backend guidance.

## Algorithm And Simulation Changes

Algorithmic changes must be explainable in cribbage rules, probability, expected
value, exhaustive enumeration, Monte Carlo simulation, or measured performance.
Document the mathematical basis when behavior changes.

When randomness is involved, preserve reproducibility where the current design
allows it and make statistical uncertainty visible in outputs or tests when that
uncertainty affects interpretation.

Prefer correctness and explainability over apparent playing strength. A strategy
that wins in anecdotal trials is not acceptable evidence unless the sample,
comparison baseline, and uncertainty are described.

A test must be able to fail for the bug it names. For a bug fix, write the
failing test first and show it failing against the unfixed code. For estimator,
sampler, checkpoint, and CI-gate logic, where a wrong answer ships silently, the
pull request also names the mutation each new test catches, and the author shows
the test failing against that mutation in a scratch copy. A test never
re-implements the logic it tests: it would then agree with a wrong
implementation. Coverage cannot tell these apart, because a vacuous test
executes the same lines as a good one.

Near the end of this section, observe these boundaries: do not tune decisions by
personal cribbage preference, vague "strong play" claims, or opaque AI-generated
rankings. Do not replace objective simulation with subjective heuristics.

## Artifact Pipeline And Statistical Tables

The issue #135 decomposition core is isolated from scheduled generation until
version-4 activation is explicitly approved. Its reduced-population oracle
enumerates ordered opponent hands and physical starters under a fixed
suit-sensitive policy. It proves the shared rank baseline plus residual and
separate flush/nobs expectation identities, including conditional
starter-suit corrections. Retain the residual even when negative. The rule
guarantees a suited flush is impossible at either discarded rank and that an
unsuited discard never flushes; positive flush *possibility* at other ranks is
not a guarantee of positive policy-weighted expectation. Neither the oracle
nor this rule justifies a per-cut suited-minus-unsuited sign gate.

When generating Monte Carlo artifact tables, make long runs resumable and
checkpointed where practical. Persist enough state in the artifact to continue
without duplicating samples, validate resume compatibility, and summarize
uncertainty correctly. For crib point tables, this means preserving at least
sample count, mean, and standard error (`n`, `mu`, and `se`) for each generated
bucket, plus seed and generation-method metadata for the file as a whole.

Seeded generation should be reproducible across resume boundaries. A resumed
seeded run to a target sample count should produce the same table as a fresh
seeded run to that same target. Unseeded resumed runs may add fresh
non-reproducible samples, but they must still respect saved sample counts,
preserve the unseeded metadata, reject later seeded resumes, and avoid
overwriting prior work.

Summary views must represent impossible card states explicitly. For example,
same-rank discards cannot be suited, so suited-only discard summaries should
leave pair cells blank rather than reusing unsuited pair values.

When comparing generated tables to published cribbage tables, include
uncertainty in the comparison. Treat differences within statistical uncertainty
or within a small stated tolerance as rough agreement, and document known
methodology differences such as suited handling, crib flushes, opponent discard
policy, or static versus iterative discard selection.

For analytical crib-table work, distinguish exact deterministic enumeration
inside a stated model from a closed-form global optimum. Iterative best response
is deterministic and can converge to a stable policy for the modeled table, but
it is still an iterative policy process. If dampening is used, keep measured
sample statistics (`n`, `mu`, `se`) separate from policy-transition values
(`policy_mu`, `policy_se`). Reports and summaries should use measured
statistics; policy selection and convergence checks may use dampened policy
values when that is the policy that will actually drive the next generation.

Convergence checks must not ignore missing conditional buckets. If a generated
table is expected to compare every discard pair, player role, and starter rank,
missing measured cut-rank data should prevent a finite convergence claim rather
than silently counting as zero shift.

Historical crib tables should be named with enough attribution and methodology
context to avoid overstating provenance. If a table is believed to be
Colvert/Bowman, Rasmussen, Schell, Hessel, or another source, document the
source and uncertainty instead of implying stronger provenance than the project
has verified.

Near the end of this section, observe these boundaries: do not summarize
Monte Carlo output without the sample counts needed to compute the displayed
uncertainty. Do not claim exact agreement with external tables when the
generation methodology differs.

The pipeline emits two artifacts. `generate_table.py` writes the full table plus
a lean client artifact (`build_client_table`, the `--client-output`
`expected_crib_points.client.json`) that the `cribbage-trainer` web app consumes
directly. The client artifact keeps only what the browser reads: per-bucket `mu`
and per-category point `mu`, plus `starter_suit_relation` only for suited or
Jack discards. It is published to the rolling `expected-crib-points` release.
Keep the two repos in sync: bucket-schema changes must be reflected in both
`build_client_table` here and the trainer's lookup.

Issue #135's version-4 crib estimator is opt-in through `--estimator-v4`.
The default command and the manual v3 artifact workflow still select version 3;
version 4 generation is on demand. Its inputs are the existing
canonical discard keys and card deck, the frozen opponent policy (either the
legacy static selector or an explicitly supplied bootstrap table), the user
seed or saved nonce, and the target rows per stream. The exact centering
constants come from uniform rank-pair completion after removing both own ranks
and a starter rank. Version-4 sample rows enumerate each remaining physical
starter and retain joint integer moments, including cross-cut and cross-variant
products. Resume from the full version-4 checkpoint only; displayed means and
standard errors and the lean client file are derived views. Keep the existing
client shape and exclude producer-only moments and policy state. Neither this
opt-in path nor its reduced-population oracle proves production precision,
runtime, a pre-cut sign rule, or policy-learning uncertainty.

Crib EV depends on the starter's suit only through flushes (possible only for a
suited discard) and his-nobs (an own or opponent discarded Jack matching the
starter suit). The lean client retains relation buckets for suited or own-Jack
discards; this retention policy is not a proof that opponent-contributed nobs
or suit-sensitive opponent selection is independent of starter suit elsewhere.

Crib v4 generation is on demand. The
[activation and restore runbook](docs/crib-v4-activation.md) governs the
separate preparation, publication and exact v3 restore dispatches. The legacy
v3 workflow keeps manual and bounded PR artifact generation. Preserve the
approved sample budget and gate on the activation path.
The reusable sampler must enforce manual main dispatch, first attempt and
explicit confirmation before bootstrap and each measurement wave. Keep its
sampling concurrency separate from the shared publish/restore writer lock.

Uncertainty publication has a standalone read/export boundary documented in
[the sidecar contract](docs/uncertainty-sidecars.md). For v1, export the
top-level measured buckets matching the client means. For v2, project the
measured v4 moments in `artifact_pipeline/crib_uncertainty_v2.py`. Never
export `generation_accumulators` or dampened policy values. Recoverable marginal moments do not supply the missing
joint weighted-estimator moments or establish calibration. Keep crib weight
sums fractional, use play's paired delta SE, and retain policy provenance.
Version-1 JSON readers ignore new named record groups; future categories belong
in a separate group, never in the existing totals group. The exporter must not
import generators, train, resume, sample, modify means, or publish releases.

Export from the same generation's exact table and means bytes. Check the
uploaded digests of all three verified release assets. The
bounded v3 crib and play PR jobs still exercise the v1 exporter. The v4
preparation job exports before a separate publication decision. The
client means digest must match throughout export and publication.

On pull requests both generation workflows are filtered to the paths that can
reach generation or the export step: `artifact_pipeline/**`,
`simulate_cribbage_games.py` (which `adapter.py` imports), `requirements.txt`,
`.python-version`, and the workflow's own file; the play workflow also lists
`scripts/run_fixed_play_smoke.py` for its bounded fixed-policy step. Keep that
list in step with what generation actually reads, because a path the filter
omits is a path whose changes reach `main` without the bounded run ever having
exercised them. The filter is safe only while neither workflow supplies a
required status check: a path-filtered workflow reports no check at all rather
than a skipped one, so making `generate-table` required would leave every
filtered pull request waiting on a check that never arrives. Dispatched runs
are unfiltered and unaffected.

A manual generation dispatch runs a full generation. The play workflow
publishes only from main and only with `replace_release`, and the crib v4 preparation path consumes the full eight-shard
budget. Use bounded local fixtures and PR checks for validation. The manual
uncertainty backfill applies only to play and verifies its client digest by
default.

The expected-play pipeline is separate from the expected-crib pipeline.
Its [opening-lines companion](docs/pegging-lines.md) observes the first two
actual selections in the final frozen-policy measurement simulations. Dealer
delta means condition on the opponent lead, including every response. V1 keeps
the modal reply. V2 exports all observed reply counts in rank order and checks
that they sum to that lead's count. Retain thin cells with counts and null
mean/SE, and hash exact client means bytes. Published rounded SEs are not
checkpoint moments. The generation job stages both schemas. Follow the lines
contract and the #289 prerequisite before publishing v2 with its paired assets.

`generate_play_table.py` uses the analytical `E(h +/- c)` solution as its
initial discard policy, trains a rank-only hidden-information pegging policy by
rollout iterative best response, and refines discards using
`E(h +/- c +/- deltaP)`. Its full artifact stores paired uncertainty for the
keyed player's delta plus absolute Pone and Dealer point-type totals. Its lean
client artifact recursively strips `n` and `se` while retaining those means.
Do not expose hidden opponent cards to policy inputs or move rollout decisions
into the browser.

The promotion gate (`artifact_pipeline/promotion_gate.py`) plays each gate deal
three times on one play seed so the trained and heuristic seats are compared
on identical cards and draws, and averages the two seats within a deal before
estimating the both-seat standard error, which keeps the covariance the shared
deal induces. Its deal and play streams carry their own label so they cannot
coincide with training or measurement streams from the same `--seed`. Report
mode must leave every measured value unchanged. When checking that, compare
parsed documents rather than re-serialized bytes: JSON turns the opening
lines' integer response keys into strings, which sort differently, so loading
and rewriting an unchanged full play table does not reproduce its bytes.

`--promotion-gate=enforce` must never publish a table whose discards and
measurement come from different pegging models. When the gate fails, the
fallback restarts discard refinement from the analytical context, not from the
trained-refined one, because that context's discards already carry the trained
policy's deltas; it refines with heuristic play tables only and measures the
heuristic on the keeps that refinement produced. Only enforced runs write
`measured_policy` and `discard_policy_fingerprint`, which keeps report and off
outputs byte-identical; readers therefore treat an absent `measured_policy` as
an older or report-mode document, never as an error.

Expected opponent hand points conditional on a user's known six-card deal are
invariant across that user's 15 discard choices: all six known cards are removed
from the opponent-deal and starter populations regardless of which two enter the
crib, and a hidden-information opponent cannot condition on the selected
discard. Adding that value linearly to the current position-unaware objective
cannot change discard rankings. It can still inform a nonlinear board-position
policy, where the likely opponent score affects offensive, defensive, and
variance choices. Before publishing an artifact, determine whether that policy
needs the opponent mean, a score distribution, tail probabilities, or joint
outcomes. Suit-aware research may canonicalize physical deals under all 24
global suit permutations, provided rank-to-suit incidence is preserved; this
reduces the six-card state space to 962,988 entries but does not by itself make
JSON browser-friendly. Start positional experiments with the compact exact rank
model, keep expensive calculation producer-side, and require a separate
precision and consumer-contract decision before suit-aware publication.

Seeded play-table samples are independent by canonical hand, role, and
cumulative sample index. Preserve this property when changing generation or
checkpoint behavior so resumed runs remain equivalent to uninterrupted runs.
The Cribbage Pro comparison runs on every production generation, offline,
against a small, attributed sample of their published (empirical human-play)
pegging values vendored in `artifact_pipeline/cribbage_pro_reference.py`
(re-expressed in this project's keys, with a no-copyright-claim note like the
historical crib tables). It records regression metrics in the artifact metadata
and gates the build: `--fail-on-regression` fails generation when the
role-relative deltas diverge grossly from the reference (sign flip,
scaling/offset bug). Keep a small representative sample rather than the full
table, and do not add a live network fetch back into the pipeline.

Runtime was measured end to end on the current code, single-threaded on an
Apple M2 laptop. Fixed setup -- the analytical seed, rollout
best-response training, and the per-outer policy tables -- is about 16 minutes,
and the final sampling phase adds about 0.47 seconds per `--samples` step across
all 3,640 seat entries (roughly 7,750 pegging simulations per second). So
`T_local ~= 16 min + 0.47 s * samples`. The GitHub-hosted runner measured about
1.6x slower than that laptop, consistent across both an exact analytical test
shard and the sampling-heavy fast suite (each isolated from checkout and
install), so multiply the local figure by ~1.6 for the real run and by ~2.5 for
a paranoid bound. The CI figures below are the operative ones; the local number
is only the measurement source behind that multiplier.

`generate-play-artifact.yml` runs a deliberately time-capped single pass
(`--ibr-samples=30000`, `--samples=13000`, two outer and two IBR iterations, no
`--target-standard-error`, no `--max-samples`, no `--fail-on-non-convergence`,
and `--no-resume`). At `--samples=13000` the local run is about 118 minutes,
i.e. about 3.1 hours on the CI runner and about 4.9 hours at the paranoid 2.5x
-- inside the six-hour cap and the job's 330-minute `timeout-minutes`. The
per-entry standard error is about 2.7 / sqrt(samples), near 0.024. The emitted
artifact records `joint_policy_converged: false`; that is expected for the
capped run and is not a failure.

Each sampling pass (the per-outer policy tables and the final pass) emits a
progress heartbeat to stderr -- a start line plus `hand X/Y` lines at every
checkpoint with elapsed, remaining, and median standard error -- so a long run
is observable rather than silent. The rollout-IBR training phases stay quiet.

Raising `--samples` tightens the SE (and `--ibr-samples` improves policy quality
at a fixed setup cost): about 16,000 samples still finishes under the cap at the
paranoid 2.5x. Beyond that -- for example a tight `--target-standard-error=0.02`
goal, near 18,000 samples, which fits at the measured speed but approaches the
cap if a runner is much slower -- adopt the resume-across-runs checkpoint design
above rather than risk a single-job timeout. Do not silently cut samples below
the configured value to buy wall-clock time.

`artifact_pipeline/cfr_prior.py` builds the chance prior for issue #203's Rust
CFR+ solve: a timing-free heuristic-refined discard population, then the exact
50/50 mixture of uniform four-card deals and that population's physical
twelve-card deals. Its output layout (1,820 x 1,820 little-endian u64, Pone keep
major, `get_canonical_hands` order) is fixed by the Rust reader, so change it
only together with `native/cfr`. Its total mass must stay within the Rust
certificate's `MASS_LIMIT` (about 2^58), which `build_prior` checks. Three facts
are easy to get wrong here. There are 18,395 six-card rank multisets that can be
dealt, not the 18,564 that `combinations_with_replacement` yields, because five
of a rank cannot be dealt. The joint matrix is computed by an
inclusion-exclusion expansion rather than by visiting every deal pair, and each
Dealer factor must still include the ranks the shared sub-multiset does not use;
omitting them was a real bug, caught by the card-level oracle test. And a
mixture test whose two inputs have equal masses cannot tell an equal-probability
mixture from a raw sum, so its vectors must have different totals.

`.github/workflows/generate-cfr-inputs.yml` regenerates those inputs on a hosted
runner: the prior, then the Rust menus, offsets and trees, the solve and the
one-bit support. It is manual only, runs only from `main` on a first attempt
with the approval input `generate`, and never publishes; outputs are 30-day
Actions artifacts, re-pinned into the measurement manifest only after review.
Dispatching it is a separate approval from merging it. Actions expression
equality ignores case, so a job `if` comparing `github.ref` with
`refs/heads/main` also accepts a branch named `Main`; each job therefore repeats
the check as an exact bash comparison. The menus, trees and offsets do not
depend on the prior, so every solve job checks them against the `reproducible`
digests in `native/cfr/digests.json` before solving; a mismatch means the rules,
the menu and tree code or the toolchain changed their output, and a re-pin needs
a reviewed reason. The solve's budget ends 45 minutes before its job's limit,
because the binary checks it only between iterations and a certificate can
follow the last one; the second job resumes from the uploaded checkpoint, and a
second pause fails the run rather than chaining further jobs without approval.
The paused-state upload excludes the roughly 9 GB of menus, trees and offsets,
which each job rebuilds in minutes rather than storing them as an artifact, and
the per-certificate `policy-N.bin` files, which a resume never reads.
`scripts/run_cfr_inputs.py` holds the job logic so it can be tested against a
fake binary. `scripts/run_cfr_inputs.py build-inputs` rebuilds and digest-checks
only the menus and offsets, for a job that needs them without a solve, such as
the measurement's input bundle. The binary writes a solve's progress only to
files (`curve.jsonl` after each iteration, `certificate-N.json` on schedule) and
the wrapper captures its stdout, so without help a solve step is silent in the
Actions log for hours. The wrapper therefore logs each step's start and end to
stderr and, while a step runs, a heartbeat every `--heartbeat-seconds` (five
minutes by default) with free disk and, for the solve, time left before it
pauses, the latest iteration and the newest certificate's exposure. The
heartbeat reads those files while the solver writes them, so it skips a
partial line and never lets a failed read stop the step. Logging is best
effort throughout: a broken stderr, a thread that cannot start, or a stuck
read (a step signals its heartbeat to stop and never waits for it) must
never change the job's result, timing or evidence. Two traps sit outside the
workflow's `python -u`. A failed buffered write leaves bytes that Python
flushes again at exit, and that second failure sets exit code 120, so `log`
writes each line unbuffered to the descriptor. And a stderr closed at launch
makes `sys.stderr` None, which `print` treats as stdout. A test of the
buffered case must clear an inherited unbuffered-output setting from the
child's environment, or it passes against the bug.

`.github/workflows/bundle-cfr-inputs.yml` turns one finished run of that
workflow into the measurement's input artifact, `fixed-play-policy-inputs`,
without solving again. It takes the source run's id as an input, so a run's
outputs can be bundled at any time within their 30-day retention, and it has
the same manual, main-only, first-attempt guards with the approval input
`bundle`. Before bundling it checks, through `scripts/check_cfr_bundle_sources.py`,
that the source is a successful manual run of the CFR workflow on main in this
repository on its first attempt, rebuilds the menus and offsets against their
pins, and matches the downloaded policy, support and prior to the SHA-256 the
converged job recorded in its evidence. A re-run attempt of the CFR workflow
skips every job yet can report success, which is why the attempt is checked.
The solve's evidence does not record the discard population, so the workflow
matches it to the SHA-256 the run's prior job printed in its log. Rebuilding
the prior from the population is not enough on its own: two populations that
swap keeps between hands can give identical prior bytes while changing which
opponent keeps the measurement deals. The workflow still rebuilds the prior as
a consistency check; the build is exact integer arithmetic, and a Linux-built
prior reproduces byte for byte on macOS. Its run id and the printed `policy_manifest_sha256` are what
`examples/fixed-play-inputs.json` pins. A step that pipes a check into `tee`
fails with the check only if bash fails a pipeline on any stage, which Actions
sets up only when a step names its shell, so that workflow names `bash` as
its default shell.

`archive-fixed-play-inputs.yml` retains the original Actions ZIPs under distinct
tags. It checks the ZIP digest before inspecting a member and verifies draft
asset digests before publication. A missing environment would bypass approval,
so the read-only job checks protection before the writer can start. Release
downloads for measurement check the committed ZIP digest before extraction.
See the [archive runbook](docs/fixed-play-archives.md) for approval and recovery.

`measure-fixed-play.yml` measures the play table from those pins under the same
manual, main-only, first-attempt guards, with the approval input `measure`.
`publish-fixed-play.yml` then publishes one finished run, with the approval
input `publish`, without measuring again: merging a change to
`examples/fixed-play-release.sha256` is what approves the exact bytes. An
Actions job that names an environment nobody has created gets an unprotected
one, so the job before it checks that `play-release` has a required reviewer
whom an administrator cannot bypass, and every job that can write the play
release names that environment. A re-run uses its original workflow file, so
never re-run `generate-play-artifact.yml` from before this rule. The Python code
and the packages it installs run only in that first job, whose token can only
read; the job that can write just matches digests and attaches. A re-run of one
failed job does not repeat the jobs it needs, so every job repeats the
first-attempt guard. Its weekly schedule is retired, because a scheduled run
would replace the CFR table. A step's own time limit fails the step and leaves
later `failure()` steps to run, so a long step gets a limit under the job's and
its partial work is uploaded last.

The pegging-policy shard release uses the same approval pattern. GitHub allows
1,000 assets per release, so ship the pinned export ZIP as one asset, preserving
the index and role directories for vendoring. Keep the release assets
append-only and update the current link only after verifying the new asset.
See [the shard contract](docs/policy-shards.md).

## Strength Ladder Games

Issue #263's strength ladder plays full games to 121 between players, each a
discard rule plus a pegging policy (`artifact_pipeline/ladder_game.py`).
Pegging steps through `pegging.py`'s own play and go functions rather than a
copy of the rules, so a policy sees exactly the views it sees in table
generation; a test compares the two engines view for view, because equal
point totals alone would miss a changed public history that the CFR policy
keys on. Every random stream is keyed by the game seed, the hand number and
the seat's role, never by the player, so two games on one seed with the seats
swapped see the same deals. Stop after the first count that reaches the
target, in counting order (heels, each pegging action, Pone's hand, Dealer's
hand, crib), and call no policy once the game is over. A play's points count
together, a pair and 31 or a play and the last card, because splitting one
play's points would make the result depend on an arbitrary order within it.
The winner's score is then recorded as 121, as a game is scored, while
pegging totals keep every pegged point. The cap can hide a scoring bug that
only overshoots the target. Check which counts run after a winning play or
hand, and check both the capped score and the full pegging total. A test of
crib scoring must use cards where the rule matters, such as a four-card crib
flush whose starter is of another suit. Keep the legacy adapter import lazy,
since importing the simulator opens its SQLite cache in the caller's working
directory. The ladder's command line is an exception: importing
`strength_ladder.py` loads the simulator through `generate_play_table.py`, so
even `--help` opens that cache and its workers fork with the simulator loaded.
No player it offers reads the cache; one that did, such as the best-static
discard rule, would first need a lazy import.

A match (`artifact_pipeline/ladder_match.py`) plays deal pairs: two games on
one pair seed with the seats swapped. Its standard error is the spread of the
per-pair results over independent pairs; the two games of a pair share cards,
so counting them as independent games misstates it, and the summary reports
that naive figure only for comparison. Keep the statistics as exact integer
sums so worker partials merge exactly and the reversed match is an exact
transform, which a test checks against actually playing B against A. Each
match in a ladder is seeded from the ladder seed and its two players' names
in either order (Mark's choice, 2026-11-27). Distinct matches draw independent
deal pairs, so variances add when summing their estimates. Mirrored win rates
sum to one with zero variance because they use the same observations. Adding
or removing a rung leaves estimates for the other matches unchanged.
Do not start the match tests with `&` from a script: a non-interactive shell
makes such jobs ignore SIGINT, so the interrupt tests fail for no real reason.
Fork workers to inherit CFR policies' memory maps and give each worker a
contiguous range of pairs. Read a worker's private temporary result file
after it exits successfully. A worker killed partway through a write can
leave a shared result queue blocked while the reader waits for the rest of
the message. Fail the match on an abnormal exit and reap the other workers.
Use the same process-local lock for worker startup and the lazy adapter
imports in hand scoring and heuristic pegging. This lets workers perform
their own first import when the parent has not needed the adapter. Callers
must avoid concurrent unguarded imports that workers may need, including
direct imports of the adapter. Run cache-using worker policies from a process
that has not loaded the legacy simulator, since forking inherits SQLite
state already initialized by the parent.
Test concurrent startup with stand-in workers and run the worker body
in-process for coverage. Exercise real forks with a mapped policy from a
single-threaded test process. Hold both locks in the parent to test that the
child can acquire each one. Workers reset and read their own decision counters.
Serial matches hold a lock across resets, games, and counter reads. Reset
both locks in the child so it can start a match even if a parent thread
holds either lock. The CFR policy's off-support calls sample its stored row,
so report them apart from heuristic fallbacks.

`python -m artifact_pipeline.strength_ladder` runs the ladder. Its built-in
rungs share one discard rule, so a rung's edge over the one below is pegging
alone; added players bring their own discard rules.
[The strength-ladder page](docs/strength-ladder.md) records a reproducible
run with its input digests and commit. Tests need no real policy bundle:
`test_fixed_policy_fixtures.make_bundle` builds a complete small one. A summary
test needs an asymmetric match, because a fixture whose win rate is 50% cannot
tell a row from its reverse. The commit hook's spelling checker rejects the
name of unittest's membership assertion, so test membership with
`assertTrue(item in container, ...)`.
Hash the manifest bytes you load, not a second read of the file, and refuse
an `--output` that is, sits in, or hard-links to a bundle file before any game
starts. Check manifest-referenced files too, since a directory walk skips
directory symlinks and some rungs skip loading parts of the bundle. Open the
validated output directory before play and use its descriptor for the atomic
replacement.
Checking the parent path before a path-based rename leaves a race if that
parent is redirected. Provide a pinned source rebuild for a recorded ladder
whose downloaded inputs expire.

A rank-only discard rule must not always keep the lowest suit of a kept rank:
that biases suits and raised the hand-flush rate by about half, so the seat's
discard stream picks the card. Quote the CFR policy's
off-support share over non-forced calls, since forced calls never consult a
row, and define off-support as zero opponent reach under the saved policy
and prior, never as untrained or uncertified.

A `--table-player` discards as the cribbage-trainer app advises
(`artifact_pipeline/table_discards.py`): exact hand value over the 46 unseen
starters, the crib table by starter rank and, where a cell splits it, by each
unseen starter's suit relation, and the play table's margin for the seat.
The tables are release assets and trainer commits, not repository files, so
the command takes their paths and the report records each file's SHA-256;
cite the release or commit beside the digest. Check the rule against the
app's own TypeScript, not a second Python copy: export the trainer's `main`
with `git archive`, run `npm ci --ignore-scripts` there, bundle a script
that calls `allScoredKeepDiscardsByExpectedNetScoreDescending` with
`esbuild --bundle --platform=node`, and compare every keep's value over a
few thousand deals with both table sets. The app breaks exact ties by rank
and suit; the ladder draws among them so no suit is favoured, and such
ties occur in about 3% of deals. A test of an argument check must assert
the check's own message: five table-player mutants survived because another
check rejected the same command line first.

A `--rule-player` plays an older discard rule. `pre-cut` and
`legacy-default` call the legacy simulator's own keep functions
(`artifact_pipeline/legacy_discards.py`). Those settle the kept ranks in
sorted rank order, whatever order the cards arrive in, and then keep the first
dealt card of each kept rank, so the seat's stream shuffles the deal first and
decides only suits. The report records the simulator file's SHA-256 for these
two, because a run can do without a bundle, and the bundle check compares only
the heuristic's code and what an import reaches, which leaves out `pre-cut`'s
keep function. Two legacy rules are left out on purpose:
`keep_max_pre_cut_hand_points` raises on any four-card flush keep, because
it scores a flush against a missing starter, and the best-static rule took
about 19 ms a decision on an M2 after a first decision on an empty disk
cache, and prints to stdout whenever that cache misses.
`hand-48` is the exact hand over the 48 starters that include the player's
own discards, from `TableDiscardRule`; its crib, when given one, still
counts only the 46 unseen starters. Keep that rule's float totals
running sums in a fixed order: since Python 3.12, `sum()` over floats
compensates rounding, which changed the last bit of about a third of the
keep values and can move a near tie across the 1e-9 tolerance, so recorded
runs would no longer replay.

## Lint Configuration Expectations

Do not assume lint rules are enforced unless they are present in local
configuration or pre-commit output. The legacy simulator is protected against
new lint regressions by a ratchet gate (`python
scripts/check_legacy_pylint_ratchet.py`) that fails in pre-push and CI if
`simulate_cribbage_games.py` reports any message beyond the committed baseline
in `.pylint-legacy-baseline.json` (comparing path, line, and symbol). Plain
`pylint simulate_cribbage_games.py` remains advisory until notices are cleared
under #37; to refresh the baseline after an approved tooling bump, run
`python scripts/check_legacy_pylint_ratchet.py --refresh` and state the
rationale in the pull request description. The legacy simulator is also gated on
duplicate-code similarities (`pylint --persistent=n --disable=all
--enable=duplicate-code simulate_cribbage_games.py`). The artifact pipeline is
covered by local pre-commit and CI checks for both `pylint --persistent=n
artifact_pipeline` and `flake8 artifact_pipeline`. The current pylint
configuration does not enforce magic-number checks or unusually strict
short-variable-name checks. Use `npm run spellcheck` to catch misspellings and
many opaque identifier fragments that pylint accepts as valid snake_case.

The approved v4 eight-shard layout and assembly rejection contract are in
[the production-layout design](docs/v4-production-layout.md). Workers must not
transition a partial table. The initial workflow is manual and non-publishing;
its dispatch and eventual activation still require separate approval.
Sharded resumes verify immutable snapshot digests before writing, and commit
the manifest pointer before pruning old snapshots. See the
[shadow implementation guide](docs/v4-shadow.md) for the tested protocol.

## Pull Request Readiness

Before telling the maintainer that work is ready for human review, obtain an
independent adversarial review of the current diff. Use a separate reviewer
who did not implement the change. Self-review, passing CI, coverage and mutation
checks are supporting evidence, not substitutes. Give the reviewer the current
issue/specification and authorization boundaries; require practical attempts to
falsify material correctness and operational claims in proportion to risk.
Address actionable findings and obtain a follow-up review of fixes. Record the
reviewed commit, reviewer scope, findings, fixes and remaining limits in the PR.
If independent review is unavailable or incomplete, say so and do not call the
work ready. Independent review does not replace required human review or grant
merge, execution or publication authority.

Before opening or updating a pull request, summarize what changed, why it
changed, and which validation commands were run. Include any skipped checks and
the reason they were skipped.

Every pull request must also capture the session's durable, non-obvious
learnings — new invariants, debugging techniques, validation pitfalls, or
review-workflow quirks discovered while doing the work — in `AGENTS.md` or the
matching `skills/` document as part of the same pull request, not as a
follow-up. If the work produced no such learnings, say so explicitly in the
pull request description.

Use local `git` as the source of truth for branch, commit, and push state before
creating a pull request. After pushing, verify that the remote branch exists and
record the pull request URL. If one GitHub integration cannot create the pull
request because of permissions, use another authenticated path such as the
GitHub CLI or GitHub web UI rather than changing the branch or pushing to
`main`.

When an app or connector reports expired GitHub authentication, do not assume
all GitHub access is unavailable. First run `gh auth status` to check whether
the GitHub CLI still has a valid keyring token. If it does, use `gh pr view`
for pull request status and `gh api graphql` for review-thread state before
asking the human maintainer to reauthenticate the connector. If CLI
authentication also fails, ask the maintainer to run `gh auth login` or
`gh auth refresh` before continuing GitHub work.

If GitHub review comments exist, inspect their current thread status and address
unresolved comments before requesting review again. Reply clearly when an agent
implemented a change on behalf of a human.

Before resolving a pull request review thread, add a reply that explains why
the thread is considered resolved. Reference the code, documentation, test, or
reasoned no-change decision that addresses the feedback, and identify the agent
or human who made that assessment.

After review comments exist, avoid force-pushing a pull request branch because it
can destabilize GitHub review anchors and make human review harder. Use additive
commits unless a human maintainer explicitly asks for history rewriting.

When an AI agent posts or edits pull request prose, comments, summaries, or
resolution notes that a human maintainer has not reviewed, attribute the prose
to the agent alone, for example "OpenAI Codex". Do not use ambiguous shared
attribution such as "OpenAI Codex / me" unless the human maintainer explicitly
approved that wording. Prefer natural Markdown paragraphs for GitHub-rendered
PR prose; do not hard-wrap prose in PR descriptions or comments when GitHub's
renderer will wrap it for the viewer.

Near the end of this section, observe these boundaries: do not claim an issue is
complete until requested files are updated, required constraints are represented
in documentation, and the diff has been reviewed against the issue text. Do not
resolve review feedback without either making the requested change or explaining
why no change is appropriate.

## Manual v4 diagnostic operations

The separate [first-shard diagnostic](docs/v4-diagnostic.md) is manual and
has no release step. Its fixed groups/target, historical asset IDs, exact
input/policy/source hashes and earlier complete-round deadline are part of
the experiment. A four-hour first-job ceiling is not a multi-shard budget.
Checkpoints restored from Actions need the matching source manifest; complete
groups require validation but no new sampling. Report incomplete/not-started
counts honestly, preserve per-group files, and never rely on a hard runner
termination to save local state. The upload step's own duration belongs in
its Actions log; it cannot be finalized inside the archive it is uploading.
A deleted historical release asset is an input-availability gap, not permission
to substitute another generating policy. Implementation or merge does not
authorize dispatch, production generation, publication or automatic continuation.

A fixed-policy diagnostic also pins generation zero: the general checkpoint
reader permits later generations, and generation is part of every row seed.
A hash-rejection regression must start from an otherwise valid checkpoint;
an invalid file can raise an unrelated error and hide a missing digest check.

## V4 survey timing and authorization

The [four-shard survey](docs/v4-survey.md) records Mark's November 1 budget:
one manual-only workflow PR, then one dispatch after Mark merges it. Any failed
or incomplete shard needs approval before retry or resume. Production and
publication remain separate decisions. V4 crib generation measured about M2
speed on the GitHub runner; the play pipeline's 1.6 multiplier does not apply.
The N=22,000 resume cost was already measured at 25.0 seconds for 3-8 on the M2
after #205's exact PSD optimization; later 45-75 second extrapolations were
too high. No further optimization is required for this survey budget.

## Fixed Policy Measurement Invariants

The fixed six-layer Python measurement path is described in
[its input contract](docs/fixed-pegging-policy.md). It measures fresh v3 samples
in both seats; it must never import previously measured statistics, train or
refine discards. A failed enforced gate aborts instead of silently changing the
chosen model. Preserve both convergence flags and the frozen discard limits.
It writes `measured_policy` in every gate mode, unlike the enforced-only rule
for `generate_play_table`, because it never substitutes a fallback model.

Commit no input pin that pushed code cannot reproduce. The fixed-play inputs
file stays unpinned until a CFR input generation run produces the bytes, and
then its run id is committed beside the manifest digest that run printed. A
release requires zero missing-menu and zero off-support decisions. A missing
menu means that decision was played by the heuristic fallback; an off-support
decision still samples the stored row, but breaks the condition the support
file certifies, so the input bundle no longer matches its approval.

Historical opponent training reach was not retained. A saved counterfactual
support mask cannot justify "never trained": it identifies zero opponent reach
under a saved policy/prior while ignoring own-action reach. Automatic goes are
not policy calls; count final measurement calls only, excluding gate calls.
Behavioral fingerprints must bind actual components, not a Python class name.
Test live real-state selections and fractional outcome mixtures; literal views
and constant payoffs alone miss policy activation and sampler mistakes.

Fixed-policy parallel measurement keeps each complete key/role stream on one
worker. Complete-cell checkpoints bind code, interpreter, inputs, timestamp,
seed and schedule; reject changes rather than reconstructing M2 from displayed
SEs. Normalize opening-response JSON key types before computing checksums and merging,
including multi-digit ranks. Test a real killed worker and verify surviving
complete files byte-for-byte. The draft fixed-policy release definition lives
outside `.github/workflows`; activation, approved input distribution and release
authorization remain human decisions. Its bounded fixture is an offline CLI
acceptance check, not a production policy or gate result.
The inert release example retains the offline Cribbage Pro check before
companion export. Its metadata write changes no parsed observation; derive the
sidecar afterward from the final full bytes.

Artifact-only discovery replaces the default coverage data. Append the root
release acceptance and legacy ratchet tests before the combined local threshold;
CI combines their default-suite data with artifact data instead.

A published replay must name the commit that recorded it. A bundle pins the
legacy file it was made with, and another checkout loads it only while it has
that file or accepts it as an older source (Immutable External Dependency).

Browser policy shards ([their format](docs/policy-shards.md)) read rows only
through `SixLayerPolicy.menu_rows`, the one place that maps a menu record to
its global row, offset and support byte, and find a menu's part of any other
per-action array through its `menu_slots`; do not re-derive that mapping in
another module. Their values are best responses to the policy, never the
policy's own continuation, and measure pegging margin, own points minus the
opponent's. A digest taken before and after a long computation does not prove
which bytes it used, because a file can change and be put back between them:
hash the bytes as they are read, or work from a copy. The solver weights its
stored average by the player's own earlier choices, so after a card the policy
never makes the rows are mostly even splits, and following them would charge
that card for coin-flip play later. For the same reason never read an even
split there as the solver's advice. A reached decision's payoffs can all be
zero, so record reach separately from payoff. Measure the largest real value
before fixing a stored number's width, and stop rather than clamp above it: a
draft that capped costs at one byte's 2.54 points hid 5% of them. Keep `native/cfr/src/values.rs`
apart from the certificate's code: the equality of their totals is evidence
only while they are two computations. That total needs the four-of-a-kind
hands, which have no rows, and Dealer's bound has the opposite sign. The
exporter opens the bundle with `rows_only`, because the manifest pins the
legacy engine's source and a later edit to that file could otherwise block an
export that has no fallback. The export keeps every row, including those the
seat's own zero-count actions cannot reach: the app's review needs a row after
a player leaves the policy, and the app must replay the solver's event rules
exactly, since a history recorded differently finds no row. The trainer checked
its port by enumerating every feasible opponent keep for real shards.
