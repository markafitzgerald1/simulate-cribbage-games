#!/usr/bin/env bash
# Append the verified ZIP and switch the current link in one release update.
set -euo pipefail

releases="repos/$GITHUB_REPOSITORY/releases"
tag="${ARCHIVE%.zip}"
digest="$(jq -er '.artifact_sha256 | select(test("^[0-9a-f]{64}$"))' "$PINS")"
index_digest="$(jq -er .index_sha256 "$PINS")"
run_id="$(jq -er .run_id "$PINS")"
printf '%s  %s\n' "$digest" "$ARCHIVE" | sha256sum --check --strict
release="$(gh api "$releases?per_page=100" --paginate --slurp |
  jq -ce --arg tag "$tag" '[.[][] | select(.tag_name == $tag)] |
    if length <= 1 then .[0] // {} else error("Duplicate rolling release") end')"
release_id="$(jq -r '.id // empty' <<< "$release")"
assets='[]'
if [[ -n "$release_id" ]]; then
  assets="$(gh api "$releases/$release_id/assets?per_page=100" --paginate --slurp | jq -ce '[.[][]]')"
else
  release_id="$(gh api "$releases" --method POST --raw-field "tag_name=$tag" \
    --raw-field "target_commitish=$GITHUB_SHA" --raw-field 'name=Pegging Policy Shards' \
    --field draft=true | jq -er '.id')"
fi
base="$tag-$digest"
match="$(jq -r --arg pattern "^$base(-[1-9][0-9]*)?\\.zip$" --arg digest "sha256:$digest" '
  map(select((.name | test($pattern)) and .state == "uploaded" and .digest == $digest))
  | sort_by(.id) | first | [.name, .id] | @tsv
' <<< "$assets")"
read -r asset asset_id <<< "$match"
if [[ -z "$asset" ]]; then
  asset="$base.zip"
  # A failed upload can reserve a name. Leave it untouched and use the next slot.
  for ((suffix=1; ; suffix++)); do
    jq -e --arg name "$asset" 'any(.[]; .name == $name)' <<< "$assets" > /dev/null || break
    asset="$base-$suffix.zip"
  done
  asset_id="$(gh api "https://uploads.github.com/$releases/$release_id/assets?name=$asset" \
    --method POST -H 'Content-Type: application/zip' --input "$ARCHIVE" | jq -er '.id')"
fi
gh api "$releases/assets/$asset_id" |
  jq -e --arg name "$asset" --arg digest "sha256:$digest" \
    '.name == $name and .state == "uploaded" and .digest == $digest' > /dev/null
notes="$(
  printf 'Current ZIP: [%s](https://github.com/%s/releases/download/%s/%s)\n\n' "$asset" "$GITHUB_REPOSITORY" "$tag" "$asset"
  printf 'Source export run: [%s](https://github.com/%s/actions/runs/%s)\n\nshards.json SHA-256: %s\n' "$run_id" "$GITHUB_REPOSITORY" "$run_id" "$index_digest"
)"
if ! jq -e --arg body "$notes" '.draft == false and .body == $body' <<< "$release" > /dev/null; then
  gh api "$releases/$release_id" --method PATCH --raw-field "body=$notes" \
    --field draft=false --raw-field make_latest=false |
    jq -e --arg body "$notes" '.draft == false and .body == $body' > /dev/null
fi
