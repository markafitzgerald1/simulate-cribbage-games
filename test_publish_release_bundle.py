"""Exercise release publication against an offline API model."""

# cspell:ignore commitish  # codespell:ignore commitish
from copy import deepcopy
import hashlib
from io import BufferedReader, BytesIO, StringIO
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from scripts.publish_release_bundle import GitHub, main, publish

TOKEN = "offline-token"
NOTES = "Measured policy and promotion gate results\n"
TRANSPORT = "scripts.publish_release_bundle.urlopen"


class OfflineAPI:
    def __init__(self):
        self.releases = {"play": dict(id=1, draft=False, assets=["old"])}
        self.by_id = {"1": self.releases["play"]}
        self.calls = []
        self.fault = (0, False)
        self.corrupt = None
        self.stale_targets = set()

    def open(self, request, *, timeout):
        # Inspect the real urllib request before its body is sent.
        assert request.get_header("Authorization") == f"Bearer {TOKEN}"
        assert "Authorization" not in request.headers
        assert request.get_header("Accept") == "application/vnd.github+json"
        assert timeout > 0
        route = urlsplit(request.full_url)
        assert route.scheme == "https"
        method = request.get_method()
        upload_request = route.netloc == "uploads.github.com"
        if upload_request:
            assert method == "POST" and request.data is not None
        else:
            assert route.netloc == "api.github.com"
            assert route.path.startswith("/repos/local/test/releases")
            assert request.get_header("Content-type") == "application/json"
        fields = (
            json.loads(request.data)
            if request.data is not None and not upload_request
            else None
        )
        key = route.path.split("/releases", 1)[1].strip("/")
        self.calls.append(method)
        before = self.fault == (len(self.calls), False)
        if before and not upload_request:
            raise HTTPError(request.full_url, 502, "request failed", {}, None)
        result = None
        if upload_request:
            assert route.path.endswith("/assets")
            assert request.get_header("Content-type") == "application/octet-stream"
            assert isinstance(request.data, BufferedReader)
            content = request.data.read()
            assert request.get_header("Content-length") == str(len(content))
            release = self.by_id[key.split("/")[0]]
            name = parse_qs(route.query)["name"][0]
            assert release["draft"] and all(
                a["name"] != name for a in release["assets"]
            )
            digest = hashlib.sha256(content).hexdigest()
            asset = dict(name=name, state="uploaded", digest=f"sha256:{digest}")
            release["assets"].append(asset)
            if before:
                asset.update(state="starter", digest=None)
                raise HTTPError(request.full_url, 502, "upload failed", {}, None)
            if self.corrupt == "upload":
                asset["digest"] = None
        elif method == "POST":
            self.check_target(request, fields.get("target_commitish"))
            tag = fields["tag_name"]
            assert tag not in self.releases
            number = len(self.by_id) + 1
            upload = (
                f"https://uploads.github.com/releases/{number}/assets{{?name,label}}"
            )
            result = self.by_id[str(number)] = self.releases[tag] = dict(
                id=number, assets=[], upload_url=upload, **fields
            )
        elif method == "PATCH":
            result = self.by_id[key]
            self.check_target(
                request, fields.get("target_commitish", result.get("target_commitish"))
            )
            if self.corrupt != "pointer" or result["tag_name"] != "play-current":
                result.update(fields)
            if self.corrupt == "publish" and "draft" in fields:
                result["assets"].pop()
            if self.corrupt == "published digest" and "draft" in fields:
                result["assets"][0]["digest"] = "sha256:" + "0" * 64
        elif key.startswith("tags/"):
            match = self.releases.get(key.removeprefix("tags/"))
            result = match if match and not match["draft"] else None
            if self.corrupt == "missing pointer" and key == "tags/play-current":
                result = None
            if result is None:
                raise HTTPError(request.full_url, 404, "release missing", {}, None)
        else:
            result = deepcopy(self.by_id[key])
            if self.corrupt == "draft flag":
                result["draft"] = False
            if self.corrupt == "extra starter":
                result["assets"].append(
                    dict(name="extra", state="starter", digest=None)
                )
            if self.corrupt == "asset state":
                # Keep the digest so only the state check can catch it.
                result["assets"][0]["state"] = "starter"
            if self.corrupt == "draft digest":
                result["assets"][0]["digest"] = "sha256:" + "0" * 64
        if self.fault == (len(self.calls), True):
            raise KeyboardInterrupt()
        return BytesIO(json.dumps(result).encode() if result is not None else b"")

    def check_target(self, request, target):
        # Model the release API's workflow-file check with the Actions token.
        if target in self.stale_targets:
            raise HTTPError(
                request.full_url, 404, "workflow permission needed", {}, None
            )


class TestPublication(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def bundle(self, data):
        full, means, sidecar, lines = files = [
            self.folder / f"expected_play_points{suffix}.json"
            for suffix in ("", ".client", ".uncertainty", ".lines")
        ]
        full.write_bytes(b"full:" + data)
        means.write_bytes(data)
        means_digest = hashlib.sha256(data).hexdigest()
        sidecar.write_text(
            json.dumps(
                {
                    "source_full_sha256": hashlib.sha256(full.read_bytes()).hexdigest(),
                    "means_sha256": means_digest,
                }
            ),
            encoding="utf-8",
        )
        lines.write_text(json.dumps({"means_sha256": means_digest}), encoding="utf-8")
        bindings = [
            (sidecar.name, "source_full_sha256", full.name),
            (sidecar.name, "means_sha256", means.name),
            (lines.name, "means_sha256", means.name),
        ]
        return files, bindings

    def publish(self, api, data):
        return self.publish_bundle(api, *self.bundle(data))

    def publish_bundle(self, api, files, bindings=()):
        with patch(TRANSPORT, side_effect=api.open):
            return publish(
                GitHub("local/test", TOKEN), "play", "commit", NOTES, files, bindings
            )

    def current(self, api):
        pointer = api.releases.get("play-current")
        if pointer is None:
            return None
        manifest = json.loads(pointer["body"])
        snapshot = api.releases[manifest["tag"]]
        self.assertFalse(snapshot["draft"])
        self.assertEqual(len(snapshot["assets"]), len(manifest["assets"]))
        inventory = {
            a["name"]: a["digest"]
            for a in snapshot["assets"]
            if a["state"] == "uploaded"
        }
        self.assertEqual(manifest["assets"], inventory)
        return snapshot["tag_name"]

    def test_recovery_at_each_boundary(self):
        for first in (True, False):
            old = OfflineAPI()
            previous = None if first else self.publish(old, b"old")
            old.calls.clear()
            clean = deepcopy(old)
            expected = clean.releases[self.publish(clean, b"new")]["assets"]
            self.assertEqual(clean.calls[-2:], ["POST" if first else "PATCH", "GET"])
            for count, method in enumerate(clean.calls, 1):
                for after in (False, True) if method != "GET" else (False,):
                    with self.subTest(first=first, count=count, after=after):
                        api = deepcopy(old)
                        api.fault = (count, after)
                        if after:
                            with self.assertRaises(KeyboardInterrupt):
                                self.publish(api, b"new")
                        else:
                            with self.assertRaises(HTTPError) as raised:
                                self.publish(api, b"new")
                            self.assertEqual(raised.exception.code, 502)
                        visible = self.current(api)
                        if visible != previous:
                            self.assertEqual(api.releases[visible]["assets"], expected)
                        api.fault = (0, False)
                        tag = self.publish(api, b"new")
                        self.assertEqual(self.current(api), tag)
                        self.assertEqual(api.releases[tag]["assets"], expected)
                        for name in ("play", previous) if previous else ("play",):
                            self.assertEqual(api.releases[name], old.releases[name])
                        api.calls.clear()
                        self.publish(api, b"new")
                        self.assertEqual(set(api.calls), {"GET"})

    def test_mismatch_refuses_publication(self):
        for phase in (
            "upload",
            "draft digest",
            "published digest",
            "draft flag",
            "extra starter",
            "asset state",
            "publish",
        ):
            with self.subTest(phase=phase):
                api = OfflineAPI()
                api.corrupt = phase
                with self.assertRaisesRegex(ValueError, "inventory or digest mismatch"):
                    self.publish(api, b"new")
                self.assertIsNone(self.current(api))
                snapshot = next(r for tag, r in api.releases.items() if tag != "play")
                self.assertEqual(
                    snapshot["draft"], phase not in ("publish", "published digest")
                )

    def test_retry_rechecks_the_assets_named_by_the_pointer(self):
        api = OfflineAPI()
        tag = self.publish(api, b"new")
        api.releases[tag]["assets"].pop()
        api.calls.clear()
        with self.assertRaisesRegex(ValueError, "inventory or digest mismatch"):
            self.publish(api, b"new")
        self.assertEqual(api.calls, ["GET", "GET"])

    def test_pointer_update_requires_confirmation(self):
        api = OfflineAPI()
        tag = self.publish(api, b"old")
        api.corrupt = "pointer"
        with self.assertRaisesRegex(ValueError, "pointer did not match"):
            self.publish(api, b"new")
        self.assertEqual(self.current(api), tag)

    def test_pointer_creation_requires_confirmation(self):
        api = OfflineAPI()
        api.corrupt = "missing pointer"
        with self.assertRaisesRegex(ValueError, "pointer did not match"):
            self.publish(api, b"new")
        self.assertIsNotNone(self.current(api))

    def test_publish_after_main_changes_workflow_files(self):
        api = OfflineAPI()
        api.stale_targets.add("commit")
        first = self.publish(api, b"old")
        self.assertEqual(self.current(api), first)
        # An existing pointer can have a historical target after main changes.
        api.releases["play-current"]["target_commitish"] = "previous-commit"
        api.stale_targets.add("previous-commit")
        second = self.publish(api, b"new")
        self.assertEqual(self.current(api), second)
        self.assertNotEqual(first, second)

    def test_release_notes_and_flags(self):
        api = OfflineAPI()
        first = self.publish(api, b"old")
        pointer = api.releases["play-current"]
        self.assertIs(pointer["prerelease"], True)
        self.assertEqual(pointer["make_latest"], "false")
        # The update must enforce the flags even if an existing pointer drifted.
        pointer.update(prerelease=False, make_latest="true")
        second = self.publish(api, b"new")
        for tag in (first, second):
            snapshot = api.releases[tag]
            self.assertTrue(snapshot["body"].startswith(NOTES))
            self.assertEqual(snapshot["target_commitish"], "main")
            self.assertIs(snapshot["prerelease"], True)
            self.assertEqual(snapshot["make_latest"], "false")
        self.assertIs(pointer["prerelease"], True)
        self.assertEqual(pointer["make_latest"], "false")

    def test_upload_refuses_an_unexpected_host(self):
        asset = self.folder / "asset.json"
        asset.write_bytes(b"asset")
        with patch(TRANSPORT, return_value=BytesIO()) as request:
            with self.assertRaisesRegex(ValueError, "Unexpected release upload host"):
                GitHub("local/test", TOKEN).upload(
                    {
                        "upload_url": "https://example.invalid/releases/123/assets{?name,label}"
                    },
                    asset,
                )
            request.assert_not_called()

    def test_missing_is_only_allowed_for_tag_lookups(self):
        api = GitHub("local/test", TOKEN)
        error = HTTPError(api.releases, 404, "release missing", {}, BytesIO())
        with patch(TRANSPORT, side_effect=error):
            with self.assertRaises(HTTPError) as raised:
                api.request(api.releases)
        self.assertEqual(raised.exception.code, 404)

    def test_invalid_asset_names_fail_before_requests(self):
        valid = self.folder / "table.json"
        invalid = self.folder / "bad name.json"
        invalid.write_bytes(b"table")
        for files in ([], [valid, valid], [invalid]):
            with self.subTest(files=files):
                api = OfflineAPI()
                with self.assertRaisesRegex(ValueError, "distinct release asset names"):
                    self.publish_bundle(api, files)
                self.assertEqual(api.calls, [])

    def test_cli_validates_each_binding_before_requests(self):
        files, bindings = self.bundle(b"new")
        paths = {path.name: path for path in files}
        notes = self.folder / "notes.md"
        notes.write_text(NOTES, encoding="utf-8")
        command = ["publish_release_bundle.py", "play", str(notes), *map(str, files)]
        for binding in bindings:
            command.extend(("--bind", *binding))
        api = OfflineAPI()
        output = StringIO()
        env = {
            "GITHUB_REPOSITORY": "local/test",
            "GITHUB_SHA": "commit",
            "GH_TOKEN": TOKEN,
        }
        with (
            patch.dict("os.environ", env),
            patch("sys.argv", command),
            patch("sys.stdout", output),
            patch(TRANSPORT, side_effect=api.open),
        ):
            for companion, field, _ in bindings:
                with self.subTest(companion=companion, field=field):
                    path = paths[companion]
                    original = path.read_text(encoding="utf-8")
                    path.write_text(
                        json.dumps({**json.loads(original), field: "wrong"}),
                        encoding="utf-8",
                    )
                    with self.assertRaisesRegex(ValueError, f"wrong {field}"):
                        main()
                    self.assertEqual(api.calls, [])
                    path.write_text(original, encoding="utf-8")
            with patch("urllib.request.urlopen", side_effect=api.open):
                runpy.run_path(
                    str(Path(__file__).parent / "scripts/publish_release_bundle.py"),
                    run_name="__main__",
                )
        tag = output.getvalue().strip()
        self.assertEqual(self.current(api), tag)
        self.assertEqual(
            api.releases[tag]["body"], f"{NOTES}\nGenerated from commit `commit`.\n"
        )

    def test_cli_records_a_named_generation_commit(self):
        # Catches notes naming the publishing run's commit instead of the one
        # the table was generated from.
        files, _bindings = self.bundle(b"new")
        notes = self.folder / "notes.md"
        notes.write_text(NOTES, encoding="utf-8")
        command = ["publish", "play", str(notes), *map(str, files), "--commit"]
        env = {
            "GITHUB_REPOSITORY": "local/test",
            "GITHUB_SHA": "publishing-commit",
            "GH_TOKEN": TOKEN,
        }
        measured = "0123456789abcdef" * 2 + "01234567"
        for value in (measured, "", "null", measured[:-1]):
            api = OfflineAPI()
            output = StringIO()
            with (
                self.subTest(value=value),
                patch.dict("os.environ", env),
                patch("sys.argv", [*command, value]),
                patch("sys.stdout", output),
                patch("sys.stderr", StringIO()),
                patch(TRANSPORT, side_effect=api.open),
            ):
                if value == measured:
                    main()
                    self.assertTrue(
                        api.releases[output.getvalue().strip()]["body"].endswith(
                            f"Generated from commit `{measured}`.\n"
                        )
                    )
                else:
                    with self.assertRaises(SystemExit):
                        main()
                    self.assertEqual(api.calls, [])

    def test_invalid_binding_metadata_reports_the_companion_and_field(self):
        for metadata in ([], {"means_sha256": None}, {"means_sha256": 42}):
            api = OfflineAPI()
            files, bindings = self.bundle(b"new")
            lines = files[-1]
            lines.write_text(json.dumps(metadata), encoding="utf-8")
            with self.subTest(metadata=metadata):
                with self.assertRaisesRegex(
                    ValueError,
                    r"expected_play_points\.lines\.json has the wrong means_sha256",
                ):
                    self.publish_bundle(api, files, bindings)
                self.assertEqual(api.calls, [])
