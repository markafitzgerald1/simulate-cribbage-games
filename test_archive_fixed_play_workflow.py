"""Exercise archive gates locally with an offline GitHub stub."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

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


class ArchiveFixedPlayWorkflowTest(unittest.TestCase):
    def test_only_a_reviewed_manual_first_attempt_can_publish(self) -> None:
        workflow = load(WORKFLOW)
        self.assertEqual(set(workflow["on"]), {"workflow_dispatch"})
        self.assertEqual(
            workflow["permissions"], {"actions": "read", "contents": "read"}
        )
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
        for job in (verify, publish):
            self.assertTrue(guard_accepts(job["if"], APPROVED))
            for key, value in zip(APPROVED, ("push", "feature", "2", "no", "bundle")):
                self.assertFalse(
                    guard_accepts(job["if"], {**APPROVED, key: value}), key
                )
            for branch, allowed in (("main", True), ("Main", False)):
                result = subprocess.run(
                    ["bash", "-e", "-c", job["steps"][0]["run"]],
                    env={
                        "GITHUB_REF": f"refs/heads/{branch}",
                        "ARCHIVE": "solve",
                        "APPROVAL": "solve",
                    },
                    check=False,
                )
                self.assertEqual(result.returncode == 0, allowed)

    @unittest.skipUnless(
        shutil.which("jq") and shutil.which("sha256sum"), "needs jq and sha256sum"
    )
    def test_writer_rejects_corruption_collision_and_bad_draft(self) -> None:
        step = load(WORKFLOW)["jobs"]["publish"]["steps"][-1]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "archive"
            archive.mkdir()
            (root / "scripts").symlink_to(ROOT / "scripts")
            asset = archive / "cfr-inputs.zip"
            asset.write_bytes(b"fixture")
            digest = hashlib.sha256(asset.read_bytes()).hexdigest()
            (archive / "ZIP-SHA256SUMS").write_text(f"{digest}  {asset.name}\n")
            (archive / "provenance.md").write_text("Fixture provenance.\n")
            checksums = archive / "SHA256SUMS"
            checksums.write_text(
                "".join(
                    f"{hashlib.sha256((archive / name).read_bytes()).hexdigest()}  {name}\n"
                    for name in ("ZIP-SHA256SUMS", "provenance.md")
                )
            )
            (archive / "response.json").write_text(
                json.dumps(
                    {
                        "tag_name": "test",
                        "draft": False,
                        "prerelease": True,
                        "assets": [
                            {
                                "name": asset.name,
                                "state": "uploaded",
                                "digest": f"sha256:{digest}",
                            }
                        ],
                    }
                )
            )
            stub = root / "gh"
            stub.write_text(
                """#!/bin/sh
case "$*" in
  "api repos/o/r/git/matching-refs/tags/test") echo '[]' ;;
  "api --paginate --slurp repos/o/r/releases")
    if [ -f created ] || [ "$MODE" = collision ]; then
      echo '[[{"tag_name":"test","draft":true,"id":3}]]'
    else
      echo '[[]]'
    fi ;;
  "release create test cfr-inputs.zip "*)
    touch created ;;
  "api repos/o/r/releases/3")
    if [ "$MODE" = bad-draft ]; then echo '{"assets":[]}'; else cat response.json; fi ;;
  "api --method PATCH repos/o/r/releases/3 -F draft=false -f make_latest=false")
    touch published
    cat response.json ;;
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
                "CHECKSUMS": hashlib.sha256(checksums.read_bytes()).hexdigest(),
            }
            created = archive / "created"
            published = archive / "published"
            for mode in ("corruption", "collision", "bad-draft", "valid"):
                with self.subTest(mode=mode):
                    asset.write_bytes(
                        b"changed" if mode == "corruption" else b"fixture"
                    )
                    result = subprocess.run(
                        ["bash", "-eo", "pipefail", "-c", step["run"]],
                        cwd=archive,
                        env={**env, "MODE": mode},
                        capture_output=True,
                        check=False,
                    )
                    self.assertEqual(
                        result.returncode == 0, mode == "valid", result.stderr
                    )
                    self.assertEqual(created.exists(), mode in ("bad-draft", "valid"))
                    self.assertEqual(published.exists(), mode == "valid")
                    created.unlink(missing_ok=True)
