"""Exercise the policy shard release gates without publishing anything."""

# cspell:words argjson esac pipefail shasum target_commitish
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

from scripts.verify_policy_shards_release import verify
from test_cfr_inputs_workflow import guard_accepts, load
from test_export_policy_shards_workflow import APPROVED, ROOT

WORKFLOW = ROOT / ".github/workflows/publish-policy-shards.yml"
TAG = "pegging-policy-shards"
SHARD = "pone/A_2_3_4.bin.gz"
INDEX_DIGEST = "a" * 64
PUBLISH_STEP = "Publish the rolling release"


class PublishPolicyShardsWorkflowTest(unittest.TestCase):
    def test_protected_first_attempt_and_verified_handoff(self) -> None:
        workflow = load(WORKFLOW)
        jobs = workflow["jobs"]
        self.assertEqual(set(workflow["on"]), {"workflow_dispatch"})
        self.assertEqual(set(jobs), {"verify", "publish"})
        self.assertEqual(
            workflow["permissions"], {"contents": "read", "actions": "read"}
        )
        self.assertEqual(workflow["concurrency"]["cancel-in-progress"], "false")
        approved = {**APPROVED, "inputs.approval": "publish"}
        for job in jobs.values():
            self.assertTrue(guard_accepts(job["if"], approved))
            for key, value in approved.items():
                alternate = "2" if value == "1" else "wrong"
                self.assertFalse(guard_accepts(job["if"], {**approved, key: alternate}))
            for step in [job, *job["steps"]]:
                self.assertNotIn("continue-on-error", step)
            self.assertFalse(any("if" in step for step in job["steps"]))
        verify_job, publish = jobs["verify"], jobs["publish"]
        fixed = load(ROOT / ".github/workflows/publish-fixed-play.yml")
        self.assertEqual(verify_job["steps"][:2], fixed["jobs"]["verify"]["steps"][:2])
        self.assertNotIn("permissions", verify_job)
        self.assertEqual(publish["needs"], "verify")
        self.assertEqual(publish["environment"], "play-release")
        self.assertEqual(publish["permissions"], {"contents": "write"})
        checkout, fetch, *_ = publish["steps"]
        self.assertNotIn("ref", checkout["with"])
        self.assertEqual(fetch["with"]["name"], verify_job["steps"][-1]["with"]["name"])


@unittest.skipUnless(
    shutil.which("jq") and shutil.which("shasum"), "needs jq and shasum"
)
class PolicyShardsReleaseStepsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        workflow = load(WORKFLOW)
        self.env = {
            **workflow["env"],
            "GITHUB_REPOSITORY": "test/repo",
            "GITHUB_SHA": "a" * 40,
        }
        self.steps = {
            step.get("name"): step["run"]
            for job in workflow["jobs"].values()
            for step in job["steps"]
            if "run" in step
        }
        (self.folder / self.env["PINS"]).parent.mkdir()
        (self.folder / "scripts").symlink_to(ROOT / "scripts", target_is_directory=True)
        self.pin(b"ZIP")

    def fixture(self, file: str, value: object) -> None:
        (self.folder / file).write_text(json.dumps(value))

    def pin(self, data: bytes) -> None:
        self.digest = hashlib.sha256(data).hexdigest()
        self.fixture(
            self.env["PINS"],
            {
                "run_id": "12345",
                "artifact_sha256": self.digest,
                "index_sha256": INDEX_DIGEST,
            },
        )
        (self.folder / self.env["ARCHIVE"]).write_bytes(data)

    def run_step(self, name: str, fault: str = "", *, succeeds: bool = True) -> None:
        stubs = r"""
        change() { jq "$@" release.json > next.json && mv next.json release.json; }
        gh() {
          [[ "$1" == api ]] || return 2
          case "$2" in
            */actions/runs/12345) cat run.json ;;
            */actions/runs/12345/artifacts\?*) cat artifacts.json ;;
            */actions/artifacts/678/zip) cat export.zip ;;
            */releases\?*)
              [[ "$FAULT" != list ]] && jq -c '[[. | select(. != null)]]' release.json ;;
            */releases)
              [[ "$4:$6:$8:${12}" == "POST:tag_name=${ARCHIVE%.zip}:target_commitish=$GITHUB_SHA:draft=true" ]] || return 2
              [[ "$FAULT" != create ]] || return 1
              echo '{"id":123,"tag_name":"pegging-policy-shards","draft":true,"assets":[]}' > release.json
              [[ "$FAULT" != created ]] && cat release.json ;;
            repos/test/repo/releases/123/assets\?*)
              [[ "$FAULT" != inventory ]] && jq -c '[.assets[:1], .assets[1:]]' release.json ;;
            https://uploads.github.com/*/releases/123/assets\?name=*)
              [[ "$4:$6:$8" == "POST:Content-Type: application/zip:$ARCHIVE" ]] || return 2
              [[ "$FAULT" != upload ]] || return 1
              local state=uploaded digest name="${2#*name=}"
              digest="$(shasum -a 256 "$ARCHIVE" | cut -d' ' -f1)"
              case "$FAULT" in starter) state=starter; digest= ;; wrong) digest=wrong ;; esac
              change --arg state "$state" --arg name "$name" --arg digest "sha256:$digest" '
                if any(.assets[]; .name == $name) then error("duplicate name")
                else .assets += [{id: (100 + (.assets | length)), name: $name,
                                  state: $state, digest: $digest}] end' || return
              [[ "$FAULT" != starter && "$FAULT" != uploaded ]] && jq '.assets[-1]' release.json ;;
            */releases/assets/*)
              [[ $# == 2 && "$FAULT" != asset ]] &&
                jq --argjson id "${2##*/}" '.assets[] | select(.id == $id)' release.json ;;
            */releases/123)
              [[ "$4:$8:${10}" == 'PATCH:draft=false:make_latest=false' ]] || return 2
              [[ "$FAULT" != notes ]] || return 1
              change --arg body "${6#body=}" '.body = $body | .draft = false'
              [[ "$FAULT" != updated ]] && cat release.json ;;
            *) return 2 ;;
          esac
        }
        sha256sum() { shasum -a 256 "$@"; }
        export -f gh change sha256sum
        python() { [[ "$FAULT" != index && "$*" == "-m scripts.verify_policy_shards_release $ARCHIVE $INDEX_DIGEST" ]]; }
        """
        result = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", stubs + self.steps[name]],
            cwd=self.folder,
            env={
                **self.env,
                "PATH": os.environ["PATH"],
                "INDEX_DIGEST": INDEX_DIGEST,
                "FAULT": fault,
            },
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode == 0, succeeds, result.stderr)

    def test_source_run_and_archive_gates(self) -> None:
        step = "Download and verify the pinned export"
        run = {
            "path": ".github/workflows/export-policy-shards.yml",
            "event": "workflow_dispatch",
            "head_branch": "main",
            "run_attempt": 1,
            "conclusion": "success",
        }
        artifact = {
            "name": TAG,
            "digest": f"sha256:{self.digest}",
            "expired": False,
            "id": 678,
        }
        self.fixture("artifacts.json", {"total_count": 1, "artifacts": [artifact]})
        (self.folder / "export.zip").write_bytes(b"ZIP")
        for field in (None, *run):
            self.fixture("run.json", {**run, **({field: "wrong"} if field else {})})
            self.run_step(step, succeeds=field is None)
        self.fixture("run.json", run)
        for assets in (
            [{**artifact, "digest": "wrong"}],
            [{**artifact, "expired": True}],
            [artifact, artifact],
        ):
            self.fixture(
                "artifacts.json", {"total_count": len(assets), "artifacts": assets}
            )
            self.run_step(step, succeeds=False)
        self.fixture("artifacts.json", {"total_count": 1, "artifacts": [artifact]})
        self.run_step(step, "index", succeeds=False)
        (self.folder / "export.zip").write_bytes(b"changed")
        self.run_step(step, succeeds=False)
        self.run_step(PUBLISH_STEP, succeeds=False)

    def test_every_release_failure_recovers(self) -> None:
        for existing in (False, True):
            faults = [
                "list",
                "upload",
                "starter",
                "uploaded",
                "wrong",
                "asset",
                "notes",
                "updated",
            ]
            faults.extend(["inventory"] if existing else ["create", "created"])
            for fault in faults:
                for change_pin in (False, True):
                    with self.subTest(
                        existing=existing, fault=fault, change_pin=change_pin
                    ):
                        self.exercise_recovery(existing, fault, change_pin)

    def exercise_recovery(self, existing: bool, fault: str, change_pin: bool) -> None:
        self.fixture("release.json", None)
        if existing:
            self.pin(b"previous")
            self.run_step(PUBLISH_STEP)
        old = self.release()
        self.pin(b"ZIP")
        self.run_step(PUBLISH_STEP, fault, succeeds=False)
        partial = self.release() or {}
        if fault == "updated":
            self.assert_current(partial)
        elif existing:
            self.assertEqual(partial["body"], old["body"])
            self.assertTrue(old["assets"][0] in partial["assets"])
        elif partial:
            self.assertTrue(partial["draft"])
        if change_pin:
            self.pin(b"new dispatch")
        self.run_step(PUBLISH_STEP)
        final = self.release()
        self.assert_current(final)
        self.assertTrue(
            all(asset in final["assets"] for asset in partial.get("assets", []))
        )
        self.run_step(PUBLISH_STEP, "notes")
        self.assertEqual(self.release(), final)

    def release(self) -> dict:
        return json.loads((self.folder / "release.json").read_text())

    def assert_current(self, release: dict) -> None:
        self.assertFalse(release["draft"])
        (asset,) = [
            asset
            for asset in release["assets"]
            if asset["digest"] == f"sha256:{self.digest}"
        ]
        name = asset["name"]
        self.assertEqual(asset["state"], "uploaded")
        self.assertRegex(name, rf"^{TAG}-{self.digest}(-[1-9][0-9]*)?\.zip$")
        link = f"Current ZIP: [{name}](https://github.com/test/repo/releases/download/{TAG}/{name})"
        self.assertEqual(release["body"].splitlines()[0], link)


V2_UNITS = {"values_per_point": 100, "no_value": 65535}


class VerifyPolicyShardsReleaseTest(unittest.TestCase):
    def test_rejects_a_version_2_index_with_other_value_units(self) -> None:
        # The first is the unpublished draft's, whose values took one byte.
        data = gzip.compress(b"CPS2rows")
        entry = {"file": SHARD, "sha256": hashlib.sha256(data).hexdigest()}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "policy.zip"
            for units in (
                {"values_per_point": 100, "value_cap": 254, "no_value": 255},
                {**V2_UNITS, "values_per_point": 10},
                {},
            ):
                index = json.dumps(
                    {"schema": "pegging-policy-shards.v2", "shards": [entry], **units}
                ).encode()
                with ZipFile(path, "w") as archive:
                    archive.writestr("shards.json", index)
                    archive.writestr(SHARD, data)
                with self.subTest(units=units), self.assertRaisesRegex(
                    ValueError, "value units"
                ):
                    verify(path, hashlib.sha256(index).hexdigest())

    def test_rejects_changed_or_unlisted_bytes(self) -> None:
        data, newer = (gzip.compress(magic + b"rows") for magic in (b"CPS1", b"CPS2"))
        entry = {"file": SHARD, "sha256": hashlib.sha256(data).hexdigest()}
        second = {"file": SHARD, "sha256": hashlib.sha256(newer).hexdigest()}
        schema, v2 = "pegging-policy-shards.v1", "pegging-policy-shards.v2"
        cases: tuple[
            tuple[list[dict[str, str]], dict[str, bytes], str, str | None], ...
        ] = (
            ([entry], {SHARD: data}, schema, None),
            ([second], {SHARD: newer}, v2, None),
            ([entry], {SHARD: data}, v2, "index's version"),
            ([second], {SHARD: newer}, schema, "index's version"),
            ([entry], {SHARD: data}, "pegging-policy-shards.v3", "nonempty"),
            ([entry], {SHARD: data}, "wrong", "nonempty"),
            ([entry], {SHARD: data}, schema, "shards.json SHA-256"),
            ([entry], {SHARD: b"changed"}, schema, "Shard SHA-256"),
            ([entry], {}, schema, "ZIP members"),
            ([entry], {SHARD: data, "extra": b""}, schema, "ZIP members"),
            ([{**entry, "file": "../escape"}], {}, schema, "Invalid shard path"),
            ([entry, entry], {SHARD: data}, schema, "Duplicate index entry"),
            ([], {}, schema, "nonempty"),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "policy.zip"
            for entries, members, version, error in cases:
                with self.subTest(error=error, members=members):
                    units = V2_UNITS if version == v2 else {}
                    index = json.dumps(
                        {"schema": version, "shards": entries, **units}
                    ).encode()
                    with ZipFile(path, "w") as archive:
                        for name, content in {"shards.json": index, **members}.items():
                            archive.writestr(name, content)
                    digest = (
                        "0" * 64
                        if error == "shards.json SHA-256"
                        else hashlib.sha256(index).hexdigest()
                    )
                    if error:
                        with self.assertRaisesRegex(ValueError, error):
                            verify(path, digest)
                    else:
                        self.assertEqual(verify(path, digest), 1)
