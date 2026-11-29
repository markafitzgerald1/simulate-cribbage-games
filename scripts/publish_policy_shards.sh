#!/usr/bin/env bash
# Preserve and replace the single asset on the rolling policy shard release.
set -euo pipefail

releases="repos/$GITHUB_REPOSITORY/releases"
tag="${ARCHIVE%.zip}"
digest="$(jq -er .artifact_sha256 "$PINS")"
candidate="$tag-$digest.zip"
previous="$tag-previous.zip"
expected="sha256:$digest"

release="$(gh api "$releases?per_page=100" --paginate --slurp |
  jq -ce --arg tag "$tag" '[.[][] | select(.tag_name == $tag)] |
    if length <= 1 then .[0] // {} else error("Duplicate rolling release") end')"
release_id="$(jq -r '.id // empty' <<< "$release")"
assets='[]'
if [[ -n "$release_id" ]]; then
  assets="$(gh api "$releases/$release_id/assets?per_page=100" --paginate --slurp | jq -ce '[.[][]]')"
fi
if ! jq -e --arg live "$ARCHIVE" --arg staged "$candidate" --arg saved "$previous" --arg digest "$expected" '
  length == (unique_by(.name) | length)
  and all(.[]; if .name == $staged then (.state == "starter" or .state == "uploaded")
    else (.name == $live or .name == $saved) and .state == "uploaded" end)
  and ((any(.[]; .name == $saved) | not) or all(.[]; .name != $live or .digest == $digest))
' <<< "$assets" > /dev/null; then
  echo 'Unexpected rolling release asset inventory' >&2
  exit 1
fi

asset_field() { jq -r --arg name "$1" --arg field "$2" '.[] | select(.name == $name) | .[$field] // empty' <<< "$assets"; }
rename_asset() { gh api "$releases/assets/$1" --method PATCH --raw-field "name=$2" --silent; }
delete_asset() { gh api "$releases/assets/$1" --method DELETE --silent; }

live="$(asset_field "$ARCHIVE" id)"
saved="$(asset_field "$previous" id)"
if [[ "$1" == backup ]]; then
  old="${saved:-$live}"
  if [[ -n "$old" ]]; then
    mkdir -p previous
    gh api "$releases/assets/$old" -H 'Accept: application/octet-stream' > "previous/$ARCHIVE"
    jq -r '.body // ""' <<< "$release" > previous/release-notes.md
    echo 'exists=true' >> "$GITHUB_OUTPUT"
  fi
  exit 0
fi
[[ "$1" == publish ]]

if [[ -z "$release_id" ]]; then
  release_id="$(gh api "$releases" --method POST --raw-field "tag_name=$tag" \
    --raw-field "target_commitish=$GITHUB_SHA" --raw-field 'name=Pegging Policy Shards' \
    --field draft=true | jq -er '.id')"
fi
staged="$(asset_field "$candidate" id)"
if [[ "$(asset_field "$ARCHIVE" digest)" != "$expected" ]]; then
  if [[ "$(asset_field "$candidate" state)" != uploaded || "$(asset_field "$candidate" digest)" != "$expected" ]]; then
    if [[ -n "$staged" ]]; then delete_asset "$staged"; fi
    staged="$(gh api "https://uploads.github.com/$releases/$release_id/assets?name=$candidate" \
      --method POST -H 'Content-Type: application/zip' --input "$ARCHIVE" |
      jq -er --arg name "$candidate" --arg digest "$expected" \
        'select(.name == $name and .state == "uploaded" and .digest == $digest) | .id')"
  fi
  # Keep the old bytes until the verified candidate has the canonical name.
  if [[ -n "$live" ]]; then
    rename_asset "$live" "$previous"
    saved="$live"
  fi
  if ! rename_asset "$staged" "$ARCHIVE"; then
    if [[ -n "$saved" ]]; then rename_asset "$saved" "$ARCHIVE"; fi
    exit 1
  fi
elif [[ -n "$staged" ]]; then
  delete_asset "$staged"
fi
gh api "$releases/$release_id" --method PATCH --field body=@release-notes.md \
  --raw-field 'name=Pegging Policy Shards' --field draft=false --raw-field make_latest=false --silent
if [[ -n "$saved" ]]; then delete_asset "$saved"; fi
