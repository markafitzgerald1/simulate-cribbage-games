"""Exercise archive gates locally with an offline GitHub stub."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile

from test_cfr_inputs_workflow import guard_accepts, load

ROOT = Path(__file__).resolve().parent
WORKFLOW = ROOT / ".github/workflows/archive-fixed-play-inputs.yml"
APPROVED = {
    "github.event_name": "workflow_dispatch",
    "github.ref": "refs/heads/main",
    "github.run_attempt": "1",
    "inputs.approval": "solve",
    "inputs.archive": "solve",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ArchiveFixedPlayWorkflowTest(unittest.TestCase):
    def test_only_a_reviewed_manual_first_attempt_can_publish(self) -> None:
        workflow = load(WORKFLOW)
        self.assertEqual(set(workflow["on"]), {"workflow_dispatch"})
        approval = workflow["on"]["workflow_dispatch"]["inputs"]["approval"]
        self.assertEqual(approval["type"], "string")
        self.assertEqual(approval["required"], "true")
        self.assertNotIn("default", approval)
        self.assertEqual(
            workflow["permissions"], {"actions": "read", "contents": "read"}
        )
        self.assertEqual(workflow.get("defaults"), {"run": {"shell": "bash"}})
        self.assertEqual(
            workflow.get("concurrency"),
            {"group": "fixed-play-input-archive", "cancel-in-progress": "false"},
        )
        self.assertEqual(set(workflow["jobs"]), {"verify", "publish"})
        verify, publish = (workflow["jobs"][name] for name in ("verify", "publish"))
        self.assertNotIn("permissions", verify)
        self.assertEqual(publish["permissions"], {"contents": "write"})
        self.assertEqual(publish["needs"], "verify")
        self.assertEqual(publish.get("environment"), "play-release")
        protection = load(WORKFLOW.with_name("publish-fixed-play.yml"))["jobs"][
            "verify"
        ]
        reference = next(
            step
            for step in protection["steps"]
            if step.get("name") == "Require a protected release environment"
        )
        self.assertEqual(verify["steps"][1], reference)
        self.assertEqual(
            verify["steps"][0].get("env"),
            {"APPROVAL": "${{ inputs.approval }}", "ARCHIVE": "${{ inputs.archive }}"},
        )
        for job in (verify, publish):
            for part in (job, *job["steps"]):
                self.assertNotIn("continue-on-error", part)
                self.assertNotIn("defaults", part)
                self.assertNotIn("shell", part)
            self.assertTrue(guard_accepts(job["if"], APPROVED))
            for key, value in zip(
                APPROVED, ("push", "refs/heads/feature", "2", "no", "bundle")
            ):
                self.assertFalse(
                    guard_accepts(job["if"], {**APPROVED, key: value}), key
                )
        for job, branch, approval_text, allowed in (
            (verify, "main", "solve", True),
            (verify, "Main", "solve", False),
            (verify, "main", "SOLVE", False),
            (publish, "main", "solve", True),
            (publish, "Main", "solve", False),
        ):
            result = subprocess.run(
                ["bash", "-e", "-c", job["steps"][0]["run"]],
                env={
                    "GITHUB_REF": f"refs/heads/{branch}",
                    "ARCHIVE": "solve",
                    "APPROVAL": approval_text,
                },
                check=False,
            )
            self.assertEqual(result.returncode == 0, allowed, (branch, approval_text))

    @unittest.skipUnless(
        shutil.which("jq") and shutil.which("sha256sum"), "needs jq and sha256sum"
    )
    def test_writer_checks_handoff_and_release(self) -> None:
        step = load(WORKFLOW)["jobs"]["publish"]["steps"][-1]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "archive"
            archive.mkdir()
            (root / "scripts").symlink_to(ROOT / "scripts")
            asset = archive / "cfr-inputs.zip"
            asset.write_bytes(b"fixture")
            zip_sums = archive / "ZIP-SHA256SUMS"
            provenance = archive / "provenance.md"
            checksums = archive / "SHA256SUMS"
            digest = sha256(asset)
            zip_sums.write_text(f"{digest}  {asset.name}\n")
            provenance.write_text("Fixture provenance.\n")
            sums = "".join(
                f"{sha256(path)}  {path.name}\n" for path in (zip_sums, provenance)
            )
            checksums.write_text(sums)
            release = {
                "tag_name": "test",
                "prerelease": True,
                "assets": [
                    {
                        "name": asset.name,
                        "state": "uploaded",
                        "digest": f"sha256:{digest}",
                    }
                ],
            }
            (archive / "draft.json").write_text(json.dumps(dict(release, draft=True)))
            (archive / "published.json").write_text(
                json.dumps(dict(release, draft=False))
            )
            (archive / "tag.json").write_text(
                json.dumps(
                    {
                        "ref": "refs/tags/test",
                        "object": {"type": "commit", "sha": "commit"},
                    }
                )
            )
            stub = root / "gh"
            stub.write_text(
                """#!/bin/sh
case "$*" in
  "api repos/o/r/git/matching-refs/tags/test")
    if [ "$MODE" = tag-exists ]; then echo '[{"ref":"refs/tags/test"}]'; else echo '[]'; fi ;;
  "api --paginate --slurp repos/o/r/releases")
    if [ -f created ] || [ "$MODE" = collision ]; then
      echo '[[{"tag_name":"test","draft":true,"id":3}]]'
    else
      echo '[[]]'
    fi ;;
  "api --method POST repos/o/r/git/refs -f ref=refs/tags/test -f sha=commit")
    touch tag-attempted
    [ "$MODE" != tag-race ] || exit 1
    cat tag.json ;;
  "api repos/o/r/git/ref/tags/test")
    if [ "$MODE" = moved-before ] || { [ "$MODE" = moved-after ] && [ -f published ]; }; then
      echo '{"ref":"refs/tags/test","object":{"type":"commit","sha":"other"}}'
    else
      cat tag.json
    fi ;;
  "release create test cfr-inputs.zip --repo o/r --verify-tag --target commit --title test --notes-file provenance.md --draft --prerelease --latest=false")
    [ -f tag-attempted ] || exit 1
    touch created ;;
  "api repos/o/r/releases/3")
    if [ "$MODE" = bad-draft ]; then
      jq '.assets = []' draft.json
    elif [ "$MODE" = draft-already-published ]; then
      cat published.json
    else
      cat draft.json
    fi ;;
  "api --method PATCH repos/o/r/releases/3 -F draft=false -f make_latest=false")
    touch published
    if [ "$MODE" = bad-publication ]; then
      jq '.assets = []' published.json
    elif [ "$MODE" = still-draft ]; then
      cat draft.json
    else
      cat published.json
    fi ;;
  *) exit 1 ;;
esac
"""
            )
            stub.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "GITHUB_REPOSITORY": "o/r",
                "GITHUB_SHA": "commit",
                "TAG": "test",
                "CHECKSUMS": sha256(checksums),
            }
            tag_attempted = archive / "tag-attempted"
            created = archive / "created"
            published = archive / "published"
            for mode, stage in (
                ("corruption", 0),
                ("provenance-changed", 0),
                ("consistent-rewrite", 0),
                ("collision", 0),
                ("tag-exists", 0),
                ("tag-race", 1),
                ("bad-draft", 2),
                ("draft-already-published", 2),
                ("moved-before", 2),
                ("bad-publication", 3),
                ("still-draft", 3),
                ("moved-after", 3),
                ("valid", 3),
            ):
                with self.subTest(mode=mode):
                    asset.write_bytes(b"fixture")
                    provenance.write_text("Fixture provenance.\n")
                    zip_sums.write_text(f"{digest}  {asset.name}\n")
                    checksums.write_text(sums)
                    if mode in ("corruption", "consistent-rewrite"):
                        asset.write_bytes(b"changed")
                    if mode == "provenance-changed":
                        provenance.write_text("Changed provenance.\n")
                    if mode == "consistent-rewrite":
                        zip_sums.write_text(f"{sha256(asset)}  {asset.name}\n")
                        checksums.write_text(
                            "".join(
                                f"{sha256(path)}  {path.name}\n"
                                for path in (zip_sums, provenance)
                            )
                        )
                    result = subprocess.run(
                        ["bash", "-eo", "pipefail", "-c", step["run"]],
                        cwd=archive,
                        env={**env, "MODE": mode},
                        capture_output=True,
                        check=False,
                    )
                    self.assertEqual(
                        result.returncode == 0, mode == "valid", result.stderr.decode()
                    )
                    self.assertEqual(tag_attempted.exists(), stage >= 1)
                    self.assertEqual(created.exists(), stage >= 2)
                    self.assertEqual(published.exists(), stage >= 3)
                    if mode in ("bad-publication", "still-draft"):
                        self.assertTrue(
                            b"::error::Release 3 for test may already be public."
                            in result.stdout,
                            result.stdout,
                        )
                    elif mode == "moved-after":
                        self.assertTrue(
                            b"::error::Release 3 was published, but refs/tags/test "
                            b"could not be verified at commit." in result.stdout,
                            result.stdout,
                        )
                for marker in (tag_attempted, created, published):
                    marker.unlink(missing_ok=True)

    def test_committed_pins_identify_all_source_archives(self) -> None:
        examples = ROOT / "examples"
        pins = json.loads((examples / "fixed-play-inputs.json").read_text())
        self.assertIs(type(pins["input_run_id"]), int)
        self.assertGreater(pins["input_run_id"], 0)
        # Artifact IDs observed in the source runs' Actions API responses.
        self.assertIs(type(pins["input_artifact_id"]), int)
        self.assertEqual(pins["input_artifact_id"], 14983523638)
        for key in ("input_archive_sha256", "policy_manifest_sha256"):
            self.assertIsInstance(pins[key], str, key)
            self.assertRegex(pins[key], r"\A[0-9a-f]{64}\Z", key)
        rows = [
            line.split()
            for line in (examples / "cfr-solve-archives.txt").read_text().splitlines()
        ]
        self.assertCountEqual(
            [(artifact_id, name) for artifact_id, name, _ in rows],
            [
                ("14888807467", "cfr-prior"),
                ("14890903059", "cfr-inputs"),
                ("14891077538", "cfr-evidence-first"),
            ],
        )
        for _, _, digest in rows:
            self.assertRegex(digest, r"\A[0-9a-f]{64}\Z")


@unittest.skipUnless(
    all(map(shutil.which, ("jq", "sha256sum", "unzip"))),
    "needs jq, sha256sum and unzip",
)
class PrepareFixedPlayArchiveTest(unittest.TestCase):
    def prepare(
        self,
        root: Path,
        *,
        selection: str = "bundle",
        run_changes: dict | None = None,
        artifact_changes: dict | None = None,
        member: tuple[str, bytes] = ("policy.json", b"{}"),
        run_id: int | None = None,
        invalid_row: bool = False,
        corrupt_zip: bool = False,
        absolute_output: bool = False,
    ) -> subprocess.CompletedProcess:
        examples = root / "examples"
        examples.mkdir()
        solve = selection == "solve"
        run_id = (45322543914 if solve else 42) if run_id is None else run_id
        name = "cfr-prior" if solve else "fixed-play-policy-inputs"
        archive = root / "fixture.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr(*member)
        digest = sha256(archive)
        (examples / "fixed-play-inputs.json").write_text(
            json.dumps(
                {
                    "input_run_id": run_id,
                    "input_artifact_id": 19,
                    "input_archive_sha256": digest,
                    "policy_manifest_sha256": hashlib.sha256(b"{}").hexdigest(),
                }
            )
        )
        if invalid_row:
            name = "UPPERCASE"
        (examples / "cfr-solve-archives.txt").write_text(f"19 {name} {digest}\n")
        workflow = "generate-cfr-inputs" if solve else "bundle-cfr-inputs"
        (root / "run.json").write_text(
            json.dumps(
                {
                    "path": f".github/workflows/{workflow}.yml",
                    "event": "workflow_dispatch",
                    "head_branch": "main",
                    "head_repository": {"full_name": "o/r"},
                    "run_attempt": 1,
                    "conclusion": "success",
                    **(run_changes or {}),
                }
            )
        )
        (root / "artifact.json").write_text(
            json.dumps(
                {
                    "name": name,
                    "digest": "sha256:" + digest,
                    "expired": False,
                    "workflow_run": {"id": run_id},
                    **(artifact_changes or {}),
                }
            )
        )
        if corrupt_zip:
            with zipfile.ZipFile(archive, "a") as bundle:
                bundle.writestr("changed", b"unexpected")
        stub = root / "gh"
        stub.write_text(
            f"""#!/bin/sh
printf '%s\\n' "$*" >> calls
case "$*" in
  "api repos/o/r/actions/runs/{run_id}") cat run.json ;;
  "api repos/o/r/actions/artifacts/19") cat artifact.json ;;
  "api repos/o/r/actions/artifacts/19/zip") cat fixture.zip ;;
  *) exit 1 ;;
esac
"""
        )
        stub.chmod(0o755)
        output = root / "archive output"
        return subprocess.run(
            ["bash", ROOT / "scripts/prepare_fixed_play_archive.sh", selection],
            cwd=root,
            env={
                **os.environ,
                "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "GITHUB_REPOSITORY": "o/r",
                "GITHUB_OUTPUT": str(output) if absolute_output else output.name,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_accepts_pinned_bundle_and_writes_output_in_callers_directory(self) -> None:
        for absolute in (True, False):
            with self.subTest(
                absolute=absolute
            ), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                result = self.prepare(root, absolute_output=absolute)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue((root / "archive output").is_file())
                self.assertEqual(
                    (root / "archive output").read_text().splitlines(),
                    [
                        "tag=fixed-play-policy-inputs-42",
                        f"checksums={sha256(root / 'archive/SHA256SUMS')}",
                    ],
                )
                self.assertEqual(
                    (root / "archive/fixed-play-policy-inputs.zip").read_bytes(),
                    (root / "fixture.zip").read_bytes(),
                )

    def test_rejects_ineligible_run_or_artifact_before_download(self) -> None:
        run_changes = (
            {"path": ".github/workflows/generate-cfr-inputs.yml"},
            {"event": "push"},
            {"head_branch": "Main"},
            {"head_repository": {"full_name": "other/r"}},
            {"run_attempt": 2},
            {"conclusion": "failure"},
        )
        artifact_changes = (
            {"name": "other-artifact"},
            {"digest": "sha256:" + "0" * 64},
            {"expired": True},
            {"workflow_run": {"id": 43}},
        )
        cases: tuple[tuple[dict, int], ...] = (
            *(({"run_changes": change}, 1) for change in run_changes),
            *(({"artifact_changes": change}, 2) for change in artifact_changes),
            ({"run_id": 0}, 0),
            ({"selection": "solve", "invalid_row": True}, 1),
        )
        for changes, calls in cases:
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                result = self.prepare(root, **changes)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((root / "archive output").exists())
                log = root / "calls"
                self.assertEqual(
                    len(log.read_text().splitlines()) if log.exists() else 0, calls
                )

    def test_rejects_corrupt_zip_or_wrong_pinned_member(self) -> None:
        for changes in (
            {"corrupt_zip": True},
            {"member": ("other.json", b"{}")},
            {"member": ("policy.json", b'{"wrong":true}')},
        ):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                result = self.prepare(root, absolute_output=True, **changes)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                calls = (root / "calls").read_text()
                self.assertTrue("/artifacts/19/zip" in calls, calls)
                self.assertFalse((root / "archive output").exists())
                self.assertFalse((root / "archive/SHA256SUMS").exists())

    def test_rejects_population_against_source_job_digest(self) -> None:
        # Independent digest from the prior job's log (job 138204281821).
        expected = "a956301cc916cfbf147dd14bff12dc0d3cf29b006a29eda2da7460bb178d12bf"
        diagnostic = f"population.json digest mismatch (expected {expected},"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            result = self.prepare(
                root, selection="solve", member=("population.json", b"{}")
            )
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertTrue("cfr-prior.zip: OK" in result.stdout, result.stdout)
            self.assertTrue(diagnostic in result.stderr, result.stderr)
            self.assertFalse((root / "archive output").exists())
            self.assertFalse((root / "archive/SHA256SUMS").exists())
