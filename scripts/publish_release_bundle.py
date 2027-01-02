"""Publish a complete release snapshot, then advance its channel pointer."""

# cspell:ignore codespell commitish fstat  # codespell:ignore commitish
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4


class GitHub:
    def __init__(self, repository, token):
        self.releases = f"https://api.github.com/repos/{repository}/releases"
        self.token = token

    def request(self, url, method="GET", *, fields=None, file=None, missing=False):
        headers = {"Accept": "application/vnd.github+json"}
        if file is None:
            data = json.dumps(fields).encode() if fields is not None else None
            headers["Content-Type"] = "application/json"
        else:
            data = file
            headers["Content-Type"] = "application/octet-stream"
            headers["Content-Length"] = str(os.fstat(file.fileno()).st_size)
        request = Request(url, data, headers, method=method)
        request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        try:
            with urlopen(request, timeout=120) as response:
                body = response.read()
                return json.loads(body) if body else None
        except HTTPError as error:
            error.close()
            if error.code == 404 and missing:
                return None
            raise

    def tagged(self, tag):
        return self.request(f"{self.releases}/tags/{tag}", missing=True)

    def create(self, tag, body, *, draft):
        fields = dict(tag_name=tag, body=body, draft=draft, prerelease=True)
        fields["target_commitish"] = "main"
        fields["make_latest"] = "false"
        return self.request(self.releases, "POST", fields=fields)

    def edit(self, release, **fields):
        # A historical target can require workflow permissions after main moves.
        fields["target_commitish"] = "main"
        return self.request(f"{self.releases}/{release['id']}", "PATCH", fields=fields)

    def upload(self, release, path):
        url = release["upload_url"].split("{")[0]
        if not url.startswith("https://uploads.github.com/"):
            raise ValueError("Unexpected release upload host")
        with path.open("rb") as file:
            self.request(f"{url}?{urlencode({'name': path.name})}", "POST", file=file)


def asset_digests(release):
    return {
        asset["name"]: asset["digest"]
        for asset in release["assets"]
        if asset["state"] == "uploaded"
    }


def verify(release, expected, *, draft):
    if (
        release is None
        or release["draft"] != draft
        or len(release["assets"]) != len(expected)
        or asset_digests(release) != expected
    ):
        raise ValueError("Release asset inventory or digest mismatch")


def publish(api, channel, commit, notes, paths, bindings=()):
    files = {path.name: path for path in paths}
    if (
        not files
        or len(files) != len(paths)
        or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) for name in files)
    ):
        raise ValueError("Expected distinct release asset names")
    expected = {}
    for name, path in files.items():
        with path.open("rb") as file:
            expected[name] = "sha256:" + hashlib.file_digest(file, "sha256").hexdigest()
    for companion, field, source in bindings:
        metadata = json.loads(files[companion].read_bytes())
        source_digest = expected[source].removeprefix("sha256:")
        if not isinstance(metadata, dict) or metadata.get(field) != source_digest:
            raise ValueError(f"{companion} has the wrong {field}")

    pointer_tag = f"{channel}-current"
    pointer = api.tagged(pointer_tag)
    if pointer is not None:
        current = json.loads(pointer["body"])
        if current["assets"] == expected:
            verify(api.tagged(current["tag"]), expected, draft=False)
            return current["tag"]

    # A failed attempt may leave an incomplete draft. Each attempt stages
    # under a fresh tag so a starter asset can never block a retry.
    tag = f"{channel}-snapshot-{uuid4().hex}"
    notes = f"{notes.rstrip()}\n\nGenerated from commit `{commit}`.\n"
    draft = api.create(tag, notes, draft=True)
    for path in paths:
        api.upload(draft, path)
    draft = api.request(f"{api.releases}/{draft['id']}")
    verify(draft, expected, draft=True)
    api.edit(draft, draft=False, make_latest="false")
    verify(api.tagged(tag), expected, draft=False)

    body = json.dumps({"tag": tag, "assets": expected}, sort_keys=True)
    if pointer is None:
        api.create(pointer_tag, body, draft=False)
    else:
        api.edit(pointer, body=body, prerelease=True, make_latest="false")
    confirmed = api.tagged(pointer_tag)
    if confirmed is None or confirmed["body"] != body:
        raise ValueError("Published release pointer did not match")
    return tag


def commit_sha(value):
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise argparse.ArgumentTypeError("expected a full commit SHA")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel")
    parser.add_argument("notes", type=Path)
    parser.add_argument("assets", type=Path, nargs="+")
    parser.add_argument("--bind", nargs=3, action="append", default=[])
    parser.add_argument("--commit", type=commit_sha, help="generation commit")
    args = parser.parse_args()
    api = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"])
    commit = args.commit or os.environ["GITHUB_SHA"]
    notes = args.notes.read_text(encoding="utf-8")
    print(publish(api, args.channel, commit, notes, args.assets, args.bind))


if __name__ == "__main__":
    main()
