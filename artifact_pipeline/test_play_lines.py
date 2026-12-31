"""Independent first-exchange attribution and exact-byte pairing checks."""

from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from artifact_pipeline.export_uncertainty import build_sidecar, decode_sidecar
from artifact_pipeline.generate_play_table import (
    GENERATION_METHOD,
    _write_lines,
    build_client_table,
    generate_play_table,
    validate_resume_table,
)
from artifact_pipeline.pegging import (
    DEALER,
    PONE,
    POINT_TYPES,
    PeggingResult,
    simulate_pegging,
)
from artifact_pipeline.play_lines import OpeningLines, build_lines, decode_lines, main
from artifact_pipeline.test_export_uncertainty import fixture as uncertainty_fixture


class RandomPolicy:  # pylint: disable=too-few-public-methods
    def select_rank(self, view, rng):
        return rng.choice(view.legal_ranks)


def measured_result(lead, response, role, delta):
    players = {seat: dict.fromkeys(POINT_TYPES, 0.0) for seat in (PONE, DEALER)}
    players[PONE]["pair"] = 10 + (delta if role == PONE else 0)
    players[DEALER]["pair"] = 10 + (delta if role == DEALER else 0)
    return PeggingResult(players, opening=[lead, response])


def measured_fixture(test_case):
    # Lead A has three different outcomes. Dealer lead 9 has two responses:
    # the non-modal response's -8 must contribute to its lead mean too.
    scripted = [
        (0, 4, PONE, 2),
        (0, 5, PONE, 6),
        (1, 6, PONE, -3),
        (0, 4, PONE, -2),
        (2, 4, PONE, 0),
        (8, 0, DEALER, 4),
        (8, 0, DEALER, 0),
        (8, 1, DEALER, -8),
        (9, 3, DEALER, 0),
        (9, 2, DEALER, 0),
    ]
    with patch(
        "artifact_pipeline.generate_play_table.sample_opponent_keep",
        return_value=(4, 5, 6, 7),
    ), patch(
        "artifact_pipeline.generate_play_table.simulate_pegging",
        side_effect=[measured_result(*row) for row in scripted],
    ) as simulate:
        full = generate_play_table(
            None, {}, 5, 42, hands=[(0, 1, 2, 3)], play_policy_fingerprint="frozen"
        )
    test_case.assertEqual(simulate.call_count, 10)
    full["__metadata__"]["joint_policy_converged"] = False
    means = json.dumps(build_client_table(full)).encode()
    return full, means, build_lines(full, means)


class TestPlayLines(unittest.TestCase):
    def test_generator_lead_counts_and_all_outcome_attribution(self):
        full, _means, data = measured_fixture(self)
        self.assertAlmostEqual(full["A_2_3_4"][PONE]["mu"], 0.6)
        self.assertAlmostEqual(full["A_2_3_4"][DEALER]["mu"], -0.8)
        pone, dealer = data["entries"][0]
        self.assertEqual(
            pone, [[0, 3, 2.0, 2.3], [1, 1, None, None], [2, 1, None, None]]
        )
        self.assertEqual(dealer, [[8, 3, -1.333, 3.5, 0, 2], [9, 2, 0.0, 0.0, 2, 1]])
        # Counts give lead frequency 3/5 and response frequency 2/3,
        # independent of the role's whole-hand mean or the modal outcome mean.
        self.assertEqual(sum(row[1] for row in dealer), 5)
        self.assertEqual(dealer[0][1] / 5, 0.6)
        self.assertAlmostEqual(dealer[0][5] / dealer[0][1], 2 / 3)
        self.assertNotIn(3, [row[0] for row in pone])

    def test_digest_pairs_exact_bytes_including_whitespace(self):
        _full, means, data = measured_fixture(self)
        encoded = json.dumps(data).encode()
        self.assertEqual(data["means_sha256"], hashlib.sha256(means).hexdigest())
        self.assertEqual(decode_lines(encoded, means), data)
        for wrong in (
            means + b"\n",
            b"{}",
            json.dumps(json.loads(means), indent=2).encode(),
        ):
            with self.subTest(wrong=wrong[:15]), self.assertRaises(ValueError):
                decode_lines(encoded, wrong)

    def test_observation_uses_actual_policy_calls_and_rng(self):
        selected = []

        class RecordingPolicy(RandomPolicy):  # pylint: disable=too-few-public-methods
            def select_rank(self, view, rng):
                rank = super().select_rank(view, rng)
                selected.append((view.role, rank))
                return rank

        policies = {PONE: RecordingPolicy(), DEALER: RecordingPolicy()}
        rng = random.Random(17)
        result = simulate_pegging((0, 1, 2, 3), (4, 5, 6, 7), policies, rng)
        self.assertEqual(result.opening, [selected[0][1], selected[1][1]])
        self.assertEqual([seat for seat, _rank in selected[:2]], [PONE, DEALER])
        self.assertEqual(len(selected), 8)
        plain_rng = random.Random(17)
        plain = simulate_pegging(
            (0, 1, 2, 3),
            (4, 5, 6, 7),
            {PONE: RandomPolicy(), DEALER: RandomPolicy()},
            plain_rng,
        )
        self.assertEqual(result.players, plain.players)
        self.assertEqual(rng.getstate(), plain_rng.getstate())
        forced = simulate_pegging(
            (0, 0, 0, 0), (1, 1, 1, 1), policies, random.Random(1)
        )
        self.assertEqual(forced.opening, [0, 1])

    def test_checkpoint_exact_moments_and_incomplete_counts(self):
        lines = OpeningLines()
        for value in (2, 6, -2):
            lines.add([0, 4], value)
        saved = json.loads(json.dumps(lines.checkpoint()))
        restored = OpeningLines.restore(saved, 3)
        lines.add([0, 5], -5)
        restored.add([0, 5], -5)
        self.assertEqual(restored.checkpoint(), lines.checkpoint())
        with self.assertRaisesRegex(ValueError, "lead counts"):
            OpeningLines.restore(saved, 4)
        saved["0"]["responses"]["4"] = 2
        with self.assertRaisesRegex(ValueError, "response counts"):
            OpeningLines.restore(saved, 3)

    def test_checkpoint_rejects_malformed_moments(self):
        for bad_saved in (None, []):
            with self.subTest(bad_saved=bad_saved), self.assertRaises(ValueError):
                OpeningLines.restore(bad_saved, 0)
        with self.subTest(bad_cell=None), self.assertRaises(ValueError):
            OpeningLines.restore({"0": None}, 1)
        base = {"0": {"n": 3, "mean": 0.0, "moment_2": 1.0, "responses": {"4": 3}}}
        for field, values in (
            (
                "mean",
                (
                    True,
                    False,
                    None,
                    "0",
                    float("nan"),
                    float("inf"),
                    float("-inf"),
                    10**400,
                ),
            ),
            (
                "moment_2",
                (
                    True,
                    False,
                    None,
                    "0",
                    float("nan"),
                    float("inf"),
                    float("-inf"),
                    10**400,
                    -0.1,
                ),
            ),
        ):
            for value in values:
                broken = deepcopy(base)
                broken["0"][field] = value
                with self.subTest(field=field, value=value), self.assertRaisesRegex(
                    ValueError, "moments"
                ):
                    OpeningLines.restore(broken, 3)
        single = {"0": {"n": 1, "mean": 0.0, "moment_2": 4.0, "responses": {"4": 1}}}
        with self.assertRaisesRegex(ValueError, "moments"):
            OpeningLines.restore(single, 1)
        valid = deepcopy(base)
        valid["0"]["mean"] = -1.5
        valid["0"]["moment_2"] = -0.0
        restored = OpeningLines.restore(valid, 3)
        self.assertEqual(restored.deltas[0].mean, -1.5)

    def test_published_precision_does_not_round_positive_se_to_zero(self):
        lines = OpeningLines()
        lines.add([0, 1], 1.23456)
        lines.add([0, 1], 1.23458)
        self.assertEqual(lines.rows(PONE), [[0, 2, 1.235, 0.00001]])
        self.assertEqual(OpeningLines().rows(PONE), [])

    def test_publication_normalizes_negative_zero_without_changing_checkpoint(self):
        lines = OpeningLines()
        lines.add([0, 1], -0.0004)
        lines.add([0, 1], -0.0004)
        before = deepcopy(lines.checkpoint())
        rows = lines.rows(PONE)
        self.assertEqual(math.copysign(1, rows[0][2]), 1)
        self.assertEqual(json.dumps(rows), "[[0, 2, 0.0, 0.0]]")
        self.assertEqual(lines.checkpoint(), before)

    def test_publication_normalizes_negative_zero_se_from_restored_checkpoint(self):
        restored = OpeningLines.restore(
            {"0": {"n": 2, "mean": -0.0, "moment_2": -0.0, "responses": {"0": 2}}}, 2
        )
        rows = restored.rows(PONE)
        self.assertEqual(math.copysign(1, rows[0][3]), 1)
        self.assertEqual(json.dumps(rows), "[[0, 2, 0.0, 0.0]]")

    def test_mode_uses_count_before_rank(self):
        lines = OpeningLines()
        for response in (0, 3, 3):
            lines.add([9, response], 0)
        self.assertEqual(lines.rows(DEALER), [[9, 3, 0.0, 0.0, 3, 2]])

    def test_publication_sorts_leads_observed_out_of_order(self):
        lines = OpeningLines()
        for lead, delta in ((2, 6), (0, 4), (2, 10), (1, 1)):
            lines.add([lead, 3], delta)
        self.assertEqual(
            lines.rows(PONE), [[0, 1, None, None], [1, 1, None, None], [2, 2, 8.0, 2.0]]
        )

    def test_fractional_checkpoint_preserves_mean_and_central_moment(self):
        lines = OpeningLines()
        for delta in (1 / 7, -2 / 11, 4 / 13):
            lines.add([0, 1], delta)
        original = deepcopy(lines.deltas[0])
        saved = json.loads(json.dumps(lines.checkpoint()))
        self.assertEqual(saved["0"]["mean"], original.mean)
        self.assertEqual(saved["0"]["moment_2"], original.moment_2)
        restored = OpeningLines.restore(saved, 3)
        self.assertEqual(restored.deltas[0], original)
        lines.add([0, 2], -5 / 17)
        restored.add([0, 2], -5 / 17)
        self.assertEqual(restored.checkpoint(), lines.checkpoint())

    def test_resume_rejects_v2_generation_method(self):
        old = {
            "__metadata__": {
                "generation_method": "artifact_pipeline.generate_play_table.v2",
                "seed": 42,
            }
        }
        with self.assertRaisesRegex(ValueError, "generation method"):
            validate_resume_table(old, 42)

    def test_reader_rejects_non_object_and_malformed_containers_as_value_error(self):
        _full, means, data = measured_fixture(self)
        for document in (
            None,
            True,
            1,
            "text",
            [],
            {},
            {**data, "qualifications": []},
            {**data, "provenance": {}},
            {**data, "keys": None},
            {**data, "keys": [{}]},
            {**data, "entries": None},
            {**data, "keys": {}, "entries": {}},
            {**data, "entries": [[{}, []]]},
            {**data, "entries": [[[], {}]]},
            {**data, "entries": [[None, []]]},
            {**data, "entries": [[[None], []]]},
            {**data, "entries": [[[[0, 2, 10**400, 0]], []]]},
        ):
            with self.subTest(document=document), self.assertRaises(ValueError):
                decode_lines(json.dumps(document).encode(), means)

    def test_reader_requires_rank_order_keys_and_ascending_lead_rows(self):
        _full, means, data = measured_fixture(self)
        data["keys"] = ["A_A_A_A", "2_2_2_2"]
        data["entries"] = [
            [[[0, 2, 0, 0]], [[3, 2, 0, 0, 0, 1]]],
            [[[1, 2, 0, 0]], [[3, 2, 0, 0, 1, 1]]],
        ]
        self.assertEqual(decode_lines(json.dumps(data).encode(), means), data)
        reversed_keys = {
            **data,
            "keys": data["keys"][::-1],
            "entries": data["entries"][::-1],
        }
        with self.assertRaises(ValueError):
            decode_lines(json.dumps(reversed_keys).encode(), means)
        _full, means, data = measured_fixture(self)
        for role_index in (0, 1):
            broken = deepcopy(data)
            broken["entries"][0][role_index].reverse()
            with self.subTest(role_index=role_index), self.assertRaises(ValueError):
                decode_lines(json.dumps(broken).encode(), means)

    def test_rank_order_provenance_and_old_checkpoint_rejection(self):
        full, means, _data = measured_fixture(self)
        full["2_3_4_5"] = deepcopy(full["A_2_3_4"])
        data = build_lines(full, means)
        self.assertEqual(data["keys"], ["A_2_3_4", "2_3_4_5"])
        self.assertEqual(data["provenance"]["policy_fingerprint"], "frozen")
        self.assertIs(data["provenance"]["joint_policy_converged"], False)
        self.assertEqual(data["provenance"]["generation_method"], GENERATION_METHOD)
        del full["A_2_3_4"][PONE]["opening"]
        with self.assertRaisesRegex(ValueError, "lead counts"):
            generate_play_table(
                None, {}, 5, 42, hands=[(0, 1, 2, 3)], existing_table=full
            )

    def test_reader_requires_qualifications_and_frozen_policy(self):
        _full, means, data = measured_fixture(self)
        for field, value in (
            ("qualifications", {}),
            ("qualifications", {**data["qualifications"], "policy": ""}),
            ("qualifications", {**data["qualifications"], "missing": 0}),
            ("provenance", {**data["provenance"], "joint_policy_converged": 0}),
            ("provenance", {**data["provenance"], "policy_fingerprint": ""}),
            ("provenance", {**data["provenance"], "generation_method": 0}),
            ("keys", ["2_A_3_4"]),
        ):
            broken = {**data, field: value}
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                decode_lines(json.dumps(broken).encode(), means)

    def test_reader_rejects_missing_seed(self):
        _full, means, data = measured_fixture(self)
        del data["provenance"]["seed"]
        with self.assertRaises(ValueError):
            decode_lines(json.dumps(data).encode(), means)

    def test_reader_rejects_object_and_other_non_integer_seeds(self):
        _full, means, data = measured_fixture(self)
        for seed in ({}, {"seed": 42}, [], None, "42", 42.0, True, False):
            broken = deepcopy(data)
            broken["provenance"]["seed"] = seed
            with self.subTest(seed=seed), self.assertRaises(ValueError):
                decode_lines(json.dumps(broken).encode(), means)

    def test_reader_accepts_integer_seed_without_coercion(self):
        _full, means, data = measured_fixture(self)
        for seed in (-1, 0, 42, 2**64):
            data["provenance"]["seed"] = seed
            with self.subTest(seed=seed):
                decoded = decode_lines(json.dumps(data).encode(), means)
                self.assertEqual(decoded["provenance"]["seed"], seed)
                self.assertIs(type(decoded["provenance"]["seed"]), int)

    def test_reader_rejects_invalid_positional_data(self):
        _full, means, data = measured_fixture(self)
        mutations = [
            ("schema", "old"),
            ("ranks", ""),
            ("roles", [DEALER, PONE]),
            ("precision", {}),
            ("columns", []),
            ("entries", []),
            ("keys", ["A_2_3_4", "A_2_3_4"]),
            ("keys", ["A_2_3"]),
            ("keys", ["A_2_3_X"]),
            ("keys", ["A_2_3_10"]),
            ("entries", [[[]]]),
        ]
        for field, value in mutations:
            broken = {**data, field: value}
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                decode_lines(json.dumps(broken).encode(), means)
        for row in (
            [0, 1, 0, None],
            [0, 1, None, 0],
            [0, 2, None, 0],
            [0, 2, 0, -1],
            [0, 2, float("nan"), 0],
            [0, 2, 0, "0"],
            [0, 2, True, 0],
            [True, 2, 0, 0],
            [13, 2, 0, 0],
            [0, True, None, None],
            [0, 0, None, None],
            [0],
            [4, 2, 0, 0],
            ["0", 2, 0, 0],
        ):
            broken = deepcopy(data)
            broken["entries"][0][0] = [row]
            with self.subTest(row=row), self.assertRaises(ValueError):
                decode_lines(json.dumps(broken).encode(), means)
        for response, count in ((True, 1), (13, 1), (4, 1), (0, True), (0, 0), (0, 4)):
            broken = deepcopy(data)
            broken["entries"][0][1] = [[8, 3, 0, 0, response, count]]
            with self.subTest(response=response, count=count), self.assertRaises(
                ValueError
            ):
                decode_lines(json.dumps(broken).encode(), means)
        broken = deepcopy(data)
        broken["entries"][0][0].append(broken["entries"][0][0][0])
        with self.assertRaises(ValueError):
            decode_lines(json.dumps(broken).encode(), means)


class TestPlayLinesExport(unittest.TestCase):
    def test_resumed_measurement_cannot_write_an_impossible_v2_reply(self):
        full, means, legacy = measured_fixture(self)
        saved = json.loads(json.dumps(full))
        saved["A_2_3_4"][DEALER]["opening"]["8"]["responses"] = {"0": 2, "4": 1}
        resumed = generate_play_table(
            None,
            {},
            5,
            42,
            hands=[(0, 1, 2, 3)],
            existing_table=saved,
            play_policy_fingerprint="frozen",
        )
        self.assertEqual(build_lines(resumed, means), legacy)
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            means_path = folder / "means.json"
            means_path.write_bytes(means)
            output = folder / "expected_play_points.lines-v2.json"
            with self.assertRaisesRegex(ValueError, "Invalid Dealer response rank"):
                _write_lines(str(output), str(means_path), resumed)
            self.assertFalse(output.exists())

    def test_v2_reader_rejects_duplicate_keys_and_nonstandard_constants(self):
        full, means, _ = measured_fixture(self)
        valid = json.dumps(build_lines(full, means, version=2)).encode()
        for field, error in (
            (b'"means_sha256": "wrong"', "Duplicate JSON key: means_sha256"),
            (b'"extra": NaN', "JSON value is not finite"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, error):
                decode_lines(b"{" + field + b"," + valid[1:], means, version=2)

    def test_versioned_writer_preserves_the_released_queen_king_split(self):
        full, _, _ = measured_fixture(self)
        hand = full.pop("A_2_3_4")
        full["2_5_Q_K"] = hand
        hand[PONE].update(
            n=1,
            opening={
                "1": {"n": 1, "mean": 0, "moment_2": 0, "responses": {"0": 1}},
            },
        )
        hand[DEALER].update(
            n=2484,
            opening={
                "10": {"n": 1, "mean": -1, "moment_2": 0, "responses": {"4": 1}},
                "3": {
                    "n": 2481,
                    "mean": 1.125,
                    "moment_2": 0,
                    "responses": {"12": 1208, "11": 1273},
                },
                "4": {"n": 2, "mean": 0, "moment_2": 0, "responses": {"11": 1, "4": 1}},
            },
        )
        means = json.dumps(build_client_table(full)).encode()
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            means_path = folder / "means.json"
            means_path.write_bytes(means)
            legacy_path = folder / "expected_play_points.lines.json"
            current_path = folder / "expected_play_points.lines-v2.json"
            _write_lines(str(legacy_path), str(means_path), full)
            _write_lines(str(current_path), str(means_path), full)
            legacy = decode_lines(legacy_path.read_bytes(), means)
            current = json.loads(current_path.read_bytes())
            self.assertEqual(legacy["entries"][0][1][0][4:], [11, 1273])
            self.assertEqual(
                current["entries"][0][1],
                [
                    [3, 2481, 1.125, 0.0, [[11, 1273], [12, 1208]]],
                    [4, 2, 0.0, 0.0, [[4, 1], [11, 1]]],
                    [10, 1, None, None, [[4, 1]]],
                ],
            )
            self.assertEqual(legacy["entries"][0][1][1][4:], [4, 1])
            for field in ("provenance", "means_sha256", "precision", "keys"):
                self.assertEqual(current[field], legacy[field])
            self.assertEqual(current["entries"][0][0], legacy["entries"][0][0])

    def test_saved_counts_reject_missing_and_malformed_observations(self):
        full, means, _ = measured_fixture(self)
        opening = full["A_2_3_4"][DEALER]["opening"]
        for responses in (
            {},
            {"0": 2},
            {"0": 3, "1": 0},
            {"0": 4, "1": -1},
            {"0": 2, "1": True},
            {"0": 2, "1": 1.0},
            {"0": 2, "1": "1"},
            {"0": 2, "01": 1},
            {"0": 2, "13": 1},
            {0: 2, "0": 1},
            [],
        ):
            with self.subTest(responses=responses):
                opening["8"]["responses"] = responses
                with self.assertRaisesRegex(ValueError, "response counts"):
                    build_lines(full, means)
        del opening["8"]["responses"]
        with self.assertRaisesRegex(ValueError, "response counts"):
            build_lines(full, means)
        with self.assertRaisesRegex(ValueError, "lead or count"):
            OpeningLines.restore({"08": opening["8"]}, 3)

    def test_v2_reader_requires_exact_pairing_and_canonical_reply_pairs(self):
        full, means, legacy = measured_fixture(self)
        data = build_lines(full, means, version=2)
        dealer = data["entries"][0][1]
        self.assertEqual(
            dealer,
            [
                [8, 3, -1.333, 3.5, [[0, 2], [1, 1]]],
                [9, 2, 0.0, 0.0, [[2, 1], [3, 1]]],
            ],
        )
        counts = full["A_2_3_4"][DEALER]["opening"]["8"]["responses"]
        counts.update({0: 1, 1: 2})
        self.assertEqual(
            build_lines(full, means, version=2)["entries"][0][1][0][4], [[0, 1], [1, 2]]
        )
        encoded = json.dumps(data).encode()
        self.assertEqual(decode_lines(encoded, means, version=2), data)
        for payload, paired, version in (
            (encoded, means + b"\n", 2),
            (encoded, means, 1),
            (json.dumps(legacy).encode(), means, 2),
        ):
            with self.assertRaisesRegex(
                ValueError, "contract or mismatched means digest"
            ):
                decode_lines(payload, paired, version=version)
        for responses in (
            None,
            [],
            [0],
            [[0, 3, 1]],
            [[True, 3]],
            [[13, 3]],
            [[4, 3]],
            [[0, True], [1, 2]],
            [[0, 0], [1, 3]],
            [[0, 2.5], [1, 0.5]],
            [[1, 1], [0, 2]],
            [[0, 1], [0, 2]],
            [[0, 2]],
            [[0, 4]],
            [[0, 2], [1, 2]],
        ):
            dealer[0][4] = responses
            with self.subTest(responses=responses), self.assertRaisesRegex(
                ValueError, "response"
            ):
                decode_lines(json.dumps(data).encode(), means, version=2)
        del dealer[0][4]
        with self.assertRaisesRegex(ValueError, "row width"):
            decode_lines(json.dumps(data).encode(), means, version=2)

    def test_v2_reader_retains_thin_cells_and_rejects_negative_zero_mean(self):
        full, means, legacy = measured_fixture(self)
        data = build_lines(full, means, version=2)
        data["entries"][0][1].append([10, 1, None, None, [[0, 1]]])
        self.assertEqual(
            decode_lines(json.dumps(data).encode(), means, version=2), data
        )
        bad_thin = deepcopy(data)
        bad_thin["entries"][0][1][-1][2] = 0.0
        with self.assertRaisesRegex(ValueError, "Thin cell"):
            decode_lines(json.dumps(bad_thin).encode(), means, version=2)
        for version, doc in ((1, legacy), (2, data)):
            neg_zero = deepcopy(doc)
            neg_zero["entries"][0][1][0][2] = -0.0
            with self.subTest(version=version), self.assertRaisesRegex(
                ValueError, "moments"
            ):
                decode_lines(json.dumps(neg_zero).encode(), means, version=version)
            neg_zero["entries"][0][1][0][2] = "integer negative zero"
            raw = json.dumps(neg_zero).replace('"integer negative zero"', "-0")
            with self.subTest(version=version, token="-0"), self.assertRaisesRegex(
                ValueError, "moments"
            ):
                decode_lines(raw.encode(), means, version=version)

    def test_export_uses_the_exact_released_measurement(self):
        full, means, _ = measured_fixture(self)
        expected = build_lines(full, means, version=2)
        full_bytes = json.dumps(full).encode()
        sidecar = json.dumps(build_sidecar("play", full_bytes, means)).encode()
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            sources = {"full": full_bytes, "means": means, "sidecar": sidecar}
            args = ["play_lines"]
            for name, contents in sources.items():
                path = folder / name
                path.write_bytes(contents)
                args.extend((f"--{name}", str(path)))
            output = folder / "lines"
            args.extend(("--output", str(output)))
            with patch("sys.argv", args):
                (folder / "full").write_bytes(full_bytes + b"\n")
                with self.assertRaisesRegex(ValueError, "does not bind"):
                    main()
                self.assertFalse(output.exists())
                (folder / "full").write_bytes(full_bytes)
                main()
                self.assertEqual(
                    decode_lines(output.read_bytes(), means, version=2), expected
                )
                with self.assertRaises(FileExistsError):
                    main()
                legacy = output.with_name("expected_play_points.lines.json")
                args[-1] = str(legacy)
                main()
                self.assertEqual(
                    decode_lines(legacy.read_bytes(), means, version=1),
                    build_lines(full, means, version=1),
                )
            for name, contents in sources.items():
                self.assertEqual((folder / name).read_bytes(), contents)

    def test_export_validates_the_sidecar_and_opening_data(self):
        full, means, _ = measured_fixture(self)
        full_bytes = json.dumps(full).encode()
        forged_statistics = build_sidecar("play", full_bytes, means)
        first_record = next(
            iter(forged_statistics["record_groups"]["totals"]["records"].values())
        )
        first_record["reported_marginal_se"] += 1
        self._assert_export_rejected(
            full_bytes, means, forged_statistics, "does not bind"
        )

        changed_means = json.loads(means)
        changed_means["A_2_3_4"][PONE]["mu"] += 1
        changed_bytes = json.dumps(changed_means).encode()
        forged_pairing = build_sidecar("play", full_bytes, means)
        forged_pairing["means_sha256"] = hashlib.sha256(changed_bytes).hexdigest()
        self._assert_export_rejected(
            full_bytes, changed_bytes, forged_pairing, "Source and client means"
        )

        crib_full, crib_means = uncertainty_fixture("crib")
        crib_full_bytes = json.dumps(crib_full).encode()
        crib_means_bytes = json.dumps(crib_means).encode()
        self._assert_export_rejected(
            crib_full_bytes,
            crib_means_bytes,
            build_sidecar("crib", crib_full_bytes, crib_means_bytes),
            "Unexpected artifact keys",
        )

        # This rank and total are valid but the card is absent from Dealer's hand.
        full["A_2_3_4"][DEALER]["opening"]["8"]["responses"] = {"4": 3}
        full_bytes = json.dumps(full).encode()
        self._assert_export_rejected(
            full_bytes,
            means,
            build_sidecar("play", full_bytes, means),
            "Invalid Dealer response rank or count",
        )

    def test_export_rejects_mismatched_sidecar_provenance(self):
        full, means, _ = measured_fixture(self)
        full_bytes = json.dumps(full).encode()
        sidecar = build_sidecar("play", full_bytes, means)
        sidecar["provenance"]["seed"] = 43

        self.assertEqual(decode_sidecar(json.dumps(sidecar).encode(), means), sidecar)
        self._assert_export_rejected(full_bytes, means, sidecar, "does not bind")

    def test_export_rejects_extra_sidecar_record_for_one_sample_role(self):
        with patch(
            "artifact_pipeline.generate_play_table.sample_opponent_keep",
            return_value=(4, 5, 6, 7),
        ):
            full = generate_play_table(
                None,
                {PONE: RandomPolicy(), DEALER: RandomPolicy()},
                1,
                42,
                hands=[(0, 1, 2, 3)],
                play_policy_fingerprint="frozen",
            )
        full["__metadata__"]["joint_policy_converged"] = False
        full_bytes = json.dumps(full).encode()
        means = json.dumps(build_client_table(full)).encode()
        sidecar = build_sidecar("play", full_bytes, means)
        totals = sidecar["record_groups"]["totals"]
        self.assertEqual(totals["records"], {})
        # The role has a client mean, but one sample cannot support a measured SE.
        totals["records"]["A_2_3_4/Dealer/delta"] = {
            "n": 2,
            "reported_marginal_se": 0.0,
        }
        totals["record_count"] = 1

        self.assertEqual(decode_sidecar(json.dumps(sidecar).encode(), means), sidecar)
        self._assert_export_rejected(full_bytes, means, sidecar, "does not bind")

    def test_export_accepts_compatible_sidecar_extensions(self):
        full, means, _ = measured_fixture(self)
        full_bytes = json.dumps(full).encode()
        original = build_sidecar("play", full_bytes, means)
        with TemporaryDirectory() as directory:
            paths = {
                name: Path(directory) / name for name in ("full", "means", "sidecar")
            }
            args = ["play_lines"]
            for name, path in paths.items():
                args.extend((f"--{name}", str(path)))
            paths["full"].write_bytes(full_bytes)
            paths["means"].write_bytes(means)
            for change in ("categories", "wording", "header", "record"):
                sidecar = deepcopy(original)
                if change == "categories":
                    sidecar["record_groups"]["categories"] = {
                        "record_count": 1,
                        "records": {"example": {"n": 7}},
                    }
                elif change == "wording":
                    sidecar["qualifications"]["play"] = "Reworded qualification."
                elif change == "header":
                    sidecar["extension"] = "optional header field"
                else:
                    sidecar["record_groups"]["totals"]["records"][
                        "A_2_3_4/Dealer/delta"
                    ]["extension"] = "optional record field"
                encoded = json.dumps(sidecar).encode()
                self.assertEqual(decode_sidecar(encoded, means), sidecar)
                paths["sidecar"].write_bytes(encoded)
                output = Path(directory) / change
                with self.subTest(change=change), patch(
                    "sys.argv", [*args, "--output", str(output)]
                ):
                    main()
                    self.assertEqual(
                        decode_lines(output.read_bytes(), means, version=2),
                        build_lines(full, means, version=2),
                    )

    def _assert_export_rejected(self, full_bytes, means_bytes, sidecar, error):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            args = ["play_lines"]
            for name, contents in (
                ("full", full_bytes),
                ("means", means_bytes),
                ("sidecar", json.dumps(sidecar).encode()),
            ):
                path = folder / name
                path.write_bytes(contents)
                args.extend((f"--{name}", str(path)))
            output = folder / "lines"
            with patch("sys.argv", [*args, "--output", str(output)]):
                with self.assertRaisesRegex(ValueError, error):
                    main()
            self.assertFalse(output.exists())

    def test_export_rejects_boolean_or_invalid_saved_moments(self):
        full, means, _ = measured_fixture(self)
        lead = full["A_2_3_4"][DEALER]["opening"]["8"]
        lead["mean"] = True
        lead["moment_2"] = True
        full_bytes = json.dumps(full).encode()
        self._assert_export_rejected(
            full_bytes,
            means,
            build_sidecar("play", full_bytes, means),
            "moments",
        )

    def _write_inputs(self, folder, full_bytes, means_bytes):
        sidecar = json.dumps(build_sidecar("play", full_bytes, means_bytes)).encode()
        args = ["play_lines"]
        for name, contents in (
            ("full", full_bytes),
            ("means", means_bytes),
            ("sidecar", sidecar),
        ):
            path = folder / name
            path.write_bytes(contents)
            args.extend((f"--{name}", str(path)))
        return args

    def test_export_recovers_after_failed_write_without_partial_output(self):
        full, means, _ = measured_fixture(self)
        full_bytes = json.dumps(full).encode()
        repo = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            output = folder / "expected_play_points.lines-v2.json"
            cli_args = [
                *self._write_inputs(folder, full_bytes, means),
                "--output",
                str(output),
            ]
            limited = (
                "import resource, sys; "
                "from artifact_pipeline.play_lines import main; "
                "_, hard = resource.getrlimit(resource.RLIMIT_FSIZE); "
                "resource.setrlimit(resource.RLIMIT_FSIZE, (128, hard)); "
                f"sys.argv = {cli_args!r}; "
                "main()"
            )
            failed = subprocess.run(
                [sys.executable, "-S", "-c", limited],
                cwd=repo,
                env=os.environ | {"PYTHONPATH": str(repo)},
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertNotEqual(failed.returncode, 0)
            self.assertFalse(output.exists())
            self.assertEqual(
                {path.name for path in folder.iterdir()}, {"full", "means", "sidecar"}
            )

            with patch("sys.argv", cli_args):
                main()
            self.assertEqual(
                decode_lines(output.read_bytes(), means, version=2),
                build_lines(full, means, version=2),
            )

    def test_export_follows_the_caller_umask(self):
        full, means, _ = measured_fixture(self)
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            args = self._write_inputs(folder, json.dumps(full).encode(), means)
            for umask, mode in ((0o077, 0o600), (0o022, 0o644)):
                output = folder / f"{mode:o}.lines-v2.json"
                previous = os.umask(umask)
                try:
                    with patch("sys.argv", [*args, "--output", str(output)]):
                        main()
                finally:
                    os.umask(previous)
                self.assertEqual(output.stat().st_mode & 0o777, mode)

    def test_export_preserves_existing_paths_and_input_aliases(self):
        full, means, _ = measured_fixture(self)
        full_bytes = json.dumps(full).encode()
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            args = self._write_inputs(folder, full_bytes, means)
            (folder / "symlink.json").symlink_to(folder / "full")
            (folder / "broken.json").symlink_to(folder / "missing")
            (folder / "hardlink.json").hardlink_to(folder / "full")
            aliases = ("full", "symlink.json", "broken.json", "hardlink.json")
            for name in aliases:
                with self.subTest(alias=name), patch(
                    "sys.argv", [*args, "--output", str(folder / name)]
                ), self.assertRaises(FileExistsError):
                    main()
            self.assertEqual((folder / "full").read_bytes(), full_bytes)
            self.assertEqual(
                {path.name for path in folder.iterdir()},
                {"means", "sidecar", *aliases},
            )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
