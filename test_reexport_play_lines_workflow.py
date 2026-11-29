"""Exercise the play lines re-export workflow without GitHub writes."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from artifact_pipeline.export_uncertainty import build_sidecar, encode_json
from artifact_pipeline.play_lines import decode_lines
from test_cfr_inputs_workflow import guard_accepts, load
from test_publish_fixed_play_workflow import PLAY, TOKEN, name

ROOT = Path(__file__).parent
WORKFLOW = ROOT / ".github/workflows/reexport-play-lines.yml"
MANIFEST = Path("examples/fixed-play-release.sha256")
PIN = Path("examples/reexport-play-lines.sha256")
CHECKER = Path("scripts/check_crib_release_assets.sh")
LINES = "expected_play_points.lines.json"
V2_LINES = "expected_play_points.lines-v2.json"
CANDIDATE = Path("candidate") / V2_LINES
APPEND = "Append or verify the version 2 lines asset"
APPROVED = {
    "github.event_name": "workflow_dispatch",
    "github.ref": "refs/heads/main",
    "github.run_attempt": "1",
    "inputs.approval": "publish-lines",
}


def digest_line(path: Path) -> str:
    """Format a checksum for the file's basename."""
    return f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"


class ReexportPlayLinesWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.workflow = load(WORKFLOW)
        self.jobs = self.workflow["jobs"]
        self.steps = {
            job: {name(step): step for step in config["steps"]}
            for job, config in self.jobs.items()
        }
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def run_step(self, job, step_name, stub="", **env):
        step = self.steps[job][step_name]
        shell = self.workflow["defaults"]["run"]["shell"]
        return subprocess.run(
            [shell, "-eo", "pipefail", "-c", stub + step["run"]],
            cwd=self.folder / step.get("working-directory", ""),
            env={**os.environ, "GITHUB_REPOSITORY": "o/r", **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_dispatch_and_write_permissions(self):
        self.assertEqual(set(self.workflow["on"]), {"workflow_dispatch"})
        approval = self.workflow["on"]["workflow_dispatch"]["inputs"]["approval"]
        self.assertEqual(approval["required"], "true")
        self.assertEqual(approval["type"], "string")
        self.assertRegex(approval["description"], "cribbage-trainer#1001")
        self.assertNotIn("default", approval)
        self.assertEqual(
            self.workflow["permissions"], {"contents": "read", "actions": "read"}
        )
        self.assertEqual(self.workflow["defaults"], {"run": {"shell": "bash"}})
        self.assertEqual(self.workflow["concurrency"], load(PLAY)["concurrency"])
        self.assertEqual(self.workflow["concurrency"]["cancel-in-progress"], "false")
        self.assertEqual(set(self.jobs), {"export", "publish"})
        self.assertNotIn("permissions", self.jobs["export"])
        self.assertEqual(
            self.jobs["publish"]["permissions"],
            {"actions": "read", "contents": "write"},
        )
        self.assertEqual(self.jobs["publish"]["needs"], "export")
        self.assertEqual(self.jobs["publish"]["environment"], "play-release")
        self.assertEqual(self.steps["publish"][APPEND]["env"], TOKEN)

    def test_main_and_approval_guards_allow_repeat_attempts(self):
        deviations = {
            "github.event_name": "push",
            "github.ref": "refs/tags/main",
            "inputs.approval": "publish",
        }
        for job, config in self.jobs.items():
            self.assertTrue(guard_accepts(config["if"], APPROVED))
            self.assertTrue(
                guard_accepts(config["if"], {**APPROVED, "github.run_attempt": "2"})
            )
            for key, invalid in deviations.items():
                with self.subTest(job=job, key=key):
                    self.assertFalse(
                        guard_accepts(config["if"], {**APPROVED, key: invalid})
                    )
            self.assertEqual(next(iter(self.steps[job])), "Require main exactly")
            for ref, allowed in (("refs/heads/main", True), ("refs/heads/Main", False)):
                with self.subTest(job=job, ref=ref):
                    result = self.run_step(job, "Require main exactly", GITHUB_REF=ref)
                    self.assertEqual(result.returncode == 0, allowed, result.stderr)

    @unittest.skipUnless(shutil.which("jq"), "jq is required by the release workflow")
    def test_export_requires_a_protected_release_environment(self):
        check = "Require a protected release environment"
        self.assertEqual(self.steps["export"][check]["env"], TOKEN)
        self.assertEqual(self.steps["publish"][check], self.steps["export"][check])
        stub = """
gh() {
    [[ "$*" == 'api repos/o/r/environments/play-release' ]] || return 2
    printf '%s\n' "$RESPONSE"
    return "$API_STATUS"
}
"""
        reviewers = {"type": "required_reviewers", "reviewers": [{}]}
        for bypass, rules, status, allowed in (
            (False, [reviewers], "0", True),
            (True, [reviewers], "0", False),
            (False, [], "0", False),
            (False, [{**reviewers, "reviewers": []}], "0", False),
            (False, [{**reviewers, "type": "wait_timer"}], "0", False),
            (False, [reviewers], "1", False),
        ):
            with self.subTest(bypass=bypass, rules=rules, status=status):
                response = {"can_admins_bypass": bypass, "protection_rules": rules}
                result = self.run_step(
                    "export",
                    check,
                    stub,
                    RESPONSE=json.dumps(response),
                    API_STATUS=status,
                )
                self.assertEqual(result.returncode == 0, allowed, result.stderr)

    def test_steps_stage_the_v2_candidate_by_attempt_and_download_its_id(self):
        self.assertEqual(
            list(self.steps["export"]),
            [
                "Require main exactly",
                "Require a protected release environment",
                "actions/checkout",
                "actions/setup-python",
                "Download the current release",
                "Match the released measurement to the committed digests",
                "Export version 2 without measuring",
                "Stage the version 2 asset",
            ],
        )
        self.assertEqual(
            list(self.steps["publish"]),
            [
                "Require main exactly",
                "Require a protected release environment",
                "actions/checkout",
                "actions/download-artifact",
                APPEND,
            ],
        )
        for job in self.steps.values():
            for step in job.values():
                for key in ("if", "continue-on-error", "shell"):
                    self.assertNotIn(key, step)
        export = self.steps["export"]
        self.assertEqual(
            export["actions/setup-python"]["with"],
            {"python-version-file": ".python-version"},
        )
        stage = export["Stage the version 2 asset"]
        self.assertEqual(stage["id"], "stage")
        self.assertEqual(
            self.jobs["export"]["outputs"],
            {"candidate": "${{ steps.stage.outputs.artifact-id }}"},
        )
        self.assertEqual(
            stage["with"],
            {
                "name": "play-lines-v2-attempt-${{ github.run_attempt }}",
                "path": str(CANDIDATE),
                "if-no-files-found": "error",
            },
        )
        self.assertEqual(
            self.steps["publish"]["actions/download-artifact"]["with"],
            {
                "artifact-ids": "${{ needs.export.outputs.candidate }}",
                "github-token": "${{ github.token }}",
                "run-id": "${{ github.run_id }}",
                "path": "candidate",
            },
        )
        self.assertRegex(
            (ROOT / PIN).read_text(), rf"\A[0-9a-f]{{64}}  {re.escape(V2_LINES)}\n\Z"
        )

    def test_export_checks_the_v1_inputs_and_reports_the_pinned_v2_without_site(self):
        release = self.folder / "release"
        release.mkdir()
        previous = self.folder / "previous"
        metadata = {
            "generation_method": "fixture",
            "joint_policy_converged": False,
            "policy_fingerprint": "frozen",
            "seed": 42,
        }
        means = {"A_2_3_4": {role: {"mu": 0.0} for role in ("Pone", "Dealer")}}
        opening = {"0": {"n": 2, "mean": 0.0, "moment_2": 0.0, "responses": {"0": 2}}}
        full = {
            "__metadata__": metadata,
            "A_2_3_4": {
                role: {"mu": 0.0, "se": 0.0, "n": 2, "opening": opening}
                for role in ("Pone", "Dealer")
            },
        }
        files = {
            "expected_play_points.json": encode_json(full),
            "expected_play_points.client.json": encode_json(means),
            "expected_play_points.uncertainty.json": encode_json(
                build_sidecar("play", encode_json(full), encode_json(means))
            ),
            LINES: b"previous",
        }
        for filename, data in files.items():
            (release / filename).write_bytes(data)
        (self.folder / MANIFEST.parent).mkdir()
        (self.folder / MANIFEST).write_text(
            "".join(digest_line(release / filename) for filename in files)
        )
        download = "Download the current release"
        self.assertEqual(self.steps["export"][download].get("env"), TOKEN)
        (release / V2_LINES).write_bytes(b"staged or published v2")
        download_stub = """
gh() {
    expected='release download expected-play-points --repo o/r --dir previous '
    expected+='--pattern expected_play_points.json --pattern expected_play_points.client.json '
    expected+='--pattern expected_play_points.lines.json --pattern expected_play_points.uncertainty.json '
    [[ "$(printf '%q ' "$@")" == "$expected" ]] || return 2
    mkdir previous
    for file in "${9}" "${11}" "${13}" "${15}"; do cp "release/$file" previous; done
}
"""
        result = self.run_step("export", download, download_stub)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((previous / V2_LINES).exists())
        check = "Match the released measurement to the committed digests"
        self.assertEqual(self.run_step("export", check).returncode, 0)
        (previous / LINES).write_bytes(b"wrong v1")
        self.assertNotEqual(self.run_step("export", check).returncode, 0)
        (previous / LINES).write_bytes(files[LINES])

        summary = self.folder / "summary"
        step_name = "Export version 2 without measuring"
        # Run the workflow as written and fail if it tries to enable site-packages.
        shim = 'python() { [[ "$1" == -S ]] || return 2; "$TEST_PYTHON" "$@"; }\n'
        (self.folder / PIN).write_text(f"{'0' * 64}  {V2_LINES}\n")
        env = {
            "TEST_PYTHON": sys.executable,
            "PYTHONPATH": str(ROOT),
            "GITHUB_STEP_SUMMARY": str(summary),
        }
        result = self.run_step("export", step_name, shim, **env)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(summary.exists())
        candidate = self.folder / CANDIDATE
        self.assertTrue(candidate.is_file(), result.stderr)
        document = decode_lines(
            candidate.read_bytes(), files["expected_play_points.client.json"]
        )
        self.assertEqual(
            document["entries"], [[[[0, 2, 0.0, 0.0]], [[0, 2, 0.0, 0.0, [[0, 2]]]]]]
        )
        checksum = digest_line(candidate)
        (self.folder / PIN).write_text(checksum)
        candidate.unlink()
        candidate.parent.rmdir()
        result = self.run_step("export", step_name, shim, **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(digest_line(candidate), checksum)
        for message in (result.stdout, summary.read_text()):
            self.assertEqual(
                message.splitlines()[-1],
                f"Opening lines v2 SHA-256 {checksum.split()[0]}",
            )

    @unittest.skipUnless(shutil.which("jq"), "jq is required by the release workflow")
    def test_publish_recovers_without_mutating_uploaded_assets(self):
        for path in (MANIFEST, CHECKER):
            (self.folder / path.parent).mkdir(exist_ok=True)
            shutil.copyfile(ROOT / path, self.folder / path)
        assets = [
            {
                "id": index,
                "digest": f"sha256:{digest}",
                "name": filename,
                "state": "uploaded",
            }
            for index, (digest, filename) in enumerate(
                (line.split() for line in (ROOT / MANIFEST).read_text().splitlines()), 1
            )
        ]
        candidate = self.folder / CANDIDATE
        candidate.parent.mkdir()
        candidate.write_bytes(b"v2")
        checksum = digest_line(candidate)
        (self.folder / PIN).write_text(checksum)
        uploaded = {
            "id": 7,
            "name": V2_LINES,
            "state": "uploaded",
            "size": 2,
            "digest": f"sha256:{checksum.split()[0]}",
        }
        starter = {**uploaded, "id": 6, "digest": None, "state": "starter", "size": 0}
        conflict = {**uploaded, "digest": "sha256:other"}
        stale = [{**assets[0], "digest": "sha256:other"}, *assets[1:]]
        fake = """
gh() {
    if [[ "$*" == 'api repos/o/r/releases/tags/expected-play-points' ]]; then
        [[ "$FAULT" != preflight ]] || return 1
        [[ "$FAULT" != verification || ! -f posted ]] || return 1
        cat release.json
    elif [[ "$*" == 'api repos/o/r/releases/assets/6' ]]; then
        if [[ "$FAULT" == starter_changed ]]; then
            jq '.assets[-1].id = 6' conflict.json > release.json
        fi
        jq '.assets[-1]' release.json
    elif [[ "$*" == 'api --method DELETE repos/o/r/releases/assets/6' ]]; then
        echo DELETE >> writes
        [[ "$FAULT" != cleanup_rejected ]] || return 1
        jq '.assets |= map(select(.id != 6))' release.json > next.json
        mv next.json release.json
        [[ "$FAULT" != cleanup_ack ]]
    else
        echo forbidden >> writes
        return 2
    fi
}
curl() {
    echo POST >> writes
    [[ "$*" == *'@candidate/expected_play_points.lines-v2.json https://uploads.github.com/repos/o/r/releases/5/assets?name=expected_play_points.lines-v2.json' ]] || return 2
    if [[ "$FAULT" == rejected ]]; then return 1; fi
    if [[ "$FAULT" == lost_upload ]]; then kill -KILL "$$"; fi
    if [[ "$FAULT" == starter ]]; then cp starter.json release.json; return 1; fi
    if [[ "$FAULT" == race ]]; then cp conflict.json release.json; return 1; fi
    if [[ "$FAULT" == sibling ]]; then
        cp stale.json release.json
    elif [[ "$FAULT" != missing ]]; then
        cp published.json release.json
    fi
    touch posted
    [[ "$FAULT" != upload_ack ]] || return 1
    if [[ "$FAULT" == interrupted ]]; then kill -KILL "$$"; fi
}
"""

        def save(path, inventory):
            (self.folder / path).write_text(json.dumps({"id": 5, "assets": inventory}))

        for label, initial, fault, writes, valid, retry, retry_writes in (
            ("missing", assets, "", "POST", True, True, ""),
            ("uploaded", [*assets, uploaded], "", "", True, True, ""),
            ("starter", [*assets, starter], "", "DELETE POST", True, True, ""),
            ("rejected", assets, "rejected", "POST", False, True, "POST"),
            ("interrupted upload", assets, "lost_upload", "POST", False, True, "POST"),
            ("502", assets, "starter", "POST", False, True, "DELETE POST"),
            ("preflight unavailable", assets, "preflight", "", False, True, "POST"),
            (
                "cleanup refused",
                [*assets, starter],
                "cleanup_rejected",
                "DELETE",
                False,
                True,
                "DELETE POST",
            ),
            (
                "cleanup acknowledgement",
                [*assets, starter],
                "cleanup_ack",
                "DELETE",
                False,
                True,
                "POST",
            ),
            ("upload acknowledgement", assets, "upload_ack", "POST", False, True, ""),
            (
                "interrupted after upload",
                assets,
                "interrupted",
                "POST",
                False,
                True,
                "",
            ),
            (
                "verification unavailable",
                assets,
                "verification",
                "POST",
                False,
                True,
                "",
            ),
            (
                "upload missing on verification",
                assets,
                "missing",
                "POST",
                False,
                True,
                "POST",
            ),
            ("concurrent v2", assets, "race", "POST", False, False, ""),
            (
                "starter changed before cleanup",
                [*assets, starter],
                "starter_changed",
                "",
                False,
                False,
                "",
            ),
            ("sibling changed", assets, "sibling", "POST", False, False, ""),
            ("stale", stale, "", "", False, False, ""),
            ("conflict", [*assets, conflict], "", "", False, False, ""),
            (
                "nonempty starter",
                [*assets, {**starter, "size": 1}],
                "",
                "",
                False,
                False,
                "",
            ),
            (
                "unrelated starter",
                [*assets, {**starter, "name": "other"}],
                "",
                "",
                False,
                False,
                "",
            ),
            ("stale with starter", [*stale, starter], "", "", False, False, ""),
            ("tampered", assets, "", "", False, True, "POST"),
        ):
            with self.subTest(label=label):
                expected_originals = (
                    stale if fault == "sibling" else initial[: len(assets)]
                )
                for path, inventory in (
                    ("release.json", initial),
                    ("published.json", [*assets, uploaded]),
                    ("starter.json", [*assets, starter]),
                    ("conflict.json", [*assets, conflict]),
                    ("stale.json", [*stale, uploaded]),
                ):
                    save(path, inventory)
                candidate.write_bytes(b"bad" if label == "tampered" else b"v2")
                for attempt_fault, expected, operations in (
                    (fault, valid, writes),
                    ("", retry, retry_writes),
                ):
                    log = self.folder / "writes"
                    log.write_text("")
                    (self.folder / "posted").unlink(missing_ok=True)
                    result = self.run_step(
                        "publish",
                        APPEND,
                        fake,
                        GH_TOKEN="fake",
                        FAULT=attempt_fault,
                    )
                    self.assertEqual(result.returncode == 0, expected, result.stderr)
                    self.assertEqual(log.read_text().split(), operations.split())
                    release = json.loads((self.folder / "release.json").read_text())
                    self.assertEqual(
                        release["assets"][: len(assets)], expected_originals
                    )
                    candidate.write_bytes(b"v2")
