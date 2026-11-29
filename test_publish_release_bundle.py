"""Exercise release publication against an offline API model."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from scripts.publish_release_bundle import GitHub, publish


class OfflineAPI:
    def __init__(self):
        self.releases = {"play": dict(id="play", draft=False, assets=["old"])}
        self.calls = []
        self.fault = (0, False)
        self.corrupt = None

    def request(self, url, method="GET", *, fields=None, file=None, missing=False):
        route = urlsplit(url)
        key = route.path.split("/releases", 1)[1].strip("/")
        self.calls.append(method)
        before = self.fault == (len(self.calls), False)
        if before and file is None:
            raise OSError("request failed")
        result = None
        if file is not None:
            release = self.releases[key.split("/")[0]]
            name = parse_qs(route.query)["name"][0]
            assert release["draft"] and all(
                a["name"] != name for a in release["assets"]
            )
            digest = hashlib.sha256(file.read()).hexdigest()
            asset = dict(name=name, state="uploaded", digest=f"sha256:{digest}")
            release["assets"].append(asset)
            if before:
                asset.update(state="starter", digest=None)
                raise OSError("upload failed")
            if self.corrupt == "upload":
                asset["digest"] = None
        elif method == "POST":
            tag = fields["tag_name"]
            assert tag not in self.releases
            upload = f"https://uploads.github.com/releases/{tag}/assets"
            result = self.releases[tag] = dict(
                id=tag, assets=[], upload_url=upload, **fields
            )
        elif method == "PATCH":
            result = self.releases[key]
            result.update(fields)
            if self.corrupt == "publish" and "draft" in fields:
                result["assets"].pop()
        elif missing:
            match = self.releases.get(key.removeprefix("tags/"))
            result = match if match and not match["draft"] else None
        else:
            result = self.releases[key] if key else list(self.releases.values())
        if self.fault == (len(self.calls), True):
            raise KeyboardInterrupt()
        return deepcopy(result)


class TestPublication(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def publish(self, api, data, paired=True):
        full, means, sidecar, lines = files = [
            self.folder / name for name in ("full", "means", "sidecar", "lines")
        ]
        full.write_bytes(b"full:" + data)
        means.write_bytes(data)
        digest = hashlib.sha256(data if paired else b"wrong means").hexdigest()
        for companion in (sidecar, lines):
            companion.write_text(json.dumps({"means_sha256": digest}), encoding="utf-8")
        bindings = [
            (file.name, "means_sha256", means.name) for file in (sidecar, lines)
        ]
        with patch.object(GitHub, "request", side_effect=api.request):
            return publish(
                GitHub("local/test", "fake"), "play", "commit", "", files, bindings
            )

    def current(self, api):
        pointer = api.releases.get("play-current")
        if pointer is None:
            return None
        manifest = json.loads(pointer["body"])
        snapshot = api.releases[manifest["tag"]]
        self.assertFalse(snapshot["draft"])
        inventory = {
            a["name"]: a["digest"]
            for a in snapshot["assets"]
            if a["state"] == "uploaded"
        }
        self.assertEqual(manifest["assets"], inventory)
        return snapshot["id"]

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
                        with self.assertRaises(KeyboardInterrupt if after else OSError):
                            self.publish(api, b"new")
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
        api = OfflineAPI()
        with self.assertRaisesRegex(ValueError, "wrong means_sha256"):
            self.publish(api, b"new", paired=False)
        self.assertEqual(api.calls, [])
        for phase in ("upload", "publish"):
            api = OfflineAPI()
            api.corrupt = phase
            with self.assertRaisesRegex(ValueError, "inventory or digest mismatch"):
                self.publish(api, b"new")
            self.assertIsNone(self.current(api))
            snapshot = next(r for tag, r in api.releases.items() if tag != "play")
            self.assertEqual(snapshot["draft"], phase == "upload")
