# Skills

This directory contains repository-local guidance for AI agents and human
developers. Read `AGENTS.md` first, then read this file before complex work.

## Current Skills

No task-specific skill files are required for this repository yet. Until more
skills are added, use the validation and governance checklist below as the
default skill for documentation and Python backend work.

## Default Validation Skill

1. Identify whether the change affects documentation only, Python simulator
   behavior, packaging, tests, historical implementations, or the browser UI.
2. For Python behavior changes, add or update tests near the changed behavior.
3. Preserve objective mathematical simulation over subjective heuristics.
4. Keep `simulate_cribbage_games.py` immutable unless a human maintainer
   explicitly requests a direct edit.
5. If new code imports or relies on legacy `simulate_cribbage_games.py`
   behavior, prove the used legacy surface with 100% unit coverage and related
   automated acceptance coverage before relying on it.
6. Run at least one README smoke test or usage example for code changes, and
   sanity-check the output before review. For Python or core dependency
   upgrades, run the regression checking script
   [scratch/verify_upgrade.py](scratch/verify_upgrade.py)
   (passing the old and new Python binaries as arguments) to verify that
   simulated game outputs and generated tables match 100% identically.
7. Run `npm run spellcheck` with Node.js 24 or newer for Python, script,
   Markdown, and repository instruction changes. Add only real project/domain
   words to `cspell.json`; rename opaque abbreviations or unpronounceable
   identifiers instead of allowlisting them. Run `npm ci --ignore-scripts`
   before `pre-commit install` so the local cspell hook can find its npm
   dependency.
8. Run the required checks from `AGENTS.md`, or record why a check was skipped.
   For `native/cfr/`, passing `cargo test` is not evidence of byte
   equivalence. Any change to floating-point order, or to how work is split
   across threads, needs the full-size digest check in its README.
9. For long-running Monte Carlo artifact generation, preserve resumability,
   checkpoint progress periodically, and keep sample counts with means and
   standard errors so summary tables can show uncertainty honestly.
10. When randomness is seedable, make resumed seeded runs deterministic by
   cumulative sample index or another explicit non-duplicating scheme. Persist
   seed metadata and reject resume attempts that would mix seeded and unseeded
   runs or different seed values.
11. When summarizing card tables, represent impossible states explicitly rather
   than filling them from a nearby valid state. For example, same-rank discards
   are never suited.
12. Do not assume lint rules such as magic-number checks or strict short-name
   checks exist unless local configuration or pre-commit output shows them.
13. When publishing, verify the pushed branch and pull request URL. If a GitHub
   integration cannot create the PR, use another authenticated path instead of
   changing the branch or bypassing review.
14. If a GitHub app or connector token expires, run `gh auth status` before
   declaring GitHub work blocked. A valid CLI keyring token is enough to inspect
   pull request status with `gh pr view` and review-thread state with
   `gh api graphql`; ask for `gh auth login` or `gh auth refresh` only when CLI
   authentication also fails.
15. Before resolving a pull request review thread, reply with why the feedback is
   considered resolved and identify the agent or human making that assessment.
16. Update `README.md`, `AGENTS.md`, and this file together when shared workflow
   guidance changes.
17. When filing an issue, place it on the project board shared with
   `markafitzgerald1/cribbage-trainer` and set its Status and milestone; see
   `AGENTS.md`, "Issue Tracking And The Shared Project Board", for how, and for
   why an audit keys on repository and number together.
18. Before calling work ready for human review, obtain independent adversarial
    review of the current diff by a reviewer who did not implement it. Require
    practical checks proportionate to risk, address actionable findings, and
    have fixes reviewed again. Record the reviewed commit, scope, findings and
    limits in the PR. Self-review, CI, coverage and mutation checks do not
    replace this gate. If review is unavailable or incomplete, report that
    status without claiming readiness. See `AGENTS.md`, "Pull Request Readiness".

For fixed-play archive workflow changes, use the offline GitHub stub to
exercise corrupt handoffs, release collisions and draft asset mismatches.
The [archive runbook](../docs/fixed-play-archives.md) gives the read-only
verification procedure for real source ZIPs. Dispatch and publication require
the maintainer's approval.

For pegging-policy shard publication changes, verify the pinned ZIP itself,
the index inside it, and every indexed gzip digest. The release uses the ZIP
as a single asset because the shard count exceeds GitHub's per-release limit.
Test interruptions around draft creation, upload, digest verification and the
notes update. Check that prior links stay valid and a fresh approved dispatch
recovers with either the same pins or new ones.

## Skill Authoring Rules

Future skills should be written in plain, model-agnostic Markdown. Each skill
should state when it applies, what files or commands it covers, what validation
is required, and what output should be left for reviewers.

Prefer ecosystem-wide instructions that Google Jules, OpenAI Codex, Anthropic
Claude, and other agents can all understand. Keep provider-specific usage notes
out of repository governance unless they are essential to a concrete workflow.

Near the end of this section, observe these boundaries: do not add proprietary
XML tags, hidden prompt syntax, model-specific system prompt jargon, or
frontend-only rules to repository-wide skills. Do not create a skill that
permits direct pushes to `main` or bypasses pull request review.

## Python Backend Guardrails

For a bounded v4 diagnostic, select complete twins through `main(override_pairs)`
or a same-rank group; `--samples` alone still selects all 91 rank groups.
Use the saved `generation_accumulators` policy, preserving `policy_mu`, rather
than bootstrapping from a full artifact's displayed means. Record source and
policy hashes, completed rows per stream, cross-cut comparison covariance,
checkpoint cadence, and separate sampling/write/resume timings. Fraction-free
integer PSD validation preserves the exact contract: a zero pivot requires a
zero remaining row. It changes neither checkpoint bytes nor sampling identity.

For issue #135, keep the shared-rank crib decomposition opt-in until a separate
production decision. Its exact reduced-population oracle proves the component
identities for a fixed suit-sensitive policy, including the residual and
starter-relation correction. Use that oracle to reject dropped residuals,
opponent nobs, or sign clamps; do not turn positive flush possibility into a
claim that every policy or finite sample has a positive measured flush.

Completed v4 generations carry the [pre-cut twin report](../docs/v4-precut.md).
Enforcement uses the simultaneous upper bound across the fixed 156-row family,
including labelled Jack rows. Unresolved rows do not fail. Recompute reports
from moments on resume; displayed means and saved reports are derived views.

For opt-in version-4 generation, test the full checkpoint as the authority:
complete group rounds, unit-weight joint moments, exact resume compatibility,
and projections from saved moments. Check both seeded fresh-versus-resumed
equality and unseeded saved-nonce continuation. A reduced-population identity
oracle does not measure full-table runtime or achieved standard error. Follow the
[activation runbook](../docs/crib-v4-activation.md) for separate preparation,
publication, and exact v3 restore. Keep bounded v3 artifact checks.
Require manual main dispatch, first attempt and explicit confirmation inside
the reusable sampler before bootstrap and each measurement wave. Keep sampling
concurrency separate from the shared publish/restore writer lock.

Python backend work must preserve existing validation expectations: unit tests
through `coverage`, type checks through mypy (checking both
`simulate_cribbage_games.py` and `artifact_pipeline`), and lint and code
similarity checks. The immutable legacy simulator must pass
`pylint --persistent=n --disable=all --enable=duplicate-code
simulate_cribbage_games.py` as a pre-push similarities gate and
`python scripts/check_legacy_pylint_ratchet.py` as a pre-push and CI ratchet
gate that fails on any pylint message beyond the committed baseline in
`.pylint-legacy-baseline.json` (plain `pylint` on the legacy file remains
advisory until #37). Coverage of the legacy file has its own floor in
pre-push and CI; a pull request that adds legacy tests raises it (see the
Immutable External Dependency section of `AGENTS.md`). Artifact pipeline Python
code must pass both
`pylint --persistent=n artifact_pipeline` and `flake8 artifact_pipeline`
locally and in CI.

Python backend, script, Markdown, and repository-instruction changes should
also pass `npm run spellcheck`. Treat cspell findings in identifiers as naming
feedback first: if a short or unpronounceable fragment is not a real project
term, rename it rather than adding it to `cspell.json`.

Exact analytical artifact-pipeline integration tests are opt-in locally because
they solve full discard-policy equilibria and are too slow for routine
pre-push. Run them before marking analytical math changes ready, and in CI,
with `coverage run --append scripts/run_slow_analytical_tests.py` after the
fast artifact test run, followed by `coverage report --fail-under=100 -m
--include='artifact_pipeline/*'`. CI may run named slow-test groups such as
`hessel-compat`, `zero-weights-coverage`, `support-dynamic-hessel`,
`historical-true-nobs`, and `historical-flat-nobs` in parallel and combine their
coverage data with the fast artifact coverage file before the 100%
artifact-pipeline coverage report.

The artifact `coverage run` resets coverage from the root unittest run. Append
`coverage run --append -m unittest test_check_legacy_pylint_ratchet` before the
combined 100% report that also includes `scripts/check_legacy_pylint_ratchet.py`;
otherwise that script appears uncovered even though its root tests passed.
This collects the existing tests and does not relax the gate.

Size human review by the changed executable behavior and exposure. Separate
sampled evidence, diagnostic helpers and generated logs in the reading guide.
For each material risk, state the worst outcome and which later check is
independent; rerunning the same validator is not a second mathematical oracle.
A useful manual test checks observable acceptance behavior with expected output
and a time estimate, rather than asking the maintainer to re-read tests.
Diagnostic source preservation must check the writer's temporary path as well
as its output, including existing symbolic and hard links before any write.

Exact analytical test coverage should be as small as the behavior under review
allows. Full convergence is appropriate for published artifact generation and
for explicitly expensive CI gates, but regression tests can often use smaller
deterministic cases or paired statistical comparisons with a documented minimum
sample count and confidence threshold. If a comparison uses
`simulate_cribbage_games.py`, first cover every used legacy path as required by
`AGENTS.md`.

For analytical crib-table work, keep model claims precise. Deterministic
enumeration inside the rank/suit-free analytical model is exact for that model,
but iterative best response remains an iterative policy convergence process,
not a closed-form global proof. When dampening is used, preserve honest
measured statistics (`n`, `mu`, `se`) separately from policy values
(`policy_mu`, `policy_se`): reports should use measured values, while policy
selection and convergence checks may use dampened policy values when those are
the values that drive the next generation.

Convergence checks must require the expected conditional coverage. Missing
discard pair, player role, or starter-rank buckets should block finite
convergence claims unless the test or artifact explicitly documents a smaller
coverage surface.

Generated crib artifacts intended for browser-hosted TypeScript consumers, such
as `cribbage-trainer`, should be treated as the dependency boundary. Browser
code cannot call the Python solver directly, so either encode needed
conditional values in the artifact or reimplement runtime adjustments in
TypeScript with Python-generated golden tests.

The [opening-lines contract](../docs/pegging-lines.md) retains observed thin
cells with counts and null conditional moments. Dealer means include all
responses to the opponent lead. V2 reply counts must be positive integers that
sum to the lead's sample size. Validate individual saved counts before taking
their sum, since booleans and floats can otherwise pass an integer total check.
Observe actual policy selections without additional randomness, keep unrounded
checkpoint moments, and validate exact client-byte digest pairing before use.
Re-export from the saved measurement and keep #289 as a prerequisite for v2
publication with its paired assets.

Publication rounding must normalize signed zero without altering checkpoint
moments. Test modes where count and rank disagree, leads observed out of order,
and fractional checkpoint moments; integer fixtures hide these mutation gaps.
Opening-lines readers reject malformed documents with `ValueError`, including
invalid canonical key order or lead-row order. Digest pairing does not verify
numerical agreement with the client means.

The expected-play artifact follows the same boundary. Pegging policy training,
hidden-information rollouts, discard-policy refinement, and uncertainty remain
in Python. The browser receives only means keyed by four kept ranks and role,
including absolute Pone and Dealer point-type components and the keyed player's
paired delta. Keep policy views limited to the acting player's cards and public
history.

For opening-book research, key an override on the complete opening information
state, including role, remaining-card counts and empty public history. A zero
count alone also matches later sequence resets. Screen leads with statistics
of paired whole-hand deltas on shared hidden deals, then evaluate the frozen
book on the independent promotion-gate stream. With only Pone overrides,
Dealer's candidate-seat advantage is exactly zero and the both-seat gate
advantage is half Pone's; passing does not establish improved Dealer play or
validate each selected entry independently.

Confirm exploratory opening-book entries by re-estimating the frozen selected
actions on a separately labeled opponent stream, with the confirmation screen
fixed before observing it. Count every tested alternative for a nominal null
threshold benchmark, and distinguish that benchmark from a measured false
discovery rate. Compare restricted and original books using per-deal paired
differences; their separate marginal standard errors cannot recover the
comparison's shared-deal covariance.

For deterministic rank-only continuations, prefer exact hidden-hand enumeration
with physical multiplicities after removing known cards. Compare integer score
sums before any decimal conversion. Check the full conditional population mass
and an independent physical-draw oracle; exact model expectations need no
sampling significance screen. Condition later books on the frozen policy's
actual public actions and key them from real state views. The default promotion
gate's opposite seat is the heuristic, which can differ from the frozen book
used to define a conditional training population. Prove non-empty overrides
fire inside real simulations, and collect research regressions explicitly in
ordinary unittest discovery when the research directory is not a package.

For depth budgets, count optional full public views by actual cards played,
including go and reset history; passes and final cards are forced. Distinguish
reachable support under one frozen policy from counterfactual history trees.
Benchmark distinct rank continuations while physical multiplicities weight
their means. Separate action-only storage from candidate evidence and peak
process memory, and treat fixed-point sweep budgets as scenarios until actual
convergence is measured. Exact improvements against one frozen opponent do not
guarantee marginal improvement against the promotion gate's heuristic opponent.

Production play generation runs `--promotion-gate=enforce`: when the trained
pegging policies do not beat the legacy heuristic on the duplicate-deal gate,
the release is measured with the heuristic, with opponent discards refined
under that same heuristic, and `measured_policy` says so in the full table,
the lines and the sidecar. Keep discards and measurement on one pegging model,
keep report and off outputs byte-identical, and keep the release notes stating
the gate outcome. See `AGENTS.md`, "Artifact Pipeline And Statistical Tables".

For standalone uncertainty exports, follow
[the JSON sidecar contract](../docs/uncertainty-sidecars.md).
Crib v1 admission must use the explicit v3 generation method, not the presence
of an estimator-contract field: v4 counts cannot become weighted v1 counts.
Reject unsupported input before creating or replacing output. Preserve exact
client means bytes and export only their top-level measured statistics, not
the frozen policy snapshot. Crib weight sums and recoverable marginal moments
do not establish joint weighted-estimator uncertainty or calibration. Preserve
play's directly measured paired delta SE and policy provenance. Test measured
zero separately from missing data and keep future category records in their
own group so existing readers remain compatible. Export must not import
generators, train, resume, sample, or publish a release; generator changes and
trainer integration remain separate work.
Publication of those sidecars belongs in the generation job, beside the table
they describe, so that a release can never carry a sidecar and means that came
from different tables. See `AGENTS.md`, "Artifact Pipeline And Statistical
Tables", for why, for the pull-request coverage that follows from it, and
for why dispatching a generation workflow is not a way to test any of this.

An expected opponent hand value conditioned on the user's full six-card deal is
constant across that user's discard candidates, because every candidate removes
the same six cards from the opponent-deal and starter populations. It cannot
change rankings as a linear term in the current position-unaware objective, but
it can inform nonlinear board-position strategy such as offensive, defensive,
or variance-seeking play. Use the compact exact rank model for initial
positional experiments and establish whether the consumer needs a mean,
distribution, tail probabilities, or joint outcomes before defining an
artifact. For suit-aware analysis, normalize only by global suit permutations
that preserve each rank's suit incidence. The resulting 962,988 six-card states
are manageable for packed producer storage but require explicit precision,
indexing, transfer, and parsed-memory analysis before becoming a browser
contract.

Coverage must not decrease as a result of code changes. New simulator behavior
must include focused tests, especially for cribbage scoring, discard selection,
play selection, game-state transitions, and command-line options.

When new code uses the legacy simulator file, coverage expectations are stricter
for the used surface: every imported or relied-on function, class, constant, and
execution path from `simulate_cribbage_games.py` must have 100% unit coverage
and related automated acceptance coverage before the new code depends on it.

Every code change should run at least one acceptance-style README command from
the smoke tests or usage examples, ideally through automation, with a quick
human sanity check of the resulting output. `test_legacy_golden_outputs.py`
automates most of the README smoke list for the legacy simulator (see its
docstring for the omissions) and runs in the default unittest discovery. For Python or core dependency
upgrades, run the regression checking script
[scratch/verify_upgrade.py](scratch/verify_upgrade.py)
(passing the old and new Python binaries as arguments) to verify that simulated
game outputs and generated tables match 100% identically. (Note: Once full test
automation is complete under issue #37, this script may be retired.)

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

Artifact pipeline changes that produce statistical tables should include
focused tests for resume behavior, seeded reproducibility, checkpoint output,
summary-table formatting, and impossible card states such as suited pairs.

An enumeration oracle for estimator identities can bypass the sampler and
therefore cannot prove its distribution. Pin each sampler's ordered physical
population and random operations separately, including the residual stream's
shuffle after forced inclusion. Seed fixtures must use the contract's exact
population order. Four-suit toy decks test relation multiplicities that a
three-suit fixture cannot represent.

Centering terms cancel in expectation, so agreement between averaged estimators
with and without centering cannot prove the chosen constant. Test individual
integer rows against `1176*R - h_num`, using independently enumerated center
numerators and nonzero occupancy shifts. A residual integer-scale fixture must
contain a nonzero paired rank difference to exercise its `42336/k` factor.

When publishing or updating a pull request, avoid force-pushing once review
comments exist unless a human maintainer explicitly requests rewritten history.
Attribute AI-written PR prose and comments to the agent alone when a human
maintainer has not reviewed the wording. Do not use ambiguous shared
attribution such as "OpenAI Codex / me" unless the human maintainer explicitly
approved that wording. Avoid manual hard-wrapping in GitHub-rendered PR
descriptions or comments.

If a GitHub connector or app reports an expired token, check CLI authentication
with `gh auth status` before stopping. When the CLI is authenticated, use
`gh pr view` for current status and `gh api graphql` for review-thread details;
only ask for a fresh sign-in when the CLI token is also invalid or lacks the
required scope.

Near the end of this section, observe these boundaries: do not lower coverage
requirements, remove quality checks, add broad ignore comments, or refactor the
legacy `simulate_cribbage_games.py` dependency. Do not replace mathematical
simulation with subjective heuristics. Do not build on untested legacy behavior
or skip end-to-end smoke coverage for code changes.

For fixed six-layer pegging measurement, follow
[the producer input contract](../docs/fixed-pegging-policy.md). Keep the frozen
model in both seats, bind actual policy bytes and complete discard choices,
and distinguish saved counterfactual support from unavailable historical
training reach. The entry points sample fresh Python v3 observations. Parallel measurement uses
single-owner complete cells and canonical parent reduction; preserve the caller's
timestamp and input/code/schedule binding on resume. Do not reconstruct moments
from displayed SEs or merge floating partial streams. Include real worker-failure
recovery and multi-digit opening-key byte tests. Run the offline bounded CLI
fixture and lint the inert release example; input-distribution approval,
workflow activation and release authorization remain human decisions.
After artifact-only coverage resets the default data, append the root release
acceptance and legacy ratchet tests before the combined local threshold. CI
combines those default-suite observations with artifact-suite data.
Retain the offline Cribbage Pro gate in the inert release example. Record its
metadata before exporting the sidecar against the final full bytes.

The pre-commit mypy hook pins mirrors-mypy 1.13, older than the mypy in
`requirements.txt`, and can reject code the direct `mypy` gate accepts, so run
`pre-commit run --all-files` as well. That hook also runs under whichever
Python `pre-commit install` used: a hook installed by an older interpreter
rejects newer typing such as `typing.TypeGuard`, so check `INSTALL_PYTHON` in
`.git/hooks/pre-commit` before changing code to satisfy it. The pinned
spelling hook rejects the unittest membership assertion's name as a typo;
prefer `assertRegex` for message checks. A test that edits a digest-pinned
manifest must re-pin the digest and assert the expected refusal message, or
the digest check refuses first and the test passes for the wrong reason.

The [eight-shard production design](../docs/v4-production-layout.md) requires
complete table assembly before any policy transition. A shard-local key list
is an explicit subset of the global plan, not a different sampling identity.
Checkpoint validation and transfer costs belong in the wall-time budget.
Never accept changed resume bytes by replacing their saved digest. Commit an
immutable snapshot before its manifest pointer, and prune only after the
pointer commits. Temporary paths must not alias saved inputs. Pin reference
asset IDs and verify their digests before expensive work; re-reading a rolling
tag can pair different bytes with old provenance. Keep failed convergence
shifts in diagnostic logs and compare absolute means as well as twin gaps.
See the [shadow guide](../docs/v4-shadow.md).

## Manual v4 diagnostic operations

The separate [first-shard diagnostic](../docs/v4-diagnostic.md) is manual and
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

The [four-shard survey](../docs/v4-survey.md) records Mark's November 1 budget:
one manual-only workflow PR, then one dispatch after Mark merges it. Any failed
or incomplete shard needs approval before retry or resume. Production and
publication remain separate decisions. V4 crib generation measured about M2
speed on the GitHub runner; the play pipeline's 1.6 multiplier does not apply.
The N=22,000 resume cost was already measured at 25.0 seconds for 3-8 on the M2
after #205's exact PSD optimization; later 45-75 second extrapolations were
too high. No further optimization is required for this survey budget.

## Frontend dependency validation

The legacy frontend and spellcheck CI jobs run Node.js 24. Check package engines
as well as peer ranges before accepting grouped npm updates. Keep incompatible
updates behind bounded Dependabot ignores so later releases prompt a fresh
compatibility check. React, React DOM and their type packages move together;
`react-helmet` also brings a `react-side-effect` React peer constraint.

Verify dependency removals with `npm ci` and a production build in an isolated
clone with no `node_modules` in any parent directory. A nested worktree can
resolve a removed package from the parent checkout and hide a broken build.

TypeScript 6 needs explicit `node` and `jest` entries in `compilerOptions.types`
for the simulator and test globals. Generate CSS declarations before compiling
or collecting coverage. When migrating ESLint recommended presets, retain prior
rules that the newer preset no longer enables, using their supported replacement
rules where necessary. An assertion such as `.toThrow` must be called as
`.toThrow()` to exercise the callback and check that an exception occurs.

Parcel initializes its LMDB cache even with `--no-cache`. An empty `data.mdb`
left after a denied cache open can turn the next error into `MDB_INVALID`.
Use a fresh temporary `--cache-dir` to distinguish a stale cache from an
operation denied by the execution environment; do not weaken CI to work around
that environment. Browser acceptance still needs a successful build and browser
launch: unit tests and TypeScript compilation do not exercise Parcel's CSS
module integration.

Parcel 2.16's PostCSS module adapter requires postcss-modules 6 and its private
loader path. Node 24 alone does not make that adapter compatible with
postcss-modules 9. The frontend uses Parcel's native `.module.css` support
instead; do not restore the old PostCSS module adapter when updating
PostCSS dependencies. Scoped class names are internal and flow through the
CSS module imports rather than fixed strings in components.

yargs 18 is ESM-only, but the CommonJS simulator build loads it unchanged
because Node 24 can `require()` an ES module without top-level await. No
module-system migration is needed for ESM-only dependencies of that kind.

## Play UI browser acceptance

Use `npm run e2e` after installing Chromium with `npm run e2e:install` on
Node.js 24 or newer. It builds with Parcel and serves the production `dist/`
on port 4173. The existing frontend CI job runs it without path filters and
uploads the HTML report, screenshot and retained trace on failure. Jest's
`.spec.ts` tests and the simulator TypeScript build exclude the browser suite.

Select cards using the player-hand test ID and their `aria-disabled` state;
use visible headings and button names elsewhere. Never depend on Parcel's
scoped CSS names. A player's empty hand does not prove the opponent finished:
require all eight cards in the play history. Count retained sequences as well
as the current displayed count to cover opponent actions between clicks.
Bound the action loop and require each click to change the UI. Random deals
must not assume specific cards or require a Go on every hand. Compare the
displayed count with the current sequence inside one page evaluate, because
an opponent play can land between two separate reads. Several hands in one
page load also prove that state resets across deals; each deal is logged so
a random failure can be diagnosed without a seed. Validate what the app
supplies rather than trusting it: hand sizes alone pass a wrong-card discard,
and sequence sums alone pass a count reset after one Go.

Mutation evidence needs a successful baseline browser run and an assertion
failure on an intentionally broken scratch build. A Parcel cache permission
error or browser launch failure proves neither baseline success nor mutation
detection. Preserve that distinction when handing validation to another runner.
