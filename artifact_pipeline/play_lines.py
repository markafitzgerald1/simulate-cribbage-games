"""Observed first-exchange summaries paired with exact client means bytes."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any, Literal, Mapping, TypeGuard

from artifact_pipeline.export_uncertainty import (
    build_sidecar,
    decode_sidecar,
    read_json,
    validate_measured_policy,
)
from artifact_pipeline.pegging import DEALER, ROLES, RunningStatistics

LINES_V1 = "expected_play_points.lines.json"
LINES_V2 = "expected_play_points.lines-v2.json"
LinesVersion = Literal[1, 2]
RANKS = "A23456789TJQK"
SAVED_RANKS = {str(rank): rank for rank in range(len(RANKS))}
MAX_SAFE_INTEGER = 2**53 - 1
LEAD_COLUMNS = ["lead", "n", "mu", "se"]
COLUMNS = {
    1: [LEAD_COLUMNS, LEAD_COLUMNS + ["response", "response_n"]],
    2: [LEAD_COLUMNS, LEAD_COLUMNS + ["responses"]],
}
QUALIFICATIONS = {
    "policy": "Observed frozen policy behavior, not optimal play; see joint_policy_converged.",
    "statistics": "Whole-hand delta conditional on opening lead, not alternative-action values; SE excludes policy-learning uncertainty.",
    "missing": "Absent means unavailable, never zero; n < 2 has null mean and SE.",
}


def lines_version(filename: str, *, default: LinesVersion = 1) -> LinesVersion:
    """Select the contract by filename, with a caller's default for custom names."""
    if filename == LINES_V1:
        return 1
    return 2 if filename == LINES_V2 else default


@dataclass
class OpeningLines:
    """Unrounded per-lead delta moments and observed response counts."""

    deltas: dict[int, RunningStatistics] = field(default_factory=dict)
    responses: dict[int, dict[int, int]] = field(default_factory=dict)

    def add(self, opening: list[int], delta: float) -> None:
        """Attribute the same simulation's complete-hand delta to its lead."""
        lead, response = opening
        self.deltas.setdefault(lead, RunningStatistics()).add(delta)
        counts = self.responses.setdefault(lead, {})
        counts[response] = counts.get(response, 0) + 1

    def checkpoint(self) -> dict[str, Any]:
        """Save exact online moments, without rounding or SE reconstruction."""
        return {
            str(lead): {
                "n": stats.n,
                "mean": stats.mean,
                "moment_2": stats.moment_2,
                "responses": self.responses[lead],
            }
            for lead, stats in self.deltas.items()
        }

    @classmethod
    def restore(cls, saved: Mapping[str, Any], total: int) -> OpeningLines:
        """Reject incomplete attribution instead of inventing prior samples."""
        if not isinstance(saved, Mapping):
            raise ValueError("Invalid opening lead attribution")
        result = cls()
        for lead, cell in saved.items():
            rank = SAVED_RANKS.get(lead)
            if (
                rank is None
                or not isinstance(cell, Mapping)
                or not _integer(cell.get("n"), 1, MAX_SAFE_INTEGER)
            ):
                raise ValueError("Invalid opening lead or count")
            mean = cell.get("mean")
            moment_2 = cell.get("moment_2")
            if (
                not _finite_number(mean)
                or not _finite_number(moment_2)
                or moment_2 < 0
                # One sample has no spread, and a stored one would inflate every later SE.
                or (cell["n"] == 1 and moment_2)
            ):
                raise ValueError("Invalid opening lead moments")
            counts = _restore_responses(cell.get("responses"), cell["n"])
            result.deltas[rank] = RunningStatistics(cell["n"], mean, moment_2)
            result.responses[rank] = counts
        if sum(stats.n for stats in result.deltas.values()) != total:
            raise ValueError("Incomplete opening lead counts")
        return result

    def rows(self, role: str, version: LinesVersion = 1) -> list[list[Any]]:
        """Publish every observed lead, including thin cells, at fixed precision."""
        rows = []
        for lead, stats in sorted(self.deltas.items()):
            row: list[Any] = [
                lead,
                stats.n,
                round(stats.mean, 3) + 0.0 if stats.n >= 2 else None,
                float(f"{stats.standard_error:.2g}") + 0.0 if stats.n >= 2 else None,
            ]
            if role == DEALER and version == 1:
                counts = self.responses[lead]
                response = min((-count, rank) for rank, count in counts.items())[1]
                row.extend([response, counts[response]])
            elif role == DEALER:
                row.append(
                    [
                        [rank, count]
                        for rank, count in sorted(self.responses[lead].items())
                    ]
                )
            rows.append(row)
        return rows


def build_lines(
    full: Mapping[str, Any], means_bytes: bytes, *, version: LinesVersion = 1
) -> dict[str, Any]:
    """Build the compact companion from the final measured full-table cells."""
    keys = sorted(
        (key for key in full if key != "__metadata__"),
        key=lambda key: tuple(RANKS.index(rank) for rank in key.split("_")),
    )
    metadata = full["__metadata__"]
    provenance = {
        name: metadata[name]
        for name in (
            "generation_method",
            "seed",
            "policy_fingerprint",
            "joint_policy_converged",
        )
    }
    # Enforced runs only; older and report-mode documents carry no such field.
    for name in ("measured_policy", "discard_policy_fingerprint"):
        if name in metadata:
            provenance[name] = metadata[name]
    entries = [
        [
            OpeningLines.restore(full[key][role]["opening"], full[key][role]["n"]).rows(
                role, version
            )
            for role in ROLES
        ]
        for key in keys
    ]
    # Resumed cells may contain a non-modal reply hidden by the v1 projection.
    if version == 2:
        for key, roles in zip(keys, entries):
            for role_index, rows in enumerate(roles):
                _validate_rows(rows, key.split("_"), role_index, version)
    return {
        "schema": f"expected-play-lines.v{version}",
        "means_sha256": hashlib.sha256(means_bytes).hexdigest(),
        "ranks": RANKS,
        "roles": list(ROLES),
        "columns": [columns.copy() for columns in COLUMNS[version]],
        "precision": {"mu_decimals": 3, "se_significant_figures": 2},
        "provenance": provenance,
        "qualifications": QUALIFICATIONS,
        "keys": keys,
        "entries": entries,
    }


def _integer(value: Any, lower: int, upper: int) -> TypeGuard[int]:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and lower <= value <= upper
    )


def _finite_number(value: Any) -> TypeGuard[int | float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _is_negative_zero(value: int | float) -> bool:
    return isinstance(value, float) and value == 0.0 and math.copysign(1.0, value) < 0.0


def _signed_zero_int(token: str) -> int | float:
    # An integer "-0" would otherwise lose the sign the contract rejects.
    return -0.0 if token == "-0" else int(token)


def _restore_responses(saved: Any, lead_count: int) -> dict[int, int]:
    if not isinstance(saved, Mapping):
        raise ValueError("Missing or invalid opening response counts")
    counts: dict[int, int] = {}
    for response, count in saved.items():
        rank = SAVED_RANKS.get(response) if isinstance(response, str) else response
        if (
            not _integer(rank, 0, 12)
            or rank in counts
            or not _integer(count, 1, lead_count)
        ):
            raise ValueError("Invalid opening response counts")
        counts[rank] = count
    if sum(counts.values()) != lead_count:
        raise ValueError("Incomplete opening response counts")
    return counts


def _validate_responses(responses: Any, ranks: list[str], count: int) -> None:
    if not isinstance(responses, list):
        raise ValueError("Invalid Dealer responses array")
    previous_rank = -1
    total = 0
    for pair in responses:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("Invalid Dealer response pair")
        rank, observations = pair
        if (
            not _integer(rank, 0, 12)
            or rank <= previous_rank
            or RANKS[rank] not in ranks
            or not _integer(observations, 1, count)
        ):
            raise ValueError("Invalid Dealer response rank or count")
        previous_rank = rank
        total += observations
    if total != count:
        raise ValueError("Dealer response counts must sum to the lead count")


def _validate_rows(
    rows: list[list[Any]], ranks: list[str], role_index: int, version: LinesVersion
) -> None:
    if not isinstance(rows, list):
        raise ValueError("Invalid lines rows array")
    previous_lead = -1
    for row in rows:
        if not isinstance(row, list) or len(row) != len(COLUMNS[version][role_index]):
            raise ValueError("Invalid lines row width")
        lead, count, mean, error = row[:4]
        if (
            not _integer(lead, 0, 12)
            or lead <= previous_lead
            or not _integer(count, 1, MAX_SAFE_INTEGER)
        ):
            raise ValueError("Invalid lead or count")
        previous_lead = lead
        if count < 2:
            if mean is not None or error is not None:
                raise ValueError("Thin cell statistics must be null")
        elif (
            not _finite_number(mean)
            or _is_negative_zero(mean)
            or not _finite_number(error)
            or error < 0
        ):
            raise ValueError("Invalid conditional moments")
        if role_index == 0:
            if RANKS[lead] not in ranks:
                raise ValueError("Lead absent from keyed Pone hand")
        elif version == 2:
            _validate_responses(row[4], ranks, count)
        elif (
            not _integer(row[4], 0, 12)
            or RANKS[row[4]] not in ranks
            or not _integer(row[5], 1, count)
        ):
            raise ValueError("Invalid modal response")


def decode_lines(
    lines_bytes: bytes, means_bytes: bytes, *, version: LinesVersion = 1
) -> dict[str, Any]:
    """Validate pairing and positional cells; rejection means unavailable."""
    try:
        document = read_json(lines_bytes, _signed_zero_int)
        return _decode_document(document, means_bytes, version)
    except (AttributeError, KeyError, TypeError, IndexError, OverflowError) as error:
        raise ValueError("Malformed lines document") from error


def _decode_document(
    data: dict[str, Any], means_bytes: bytes, version: LinesVersion
) -> dict[str, Any]:
    header = {
        "schema": f"expected-play-lines.v{version}",
        "means_sha256": hashlib.sha256(means_bytes).hexdigest(),
        "ranks": RANKS,
        "roles": list(ROLES),
        "precision": {"mu_decimals": 3, "se_significant_figures": 2},
        "columns": COLUMNS[version],
    }
    if any(data.get(name) != value for name, value in header.items()):
        raise ValueError("Invalid lines contract or mismatched means digest")
    if any(
        not isinstance(data.get("qualifications", {}).get(name), str)
        or not data["qualifications"][name].strip()
        for name in QUALIFICATIONS
    ):
        raise ValueError("Missing lines qualifications")
    provenance = data["provenance"]
    if (
        not isinstance(provenance["seed"], int)
        or isinstance(provenance["seed"], bool)
        or not isinstance(provenance["joint_policy_converged"], bool)
        or any(
            not isinstance(provenance[name], str) or not provenance[name]
            for name in ("policy_fingerprint", "generation_method")
        )
    ):
        raise ValueError("Invalid frozen-policy provenance")
    validate_measured_policy(provenance)
    keys, entries = data["keys"], data["entries"]
    if (
        not isinstance(keys, list)
        or not isinstance(entries, list)
        or any(not isinstance(key, str) for key in keys)
    ):
        raise ValueError("Invalid lines key/entry arrays")
    if len(keys) != len(entries) or len(set(keys)) != len(keys):
        raise ValueError("Invalid lines key identities")
    for key, roles in zip(keys, entries):
        ranks = key.split("_")
        if (
            len(ranks) != 4
            or any(rank not in RANKS or len(rank) != 1 for rank in ranks)
            or not isinstance(roles, list)
            or len(roles) != 2
        ):
            raise ValueError("Invalid kept hand or roles")
        if ranks != sorted(ranks, key=RANKS.index):
            raise ValueError("Non-canonical kept hand")
        for role_index, rows in enumerate(roles):
            _validate_rows(rows, ranks, role_index, version)
    if keys != sorted(
        keys, key=lambda key: tuple(RANKS.index(rank) for rank in key.split("_"))
    ):
        raise ValueError("Lines keys must follow canonical rank order")
    return data


def _published_mode() -> int:
    umask = os.umask(0)
    os.umask(umask)
    return 0o666 & ~umask


def main() -> None:
    """Re-export lines from the exact measured pair named by its play sidecar."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    for name in ("full", "means", "sidecar", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()

    full_bytes = args.full.read_bytes()
    means_bytes = args.means.read_bytes()
    sidecar = decode_sidecar(args.sidecar.read_bytes(), means_bytes)
    expected = build_sidecar("play", full_bytes, means_bytes)
    records = sidecar["record_groups"]["totals"]["records"]
    expected_records = expected["record_groups"]["totals"]["records"]
    # The decoder checks wire fields and accepts compatible prose and groups.
    if (
        any(
            sidecar[name] != expected[name]
            for name in ("table", "source_full_sha256", "provenance")
        )
        or records.keys() != expected_records.keys()
        or any(
            records[identity][field] != value
            for identity, record in expected_records.items()
            for field, value in record.items()
        )
    ):
        raise ValueError("Play sidecar does not bind the supplied full table and means")

    version = lines_version(args.output.name, default=2)
    lines = build_lines(read_json(full_bytes), means_bytes, version=version)
    encoded = (json.dumps(lines, separators=(",", ":"), sort_keys=True) + "\n").encode()
    decode_lines(encoded, means_bytes, version=version)
    # Install from a completed sibling atomically without clobbering existing paths.
    descriptor, temporary = tempfile.mkstemp(
        prefix=".play-lines-", dir=args.output.parent
    )
    try:
        # mkstemp creates private files; published bytes follow the caller's umask.
        os.fchmod(descriptor, _published_mode())
        with os.fdopen(descriptor, "wb") as output:
            output.write(encoded)
        os.link(temporary, args.output)
    finally:
        os.unlink(temporary)
    print(
        f"Play lines: {len(encoded)} minified bytes; "
        f"{len(gzip.compress(encoded, 9, mtime=0))} gzip bytes"
    )


if __name__ == "__main__":  # pragma: no cover
    main()
