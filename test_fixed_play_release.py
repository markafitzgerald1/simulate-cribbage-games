"""Bounded CLI/export acceptance and fail-closed release bundle validation."""

from copy import deepcopy
import hashlib
import json
import os
import shlex
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import yaml  # type: ignore[import-untyped]

from artifact_pipeline.export_uncertainty import build_sidecar
from artifact_pipeline.generate_play_table import (
    _write_json,
    _write_lines,
    build_client_table,
)
from artifact_pipeline.measure_fixed_play_table import (
    GateSettings,
    measure_fixed_table,
    main as measure_main,
)
from artifact_pipeline.pegging import canonical_hand_key, get_canonical_hands
from artifact_pipeline.play_lines import decode_lines, main as export_lines
from artifact_pipeline.test_fixed_policy_fixtures import make_bundle
from artifact_pipeline.test_six_layer_policy import temporary_directory
from scripts.run_fixed_play_smoke import main as smoke_main, run_smoke
from scripts.verify_fixed_play_bundle import main as verify_main, verify_bundle


class TestFixedPlayRelease(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(temporary_directory()))
        self.manifest = make_bundle(self.root)
        self.pin = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        self.paths = {
            name: self.root / f"{name}.json"
            for name in ("full", "means", "sidecar", "lines")
        }
        self.table = measure_fixed_table(
            self.manifest, 2, 42, [(0, 0, 1, 8)], GateSettings("off")
        )
        self.write_bundle(self.table)

    def write_bundle(self, table):
        _write_json(str(self.paths["full"]), table)
        _write_json(str(self.paths["means"]), build_client_table(table), compact=True)
        _write_lines(str(self.paths["lines"]), str(self.paths["means"]), table)
        _write_json(
            str(self.paths["sidecar"]),
            build_sidecar(
                "play",
                self.paths["full"].read_bytes(),
                self.paths["means"].read_bytes(),
            ),
            compact=True,
        )

    def test_pairing_pin_and_stale_companions(self):
        self.assertEqual(
            verify_bundle(self.paths, self.pin), self.table["__metadata__"]
        )
        with self.assertRaisesRegex(ValueError, "approved pin"):
            verify_bundle(self.paths, "f" * 64)
        sidecar = json.loads(self.paths["sidecar"].read_bytes())
        sidecar["source_full_sha256"] = "f" * 64
        self.paths["sidecar"].write_text(json.dumps(sidecar))
        with self.assertRaisesRegex(ValueError, "Sidecar differs"):
            verify_bundle(self.paths, self.pin)
        self.write_bundle(self.table)
        lines = json.loads(self.paths["lines"].read_bytes())
        lines["provenance"]["joint_policy_converged"] = True
        self.paths["lines"].write_text(json.dumps(lines))
        with self.assertRaisesRegex(ValueError, "Opening lines differ"):
            verify_bundle(self.paths, self.pin)

    def test_release_completeness_counts_gate_and_provenance(self):
        with self.assertRaisesRegex(ValueError, "every canonical"):
            verify_bundle(self.paths, self.pin, 2)
        # Synthetic complete documents exercise release guards, not inference.
        complete = {}
        for hand in get_canonical_hands():
            entry = deepcopy(self.table["A_A_2_9"])
            for role in ("Pone", "Dealer"):
                entry[role]["opening"] = {
                    str(hand[0]): {
                        "n": 2,
                        "mean": 0.0,
                        "moment_2": 0.0,
                        "responses": {str(hand[0]): 2},
                    }
                }
            complete[canonical_hand_key(hand)] = entry
        complete["__metadata__"] = deepcopy(self.table["__metadata__"])
        self.write_bundle(complete)
        with self.assertRaisesRegex(ValueError, "approved samples"):
            verify_bundle(self.paths, self.pin, 3)
        with self.assertRaisesRegex(ValueError, "passed enforced"):
            verify_bundle(self.paths, self.pin, 2)
        complete["__metadata__"]["promotion_gate"] = {"mode": "report", "passed": True}
        self.write_bundle(complete)
        with self.assertRaisesRegex(ValueError, "passed enforced"):
            verify_bundle(self.paths, self.pin, 2)
        complete["__metadata__"]["promotion_gate"] = {
            "mode": "enforce",
            "passed": False,
        }
        self.write_bundle(complete)
        with self.assertRaisesRegex(ValueError, "passed enforced"):
            verify_bundle(self.paths, self.pin, 2)
        complete["__metadata__"]["promotion_gate"]["passed"] = True
        for field, wrong in [
            ("measurement_backend", "native"),
            ("joint_policy_converged", True),
            ("discard_refinement_converged", True),
        ]:
            bad = deepcopy(complete)
            bad["__metadata__"][field] = wrong
            self.write_bundle(bad)
            with self.assertRaisesRegex(ValueError, "truthful"):
                verify_bundle(self.paths, self.pin, 2)
        # The sparse fixture falls back to the heuristic; a release may not.
        self.assertGreater(
            complete["__metadata__"]["decision_count_missing_menu_fallback"], 0
        )
        complete["__metadata__"]["decision_count_missing_menu_fallback"] = 0
        complete["__metadata__"]["decision_count_off_support"] = 0
        for category, wrong in [
            ("missing_menu_fallback", 1),
            ("off_support", 1),
            ("off_support", None),
        ]:
            bad = deepcopy(complete)
            bad["__metadata__"][f"decision_count_{category}"] = wrong
            self.write_bundle(bad)
            with self.assertRaisesRegex(ValueError, f"zero {category}"):
                verify_bundle(self.paths, self.pin, 2)
        self.write_bundle(complete)
        self.assertEqual(
            verify_bundle(self.paths, self.pin, 2), complete["__metadata__"]
        )

    def test_generation_stages_both_lines_for_the_same_means(self):
        repo = Path(__file__).resolve().parent
        workflow = repo / ".github/workflows/generate-play-artifact.yml"
        jobs = yaml.safe_load(workflow.read_text())["jobs"]
        steps = jobs["generate-table"]["steps"]
        generate = {step["name"]: step for step in steps if "name" in step}
        prefix = "expected_play_points"
        names = {
            "full": f"{prefix}.json",
            "means": f"{prefix}.client.json",
            "sidecar": f"{prefix}.uncertainty.json",
            "lines": f"{prefix}.lines.json",
        }
        for name, filename in names.items():
            (self.root / filename).write_bytes(self.paths[name].read_bytes())
        export = generate["Validate opening lines"]
        self.assertNotIn("if", export)
        command = ["bash", "-e", "-c", export["run"]]
        settings = {
            "cwd": self.root,
            "env": os.environ | {"PYTHONPATH": str(repo)},
            "timeout": 30,
            "text": True,
        }
        legacy = self.root / names["lines"]
        current = self.root / f"{prefix}.lines-v2.json"
        legacy.write_bytes(b"{}")
        rejected = subprocess.run(command, **settings, capture_output=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertRegex(rejected.stderr, "Invalid lines contract")
        self.assertFalse(current.exists())
        wrong_mode = json.loads(self.paths["lines"].read_bytes())
        wrong_mode["entries"][0][1][0][4:] = [1, 1]
        legacy.write_text(json.dumps(wrong_mode))
        contradictory = subprocess.run(
            command, **settings, capture_output=True, check=False
        )
        self.assertNotEqual(contradictory.returncode, 0)
        self.assertRegex(contradictory.stderr, "Opening lines differ")
        self.assertFalse(current.exists())
        legacy.write_bytes(self.paths["lines"].read_bytes())
        subprocess.run(command, **settings, check=True)
        digest = hashlib.sha256(self.paths["means"].read_bytes()).hexdigest()
        metadata = self.table["__metadata__"]
        expected_provenance = {
            field: metadata[field]
            for field in (
                "generation_method",
                "seed",
                "policy_fingerprint",
                "joint_policy_converged",
                "measured_policy",
                "discard_policy_fingerprint",
            )
        }
        filenames = (legacy.name, current.name)
        for version, filename in enumerate(filenames, start=1):
            with self.subTest(version=version):
                path = self.root / filename
                self.assertTrue(path.exists(), f"Generation did not stage {filename}")
                lines = json.loads(path.read_bytes())
                self.assertEqual(lines["schema"], f"expected-play-lines.v{version}")
                self.assertEqual(lines["means_sha256"], digest)
                self.assertEqual(lines["provenance"], expected_provenance)
        upload = generate["Upload opening lines"]
        self.assertNotIn("if", upload)
        self.assertTrue(upload["uses"].startswith("actions/upload-artifact@"))
        self.assertEqual(set(upload["with"]["path"].split()), set(filenames))

        release = next(
            step
            for step in jobs["release-artifact"]["steps"]
            if step.get("name") == "Publish play snapshot"
        )
        arguments = release["run"].replace("\\\n", " ").split("--bind")[0].split()
        notes, *assets = arguments[arguments.index("expected-play-points") + 1 :]
        self.assertTrue(notes.endswith(".gate.md"), notes)
        self.assertEqual({Path(asset).name for asset in assets}, set(names.values()))

        legacy_bytes, current_bytes = legacy.read_bytes(), current.read_bytes()
        for path, content, wrong_content in (
            (legacy, legacy_bytes, current_bytes),
            (current, current_bytes, legacy_bytes),
        ):
            with self.subTest(path=path.name):
                bundle = self.paths | {"lines": path}
                path.write_bytes(content)
                verify_bundle(bundle, self.pin)
                path.write_bytes(wrong_content)
                with self.assertRaisesRegex(ValueError, "Invalid lines contract"):
                    verify_bundle(bundle, self.pin)
        wrong_histogram = json.loads(current_bytes)
        wrong_histogram["entries"][0][1][0][4] = [[0, 1], [8, 1]]
        current.write_text(json.dumps(wrong_histogram))
        with self.assertRaisesRegex(ValueError, "Opening lines differ"):
            verify_bundle(self.paths | {"lines": current}, self.pin)

    def test_verifier_accepts_standalone_export_with_a_custom_name(self):
        output = self.root / "standalone.json"
        args = ["play_lines", "--output", str(output)]
        for name in ("full", "means", "sidecar"):
            args.extend((f"--{name}", str(self.paths[name])))
        with patch("sys.argv", args):
            export_lines()
        self.assertEqual(
            verify_bundle(self.paths | {"lines": output}, self.pin),
            self.table["__metadata__"],
        )

    def test_measure_workflow_exports_and_verifies_both_lines(self):
        repo = Path(__file__).resolve().parent
        workflow = repo / ".github/workflows/measure-fixed-play.yml"
        steps = yaml.safe_load(workflow.read_text())["jobs"]["measure"]["steps"]
        by_name = {step["name"]: step for step in steps if "name" in step}
        export = by_name["Export and verify companions"]
        upload = by_name["Preserve the measured table and companions"]
        self.assertTrue(
            "expected_play_points.lines-v2.json" in upload["with"]["path"].split()
        )
        complete = {}
        for hand in get_canonical_hands():
            entry = deepcopy(self.table["A_A_2_9"])
            for role in ("Pone", "Dealer"):
                entry[role]["n"] = 13000
                entry[role]["opening"] = {
                    str(hand[0]): {
                        "n": 13000,
                        "mean": 0.0,
                        "moment_2": 0.0,
                        "responses": {str(hand[0]): 13000},
                    }
                }
            complete[canonical_hand_key(hand)] = entry
        seat = {"mu": 0.2, "se": 0.01}
        complete["__metadata__"] = {
            **self.table["__metadata__"],
            "decision_count_missing_menu_fallback": 0,
            "decision_count_off_support": 0,
            "promotion_gate": {
                "mode": "enforce",
                "passed": True,
                "deals": 1000,
                "Pone": seat,
                "Dealer": seat,
                "both_seats": seat,
            },
        }
        full_path = self.root / "expected_play_points.json"
        means_path = self.root / "expected_play_points.client.json"
        v1_path = self.root / "expected_play_points.lines.json"
        v2_path = self.root / "expected_play_points.lines-v2.json"
        _write_json(str(full_path), complete)
        _write_json(str(means_path), build_client_table(complete), compact=True)
        _write_lines(str(v1_path), str(means_path), complete)
        before_means = means_path.read_bytes()
        summary_path = self.root / "summary.md"
        shim = self.root / "shim"
        shim.mkdir()
        (shim / "python").write_text(
            "#!/bin/sh\n"
            f'{shlex.quote(sys.executable)} "$@" || exit\n'
            'if [ "$CORRUPT_LINES" != 1 ]; then exit 0; fi\n'
            'case "$*" in *artifact_pipeline.play_lines*)\n'
            "  echo '{}' > expected_play_points.lines-v2.json ;;\n"
            "esac\n"
        )
        (shim / "python").chmod(0o755)
        environment = os.environ | {
            "CORRUPT_LINES": "0",
            "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(repo),
            "MANIFEST_SHA256": self.pin,
            "GITHUB_STEP_SUMMARY": str(summary_path),
        }
        result = subprocess.run(
            ["bash", "-o", "errexit", "-c", export["run"]],
            cwd=self.root,
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(means_path.read_bytes(), before_means)
        self.assertRegex(result.stdout, "Play lines:")
        decoded_v2 = decode_lines(v2_path.read_bytes(), before_means, version=2)
        self.assertEqual(decoded_v2["schema"], "expected-play-lines.v2")
        self.assertEqual(len(decoded_v2["entries"]), 1820)
        good_v2 = v2_path.read_bytes()
        v2_path.unlink()
        corrupted = subprocess.run(
            ["bash", "-o", "errexit", "-c", export["run"]],
            cwd=self.root,
            env=environment | {"CORRUPT_LINES": "1"},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        v2_path.write_bytes(good_v2)
        self.assertNotEqual(corrupted.returncode, 0)
        self.assertRegex(corrupted.stderr, "Invalid lines contract")
        broken_v2 = json.loads(v2_path.read_bytes())
        broken_v2["entries"][0][1][0][4] = [[0, 12999]]
        v2_path.write_text(json.dumps(broken_v2))
        with self.assertRaisesRegex(ValueError, "sum to the lead count"):
            verify_bundle(
                {
                    "full": full_path,
                    "means": means_path,
                    "sidecar": self.root / "expected_play_points.uncertainty.json",
                    "lines": v2_path,
                },
                self.pin,
                13000,
            )

    def test_failed_export_preserves_previous_v2(self):
        previous = self.root / "expected_play_points.lines-v2.json"
        previous.write_bytes(b"previous")
        (self.root / "expected_play_points.client.json").write_bytes(b"means")
        failure = subprocess.CalledProcessError(1, "play_lines")
        with patch(
            "scripts.run_fixed_play_smoke.subprocess.run", side_effect=[None, failure]
        ):
            with self.assertRaises(subprocess.CalledProcessError):
                run_smoke(self.root)
        self.assertEqual(previous.read_bytes(), b"previous")

    def test_bounded_offline_cli_and_export(self):
        destination = self.root / "smoke"
        destination.mkdir()
        (destination / "expected_play_points.lines-v2.json").write_text("stale")
        with patch("sys.argv", ["smoke", "--output-dir", str(destination)]):
            smoke_main()
        means = (destination / "expected_play_points.client.json").read_bytes()
        v2_path = destination / "expected_play_points.lines-v2.json"
        self.assertTrue(v2_path.is_file())
        lines_v2 = decode_lines(v2_path.read_bytes(), means, version=2)
        self.assertEqual(lines_v2["schema"], "expected-play-lines.v2")
        self.assertEqual(len(lines_v2["entries"]), 21)
        smoke_pin = json.loads(
            (destination / "expected_play_points.json").read_bytes()
        )["__metadata__"]["policy_manifest_sha256"]
        verify_bundle(
            {
                "full": destination / "expected_play_points.json",
                "means": destination / "expected_play_points.client.json",
                "sidecar": destination / "expected_play_points.uncertainty.json",
                "lines": v2_path,
            },
            smoke_pin,
        )
        args = ["verify", "--policy-manifest-sha256", self.pin]
        for name, path in self.paths.items():
            args.extend([f"--{name}", str(path)])
        with patch("sys.argv", args):
            verify_main()

    def test_bounded_fixture_rejects_missing_records_and_no_activation(self):
        original = self.root / "smoke"
        # Only the failure contract is mocked; the previous test runs the CLI.
        with patch("scripts.run_fixed_play_smoke.subprocess.run"), patch(
            "pathlib.Path.read_bytes", return_value=b"{}"
        ), patch(
            "scripts.run_fixed_play_smoke.make_bundle", return_value=self.manifest
        ):
            with patch(
                "scripts.run_fixed_play_smoke.decode_sidecar",
                return_value={"record_groups": {"totals": {"record_count": 0}}},
            ), patch(
                "scripts.run_fixed_play_smoke.decode_lines",
                return_value={"entries": []},
            ):
                with self.assertRaisesRegex(ValueError, "lost measured"):
                    run_smoke(original)
            with patch(
                "scripts.run_fixed_play_smoke.decode_sidecar",
                return_value={"record_groups": {"totals": {"record_count": 42}}},
            ), patch(
                "scripts.run_fixed_play_smoke.decode_lines",
                side_effect=[{"entries": [None] * 21}, {"entries": []}],
            ):
                with self.assertRaisesRegex(ValueError, "lost measured"):
                    run_smoke(original)
            sidecar = {
                "record_groups": {"totals": {"record_count": 42}},
                "provenance": {"decision_count_trained": 0},
            }
            with patch(
                "scripts.run_fixed_play_smoke.decode_sidecar", return_value=sidecar
            ), patch(
                "scripts.run_fixed_play_smoke.decode_lines",
                return_value={"entries": [None] * 21},
            ):
                with self.assertRaisesRegex(ValueError, "never exercised"):
                    run_smoke(original)
        with patch("scripts.run_fixed_play_smoke.subprocess.run"), patch(
            "pathlib.Path.read_bytes", side_effect=[b"{}", b"{}", b"changed"]
        ), patch(
            "scripts.run_fixed_play_smoke.make_bundle", return_value=self.manifest
        ):
            with self.assertRaisesRegex(ValueError, "Client means changed"):
                run_smoke(original)

    def test_checkpoint_cli_alias_and_timestamp_guards(self):
        base = [
            "measure",
            "--policy-manifest",
            str(self.manifest),
            "--policy-manifest-sha256",
            self.pin,
            "--checkpoint-dir",
            str(self.root),
        ]
        with patch("sys.argv", base), self.assertRaises(SystemExit):
            measure_main()
        with patch(
            "sys.argv", base + ["--generated-at", "2026-10-12T16:00:00Z"]
        ), self.assertRaises(SystemExit):
            measure_main()
        safe = base[:-1] + [
            str(self.root / "cli-cells"),
            "--generated-at",
            "2026-10-12T16:00:00Z",
            "--samples",
            "2",
            "--hand-limit",
            "1",
            "--promotion-gate",
            "off",
        ]
        for flag, path in zip(
            ("output", "client-output", "uncertainty-output", "lines-output"),
            self.paths.values(),
        ):
            safe.extend([f"--{flag}", str(path)])
        with patch("sys.argv", safe):
            measure_main()
        self.assertTrue((self.root / "cli-cells" / "A_A_A_A.Pone.json").exists())


if __name__ == "__main__":
    unittest.main()
