#!/usr/bin/env bash
# Run in the read-only verification job. Pin and copy the original Actions ZIPs.
set -euo pipefail

case "$1" in
  bundle)
    pins=examples/fixed-play-inputs.json
    run="$(jq -er '.input_run_id | select(type == "number")' "$pins")"
    artifact="$(jq -er '.input_artifact_id | select(type == "number")' "$pins")"
    digest="$(jq -er '.input_archive_sha256 | select(test("^[0-9a-f]{64}$"))' "$pins")"
    manifest="$(jq -er '.policy_manifest_sha256 | select(test("^[0-9a-f]{64}$"))' "$pins")"
    source=bundle-cfr-inputs
    tag="fixed-play-policy-inputs-$run"
    rows="$artifact fixed-play-policy-inputs $digest"
    ;;
  solve)
    run=45322543914
    source=generate-cfr-inputs
    tag="cfr-solve-$run"
    rows="$(cat examples/cfr-solve-archives.txt)"
    ;;
  *) exit 1 ;;
esac
# Bash 3.2 does not honor errexit for a failed [[ ... ]] command.
[[ "$run" =~ ^[1-9][0-9]*$ ]] || exit 1
endpoint="repos/$GITHUB_REPOSITORY/actions"
gh api "$endpoint/runs/$run" |
  jq -e --arg path ".github/workflows/$source.yml" --arg repo "$GITHUB_REPOSITORY" '
    .path == $path and .event == "workflow_dispatch" and .head_branch == "main"
    and .head_repository.full_name == $repo and .run_attempt == 1 and .conclusion == "success"'

mkdir archive
{
  printf 'Original Actions ZIPs from [%s run %s](https://github.com/%s/actions/runs/%s).\n\n' \
    "$source" "$run" "$GITHUB_REPOSITORY" "$run"
  while read -r artifact name digest; do
    [[ "$artifact" =~ ^[1-9][0-9]*$ && "$name" =~ ^[a-z0-9-]+$ && "$digest" =~ ^[a-f0-9]{64}$ ]] || exit 1
    gh api "$endpoint/artifacts/$artifact" |
      jq -e --arg name "$name" --arg digest "sha256:$digest" --argjson run "$run" '
        .name == $name and .digest == $digest and .expired == false and .workflow_run.id == $run' >&2
    file="$name.zip"
    gh api "$endpoint/artifacts/$artifact/zip" > "archive/$file"
    printf '%s  %s\n' "$digest" "$file" >> archive/ZIP-SHA256SUMS
    printf -- "- \`%s\`, artifact %s, SHA-256 \`%s\`\n" "$file" "$artifact" "$digest"
  done <<< "$rows"
} > archive/provenance.md

(
  cd archive
  sha256sum -c ZIP-SHA256SUMS
  if [[ "$1" == bundle ]]; then
    actual="$(unzip -p fixed-play-policy-inputs.zip policy.json | sha256sum)"
    [[ "${actual%% *}" == "$manifest" ]] || { echo 'policy.json digest mismatch' >&2; exit 1; }
    printf '\nCommitted policy manifest SHA-256 %s.\n' "$manifest" >> provenance.md
  else
    population=a956301cc916cfbf147dd14bff12dc0d3cf29b006a29eda2da7460bb178d12bf
    actual="$(unzip -p cfr-prior.zip population.json | sha256sum)"
    if [[ "${actual%% *}" != "$population" ]]; then
      printf 'population.json digest mismatch (expected %s, got %s)\n' \
        "$population" "${actual%% *}" >&2
      exit 1
    fi
    printf '\nAttempt 1 prior job 138204281821 logged population.json SHA-256 %s.\n' \
      "$population" >> provenance.md
  fi
  sha256sum ZIP-SHA256SUMS provenance.md > SHA256SUMS
)
checksum="$(sha256sum archive/SHA256SUMS)"
printf 'tag=%s\nchecksums=%s\n' "$tag" "${checksum%% *}" >> "$GITHUB_OUTPUT"
