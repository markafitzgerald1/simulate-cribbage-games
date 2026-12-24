# Pegging policy shards

`python -m artifact_pipeline.export_policy_shards` splits the fixed six-layer
pegging policy described in [its input contract](fixed-pegging-policy.md) into
one small file per seat and original four-card keep, for a browser that plays
or reviews one hand at a time and so needs only two of them. It refuses a
manifest whose SHA-256 is not the approved one, or that the loader parsed
differently from the bytes hashed, and reads the bundle through
`SixLayerPolicy`, which checks the digests of the policy, offsets, support,
prior and menus. It does not read the discard population, which the shards do
not carry. Nor does it check the legacy engine's digest in the manifest: the
shards have no fallback, so an edit to that file does not block an export. The
shards carry the stored policy and [what every card
costs](#values) against it: no fallback and no opponent cards.

The costs come from the same bundle. Neither the bundle nor its source run
keeps the game trees they need, so rebuild them first:

```sh
(cd native/cfr && cargo build --locked --release)
python -m scripts.run_cfr_inputs build-inputs --trees \
  --binary native/cfr/target/release/cfr-inputs --output cfr-work
native/cfr/target/release/cfr-inputs values --output cfr-work \
  --policy inputs/policy.bin --prior inputs/prior.bin
python -m artifact_pipeline.export_policy_shards \
  --policy-manifest inputs/policy.json \
  --policy-manifest-sha256 <approved-manifest-sha256> \
  --values cfr-work \
  --output shards
```

The first command after the build checks the menus, offsets and trees against
`native/cfr/digests.json`. The second writes `values.bin` and `values.json`,
which names the SHA-256 of every input it read, after checking each seat's
total against the policy's exact certificate. The export refuses values
computed from any other bytes than the approved bundle's and the pinned trees',
and values that are not on exactly the supported rows. Both commands use only
bytes whose digests they checked: `values` checks each tree every time it reads
it, and the export works from its own copies. A file changed during a run
therefore stops the command or has no effect, even if it is put back. The
exception is the pair of files `values` writes: the export checks them against
each other and against the inputs they name, but it cannot tell whether the
program that wrote them computed the costs correctly. So compute them just
before the export, with the same source, as the workflow does.

The manual workflow `export-policy-shards.yml` runs exactly that on the bundle
named by `examples/fixed-play-inputs.json`, the pins the measured table used,
and uploads the folder as the artifact `pegging-policy-shards`. It publishes
nothing. Dispatching it, publishing its output and vendoring it into the app
each need separate authorization.

## Release

The manual `publish-policy-shards.yml` workflow uses the export run and
digests in [the release pins](../examples/policy-shards-release.json).
Dispatch it on main with approval `publish`, then approve the
`play-release` environment. The rolling `pegging-policy-shards` release
attaches the original export as `pegging-policy-shards-<zip-sha256>.zip`.
An occupied name from a failed upload can add a numeric suffix before
`.zip`. Each version uses one asset toward GitHub's 1,000-asset limit.

For trainer vendoring, read the first line of the release notes, labeled
`Current ZIP`, from the release-by-tag API. Download that link and check
the ZIP against the full SHA-256 (64 hex digits) in its filename. Extract
`shards.json` and the original per-hand gzip files. Pin the URL and full
digest for reproducible vendoring.

The first release stays in draft until GitHub reports the matching ZIP
digest. Later publications append the ZIP, verify it, then switch the notes
in one update. Earlier download links keep working. A fresh approved
dispatch can reuse a verified upload or use a fresh name for a failed
upload, including when its pins have changed.

Let a publication run finish rather than cancel it. Accepted edge case, on
the first publication only: if a run is cancelled while creating the draft
and another is dispatched at once, GitHub can complete both requests. Every
retry then stops with `Duplicate rolling release`. To recover, open the
repository's releases page, delete the extra `pegging-policy-shards` draft
(never a published release), and dispatch again. Cancelling a later run and
dispatching at once can also leave `Current ZIP` naming an older verified
ZIP; a further approved dispatch restores it.

## Files

The output folder holds `shards.json` and one file per own-hand menu, named
`<role>/<hand key>.bin.gz`, where the role is `pone` or `dealer` and the hand
key spells the four ranks ascending with `A23456789TJQK` joined by `_`, as
the app's play tables do (`dealer/6_9_T_K.bin.gz`). A keep whose every
decision is forced, the four of a kind, has no menu and no file.

`shards.json` is UTF-8 JSON with sorted keys and no spaces, ending in one
newline. It holds `schema` (`pegging-policy-shards.v2`), a `description` of
the policy's and the values' limits, `probability_denominator` (1000),
`values_per_point` (100), `no_value` (65535), the
`values_sha256` of all the values in policy order, the source
`policy_manifest_sha256` and `behavioral_fingerprint`, and `shards`: one
object per file in canonical seat (Pone then Dealer) and hand order, with
`role`, `own_hand` (zero-based ranks), `file`, `rows`, `bytes`, `sha256` of
the gzip file and `payload_sha256` of its decompressed bytes. The gzip
header's time is zero, so one zlib build gives identical files; another build
may compress differently, which `payload_sha256` lets a reader tell apart from
a content change.

## Values

A value says what a card costs, in expected pegging margin over the whole hand,
against the best card at the same decision, when the opponent plays the
published policy and the player plays as well as possible afterwards. The
margin is the player's pegging points minus the opponent's, so a card that
gives the opponent two points costs as much as one that gives up two of the
player's own. It is stored in hundredths of a point in two bytes, rounded half
up from exact integers: the best card is 0, 2060 means 20.60 points, and 65535
means no value. Nothing is capped, and `values` stops if a cost would reach
65535. The largest cost of the measured policy is 20.60 points; one byte could
not hold hundredths up to there, and 5% of its valued cards cost more than one
byte's 2.54.

Every row with the support flag has a value for every legal card, and no other
row has any. That includes rows after a card the policy never makes, where the
stored counts are mostly an even split: the solver weights its average by the
player's own earlier choices, and stores an even split where those weights
total zero. The published bundle was solved without the minimum probability
that the solver now applies
([why](../native/cfr/README.md#minimum-probability)); how many even splits
a new full-size bundle keeps has not been measured, and the values would still
be the measure to show. The counts alone cannot tell such a row from a trained one, because
a zero count can also be a small chance rounded away. After a card with a zero
count a reader should show the values, not the counts. A cost does not assume
the player follows the policy afterwards, because that would charge the card
for coin-flip play later in the hand.

Limits:

- The costs are against this policy, not a perfect opponent. The policy can
  reply poorly after a card it never expects, so a mistake can look cheaper
  than it would against a sound player.
- They are averages over the opponent's hands under the training prior, and
  ignore the player's own discards and the starter.
- They count pegging only, not position on the board.

## Payload

`CPS2` reads "Cribbage Policy Shard, version 2". A layout change ships
with a new magic. Version 1 (`CPS1`) had every column here but the last,
with the same bytes; its readers must reject this version, by the magic or
the index's `schema`. A draft of version 2, never published, stored each value
in one byte, with 255 for none. No reader of it was released, so the number did
not change; its index says `no_value` 255, which the release check refuses.

A decompressed shard is little-endian, column by column so that gzip sees
runs of similar bytes. With `n` rows:

| Bytes | Content |
| --- | --- |
| 4 | `CPS2` |
| 4 | `n`, unsigned 32-bit |
| 8n | each packed history minus the previous row's (the first minus 0) |
| 4n | each row's legal ranks, ascending, zero padded |
| n | each row's width, the number of legal ranks (2 to 4) |
| n | 1 when the row's support byte shares a bit with the manifest's mask |
| 2 per action | each row's counts, unsigned 16-bit, summing to 1000 |
| 2 per action | each row's values, unsigned 16-bit |

Rows are the menu's rows in ascending packed history, so every delta after
the first is positive; histories use the menu's nibble packing (rank + 1, go
14, reset 15, oldest lowest). The counts and values have no padding and the
payload has no trailing bytes. A reader looks up a decision by its history,
must check that the stored legal ranks equal the real ones, and draws a rank
with probability count / 1000. A history with a choice but no row is not in
the policy; the measurement played such a decision with the legacy heuristic,
and a reader must say so rather than invent a play.

Support means positive opponent counterfactual reach under the saved policy
and training prior, ignoring the seat's own earlier actions, as
[the input contract](fixed-pegging-policy.md) defines it; it does not mean
the row was trained or untrained. Under the solver's event rules, every
history at which the seat has two or more legal ranks among its first three
cards has a row, because a menu enumerates every feasible opponent hand. A
decision with one legal rank, or the fourth card, has no row and needs none.

Measured on the bundle pinned by `examples/fixed-play-inputs.json` (bundle run
45528665715), exported locally: 3,614 shards holding 45,366,803 rows, of which
23,052,805 have values. A hand needs two shards.

| Compressed bytes | Version 1 | Version 2 |
| --- | --- | --- |
| All shards | 32,980,231 | 63,269,992 (1.92 times) |
| Median | 5,550 | 11,187 |
| 95th percentile | 27,588 | 51,213 |
| Largest (`dealer/9_J_Q_K.bin.gz`, 102,326 rows) | 64,022 | 101,292 |

A cost's two bytes are stored together. Split into a column of low bytes and one
of high bytes, all shards came to 66,735,053 bytes, 5% more.

On an Apple M2, rebuilding the menus and trees took two minutes, the costs 80
seconds and the export about four minutes on its own. A trial that pruned the
rows a seat's own zero-count actions cannot reach saved about 40% of version 1,
but it drops the rows a review needs once a player leaves the policy, so the
export keeps every row.
