# Typical first-exchange pegging lines

`expected_play_points.lines-v2.json` accompanies the play means and uncertainty
sidecar. It describes the same frozen policy's first exchange: Pone's opening
card and Dealer's first response. The existing
`expected_play_points.lines.json` name still carries v1.

## Version 2 compact JSON contract

The UTF-8 file is minified onto one line with a trailing newline. Header fields:

- `schema`: `expected-play-lines.v2`.
- `means_sha256`: SHA-256 of the exact accompanying client means file bytes.
- `ranks`: `A23456789TJQK`; rank indexes are zero-based into this string.
- `roles`: `["Pone", "Dealer"]`, in this order.
- `columns`: `[["lead", "n", "mu", "se"],
  ["lead", "n", "mu", "se", "responses"]]`.
- `precision`: `{"mu_decimals": 3, "se_significant_figures": 2}`.
- `provenance`: `generation_method`, `seed`, `policy_fingerprint` and
  `joint_policy_converged` from the final frozen-policy measurement. `seed` is
  required and must be a non-boolean JSON integer. The play generator always
  uses an integer seed (default 42); unseeded, null and nonce forms are not
  supported. Documents from `--promotion-gate=enforce` runs also carry
  `measured_policy`: `trained`, or `legacy-heuristic` when the trained policy
  failed the promotion gate and both seats were measured with the legacy
  heuristic, and `discard_policy_fingerprint` of the measured keeps. Readers
  accept their absence, which is how older and report-mode documents look, and
  reject a value that disagrees with `policy_fingerprint`: `legacy-heuristic`
  exactly when both seats carry the heuristic's fingerprint, or an invalid
  discard policy fingerprint when `measured_policy` is present.
- `qualifications`: non-empty `policy`, `statistics` and `missing` statements
  that consumers can quote. They describe observed frozen-policy behavior,
  exclude optimality and alternative-action claims, exclude policy-learning
  uncertainty from SE, and explain unavailable statistics.
- `keys`: canonical kept four-rank keys, each sorted internally, with the list
  in rank order. For example, `A_A_A_A` precedes `A_A_A_2`; order uses the rank
  string, not ASCII sorting.
- `entries`: array parallel to `keys`. Each entry is `[pone_rows, dealer_rows]`.

A complete run has 1,820 keys and two roles. Bounded runs may contain a subset.
Each role's rows ascend strictly by observed opening rank. Only ranks actually
observed are present. `lead` is an integer rank index and `n` is its sample
count. Dealer's `responses` is an array of `[rank, count]` pairs in strictly
ascending rank order. Each rank occurs at most once and belongs to the keyed
hand. Counts are positive JSON integers up to 2^53 - 1 and sum to the lead's
`n`. The producer reads them from `opening.<lead>.responses` and rejects
missing counts, invalid ranks, invalid counts, and mismatched totals. `mu`
and `se` are the conditional delta mean and its sample standard error. An
example entry follows.

```json
[
  [[0,3,2.0,2.3],[1,1,null,null],[2,1,null,null]],
  [[8,3,-1.333,3.5,[[0,2],[1,1]]],[9,2,0.0,0.0,[[2,1],[3,1]]]]
]
```

V2 excludes later exchanges, traces, hidden hands, suits, board positions,
per-response point means and distributions, action comparisons, optimality
claims, confidence thresholds, browser simulation and trainer loading/display.

Re-exporting the November 2026 pinned fixed-play release (`4ef452e2`) produced
885,219 minified bytes and 270,797 gzip level-9 bytes. Its v1 file was 721,119
minified bytes and 239,250 gzip bytes. Sizes vary with the observed ranks and
counts.

## Migration from version 1

V1 stores `response` and `response_n` as the last two Dealer columns. It selects
the most observed response, breaking ties by ascending rank. Both schemas use
the same Pone columns and Dealer lead statistics. Trainer adoption and display
are tracked in
[cribbage-trainer#1001](https://github.com/markafitzgerald1/cribbage-trainer/issues/1001).

## Meaning for consumers

For Pone, the rows describe the keyed hand's own opening leads. For Dealer,
lead ranks describe the sampled opponent's opening leads. In both cases `mu`
is the **whole-hand** keyed player's pegging points minus the opponent's,
conditional on that opening lead. Dealer's mean includes **every** simulation
with the lead, including responses other than the mode. It is not a mean
conditional on the mode too, nor the points scored in just the first exchange.

When the measured policy is a `PolicyMixture`, frequencies reflect observations
from the fixed training blend. The counts by themselves cannot establish
equilibrium mixing. See
[#183](https://github.com/markafitzgerald1/simulate-cribbage-games/issues/183).
When `measured_policy` is `legacy-heuristic`, both seats play the
deterministic legacy heuristic, which picks a lead from Pone's own cards
alone, so each Pone key shows one lead.

Dealer publishes every observed reply, including those with count one and
those in thin lead cells. Ties use rank order, like all other counts. These
counts describe how often the policy played each reply.
Every card has count at most ten, so a Dealer response always exists; there is
no opening "go" category.

Derive frequencies from the counts instead of shipping redundant fields:

- Lead frequency: `n / sum(n over all rows for that role)`.
- Response frequency: pair count divided by `n` for that Dealer lead.
- Plug-in frequency SE: `sqrt(p * (1 - p) / denominator)`, using the role total
  for a lead and that lead's `n` for a response. With denominator below two,
  the frequency SE is unavailable. This is not a confidence interval or
  calibrated small-sample accuracy claim.

Every observed lead is published, including thin cells. With `n < 2`, `mu`
and `se` are both explicitly `null`; the count remains available. A missing
rank is unobserved and unavailable, not measured zero. An empty role array,
missing key/file, or rejected pairing is also unavailable. Measured zeros with
`n >= 2` remain numeric zero. Always test null explicitly rather than truthiness.

Means are rounded to three decimal places (nearest, ties to even), with at
most 0.0005 points of rounding error. Rounded mean zeros and published SE zeros
have a positive sign, including negative means that round to zero, and readers
reject negative-zero means. SEs are rounded to two significant figures, which
preserves positive tiny SEs instead of rounding them to zero with a fixed number
of decimals. JSON need not retain trailing zeros. Precision applies only to
this companion; client means and checkpoint statistics retain their existing
precision. Counts and frequency denominators are never rounded.

`decode_lines(lines_bytes, means_bytes, version=2)` in
[`artifact_pipeline/play_lines.py`](../artifact_pipeline/play_lines.py) is the
reference reader. It checks the schema, exact-byte pairing, declared columns
and precision, required qualifications, frozen-policy provenance, hand/role
identities, row widths, legal ranks, counts, response order and totals, finite
moments and thin-cell nulls. Keys must follow canonical rank order, and each
role's rows must ascend strictly by lead. A parse or validation failure raises
`ValueError`, and the capability is unavailable. Pairing verifies the digest
alone. Hash the original means bytes before parsing or serializing them again.
A whitespace-only change also fails pairing. Readers use `keys`, `roles` and
`columns` to interpret positions. The default decoder version is 1, which
matches the legacy filename. Each version rejects documents from the other
schema.

## Generation invariants (for simulator maintainers)

`simulate_pegging` records only the first two actual selected ranks in its
result. It does not replay, force, reselect, or consume extra randomness. The
same returned complete-hand delta feeds both the play mean and its observed
opening-lead cell. Publication uses only the final measurement pass and final
policy fingerprint.

Full-table entries retain unrounded online conditional moments and response
counts under `opening`. Checkpoints store the second central moment directly,
so resuming never reconstructs it from rounded published SEs. Generation method
v3 rejects older checkpoints; missing lead/response counts cannot be filled in
from whole-hand means. Seeded resumed sampling matches uninterrupted sampling,
including lead and response counts and conditional moments.

`--lines-output` overrides the companion path and must differ from the full
and client output paths. Both generators default to v1. The `-v2` basename
shown above selects v2. Write client means first, hash those exact on-disk
bytes, then write the minified companion. Report minified bytes and reproducible
gzip level-9 bytes (`mtime=0`). Publish the companion, means and uncertainty
sidecar in the same verified snapshot. Both the play generation workflow and the
fixed-policy measurement workflow export v2 from the same measurement and stage
both versions in their Actions artifacts. The generation workflow validates v1
before exporting v2; the measurement workflow exports v2 and then verifies
both. Fixed-policy bundle verification requires the corresponding schema under
either standard filename. For custom filenames it uses the document's declared
schema. It rebuilds the matching companion to verify the contents.

## Re-export from saved measurements

Use the full table, client means and uncertainty sidecar from the same
published measurement. Verify the four original asset digests against the
[fixed-play release pins](../examples/fixed-play-release.sha256) when using
that release. Run the read-only exporter from a reviewed checkout and write to
a new local path:

```sh
python -S -m artifact_pipeline.play_lines \
  --full previous/expected_play_points.json \
  --means previous/expected_play_points.client.json \
  --sidecar previous/expected_play_points.uncertainty.json \
  --output expected_play_points.lines-v2.json
```

The exporter rebuilds the sidecar in memory to verify the full table and
means, validates the resulting lines, and prints minified and deterministic
gzip sizes. The destination must be absent. The standalone exporter defaults
to v2 for custom basenames and selects v1 for `expected_play_points.lines.json`.

## Release prerequisite

[#289](https://github.com/markafitzgerald1/simulate-cribbage-games/issues/289)
is the publisher prerequisite for v2.
[`publish_release_bundle.py`](../scripts/publish_release_bundle.py) publishes a
verified snapshot, and the generation workflow gives it the v1 companion only.
Publishing v2 still needs it added to that asset set.

For the release, use the approved main-branch re-export workflow with the
protected `play-release` environment. The approval input in the proposed
[workflow from PR #281](https://github.com/markafitzgerald1/simulate-cribbage-games/pull/281)
is `publish-lines`. Its read-only job stages v2 from the four digest-verified
release assets. Before dispatch, verify that the workflow on main uses the
reviewed publisher from #289 and that failure and retry checks cover the
complete paired set. Record the main commit, the four source asset IDs and
digests, and the expected v2 digest from an offline re-export. Any change to
the source measurement requires new pins and review.

Mark authorizes dispatch and approves the protected publish job. The run must
verify the staged bytes and report the five published digests. Verify by
readback that the four original assets are still byte-identical and that v2
pairs with the same means. Future measurements must publish both lines schemas
with their own full table, means and sidecar through the #289 publisher.
