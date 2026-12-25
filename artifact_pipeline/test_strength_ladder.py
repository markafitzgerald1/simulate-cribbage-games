"""Tests for the strength-ladder command line (issue #263)."""

from __future__ import annotations

from collections import Counter
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import random
import shutil
import tempfile
import unittest
from unittest.mock import patch

from artifact_pipeline.generate_play_table import DiscardPolicy
from artifact_pipeline.ladder_game import RandomPeggingPolicy
from artifact_pipeline.ladder_match import run_ladder
from artifact_pipeline.pegging import DEALER, PONE, LegacyHeuristicPolicy
from artifact_pipeline.six_layer_policy import SixLayerPolicy
from artifact_pipeline.strength_ladder import (
    RULES,
    SCHEMA,
    RankDiscardRule,
    _markdown_name,
    _plus_minus,
    build_players,
    format_summary,
    main,
    parse_args,
)
from artifact_pipeline.table_discards import (
    TableDiscardRule,
    load_crib_table,
    load_play_table,
)
from artifact_pipeline.test_fixed_policy_fixtures import make_bundle
from artifact_pipeline.test_table_discards import crib_json, play_json

RANDOM_PLAY = "uniformly random playable card"
RANDOM_ARGS = ["--discards", "random", "--rungs", "random,heuristic"]


def bundle_in(directory: Path) -> Path:
    directory.mkdir()
    return make_bundle(directory)


def run_cli(argv):
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(argv)
    return code, out.getvalue()


def rejected(test, argv):
    with redirect_stderr(io.StringIO()) as err, test.assertRaises(SystemExit):
        parse_args(argv)
    return err.getvalue()


class TestRankDiscardRule(unittest.TestCase):
    def test_keeps_the_named_ranks(self):
        keeps = {
            (PONE, (0, 0, 5, 7, 9, 12)): (0, 0, 5, 7),
            (DEALER, (0, 1, 2, 3, 3, 4)): (1, 2, 3, 4),
        }
        rule = RankDiscardRule(DiscardPolicy(keeps))
        dealt = [(12, 0), (0, 3), (9, 1), (5, 2), (0, 1), (7, 0)]
        self.assertEqual(
            rule.select_discard(PONE, dealt, random.Random(0)),
            (((0, 1), (0, 3), (5, 2), (7, 0)), ((9, 1), (12, 0))),
        )
        dealt = [(3, 2), (0, 0), (4, 1), (3, 0), (2, 3), (1, 1)]
        kept, discarded = rule.select_discard(DEALER, dealt, random.Random(0))
        self.assertEqual([card[0] for card in kept], [1, 2, 3, 4])
        self.assertEqual(sorted(kept + discarded), sorted(dealt))

    def test_the_stream_picks_which_card_of_a_kept_rank(self):
        rule = RankDiscardRule(
            DiscardPolicy({(DEALER, (0, 1, 2, 3, 3, 4)): (1, 2, 3, 4)})
        )
        dealt = [(3, 2), (0, 0), (4, 1), (3, 0), (2, 3), (1, 1)]
        kept_three = Counter(
            next(
                card
                for card in rule.select_discard(DEALER, dealt, random.Random(seed))[0]
                if card[0] == 3
            )
            for seed in range(400)
        )
        # Either Four is kept about half the time (200 expected, sd 10).
        self.assertEqual(set(kept_three), {(3, 0), (3, 2)})
        self.assertTrue(
            all(150 < count < 250 for count in kept_three.values()), kept_three
        )
        self.assertEqual(
            rule.select_discard(DEALER, dealt, random.Random(9)),
            rule.select_discard(DEALER, dealt, random.Random(9)),
        )


class TestArguments(unittest.TestCase):
    def test_rejects_bad_rungs_counts_and_manifest_use(self):
        for argv in (
            ["--discards", "random", "--rungs", "random"],
            ["--discards", "random", "--rungs", "random,random"],
            ["--discards", "random", "--rungs", "random,expert"],
            ["--rungs", "random,heuristic"],
            ["--discards", "random", "--rungs", "random,cfr"],
            [*RANDOM_ARGS, "--policy-manifest", "policy.json"],
            [*RANDOM_ARGS, "--pairs", "0"],
            [*RANDOM_ARGS, "--workers", "0"],
            [*RANDOM_ARGS, "--cache-limit", "0"],
            [*RANDOM_ARGS, "--output", "no/such/directory/ladder.json"],
        ):
            rejected(self, argv)
        args = parse_args(["--discards", "random", "--rungs", " heuristic , random"])
        self.assertEqual(args.rungs, ["heuristic", "random"])

    def test_workers_need_the_fork_start_method(self):
        with patch("multiprocessing.get_all_start_methods", return_value=["spawn"]):
            self.assertTrue("fork" in rejected(self, [*RANDOM_ARGS, "--workers", "2"]))
            self.assertEqual(parse_args([*RANDOM_ARGS, "--workers", "1"]).workers, 1)

    def test_report_output_needs_directory_descriptor_support(self):
        with patch.object(os, "supports_dir_fd", set()):
            self.assertRegex(
                rejected(self, [*RANDOM_ARGS, "--output", "report.json"]),
                "directory descriptor support",
            )
            self.assertIsNone(parse_args(RANDOM_ARGS).output)

    def test_output_symlink_requires_a_resolved_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = root / "missing"
            file = root / "file"
            file.touch()
            for parent in (missing, file):
                with self.subTest(parent=parent):
                    output = root / f"{parent.name}-link.json"
                    output.symlink_to(parent / "report.json")
                    self.assertRegex(
                        rejected(self, [*RANDOM_ARGS, "--output", str(output)]),
                        rf"--output directory .*: .*{parent.name}\n",
                    )

    def test_output_must_not_touch_the_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = bundle_in(root / "bundle")
            before = manifest.read_bytes()
            outside = root / "report.json"
            os.link(manifest, outside)
            base = ["--policy-manifest", str(manifest), "--rungs", "random,heuristic"]
            for output in (manifest, root / "bundle" / "new.json", outside):
                message = rejected(self, [*base, "--output", str(output)])
                self.assertTrue("bundle" in message, message)
            self.assertEqual(manifest.read_bytes(), before)
            parse_args([*base, "--output", str(root / "fresh.json")])
            # Through a symbolic link, the guard and the loader use the target.
            elsewhere = root / "elsewhere"
            elsewhere.mkdir()
            (elsewhere / "policy.json").symlink_to(manifest)
            linked = ["--policy-manifest", str(elsewhere / "policy.json")]
            args = parse_args([*linked, "--output", str(elsewhere / "discards.json")])
            self.assertEqual(args.policy_manifest, manifest.resolve())
            rejected(
                self, [*linked, "--output", str(root / "bundle" / "discards.json")]
            )

    def test_plus_minus_shows_what_is_known(self):
        self.assertEqual(_plus_minus(None, None), "n/a")
        self.assertEqual(_plus_minus(0.5, None, 100), "50.00")
        self.assertEqual(_plus_minus(0.5612, 0.0011, 100), "56.12 +/- 0.11")


def stat(mu, se):
    return {"n": 10, "mu": mu, "se": se}


def match_summary(player, opponent, win, outcomes, decisions):
    return {
        "player": player,
        "opponent": opponent,
        "win_rate": stat(win, 0.01),
        "elo": 190.8 if win > 0.5 else -190.8,
        "elo_se": 3.0,
        "pair_outcomes": dict(zip(("both_won", "split", "both_lost"), outcomes)),
        "point_margin": stat(4.0 if win > 0.5 else -4.0, 0.5),
        "policy_decisions": decisions,
    }


class TestMarkdownName(unittest.TestCase):
    def test_a_plain_name_escapes_the_table_separator(self):
        self.assertEqual(_markdown_name("June|old", table_cell=True), r"June\|old")

    def test_every_shortcode_spelling_becomes_a_code_span(self):
        for name in (":+1:", ":smiley_cat:", ":e-mail:", ":100:", ":Smile:"):
            with self.subTest(name=name):
                self.assertEqual(_markdown_name(name), f"` {name} `")


class TestFormatSummary(unittest.TestCase):
    def test_rows_are_higher_rungs_against_lower_ones(self):
        counts = {
            "forced": 4000,
            "heuristic_equivalent": 300,
            "missing_menu_fallback": 2,
            "off_support": 17,
            "trained": 5000,
        }
        report = {
            "pairs_per_match": 10,
            "seed": 1,
            "provenance": {"discards": "random"},
            "rungs": [{"name": "low"}, {"name": "mid"}, {"name": "high"}],
            "matches": [
                match_summary("mid", "low", 0.75, (6, 3, 1), {}),
                match_summary("low", "mid", 0.25, (1, 3, 6), {}),
                match_summary("high", "low", 0.75, (6, 3, 1), {"high": counts}),
            ],
        }
        lines = format_summary(report).splitlines()
        self.assertEqual(
            lines[4:],
            [
                "| mid vs low | 75.00 +/- 1.00 | 190.80 +/- 3.00 | 6 / 3 / 1 "
                "| 4.00 +/- 0.50 | n/a |",
                "| high vs low | 75.00 +/- 1.00 | 190.80 +/- 3.00 | 6 / 3 / 1 "
                "| 4.00 +/- 0.50 | 2 / 17 / 9,319 |",
            ],
        )


class TestMain(unittest.TestCase):
    def test_rejects_a_directory_output_before_play(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "report"
            target.mkdir()
            link = root / "report-link"
            link.symlink_to(target, target_is_directory=True)
            for output in (target, link):
                with self.subTest(output=output):
                    with (
                        patch(
                            "artifact_pipeline.strength_ladder.run_ladder",
                            side_effect=AssertionError("Ladder started unexpectedly"),
                        ),
                        redirect_stderr(io.StringIO()) as error,
                        self.assertRaises(SystemExit) as exit_status,
                    ):
                        run_cli([*RANDOM_ARGS, "--pairs", "1", "--output", str(output)])
                    self.assertEqual(exit_status.exception.code, 2)
                    self.assertRegex(error.getvalue(), "--output must name a file")

    def test_prints_the_summary_when_the_report_write_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            output = str(Path(directory) / "report.json")
            printed = io.StringIO()
            with (
                patch.object(os, "replace", side_effect=OSError("disk full")),
                redirect_stdout(printed),
                self.assertRaisesRegex(OSError, "disk full"),
            ):
                main([*RANDOM_ARGS, "--pairs", "1", "--output", output])
        self.assertRegex(printed.getvalue(), r"\| heuristic vs random \|")

    @staticmethod
    def bundle_ladder():
        """Run the CLI twice on a fixture bundle, with and without workers."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = bundle_in(root / "bundle")
            manifest_bytes = manifest.read_bytes()
            argv = [
                "--policy-manifest",
                str(manifest),
                "--policy-manifest-sha256",
                hashlib.sha256(manifest_bytes).hexdigest(),
                "--pairs",
                "6",
                "--cross-table",
            ]
            reports = []
            for extra in (["--workers", "2"], []):
                output = root / "ladder.json"
                code, printed = run_cli([*argv, *extra, "--output", str(output)])
                assert code == 0
                reports.append(json.loads(output.read_text(encoding="utf-8")))
            with SixLayerPolicy(manifest) as policy:
                fingerprint = policy.behavioral_fingerprint
            return reports, printed, manifest_bytes, fingerprint

    def test_bundle_ladder_cross_table_report(self):
        (report, again), printed, manifest_bytes, fingerprint = self.bundle_ladder()
        self.assertEqual(again, report)
        population = json.loads(manifest_bytes)["discard_population"]
        self.assertEqual(report["schema"], SCHEMA)
        self.assertEqual(
            report["provenance"],
            {
                "discards": "bundle",
                "policy_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                "policy_fingerprint": fingerprint,
                "discard_population_sha256": population["sha256"],
            },
        )
        self.assertEqual(
            [r["name"] for r in report["rungs"]], ["random", "heuristic", "cfr"]
        )
        pairs = {(m["player"], m["opponent"]) for m in report["matches"]}
        self.assertEqual(len(pairs), 6)
        for match in report["matches"]:
            self.assertEqual(match["pairs"], 6)
            uses_cfr = "cfr" in (match["player"], match["opponent"])
            self.assertEqual(
                list(match["policy_decisions"]), ["cfr"] if uses_cfr else []
            )
            if uses_cfr:
                self.assertGreater(sum(match["policy_decisions"]["cfr"].values()), 0)
        lines = printed.splitlines()
        self.assertTrue(
            "6 deal pairs per match, seed 42, bundle discards" in lines[0], lines[0]
        )
        rows = [line.split(" | ")[0] for line in lines[4:]]
        self.assertEqual(
            rows, ["| heuristic vs random", "| cfr vs random", "| cfr vs heuristic"]
        )

    def test_every_rung_shares_the_bundle_discard_rule(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            manifest = make_bundle(Path(directory))
            args = parse_args(["--policy-manifest", str(manifest)])
            players, _ = build_players(args, stack)
            rules = {id(player.discard_rule) for player in players}
            self.assertEqual(len(rules), 1)
            self.assertIsInstance(players[0].discard_rule, RankDiscardRule)
            self.assertIsInstance(players[0].pegging_policy, RandomPeggingPolicy)
            self.assertIsInstance(players[1].pegging_policy, LegacyHeuristicPolicy)
            self.assertIsInstance(players[2].pegging_policy, SixLayerPolicy)

    def test_bundle_discards_without_the_cfr_rung_skip_the_policy(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            manifest = bundle_in(root / "bundle")
            document = json.loads(manifest.read_bytes())
            document["probabilities"].pop("file")
            document["offsets"]["file"] = "../report.json"
            (manifest.parent / document["support"]["file"]).unlink()
            manifest.write_text(json.dumps(document), encoding="utf-8")
            output = root / "report.json"
            output.touch()
            args = parse_args(
                [
                    "--policy-manifest",
                    str(manifest),
                    "--rungs",
                    "random,heuristic",
                    "--output",
                    str(output),
                ]
            )
            with patch(
                "artifact_pipeline.strength_ladder.SixLayerPolicy"
            ) as policy_class:
                players, provenance = build_players(args, stack)
            policy_class.assert_not_called()
            self.assertIsInstance(players[0].discard_rule, RankDiscardRule)
            self.assertNotIn("policy_fingerprint", provenance)

    def test_refuses_unverified_or_changed_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = make_bundle(Path(directory))
            base = ["--policy-manifest", str(manifest), "--pairs", "1"]
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                main([*base, "--policy-manifest-sha256", "0" * 64])
            (Path(directory) / "discards.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                main([*base, "--rungs", "random,heuristic"])

    def test_pin_binds_the_bytes_the_policy_validates(self):
        read_bytes = Path.read_bytes
        with tempfile.TemporaryDirectory() as directory:
            manifest = make_bundle(Path(directory)).resolve()
            valid = manifest.read_bytes()
            document = json.loads(valid)
            document["probability_denominator"] = float(
                document["probability_denominator"]
            )
            invalid = json.dumps(document).encode()
            snapshots = iter((invalid, valid))

            def read_snapshot(path):
                return next(snapshots) if path == manifest else read_bytes(path)

            with (
                patch.object(Path, "read_bytes", read_snapshot),
                self.assertRaisesRegex(ValueError, "probability denominator"),
            ):
                main(
                    [
                        "--policy-manifest",
                        str(manifest),
                        "--pairs",
                        "1",
                        "--policy-manifest-sha256",
                        hashlib.sha256(invalid).hexdigest(),
                    ]
                )
            self.assertIs(next(snapshots, None), valid)

    def test_output_must_not_alias_a_referenced_component(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = bundle_in(root / "bundle")
            elsewhere = root / "components"
            elsewhere.mkdir()
            (manifest.parent / "linked").symlink_to(elsewhere, target_is_directory=True)
            document = json.loads(manifest.read_bytes())
            for component in ("discard_population", "probabilities"):
                name = document[component]["file"]
                (manifest.parent / name).rename(elsewhere / name)
                document[component]["file"] = f"linked/{name}"
            manifest.write_text(json.dumps(document), encoding="utf-8")
            hard_link = root / "report.json"
            argv = ["--policy-manifest", str(manifest), "--rungs", "random,heuristic"]
            for component in ("discard_population", "probabilities"):
                source = manifest.parent / document[component]["file"]
                before = source.read_bytes()
                os.link(source, hard_link)
                for output in (source, hard_link):
                    with self.subTest(component=component, output=output):
                        with self.assertRaisesRegex(ValueError, "bundle"):
                            run_cli([*argv, "--pairs", "1", "--output", str(output)])
                        self.assertEqual(source.read_bytes(), before)
                hard_link.unlink()

    def test_report_refuses_replaced_parent_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = bundle_in(root / "bundle")
            before = manifest.read_bytes()
            parent = root / "reports"
            parent.mkdir()
            output = parent / manifest.name

            def finish_match(*args, **kwargs):
                results = run_ladder(*args, **kwargs)
                parent.rename(root / "old-reports")
                parent.symlink_to(manifest.parent, target_is_directory=True)
                return results

            with patch(
                "artifact_pipeline.strength_ladder.run_ladder", side_effect=finish_match
            ):
                with self.assertRaisesRegex(ValueError, "output directory changed"):
                    run_cli(
                        [
                            "--policy-manifest",
                            str(manifest),
                            "--rungs",
                            "random,heuristic",
                            "--pairs",
                            "1",
                            "--output",
                            str(output),
                        ]
                    )
            self.assertEqual(manifest.read_bytes(), before)
            self.assertEqual(list((root / "old-reports").iterdir()), [])

    def test_report_refuses_redirected_ancestor_before_open(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundle = root / "bundle"
            bundle.mkdir()
            manifest = bundle_in(bundle / "reports")
            before = manifest.read_bytes()
            ancestor = root / "writable"
            (ancestor / "reports").mkdir(parents=True)
            output = ancestor / "reports" / manifest.name

            def redirect_after_validation(argv):
                args = parse_args(argv)
                ancestor.rename(root / "old-writable")
                ancestor.symlink_to(bundle, target_is_directory=True)
                return args

            with patch(
                "artifact_pipeline.strength_ladder.parse_args",
                side_effect=redirect_after_validation,
            ):
                try:
                    with self.assertRaisesRegex(ValueError, "output directory changed"):
                        run_cli(
                            [
                                "--policy-manifest",
                                str(manifest),
                                "--rungs",
                                "random,heuristic",
                                "--pairs",
                                "1",
                                "--output",
                                str(output),
                            ]
                        )
                finally:
                    self.assertEqual(manifest.read_bytes(), before)

    def test_report_replacement_uses_the_open_directory(self):
        replace = os.replace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            parent, old_parent = root / "reports", root / "old-reports"
            parent.mkdir()
            sentinel = root / "report.json"
            sentinel.write_text("preserve me", encoding="utf-8")

            def swap_parent_and_replace(*args, **kwargs):
                parent.rename(old_parent)
                parent.symlink_to(root, target_is_directory=True)
                (root / Path(args[0]).name).touch()
                return replace(*args, **kwargs)

            with patch.object(os, "replace", side_effect=swap_parent_and_replace):
                code, _ = run_cli(
                    [
                        *RANDOM_ARGS,
                        "--pairs",
                        "1",
                        "--output",
                        str(parent / sentinel.name),
                    ]
                )
            self.assertEqual(code, 0)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve me")
            report = json.loads((old_parent / sentinel.name).read_bytes())
            self.assertEqual(report["schema"], SCHEMA)

    def test_report_cleans_up_after_failed_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "report.json"

            def finish_match(*args, **kwargs):
                results = run_ladder(*args, **kwargs)
                output.mkdir()
                return results

            with (
                patch(
                    "artifact_pipeline.strength_ladder.run_ladder",
                    side_effect=finish_match,
                ),
                self.assertRaises(IsADirectoryError),
            ):
                run_cli([*RANDOM_ARGS, "--pairs", "1", "--output", str(output)])
            self.assertEqual(list(root.iterdir()), [output])

    def test_report_replaces_a_late_link_without_writing_through_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "report.json"
            sentinel = root / "sentinel.txt"
            sentinel.write_text("preserve me", encoding="utf-8")

            def finish_match(*args, **kwargs):
                output.symlink_to(sentinel)
                return run_ladder(*args, **kwargs)

            with (
                patch(
                    "artifact_pipeline.strength_ladder.run_ladder",
                    side_effect=finish_match,
                ),
                patch.object(
                    Path,
                    "write_text",
                    side_effect=AssertionError("direct report write"),
                ),
            ):
                code, _ = run_cli(
                    [*RANDOM_ARGS, "--pairs", "1", "--output", str(output)]
                )
            self.assertEqual(code, 0)
            self.assertFalse(output.is_symlink())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "preserve me")
            self.assertEqual(
                json.loads(output.read_text(encoding="utf-8"))["schema"], SCHEMA
            )

    def test_random_discards_need_no_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "ladder.json"
            code, printed = run_cli(
                [*RANDOM_ARGS, "--pairs", "4", "--seed", "17", "--output", str(output)]
            )
            report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(report["seed"], 17)
        self.assertEqual(report["provenance"], {"discards": "random"})
        self.assertEqual(len(report["matches"]), 2)
        with patch(
            "artifact_pipeline.strength_ladder.run_ladder", wraps=run_ladder
        ) as spy:
            self.assertEqual(
                run_cli(
                    [*RANDOM_ARGS, "--pairs", "4", "--seed", "17", "--workers", "2"]
                ),
                (0, printed),
            )
        self.assertEqual(spy.call_args.args[2], 17)
        self.assertEqual(spy.call_args.kwargs["workers"], 2)


class TestTablePlayers(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.crib = self.root / "crib.json"
        self.play = self.root / "play.json"
        self.crib.write_text(json.dumps(crib_json()), encoding="utf-8")
        self.play.write_text(json.dumps(play_json()), encoding="utf-8")

    def table_args(self, name, pegging, crib="none", play="none"):
        return ["--table-player", name, pegging, str(crib), str(play)]

    def test_rejects_bad_table_players(self):
        app = self.table_args("app", "heuristic", self.crib)
        random_app = ["--rungs", "app,heuristic", "--discards", "random"]
        alias = self.root / "report.json"
        os.link(self.crib, alias)
        for argv, reason in (
            ([*app, *app, *random_app], "names must be distinct"),
            (
                [*self.table_args("heuristic", "random"), *random_app[2:]],
                "names must be distinct and not in",
            ),
            ([*self.table_args("app", "expert"), *random_app], "pegging must be"),
            ([*app, "--rungs", "app,other"], "--rungs needs"),
            ([*self.table_args("app", "cfr"), *random_app], "--policy-manifest"),
            ([*app, "--rungs", "app,heuristic"], "--policy-manifest"),
            (
                [*app, *self.table_args("hand", "random"), "--rungs", "app,hand"]
                + ["--policy-manifest", "policy.json"],
                "--policy-manifest",
            ),
            ([*app, *random_app, "--output", str(self.crib)], "a table file"),
            (
                [*self.table_args("app", "heuristic", "none", self.play), *random_app]
                + ["--output", str(self.play)],
                "a table file",
            ),
            ([*app, *random_app, "--output", str(alias)], "a table file"),
            (
                [*app, *self.table_args("unused", "random", self.root / "no.json")]
                + random_app,
                "files not found: " + str(self.root / "no.json"),
            ),
            ([*app, "--rungs", "", "--discards", "random"], "--rungs needs"),
        ):
            self.assertTrue(reason in rejected(self, argv), (argv, reason))
        args = parse_args(
            [*app, *self.table_args("hand", "random"), "--rungs", "hand,app"]
        )
        self.assertEqual(args.rungs, ["hand", "app"])
        with patch.object(Path, "exists", return_value=False):
            parse_args(
                [
                    *app,
                    "--rungs",
                    "app,heuristic",
                    "--discards",
                    "random",
                    "--output",
                    str(self.crib),
                ]
            )

    def test_a_cfr_player_left_out_of_the_rungs_loads_no_policy(self):
        manifest = bundle_in(self.root / "bundle")
        (manifest.parent / "probabilities.bin").unlink()
        argv = [
            *self.table_args("spare", "cfr"),
            *self.table_args("app", "heuristic", "none", self.play),
            *["--policy-manifest", str(manifest), "--rungs", "app,heuristic"],
            *["--pairs", "1"],
        ]
        self.assertEqual(run_cli(argv)[0], 0)

    def test_refuses_a_table_file_that_is_not_an_object(self):
        self.play.write_text("null", encoding="utf-8")
        argv = [
            *self.table_args("app", "heuristic", "none", self.play),
            *["--rungs", "app,heuristic", "--discards", "random", "--pairs", "1"],
        ]
        with self.assertRaisesRegex(ValueError, "play table is not a JSON object"):
            main(argv)

    def test_default_rungs_put_table_players_last(self):
        manifest = bundle_in(self.root / "bundle")
        args = parse_args(
            [
                "--policy-manifest",
                str(manifest),
                *self.table_args("app", "cfr", self.crib, self.play),
            ]
        )
        self.assertEqual(args.rungs, ["random", "heuristic", "cfr", "app"])

    def test_table_players_record_their_tables_and_pegging(self):
        manifest = bundle_in(self.root / "bundle")
        argv = [
            "--policy-manifest",
            str(manifest),
            "--rungs",
            "hand,heuristic,app",
            *self.table_args("hand", "random"),
            *self.table_args("app", "cfr", self.crib, self.play),
        ]
        with ExitStack() as stack:
            players, provenance = build_players(parse_args(argv), stack)
            self.assertEqual([p.name for p in players], ["hand", "heuristic", "app"])
            hand, heuristic, app = players[0], players[1], players[2]
            self.assertIsInstance(hand.discard_rule, TableDiscardRule)
            self.assertIsInstance(app.discard_rule, TableDiscardRule)
            self.assertIsInstance(heuristic.discard_rule, RankDiscardRule)
            self.assertIsInstance(app.pegging_policy, SixLayerPolicy)
            self.assertEqual(
                hand.pegging_policy.__class__.__name__, "RandomPeggingPolicy"
            )
            self.assertTrue(app.description.startswith("app-table discards, CFR+"))
        digest = {
            path: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (self.crib, self.play)
        }
        self.assertEqual(
            provenance["table_players"],
            {
                "hand": {"pegging": "random"},
                "app": {
                    "pegging": "cfr",
                    "crib_sha256": digest[self.crib],
                    "play_sha256": digest[self.play],
                },
            },
        )
        dealt = [(0, 2), (0, 3), (3, 2), (6, 1), (9, 0), (9, 1)]
        both = TableDiscardRule(
            load_crib_table(crib_json()), load_play_table(play_json())
        )
        for kept in (dealt[:4], dealt[2:]):
            self.assertEqual(
                hand.discard_rule.keep_value(PONE, kept, dealt),
                TableDiscardRule().keep_value(PONE, kept, dealt),
            )
            self.assertEqual(
                app.discard_rule.keep_value(PONE, kept, dealt),
                both.keep_value(PONE, kept, dealt),
            )

    def test_a_table_only_ladder_runs_without_a_bundle(self):
        output = self.root / "ladder.json"
        code, printed = run_cli(
            [
                *self.table_args("hand", "heuristic"),
                *self.table_args("app", "heuristic", self.crib, self.play),
                "--rungs",
                "hand,app",
                "--pairs",
                "3",
                "--output",
                str(output),
            ]
        )
        report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(
            [r["description"] for r in report["rungs"]],
            ["app-table discards, legacy simulator's default play"] * 2,
        )
        self.assertTrue(
            "seed 42, app-table discards for hand, app. Win" in printed, printed
        )
        _, mixed = run_cli(
            [
                *self.table_args("app", "heuristic", self.crib),
                "--discards",
                "random",
                "--rungs",
                "random,app",
                "--pairs",
                "2",
            ]
        )
        self.assertTrue("random discards; app-table discards for app." in mixed, mixed)

    def test_player_names_are_literal_in_markdown_and_unchanged_in_json(self):
        output = self.root / "ladder.json"
        lower = "hand\\\n*test*"
        upper = r"June\|old ``https://example.com/:smile::+1::smiley_cat:``"
        _, printed = run_cli(
            [
                *self.table_args(lower, "heuristic"),
                *self.table_args(upper, "heuristic"),
                "--rungs",
                f"{lower},{upper}",
                "--pairs",
                "1",
                "--output",
                str(output),
            ]
        )
        lines = printed.splitlines()
        self.assertEqual(len(lines), 5)
        paragraph_name = f"``` {upper} ```"
        cell_name = (
            r"``` June\\|old ``https://example.com/:smile::+1::smiley_cat:`` ```"
        )
        self.assertTrue(rf"for hand\\ \*test\*, {paragraph_name}." in lines[0], printed)
        self.assertTrue(
            lines[4].startswith(rf"| {cell_name} vs hand\\ \*test\* |"), printed
        )
        report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual([rung["name"] for rung in report["rungs"]], [lower, upper])


class TestRulePlayers(unittest.TestCase):
    RANDOM = ["--discards", "random"]

    def test_rejects_bad_rule_players(self):
        for argv, reason in (
            (
                [
                    "--rule-player",
                    "old",
                    "heuristic",
                    "expert",
                    "--rungs",
                    "old,random",
                ],
                "rule must be one of",
            ),
            (
                ["--rule-player", "old", "expert", "pre-cut", "--rungs", "old,random"],
                "pegging must be one of",
            ),
            (
                ["--rule-player", "old", "heuristic", "pre-cut"]
                + ["--table-player", "old", "heuristic", "none", "none"]
                + ["--rungs", "old,random"],
                "names must be distinct",
            ),
            (
                ["--rule-player", "old", "cfr", "pre-cut", "--rungs", "old,random"],
                "--policy-manifest",
            ),
        ):
            self.assertTrue(
                reason in rejected(self, [*argv, *self.RANDOM]), (argv, reason)
            )

    def test_rule_player_names_are_literal_in_markdown(self):
        _, printed = run_cli(
            [
                *self.RANDOM,
                *["--rule-player", "x|y", "random", "pre-cut"],
                *["--rungs", "random,x|y", "--pairs", "1"],
            ]
        )
        lines = printed.splitlines()
        self.assertTrue(r"older-rule discards for x\|y." in lines[0], printed)
        self.assertTrue(lines[-1].startswith(r"| x\|y vs random |"), printed)

    def test_rule_players_use_their_rule_and_pegging(self):
        argv = [
            *self.RANDOM,
            *["--rule-player", "old", "random", "legacy-default"],
            *["--rule-player", "h48", "heuristic", "hand-48"],
            *["--table-player", "hand", "heuristic", "none", "none"],
        ]
        args = parse_args([*argv, "--rungs", "random,old,h48,hand"])
        # The hash of the bytes that run, not of the file as it is by now.
        running = patch("artifact_pipeline.strength_ladder.LEGACY_SHA256", "f" * 64)
        with ExitStack() as stack, running:
            players, provenance = build_players(args, stack)
        old, h48 = players[1], players[2]
        self.assertIs(old.discard_rule, RULES["legacy-default"])
        self.assertIs(h48.discard_rule, RULES["hand-48"])
        dealt = [(0, 0), (1, 1), (2, 2), (3, 3), (4, 0), (12, 1)]
        self.assertEqual(
            h48.discard_rule.keep_value(PONE, dealt[:4], dealt),
            TableDiscardRule(hand_starters=48).keep_value(PONE, dealt[:4], dealt),
        )
        self.assertNotEqual(
            h48.discard_rule.keep_value(PONE, dealt[:4], dealt),
            TableDiscardRule().keep_value(PONE, dealt[:4], dealt),
        )
        self.assertIsInstance(old.pegging_policy, RandomPeggingPolicy)
        self.assertIsInstance(h48.pegging_policy, LegacyHeuristicPolicy)
        self.assertEqual(old.description, "legacy-default discards, " + RANDOM_PLAY)
        self.assertEqual(
            provenance["rule_players"],
            {
                "old": {
                    "pegging": "random",
                    "rule": "legacy-default",
                    "simulator_sha256": "f" * 64,
                },
                "h48": {"pegging": "heuristic", "rule": "hand-48"},
            },
        )

    def test_default_rungs_put_rule_players_before_table_players(self):
        args = parse_args(
            [
                *["--rule-player", "old", "heuristic", "pre-cut"],
                *["--table-player", "hand", "heuristic", "none", "none"],
                *["--rungs", "old,hand"],
            ]
        )
        self.assertEqual(args.rungs, ["old", "hand"])
        with patch("artifact_pipeline.strength_ladder._validate"):
            args = parse_args(
                [
                    *["--table-player", "hand", "heuristic", "none", "none"],
                    *["--rule-player", "old", "heuristic", "pre-cut"],
                ]
            )
        self.assertEqual(args.rungs, ["random", "heuristic", "cfr", "old", "hand"])

    def test_summary_names_each_kind_of_discard(self):
        _, printed = run_cli(
            [
                *self.RANDOM,
                *["--rule-player", "old", "heuristic", "pre-cut"],
                *["--table-player", "hand", "heuristic", "none", "none"],
                *["--rungs", "random,old,hand", "--pairs", "2"],
            ]
        )
        self.assertTrue(
            "seed 42, random discards; older-rule discards for old; "
            "app-table discards for hand. Win" in printed,
            printed,
        )
        _, printed = run_cli(
            [
                *["--rule-player", "old", "heuristic", "pre-cut"],
                *["--rule-player", "new", "heuristic", "hand-48"],
                *["--rungs", "old,new", "--pairs", "2"],
            ]
        )
        self.assertTrue(
            "seed 42, older-rule discards for old, new. Win" in printed, printed
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
