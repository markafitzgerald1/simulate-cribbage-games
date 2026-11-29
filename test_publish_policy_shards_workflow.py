"""Exercise the policy shard release gates without publishing anything."""

# cspell:words esac pipefail shasum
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
FIXED_PLAY = ROOT / ".github/workflows/publish-fixed-play.yml"
PUBLISH_APPROVED = {**APPROVED, "inputs.approval": "publish"}
SHARD = "pone/A_2_3_4.bin.gz"
INDEX_DIGEST = "a" * 64


class PublishPolicyShardsWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = load(WORKFLOW)
        self.jobs = self.workflow["jobs"]

    def test_only_an_approved_first_attempt_can_publish(self) -> None:
        self.assertEqual(set(self.workflow["on"]), {"workflow_dispatch"})
        approval = self.workflow["on"]["workflow_dispatch"]["inputs"]["approval"]
        self.assertEqual(approval["required"], "true")
        self.assertNotIn("default", approval)
        self.assertEqual(self.workflow["defaults"], {"run": {"shell": "bash"}})
        self.assertEqual(self.workflow["concurrency"]["cancel-in-progress"], "false")
        self.assertEqual(
            self.workflow["permissions"], {"contents": "read", "actions": "read"}
        )
        self.assertEqual(set(self.jobs), {"verify", "publish"})
        for job in self.jobs.values():
            self.assertTrue(guard_accepts(job["if"], PUBLISH_APPROVED))
            for key, value in PUBLISH_APPROVED.items():
                deviation = "2" if value == "1" else "other"
                self.assertFalse(
                    guard_accepts(job["if"], {**PUBLISH_APPROVED, key: deviation})
                )
            self.assertNotIn("continue-on-error", job)

        verify_job, publish = self.jobs["verify"], self.jobs["publish"]
        self.assertNotIn("permissions", verify_job)
        self.assertEqual(publish["needs"], "verify")
        self.assertEqual(publish["environment"], "play-release")
        self.assertEqual(publish["permissions"], {"contents": "write"})
        fixed_checks = load(FIXED_PLAY)["jobs"]["verify"]["steps"][:2]
        self.assertEqual(verify_job["steps"][:2], fixed_checks)
        for branch, allowed in (("main", True), ("Main", False)):
            result = subprocess.run(
                ["bash", "-e", "-c", verify_job["steps"][0]["run"]],
                env={"GITHUB_REF": f"refs/heads/{branch}"},
                check=False,
            )
            self.assertEqual(result.returncode == 0, allowed)

    def test_verified_archive_is_the_only_asset_and_is_rechecked(self) -> None:
        verify_steps = self.jobs["verify"]["steps"]
        download = verify_steps[4]["run"]
        self.assertTrue(".digest == $digest" in download)
        self.assertLess(
            download.index("sha256sum"), download.index("verify_policy_shards")
        )

        checkout, fetch, check, release, audit = self.jobs["publish"]["steps"]
        self.assertEqual(checkout["uses"], "actions/checkout@v7")
        self.assertNotIn("ref", checkout["with"])
        self.assertEqual(fetch["with"], {"name": verify_steps[-1]["with"]["name"]})
        self.assertEqual(verify_steps[-1]["with"]["path"], "${{ env.ARCHIVE }}")
        self.assertEqual(self.workflow["env"]["ARCHIVE"], "pegging-policy-shards.zip")
        self.assertEqual(
            release["run"], "bash scripts/publish_policy_shards.sh publish"
        )
        for step in [
            *verify_steps[:5],
            verify_steps[-1],
            checkout,
            fetch,
            check,
            release,
            audit,
        ]:
            self.assertNotIn("if", step)
            self.assertNotIn("continue-on-error", step)

        pins = json.loads((ROOT / self.workflow["env"]["PINS"]).read_text())
        self.assertRegex(pins["run_id"], r"^[0-9]+$")
        for key in ("artifact_sha256", "index_sha256"):
            self.assertRegex(pins[key], r"^[0-9a-f]{64}$")

    def test_backup_is_required_before_handoff(self) -> None:
        *_, snapshot, preserve, handoff = self.jobs["verify"]["steps"]
        self.assertEqual(snapshot.get("id"), "previous")
        self.assertNotIn("if", snapshot)
        self.assertNotIn("continue-on-error", snapshot)
        self.assertEqual(preserve.get("if"), "steps.previous.outputs.exists == 'true'")
        self.assertNotIn("continue-on-error", preserve)
        self.assertEqual(preserve["uses"], "actions/upload-artifact@v7")
        self.assertEqual(preserve["with"]["path"], "previous/")
        self.assertEqual(preserve["with"]["if-no-files-found"], "error")
        self.assertEqual(handoff["with"]["name"], "verified-policy-shards")


@unittest.skipUnless(
    shutil.which("jq") and shutil.which("shasum"), "needs jq and shasum"
)
class PolicyShardsReleaseStepsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = load(WORKFLOW)
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.env = {
            **self.workflow["env"],
            "GITHUB_REPOSITORY": "test/repo",
            "GITHUB_SHA": "a" * 40,
            "GITHUB_OUTPUT": "output.txt",
        }
        self.archive = self.folder / self.env["ARCHIVE"]
        self.pins = {
            "run_id": "12345",
            "artifact_sha256": hashlib.sha256(b"ZIP").hexdigest(),
            "index_sha256": INDEX_DIGEST,
        }
        (self.folder / self.env["PINS"]).parent.mkdir()
        (self.folder / "scripts").symlink_to(ROOT / "scripts", target_is_directory=True)

    def fixture(self, filename: str, data: object) -> None:
        (self.folder / filename).write_text(json.dumps(data))

    def run_step(self, step: dict, expected: bool, **pins: str) -> None:
        self.fixture(self.env["PINS"], {**self.pins, **pins})
        stubs = r"""
        gh() {
          [[ "$1" == api ]] || return 2
          case "$2" in
            repos/test/repo/actions/runs/12345) cat run.json ;;
            "repos/test/repo/actions/runs/12345/artifacts?name=pegging-policy-shards") cat artifacts.json ;;
            repos/test/repo/actions/artifacts/678/zip) cat export.zip ;;
            repos/test/repo/releases/tags/pegging-policy-shards) cat release.json ;;
            "repos/test/repo/releases?per_page=100") jq -c '[[. | select(. != null)]]' release.json ;;
            repos/test/repo/releases)
              [[ "$4:$6:${8#*=}:${12}" == "POST:tag_name=pegging-policy-shards:$GITHUB_SHA:draft=true" ]] || return 2
              printf '%s\n' '{"id":123,"tag_name":"pegging-policy-shards","draft":true,"assets":[]}' > release.json
              cat release.json ;;
            "repos/test/repo/releases/123/assets?per_page=100") jq -c '[.assets[:1], .assets[1:]]' release.json ;;
            repos/test/repo/releases/assets/456)
              case "$3:$4" in
                -H:*) printf 'old ZIP' ;;
                --method:DELETE) change_release '.assets |= map(select(.id != 456))' ;;
                --method:PATCH)
                  [[ ! -f fail-both-renames || "${6#name=}" != "$ARCHIVE" ]] || return 1
                  change_release '(.assets[] | select(.id == 456)).name = $name' "${6#name=}" ;;
              esac ;;
            https://uploads.github.com/repos/test/repo/releases/123/assets?name=*)
              [[ "$4:$6:$8" == "POST:Content-Type: application/zip:$ARCHIVE" ]] || return 2
              local state=uploaded digest
              digest="$(shasum -a 256 "$ARCHIVE" | cut -d' ' -f1)"
              if [[ -f fail-upload ]]; then state=starter; fi
              if [[ -f wrong-upload-digest ]]; then digest=wrong; fi
              jq --arg state "$state" --arg name "${2#*name=}" --arg digest "sha256:$digest" '
                .assets += [{id: 789, name: $name, state: $state, digest: $digest}]' release.json > changed.json
              mv changed.json release.json
              [[ "$state" == uploaded ]] && jq '.assets[-1]' release.json ;;
            repos/test/repo/releases/assets/789)
              if [[ "$4" == PATCH && ( -f fail-rename || -f fail-both-renames ) ]]; then return 1; fi
              if [[ "$4" == DELETE ]]; then change_release '.assets |= map(select(.id != 789))';
              else change_release '(.assets[] | select(.id == 789)).name = $name' "${6#name=}"; fi ;;
            repos/test/repo/releases/123)
              [[ "${4}:${6}:${10}:${12}" == 'PATCH:body=@release-notes.md:draft=false:make_latest=false' ]] || return 2
              change_release '.body = $name | .draft = false' "$(cat release-notes.md)" ;;
            *) return 2 ;;
          esac
        }
        change_release() {
          jq --arg name "${2-}" "$1" release.json > changed.json && mv changed.json release.json
        }
        export -f gh change_release
        sha256sum() { shasum -a 256 "$@"; }
        python() { [[ "$*" == "-m scripts.verify_policy_shards_release $ARCHIVE $INDEX_DIGEST" ]]; }
        """
        command = ["bash", "-eo", "pipefail", "-c", stubs + step["run"]]
        result = subprocess.run(
            command,
            cwd=self.folder,
            env={**self.env, "PATH": os.environ["PATH"], "INDEX_DIGEST": INDEX_DIGEST},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode == 0, expected, result.stderr)

    def test_download_rejects_invalid_source_and_digests(self) -> None:
        step = self.workflow["jobs"]["verify"]["steps"][4]
        run = {
            "path": ".github/workflows/export-policy-shards.yml",
            "event": "workflow_dispatch",
            "head_branch": "main",
            "run_attempt": 1,
            "conclusion": "success",
        }
        name, digest = "pegging-policy-shards", self.pins["artifact_sha256"]
        artifact = {
            "name": name,
            "digest": f"sha256:{digest}",
            "expired": False,
            "id": 678,
        }
        self.fixture("artifacts.json", {"total_count": 1, "artifacts": [artifact]})
        (self.folder / "export.zip").write_bytes(b"ZIP")
        self.fixture("run.json", run)
        self.run_step(step, True)
        for field in run:
            with self.subTest(field=field):
                self.fixture("run.json", {**run, field: "unexpected"})
                self.run_step(step, False)
        self.fixture("run.json", run)
        duplicates = [artifact, {**artifact, "id": 679}]
        self.fixture("artifacts.json", {"total_count": 2, "artifacts": duplicates})
        self.run_step(step, False)
        for field, value in (("digest", "sha256:" + "0" * 64), ("expired", True)):
            with self.subTest(field=field):
                self.fixture(
                    "artifacts.json",
                    {"total_count": 1, "artifacts": [{**artifact, field: value}]},
                )
                self.run_step(step, False)
        self.fixture("artifacts.json", {"total_count": 1, "artifacts": [artifact]})
        self.run_step(step, False, index_sha256="0" * 64)
        (self.folder / "export.zip").write_bytes(b"changed")
        self.run_step(step, False)

    def test_publish_rechecks_zip_and_uses_pinned_notes(self) -> None:
        check, _, audit = self.workflow["jobs"]["publish"]["steps"][2:]
        self.archive.write_bytes(b"ZIP")
        self.run_step(check, True)
        self.archive.write_bytes(b"changed")
        self.run_step(check, False)
        digest = self.pins["artifact_sha256"]
        asset = {"name": self.archive.name, "state": "uploaded"}
        for reported in (digest, "0" * 64):
            assets = [{**asset, "digest": f"sha256:{reported}"}]
            self.fixture("release.json", {"assets": assets})
            self.run_step(audit, reported == digest)
        notes = (self.folder / "release-notes.md").read_text()
        for pin in self.pins.values():
            self.assertTrue(pin in notes)

    def test_replacement_failure_preserves_live_release_and_retry_succeeds(
        self,
    ) -> None:
        for fault in (
            "fail-upload",
            "wrong-upload-digest",
            "fail-rename",
            "fail-both-renames",
        ):
            with self.subTest(fault=fault):
                self.exercise_replacement(fault=fault)

    def test_extra_asset_stops_publication_before_any_write(self) -> None:
        self.exercise_replacement(fault="unexpected-asset")

    def test_first_publication_stays_draft_until_the_zip_is_verified(self) -> None:
        check, publish, audit = self.workflow["jobs"]["publish"]["steps"][2:]
        self.archive.write_bytes(b"ZIP")
        self.run_step(check, True)
        self.fixture("release.json", None)
        self.run_step(self.workflow["jobs"]["verify"]["steps"][-3], True)
        self.assertFalse((self.folder / "output.txt").exists())
        failure = self.folder / "fail-upload"
        failure.touch()
        self.run_step(publish, False)
        self.assertTrue(json.loads((self.folder / "release.json").read_text())["draft"])
        failure.unlink()
        self.run_step(publish, True)
        self.assertFalse(
            json.loads((self.folder / "release.json").read_text())["draft"]
        )
        self.run_step(audit, True)

    def exercise_replacement(self, *, fault: str) -> None:
        check, publish, audit = self.workflow["jobs"]["publish"]["steps"][2:]
        snapshot = self.workflow["jobs"]["verify"]["steps"][-3]
        self.archive.write_bytes(b"ZIP")
        self.run_step(check, True)
        old = {
            "id": 456,
            "name": self.archive.name,
            "state": "uploaded",
            "digest": "sha256:" + hashlib.sha256(b"old ZIP").hexdigest(),
        }
        assets = [old]
        if fault == "unexpected-asset":
            assets.append({**old, "id": 457, "name": "readme.txt"})
        release = {
            "id": 123,
            "tag_name": self.archive.stem,
            "body": "Old notes",
            "assets": assets,
        }
        self.fixture("release.json", release)
        if fault == "unexpected-asset":
            self.run_step(snapshot, False)
            self.run_step(publish, False)
            self.assertEqual(
                json.loads((self.folder / "release.json").read_text()), release
            )
            return
        failure = self.folder / fault
        failure.touch()
        self.run_step(publish, False)
        failed = json.loads((self.folder / "release.json").read_text())
        self.assertEqual(failed["body"], release["body"])
        if fault == "fail-both-renames":
            old = {**old, "name": f"{self.archive.stem}-previous.zip"}
        self.assertEqual(failed["assets"][0], old)
        self.run_step(snapshot, True)
        previous = self.folder / "previous"
        self.assertEqual((previous / self.archive.name).read_bytes(), b"old ZIP")
        self.assertEqual((previous / "release-notes.md").read_text(), "Old notes\n")
        self.assertEqual((self.folder / "output.txt").read_text(), "exists=true\n")
        (self.folder / "output.txt").unlink()
        failure.unlink()
        self.run_step(publish, True)
        final = json.loads((self.folder / "release.json").read_text())
        self.assertEqual(
            final["body"], (self.folder / "release-notes.md").read_text().rstrip("\n")
        )
        self.run_step(audit, True)


class VerifyPolicyShardsReleaseTest(unittest.TestCase):
    def test_rejects_changed_or_unlisted_bytes(self) -> None:
        shard = b"approved shard bytes"
        entry = {"file": SHARD, "sha256": hashlib.sha256(shard).hexdigest()}
        cases = [
            ("valid", [entry], {SHARD: shard}, None),
            ("wrong schema", [entry], {SHARD: shard}, "nonempty"),
            ("index digest", [entry], {SHARD: shard}, "shards.json SHA-256"),
            ("shard digest", [entry], {SHARD: b"changed"}, "Shard SHA-256"),
            ("missing", [entry], {}, "ZIP members"),
            ("extra", [entry], {SHARD: shard, "extra": b""}, "ZIP members"),
            ("unsafe name", [{**entry, "file": "../escape"}], {}, "Invalid shard path"),
            ("duplicate", [entry, entry], {SHARD: shard}, "Duplicate index entry"),
            ("empty index", [], {}, "nonempty"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "policy.zip"
            for name, entries, members, error in cases:
                with self.subTest(case=name):
                    schema = (
                        f"pegging-policy-shards.v{2 if name == 'wrong schema' else 1}"
                    )
                    index = json.dumps({"schema": schema, "shards": entries}).encode()
                    with ZipFile(path, "w") as archive:
                        archive.writestr("shards.json", index)
                        for member in members.items():
                            archive.writestr(*member)
                    digest = hashlib.sha256(index).hexdigest()
                    if name == "index digest":
                        digest = "0" * 64
                    if error:
                        with self.assertRaisesRegex(ValueError, error):
                            verify(path, digest)
                    else:
                        self.assertEqual(verify(path, digest), 1)
