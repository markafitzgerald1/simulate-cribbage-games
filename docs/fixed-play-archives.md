# Retain fixed-play inputs

Issue #261 keeps original GitHub Actions ZIPs as assets of standalone
prereleases. The maintainer authorizes each dispatch and separately approves
the `play-release` environment. Start with the solve if its retention is
approved, since it expires first.

| Select and enter as approval | Source run | Release tag | Earliest source expiry (UTC) |
| --- | --- | --- | --- |
| `solve` | [45322543914](https://github.com/markafitzgerald1/simulate-cribbage-games/actions/runs/45322543914) | `cfr-solve-45322543914` | 2026-12-24 04:04 |
| `bundle` | [51886828329](https://github.com/markafitzgerald1/simulate-cribbage-games/actions/runs/51886828329) | `fixed-play-policy-inputs-51886828329` | 2027-03-26 02:54 |

Dispatch `archive-fixed-play-inputs.yml` from `main` once per selection.
The read-only job checks the run, artifact IDs, names and ZIP digests. It
also checks the bundle's `policy.json` or the solve's `population.json`
against its independent pin. The solve release notes retain the population
digest from the original prior job log.

The protected job checks the handoff bytes and refuses an existing tag or
release, including a draft. It creates the tag at the dispatch commit before
drafting the release. It verifies the tag target, exact asset set, and digests
before and after publication.

GitHub's release PATCH has no expected tag SHA parameter. GitHub uses
the target commit field only when creating a tag and documents no conditional
PATCH for releases. A writer can move or replace the reserved tag between
the final check and publication. The release can go public with an incorrect
tag target before the workflow reports an error. The post-publication check
observes the ref at a single point in time, so a move that is reverted before
the check or made later can escape detection.
[Update a release](https://docs.github.com/en/rest/releases/releases#update-a-release).
[Conditional requests](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api#use-conditional-requests).

A maintainer can prevent changes by configuring an active tag ruleset for
`cfr-solve-*` and `fixed-play-policy-inputs-*` before dispatch. Restrict
updates and deletions without bypasses for competing writers and allow the
workflow to create new tags. Repository-wide release immutability also
applies to the rolling `expected-play-points` release.
[Available rules for rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets).

## Recover a failed publication

1. Pause use of the archive. Record the workflow's dispatch SHA, tag, and
   release ID from the run and error annotation, where available. Inspect
   the release by ID or list releases including drafts if no ID was logged.
   Check whether it is public and whether its tag name, prerelease status,
   asset names and SHA-256 digests match the verified handoff and source
   pins. Inspect the separate Git ref and compare its commit SHA with the
   dispatch SHA.
2. If a public release has an incorrect tag or assets, withdraw the faulty
   release and tell anyone who may have used it which tag and release were
   affected. If the job failed on an API error and the checks now agree,
   record the verification before using the existing release.
3. For a replacement, resolve the cause of the mismatch and have the
   maintainer remove the faulty release or leftover draft and tag after
   confirming they belong to the failed archive attempt. Leave a competing
   writer's release or tag for the maintainer to investigate. A job re-run
   cannot publish, and a fresh dispatch refuses an existing tag or release.
   Any fresh dispatch requires maintainer authorization and environment
   approval.

## Use the archived inputs

The bundle release contains `fixed-play-policy-inputs.zip`. To measure from
it, choose `input_source: archive` when dispatching `measure-fixed-play.yml`.
The workflow verifies the ZIP before extraction and passes the same manifest
pin to the measurement CLI. The default source is `artifact`. Each source
fails closed on a download or verification error.

For a later bundle, update all pins in `examples/fixed-play-inputs.json`
together. Update the expected bundle artifact ID in the archive workflow
test from the new run's metadata. Take the manifest digest from the bundle
job summary. Read the artifact ID and ZIP digest from that run's artifact
metadata and strip the `sha256:` prefix from the digest when pinning:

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

Publishing or restoring dated four-file tables is follow-up work. The
publish workflow pins run 51894048878, whose measurement artifact expires on
2027-03-26 at 04:02 UTC. Until that run is published, the rolling release
has the four files of run 45535004794, whose artifact expires on
2027-02-23 at 02:43 UTC. After publication, those four files are in the
publish run's 90-day rollback artifact, which is temporary.
The solve archive preserves inputs and evidence for rebuilding the bundle.
The bundling workflow still reads Actions artifacts.
