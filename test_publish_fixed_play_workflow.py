"""Guard the manual fixed-policy publication workflow without dispatching it."""

# cspell:ignore fromjson
from contextlib import chdir
from copy import deepcopy
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from artifact_pipeline.export_uncertainty import build_sidecar
from artifact_pipeline.play_lines import build_lines, decode_lines
from artifact_pipeline.promotion_gate import release_summary
from artifact_pipeline.test_play_lines import measured_fixture
from scripts.publish_release_bundle import main as publish_main
from test_cfr_inputs_workflow import guard_accepts, load
from test_publish_release_bundle import TOKEN as API_TOKEN, TRANSPORT, OfflineAPI

ROOT = Path(__file__).parent
WORKFLOW = ROOT / ".github/workflows/publish-fixed-play.yml"
MEASURE = ROOT / ".github/workflows/measure-fixed-play.yml"
PLAY = ROOT / ".github/workflows/generate-play-artifact.yml"
BACKFILL = ROOT / ".github/workflows/export-uncertainty.yml"
DIGESTS = ROOT / "examples/fixed-play-release.sha256"
NOTES = ROOT / "examples/fixed-play-release.md"
ENVIRONMENT = "play-release"
TOKEN = {"GH_TOKEN": "${{ github.token }}"}
ASSETS = [
    "expected_play_points.client.json",
    "expected_play_points.json",
    "expected_play_points.lines-v2.json",
    "expected_play_points.lines.json",
    "expected_play_points.uncertainty.json",
]
APPROVED = {
    "github.event_name": "workflow_dispatch",
    "github.ref": "refs/heads/main",
    "github.run_attempt": "1",
    "inputs.approval": "publish",
}
# Every step of both jobs that runs a script, in order. Exact text, because a
# parsed match misses a dropped flag, a pipe that hides a failure, or a check
# that only echoes.
VERIFY = {
    "Require main exactly": '[[ "$GITHUB_REF" == "refs/heads/main" ]]',
    "Require a protected release environment": (
        'gh api "repos/$GITHUB_REPOSITORY/environments/play-release" |\n'
        "  jq -e '.can_admins_bypass == false\n"
        '    and any(.protection_rules[]; .type == "required_reviewers"'
        " and (.reviewers | length) > 0)'\n"
    ),
    "Check the measurement run": (
        'gh api "repos/$GITHUB_REPOSITORY/actions/runs/$MEASUREMENT_RUN" |\n'
        '  jq -e \'.path == ".github/workflows/measure-fixed-play.yml"'
        ' and .event == "workflow_dispatch"\n'
        '    and .head_branch == "main" and .run_attempt == 1'
        ' and .conclusion == "success"\'\n'
    ),
    "Install pinned dependencies": "python -m pip install -r requirements.txt",
    # Derived here from the measured full table, before anything is checked, so
    # that a copy inside a later run's artifact is never the one published.
    "Derive the v2 opening lines": (
        "rm -f candidate/expected_play_points.lines-v2.json\n"
        "python -S -m artifact_pipeline.play_lines \\\n"
        "  --full candidate/expected_play_points.json \\\n"
        "  --means candidate/expected_play_points.client.json \\\n"
        "  --sidecar candidate/expected_play_points.uncertainty.json \\\n"
        "  --output candidate/expected_play_points.lines-v2.json\n"
    ),
    "Match the download to the committed digests": (
        "sha256sum --check --strict ../examples/fixed-play-release.sha256"
    ),
    "Verify the table and its companions": (
        'pin="$(jq -er .policy_manifest_sha256 examples/fixed-play-inputs.json)"\n'
        "for lines in lines lines-v2; do\n"
        "  python -m scripts.verify_fixed_play_bundle \\\n"
        '    --policy-manifest-sha256 "$pin" --release-samples 13000 \\\n'
        "    --full candidate/expected_play_points.json \\\n"
        "    --means candidate/expected_play_points.client.json \\\n"
        "    --sidecar candidate/expected_play_points.uncertainty.json \\\n"
        '    --lines "candidate/expected_play_points.$lines.json"\n'
        "done\n"
    ),
    "Require the notes to quote the measured gate result": None,
}
PUBLISH = {
    "Match the download to the committed digests": VERIFY[
        "Match the download to the committed digests"
    ],
    "Publish the play snapshot": (
        'commit="$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$MEASUREMENT_RUN"'
        ' --jq .head_sha)"\n'
        "python -I scripts/publish_release_bundle.py expected-play-points \\\n"
        "  examples/fixed-play-release.md \\\n"
        "  candidate/expected_play_points.json \\\n"
        "  candidate/expected_play_points.client.json \\\n"
        "  candidate/expected_play_points.uncertainty.json \\\n"
        "  candidate/expected_play_points.lines.json \\\n"
        "  candidate/expected_play_points.lines-v2.json \\\n"
        '  --commit "$commit" \\\n'
        "  --bind expected_play_points.uncertainty.json source_full_sha256"
        " expected_play_points.json \\\n"
        "  --bind expected_play_points.uncertainty.json means_sha256"
        " expected_play_points.client.json \\\n"
        "  --bind expected_play_points.lines.json means_sha256"
        " expected_play_points.client.json \\\n"
        "  --bind expected_play_points.lines-v2.json means_sha256"
        " expected_play_points.client.json\n"
    ),
    "Verify the published snapshot": (
        'body="$(gh api "repos/$GITHUB_REPOSITORY/releases/tags/'
        'expected-play-points-current" --jq .body)"\n'
        "jq '{assets: [.assets | to_entries[]"
        ' | {name: .key, digest: .value, state: "uploaded"}]}\' <<< "$body" |\n'
        "  bash scripts/check_crib_release_assets.sh"
        " examples/fixed-play-release.sha256\n"
        'tag="$(jq -er .tag <<< "$body")"\n'
        'gh api "repos/$GITHUB_REPOSITORY/releases/tags/$tag" |\n'
        "  bash scripts/check_crib_release_assets.sh"
        " examples/fixed-play-release.sha256\n"
    ),
}
WITH_TOKEN = {
    "Require a protected release environment",
    "Check the measurement run",
    "Publish the play snapshot",
    "Verify the published snapshot",
}


def name(step: dict) -> str:
    return step.get("name", step.get("uses", "").partition("@")[0])


class PublishFixedPlayWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.workflow = load(WORKFLOW)
        self.jobs = self.workflow["jobs"]
        self.verify = {name(step): step for step in self.jobs["verify"]["steps"]}
        self.publish = {name(step): step for step in self.jobs["publish"]["steps"]}
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def run_step(self, step: dict, cwd: Path, **env: str) -> int:
        """Run a step's script as the job would."""
        result = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", step["run"]],
            cwd=cwd,
            env={**os.environ, "GITHUB_REPOSITORY": "o/r", **env},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return result.returncode

    def run_with_api(self, step: dict, response: object) -> int:
        """Run a step against a `gh` that prints one API response."""
        (self.folder / "response.json").write_text(json.dumps(response))
        stub = self.folder / "gh"
        stub.write_text('#!/bin/sh\ncat "$(dirname "$0")/response.json"\n')
        stub.chmod(0o755)
        path = f"{self.folder}{os.pathsep}{os.environ['PATH']}"
        return self.run_step(step, ROOT, PATH=path, MEASUREMENT_RUN="1")

    def test_manual_dispatch_only_and_one_job_can_write(self) -> None:
        # Catches another trigger, an optional confirmation, a write token on
        # the job that runs project code, or publishing without the reviewer.
        self.assertEqual(set(self.workflow["on"]), {"workflow_dispatch"})
        inputs = self.workflow["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual(set(inputs), {"approval"})
        self.assertEqual(inputs["approval"]["required"], "true")
        self.assertNotIn("default", inputs["approval"])
        self.assertEqual(
            self.workflow["permissions"], {"contents": "read", "actions": "read"}
        )
        self.assertEqual(list(self.jobs), ["verify", "publish"])
        for key in ("permissions", "environment", "env", "defaults", "outputs"):
            self.assertNotIn(key, self.jobs["verify"])
        self.assertEqual(
            self.jobs["publish"]["permissions"],
            {"actions": "read", "contents": "write"},
        )
        self.assertEqual(self.jobs["publish"]["environment"], ENVIRONMENT)
        self.assertEqual(self.jobs["publish"]["needs"], "verify")
        self.assertEqual(self.workflow["defaults"], {"run": {"shell": "bash"}})

    def test_every_writer_of_the_release_waits_for_the_reviewer(self) -> None:
        # Catches a job that can write the release without the environment.
        for path, job in ((PLAY, "release-artifact"), (BACKFILL, "export")):
            self.assertEqual(load(path)["jobs"][job]["environment"], ENVIRONMENT)

    def test_publication_shares_the_release_writer_lock(self) -> None:
        # Catches a group that no longer excludes generate-play-artifact.yml, and
        # one held by a job, which would leave the wait for approval unlocked.
        self.assertEqual(self.workflow["concurrency"], load(PLAY)["concurrency"])
        self.assertEqual(self.workflow["concurrency"]["cancel-in-progress"], "false")

    def test_both_jobs_require_the_approved_first_attempt_on_main(self) -> None:
        # Catches a guard that drops one condition in either job: a re-run of
        # the publish job alone does not repeat the verify job.
        deviations = {
            "github.event_name": "push",
            "github.ref": "refs/heads/feature",
            "github.run_attempt": "2",
            "inputs.approval": "measure",
        }
        for job in self.jobs.values():
            self.assertTrue(guard_accepts(job["if"], APPROVED))
            for key, value in deviations.items():
                with self.subTest(key=key):
                    self.assertFalse(guard_accepts(job["if"], {**APPROVED, key: value}))

    def test_steps_run_in_order_with_exactly_these_scripts(self) -> None:
        # Catches a check dropped, weakened, reordered after the publication,
        # or allowed to fail, and a script or action added to either job.
        order = {
            "verify": [
                *list(VERIFY)[:3],
                "actions/checkout",
                "actions/setup-python",
                "Install pinned dependencies",
                "Download the measured table",
                *list(VERIFY)[4:],
                "Preserve the derived lines",
            ],
            "publish": [
                "actions/checkout",
                "actions/setup-python",
                "Download the measured table",
                "Download the derived lines",
                "Match the download to the committed digests",
                "Publish the play snapshot",
                "Verify the published snapshot",
            ],
        }
        for job, scripts in (("verify", VERIFY), ("publish", PUBLISH)):
            steps = self.jobs[job]["steps"]
            self.assertEqual([name(step) for step in steps], order[job])
            for step in steps:
                for key in ("if", "continue-on-error", "shell"):
                    self.assertNotIn(key, step)
                expected = TOKEN if name(step) in WITH_TOKEN else None
                self.assertEqual(step.get("env"), expected, name(step))
                if "run" in step and scripts[name(step)] is not None:
                    self.assertEqual(step["run"], scripts[name(step)])

    def test_the_bytes_published_are_the_committed_digests(self) -> None:
        # Catches a pin that omits an asset, a download from another run or
        # artifact, a changed or missing file accepted, or other files attached.
        lines = DIGESTS.read_text(encoding="utf-8").splitlines()
        self.assertEqual([line[66:] for line in lines], ASSETS)
        for line in lines:
            self.assertRegex(line, r"\A[0-9a-f]{64}  \S+\Z")
        uploads = [
            step["with"]["name"]
            for step in load(MEASURE)["jobs"]["measure"]["steps"]
            if step.get("uses", "").startswith("actions/upload-artifact")
        ]
        for steps in (self.verify, self.publish):
            download = steps["Download the measured table"]["with"]
            self.assertEqual(
                download,
                {
                    "name": uploads[0],
                    "path": "candidate",
                    "github-token": "${{ github.token }}",
                    "run-id": "${{ env.MEASUREMENT_RUN }}",
                },
            )
            check = steps["Match the download to the committed digests"]
            self.assertEqual(check["working-directory"], "candidate")
        keep = self.verify["Preserve the derived lines"]["with"]
        self.assertEqual(
            keep,
            {
                "name": "expected-play-points-lines-v2",
                "path": "candidate/expected_play_points.lines-v2.json",
                "if-no-files-found": "error",
            },
        )
        self.assertEqual(
            self.publish["Download the derived lines"]["with"],
            {"name": keep["name"], "path": "candidate"},
        )

    def test_no_job_writes_a_release_except_through_the_publisher(self) -> None:
        # Catches a return to replacing assets in place, which can strand the
        # app's inputs part way through.
        for job in self.jobs.values():
            for step in job["steps"]:
                self.assertNotIn("action-gh-release", step.get("uses", ""))
                self.assertNotRegex(
                    step.get("run", ""), r"gh release (upload|edit|create|delete)"
                )

    def test_the_derived_lines_come_from_the_measured_table(self) -> None:
        # Catches a derivation that keeps a downloaded v2 file, writes v1 under
        # the v2 name, or reads something other than the downloaded pair.
        full, means, _lines = measured_fixture(self)
        candidate = self.folder / "candidate"
        candidate.mkdir()
        full_bytes = json.dumps(full).encode()
        (candidate / "expected_play_points.json").write_bytes(full_bytes)
        (candidate / "expected_play_points.client.json").write_bytes(means)
        (candidate / "expected_play_points.uncertainty.json").write_text(
            json.dumps(build_sidecar("play", full_bytes, means))
        )
        output = candidate / "expected_play_points.lines-v2.json"
        output.write_text("a copy inside a later run's artifact")
        (self.folder / "python").symlink_to(sys.executable)
        step = self.verify["Derive the v2 opening lines"]
        env = {
            "PATH": f"{self.folder}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(ROOT),
        }
        self.assertEqual(self.run_step(step, self.folder, **env), 0)
        self.assertEqual(
            decode_lines(output.read_bytes(), means, version=2),
            build_lines(full, means, version=2),
        )

    def publisher_arguments(self) -> list[str]:
        """Run the publish step's script and record the publisher's arguments."""
        bin_folder = self.folder / "bin"
        bin_folder.mkdir()
        (bin_folder / "gh").write_text(
            "#!/bin/sh\n"
            '[ "$*" = "api repos/o/r/actions/runs/1 --jq .head_sha" ] || exit 1\n'
            f"echo {'a' * 40}\n"
        )
        (bin_folder / "python").write_text(
            f'#!/bin/sh\nprintf "%s\\n" "$@" > "{self.folder}/argv"\n'
        )
        for stub in bin_folder.iterdir():
            stub.chmod(0o755)
        path = f"{bin_folder}{os.pathsep}{os.environ['PATH']}"
        step = self.publish["Publish the play snapshot"]
        self.assertEqual(
            self.run_step(step, self.folder, PATH=path, MEASUREMENT_RUN="1"), 0
        )
        argv = (self.folder / "argv").read_text().splitlines()
        self.assertEqual(argv[:2], ["-I", "scripts/publish_release_bundle.py"])
        return argv[1:]

    def write_candidate(self, data: bytes) -> None:
        """A paired five-file set under the names the workflow publishes."""
        (self.folder / "candidate").mkdir(exist_ok=True)
        (self.folder / "examples").mkdir(exist_ok=True)
        (self.folder / "examples/fixed-play-release.md").write_text("Notes.\n")
        means = hashlib.sha256(data).hexdigest()
        full = b"full:" + data
        paired = json.dumps({"means_sha256": means})
        sidecar = {"source_full_sha256": hashlib.sha256(full).hexdigest()}
        contents = {
            "expected_play_points.json": full,
            "expected_play_points.client.json": data,
            "expected_play_points.uncertainty.json": json.dumps(
                {**sidecar, "means_sha256": means}
            ).encode(),
            "expected_play_points.lines.json": paired.encode(),
            "expected_play_points.lines-v2.json": paired.encode(),
        }
        for asset, content in contents.items():
            (self.folder / "candidate" / asset).write_bytes(content)

    def run_publisher(self, api: OfflineAPI, argv: list[str]) -> None:
        env = {"GITHUB_REPOSITORY": "local/test", "GH_TOKEN": API_TOKEN}
        with (
            chdir(self.folder),
            patch.dict("os.environ", env),
            patch("sys.argv", argv),
            patch("sys.stdout", StringIO()),
            patch(TRANSPORT, side_effect=api.open),
        ):
            publish_main()

    def selected(self, api: OfflineAPI) -> dict[str, str] | None:
        """The pointer's inventory, required to be complete and published."""
        pointer = api.releases.get("expected-play-points-current")
        if pointer is None:
            return None
        manifest = json.loads(pointer["body"])
        snapshot = api.releases[manifest["tag"]]
        self.assertFalse(snapshot["draft"])
        self.assertEqual(sorted(manifest["assets"]), ASSETS)
        self.assertEqual(
            {a["name"]: a["digest"] for a in snapshot["assets"]}, manifest["assets"]
        )
        return manifest["assets"]

    def test_a_partial_publication_is_never_selected(self) -> None:
        # Catches a file dropped from the set, or the pointer advanced before
        # the whole set is published, at any write, lost before or after it.
        argv = self.publisher_arguments()
        for first in (True, False):
            old = OfflineAPI()
            if not first:
                self.write_candidate(b"old")
                self.run_publisher(old, argv)
            previous = self.selected(old)
            old.calls.clear()
            self.write_candidate(b"new")
            clean = deepcopy(old)
            self.run_publisher(clean, argv)
            expected = self.selected(clean)
            writes = [n for n, method in enumerate(clean.calls, 1) if method != "GET"]
            # The draft, five uploads, publishing it and setting the pointer.
            self.assertEqual(len(writes), 8)
            for count in writes:
                for after in (False, True):
                    with self.subTest(first=first, count=count, after=after):
                        api = deepcopy(old)
                        api.fault = (count, after)
                        with self.assertRaises((HTTPError, KeyboardInterrupt)):
                            self.run_publisher(api, argv)
                        self.assertTrue(self.selected(api) in (previous, expected))
                        api.fault = (0, False)
                        self.run_publisher(api, argv)
                        self.assertEqual(self.selected(api), expected)

    def test_a_mismatched_or_missing_lines_file_publishes_nothing(self) -> None:
        # Catches a lines file published without its means binding.
        argv = self.publisher_arguments()
        for asset in ("lines.json", "lines-v2.json"):
            for content in ('{"means_sha256": "wrong"}', None):
                with self.subTest(asset=asset, content=content):
                    self.write_candidate(b"new")
                    path = self.folder / f"candidate/expected_play_points.{asset}"
                    if content is None:
                        path.unlink()
                    else:
                        path.write_text(content)
                    api = OfflineAPI()
                    with self.assertRaises((ValueError, FileNotFoundError)):
                        self.run_publisher(api, argv)
                    self.assertEqual(api.calls, [])

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_the_published_snapshot_must_hold_every_pinned_file(self) -> None:
        # Catches a final check that accepts a snapshot short of a file or with
        # other bytes.
        step = self.publish["Verify the published snapshot"]
        assets = [
            {"name": line[66:], "digest": f"sha256:{line[:64]}", "state": "uploaded"}
            for line in DIGESTS.read_text(encoding="utf-8").splitlines()
        ]
        pinned = {asset["name"]: asset["digest"] for asset in assets}

        def point(inventory: dict) -> None:
            body = json.dumps({"tag": "snapshot-1", "assets": inventory})
            (self.folder / "pointer.json").write_text(json.dumps({"body": body}))

        point(pinned)
        # Answers only the pointer and the snapshot it names, applying --jq as
        # gh does, so a wrong lookup fails.
        stub = self.folder / "gh"
        stub.write_text(
            "#!/bin/sh\n"
            'here="$(dirname "$0")"\n'
            'case "$*" in\n'
            '  "api repos/o/r/releases/tags/expected-play-points-current --jq "*)\n'
            '    jq -r "$4" "$here/pointer.json" ;;\n'
            '  "api repos/o/r/releases/tags/snapshot-1") cat "$here/response.json" ;;\n'
            "  *) exit 1 ;;\n"
            "esac\n"
        )
        stub.chmod(0o755)
        path = f"{self.folder}{os.pathsep}{os.environ['PATH']}"

        def run(found: list) -> int:
            (self.folder / "response.json").write_text(json.dumps({"assets": found}))
            return self.run_step(step, ROOT, PATH=path)

        self.assertEqual(run(assets), 0)
        changed = [{**assets[0], "digest": "sha256:" + "0" * 64}, *assets[1:]]
        for found in (assets[:-1], changed, [*assets, assets[0]]):
            self.assertNotEqual(run(found), 0)
        # A lookup that prints the right snapshot and then fails.
        working = stub.read_text()
        stub.write_text(
            working.replace(
                '"$here/response.json" ;;', '"$here/response.json"; exit 1 ;;'
            )
        )
        self.assertNotEqual(run(assets), 0)
        stub.write_text(working)
        for inventory in ({}, dict(list(pinned.items())[:-1])):
            point(inventory)
            self.assertNotEqual(run(assets), 0)

    @unittest.skipUnless(shutil.which("sha256sum"), "needs sha256sum")
    def test_the_digest_step_rejects_a_changed_or_missing_file(self) -> None:
        # Catches a check that reads the wrong folder or ignores a mismatch.
        (self.folder / "examples").mkdir()
        candidate = self.folder / "candidate"
        candidate.mkdir()
        rows = []
        for asset in ASSETS:
            (candidate / asset).write_text(asset)
            rows.append(f"{hashlib.sha256(asset.encode()).hexdigest()}  {asset}\n")
        (self.folder / "examples" / DIGESTS.name).write_text("".join(rows))
        step = self.verify["Match the download to the committed digests"]
        self.assertEqual(self.run_step(step, candidate), 0)
        (candidate / ASSETS[0]).write_text("changed")
        self.assertNotEqual(self.run_step(step, candidate), 0)
        (candidate / ASSETS[0]).unlink()
        self.assertNotEqual(self.run_step(step, candidate), 0)

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_publication_waits_for_an_environment_with_a_reviewer(self) -> None:
        # Catches an environment accepted with no reviewer, or whose reviewer
        # an administrator may bypass: Actions would let the publish job pass
        # through without approval.
        step = self.verify["Require a protected release environment"]
        self.assertTrue(f"environments/{ENVIRONMENT}" in step["run"])
        branch = {"type": "branch_policy"}
        reviewed = {"type": "required_reviewers", "reviewers": [{"type": "User"}]}
        empty = {"type": "required_reviewers", "reviewers": []}
        for bypass, rules, accepted in (
            (False, [branch, reviewed], True),
            (True, [branch, reviewed], False),
            (None, [branch, reviewed], False),
            (False, [], False),
            (False, [branch], False),
            (False, [empty], False),
        ):
            with self.subTest(bypass=bypass, rules=rules):
                response = {"can_admins_bypass": bypass, "protection_rules": rules}
                code = self.run_with_api(step, response)
                self.assertEqual(code == 0, accepted)
        self.assertNotEqual(self.run_with_api(step, {"message": "Not Found"}), 0)

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_the_source_must_be_a_successful_measurement_on_main(self) -> None:
        # Catches another workflow, a branch, a re-run or a failed run.
        step = self.verify["Check the measurement run"]
        run = {
            "path": ".github/workflows/measure-fixed-play.yml",
            "event": "workflow_dispatch",
            "head_branch": "main",
            "run_attempt": 1,
            "conclusion": "success",
        }
        self.assertEqual(self.run_with_api(step, run), 0)
        deviations = {
            "path": ".github/workflows/generate-play-artifact.yml",
            "event": "push",
            "head_branch": "feature",
            "run_attempt": 2,
            "conclusion": "failure",
        }
        for key, value in deviations.items():
            with self.subTest(key=key):
                self.assertNotEqual(self.run_with_api(step, {**run, key: value}), 0)

    def test_the_notes_name_the_run_and_quote_its_gate(self) -> None:
        # Catches notes left from another run, or a gate result they misstate.
        run = self.workflow["env"]["MEASUREMENT_RUN"]
        self.assertRegex(run, r"\A\d+\Z")
        notes = NOTES.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"actions/runs/(\d+)", notes), [run])
        seat = {"mu": 0.5, "se": 0.1}
        metadata = {
            "measured_policy": "trained",
            "promotion_gate": {
                "mode": "enforce",
                "passed": True,
                "deals": 1000,
                **{label: seat for label in ("Pone", "Dealer", "both_seats")},
            },
        }
        for folder in ("candidate", "examples", "bin"):
            (self.folder / folder).mkdir()
        (self.folder / "bin/python").symlink_to(sys.executable)
        full = self.folder / "candidate/expected_play_points.json"
        full.write_text(json.dumps({"__metadata__": metadata}))
        env = {
            "PATH": f"{self.folder / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(ROOT),
        }
        step = self.verify["Require the notes to quote the measured gate result"]
        copy = self.folder / "examples/fixed-play-release.md"
        copy.write_text(f"Notes.\n\n{release_summary(metadata)}\n")
        self.assertEqual(self.run_step(step, self.folder, **env), 0)
        copy.write_text(copy.read_text().replace("+0.5000", "+0.6000"))
        self.assertNotEqual(self.run_step(step, self.folder, **env), 0)


if __name__ == "__main__":
    unittest.main()
