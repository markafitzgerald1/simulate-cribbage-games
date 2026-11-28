# Retain fixed-play inputs

Issue #261 keeps original GitHub Actions ZIPs as assets of standalone
prereleases. The maintainer authorizes each dispatch and separately approves
the `play-release` environment. Start with the solve if its retention is
approved, since it expires first.

| Select and enter as approval | Source run | Release tag | Earliest source expiry (UTC) |
| --- | --- | --- | --- |
| `solve` | [45322543914](https://github.com/markafitzgerald1/simulate-cribbage-games/actions/runs/45322543914) | `cfr-solve-45322543914` | 2026-12-24 04:04 |
| `bundle` | [45528665715](https://github.com/markafitzgerald1/simulate-cribbage-games/actions/runs/45528665715) | `fixed-play-policy-inputs-45528665715` | 2027-02-23 01:50 |

Dispatch `archive-fixed-play-inputs.yml` from `main` once per selection.
The read-only job checks the run, artifact IDs, names and ZIP digests. It
also checks the bundle's `policy.json` or the solve's `population.json`
against its independent pin. The solve release notes retain the population
digest from the original prior job log.

The protected job checks the handoff bytes and refuses an existing tag or
release, including a draft. It creates the tag at the dispatch commit before
drafting the release. It verifies the tag target, exact asset set, and digests
before and after publication. The workflow only creates archive tags. Other
writers can change them unless repository rules protect them. Repository-wide
release immutability would also affect the rolling `expected-play-points`
release. If an attempt leaves a tag or draft, inspect the tag target and any
draft and asset digests before deciding how to recover. A job re-run cannot
publish. A fresh dispatch still refuses the existing tag or draft.

The bundle release contains `fixed-play-policy-inputs.zip`. To measure from
it, choose `input_source: archive` when dispatching `measure-fixed-play.yml`.
The workflow verifies the ZIP before extraction and passes the same manifest
pin to the measurement CLI. The default source is `artifact`. Each source
fails closed on a download or verification error.

For a later bundle, update all pins in `examples/fixed-play-inputs.json`
together. Take the manifest digest from the bundle job summary. Read the
artifact ID and ZIP digest from that run's artifact metadata and strip the
`sha256:` prefix from the digest when pinning:

```sh
gh api "repos/$GITHUB_REPOSITORY/actions/runs/$BUNDLE_RUN/artifacts" \
  --jq '.artifacts[] | select(.name == "fixed-play-policy-inputs") | {id, digest, expires_at}'
```

For a read-only check before dispatch, make an empty directory and link
the checkout's `examples/` into it. Set `GITHUB_REPOSITORY` to
`markafitzgerald1/simulate-cribbage-games` and `GITHUB_OUTPUT` to a new file
path in that directory. Run
`bash /path/to/checkout/scripts/prepare_fixed_play_archive.sh solve` (or
`bundle`) there with an authenticated CLI. Expect each ZIP to report
`OK` and the output file to name the corresponding tag. Allow for a
320 MB transfer for the bundle. This exercises the source reads without
creating a release.

Publishing or restoring dated four-file tables is follow-up work. The live
fixed-play measurement artifact for run 45535004794 expires on
2027-02-23 at 02:43 UTC. The rolling release currently has the four pinned
files from that run. Its existing 90-day rollback artifact is temporary.
The solve archive preserves inputs and evidence for rebuilding the bundle.
The bundling workflow still reads Actions artifacts.
