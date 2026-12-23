"""Export a fixed six-layer pegging policy as per-hand browser shards.

The input is a bundle that `bundle_fixed_play_inputs` wrote and
`SixLayerPolicy` accepts, named by its approved manifest digest, and the
costs `cfr-inputs values` computed from that same bundle. The output
folder receives one gzip file per own hand that has a real choice, under
`<role>/<hand key>.bin.gz`, and `shards.json`, which binds every file to its
bytes and to the bundle. `docs/policy-shards.md` is the format contract.
"""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import struct
from typing import Any, Iterable

from artifact_pipeline.pegging import ROLES, get_canonical_hands
from artifact_pipeline.six_layer_policy import DENOMINATOR, SixLayerPolicy

SCHEMA = "pegging-policy-shards.v2"
MAGIC = b"CPS2"
VALUES_PER_POINT = 100
NO_VALUE = 0xFFFF
PINNED_DIGESTS = Path(__file__).resolve().parents[1] / "native/cfr/digests.json"
RANK_LABELS = "A23456789TJQK"
DESCRIPTION = (
    "Rank-only CFR pegging policy for one seat and original four-card keep, "
    "rounded to integer counts out of 1000. Trained against a fixed discard "
    "population that was not jointly refined with it. A value is what a card "
    "costs against the best card, in hundredths of a point of expected pegging "
    "margin, the player's points minus the opponent's, when the opponent plays "
    "this policy and the player plays as well as possible afterwards. Values "
    "are against this policy only, not a perfect opponent, and ignore the "
    "player's discards and the starter."
)

Row = tuple[int, tuple[int, ...], tuple[int, ...], bool]


def hand_key(hand: Iterable[int]) -> str:
    """Spell zero-based ranks the way the app's play tables key a hand."""
    return "_".join(RANK_LABELS[rank] for rank in hand)


def encode_shard(rows: list[Row], values: bytes) -> bytes:
    """Lay one menu out column by column, so gzip sees runs of like bytes.

    `values` holds each action's cost, a little-endian unsigned 16-bit number,
    in the rows' order. Its two bytes stay together: a column of low bytes and
    one of high bytes compressed 5% worse.
    """
    histories, ranks, widths, support, counts = (bytearray() for _ in range(5))
    previous = 0
    for history, legal, weights, supported in rows:
        histories += struct.pack("<Q", history - previous)
        previous = history
        ranks += bytes((*legal, *(0,) * (4 - len(legal))))
        widths.append(len(legal))
        support.append(int(supported))
        counts += struct.pack(f"<{len(weights)}H", *weights)
    header = MAGIC + struct.pack("<I", len(widths))
    return bytes(header + histories + ranks + widths + support + counts + values)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _menus_sha256(policy: SixLayerPolicy) -> str:
    """Digest the bundle's menus as `cfr-inputs digests` does a full folder.

    The bundle leaves out the empty files of hands without a choice.
    """
    hands = get_canonical_hands()
    digests = {
        (menu["role"], tuple(menu["own_hand"])): menu["sha256"]
        for menu in policy.manifest["menus"]
    }
    lines = (
        digests.get((role, hand), _sha256(b"")) + "\n"
        for role in ROLES
        for hand in hands
    )
    return _sha256("".join(lines).encode())


def load_values(folder: Path, policy: SixLayerPolicy) -> bytes:
    """Read every action's cost, refusing any not computed from this policy."""
    record = json.loads((folder / "values.json").read_bytes())
    values = (folder / "values.bin").read_bytes()
    manifest = policy.manifest
    pinned = json.loads(PINNED_DIGESTS.read_bytes())["reproducible"]
    for name, digest in (
        ("policy", manifest["probabilities"]["sha256"]),
        ("prior", manifest["prior"]["sha256"]),
        ("offsets", manifest["offsets"]["sha256"]),
        ("menus", _menus_sha256(policy)),
        ("values", _sha256(values)),
        *((name, pinned[name]) for name in ("menus", "offsets", "trees")),
    ):
        if record[f"{name}_sha256"] != digest:
            raise ValueError(f"Values were computed from other bytes: {name}")
    if len(values) != manifest["probabilities"]["bytes"]:
        raise ValueError("Values must hold two bytes per policy action")
    return values


def check_values(rows: list[Row], values: bytes) -> None:
    """Require costs at exactly the supported rows, each with a best card."""
    every_cost = struct.unpack(f"<{len(values) // 2}H", values)
    start = 0
    for history, legal, _, supported in rows:
        costs = every_cost[start : start + len(legal)]
        start += len(legal)
        valued = min(costs) == 0 and max(costs) != NO_VALUE
        empty = min(costs) == NO_VALUE
        if not (valued if supported else empty):
            raise ValueError(f"Values disagree with support at history {history:#x}")


def _write_shard(
    output: Path, own: tuple[str, tuple[int, ...]], rows: list[Row], values: bytes
) -> dict[str, Any]:
    """Write one role and own hand's shard; return its index entry."""
    role, hand = own
    payload = encode_shard(rows, values)
    data = gzip.compress(payload, 9, mtime=0)
    name = f"{role.lower()}/{hand_key(hand)}.bin.gz"
    (output / name).parent.mkdir(parents=True, exist_ok=True)
    (output / name).write_bytes(data)
    return {
        "role": role,
        "own_hand": list(hand),
        "file": name,
        "rows": len(rows),
        "bytes": len(data),
        "sha256": _sha256(data),
        "payload_sha256": _sha256(payload),
    }


def open_approved(manifest_path: Path, manifest_sha256: str) -> SixLayerPolicy:
    """Load the policy, checking every file, only if its manifest is approved."""
    # The shards carry no fallback, so a later legacy edit does not matter. Nor
    # does a later change to the large files, which this copies. The menus are
    # read again when needed, and checked again each time.
    policy = SixLayerPolicy(manifest_path, rows_only=True)
    # The digest is of the bytes the loader parsed, not of a separate read.
    if policy.manifest_sha256 != manifest_sha256:
        policy.close()
        raise ValueError("Policy manifest differs from its approved digest")
    return policy


def export(
    manifest_path: Path, manifest_sha256: str, values_folder: Path, output: Path
) -> str:
    """Write every shard and the index; return the index's SHA-256."""
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"Output folder {output} must be empty")
    hands = get_canonical_hands()
    shards: list[dict[str, Any]] = []
    with open_approved(manifest_path, manifest_sha256) as policy:
        values = load_values(values_folder, policy)
        for key in range(len(ROLES) * len(hands)):
            rows = policy.menu_rows(key)
            if not rows:
                continue
            own = (ROLES[key // len(hands)], hands[key % len(hands)])
            slots = policy.menu_slots(key)
            costs = values[2 * slots.start : 2 * slots.stop]
            check_values(rows, costs)
            shards.append(_write_shard(output, own, rows, costs))
        index = {
            "schema": SCHEMA,
            "description": DESCRIPTION,
            "probability_denominator": DENOMINATOR,
            "values_per_point": VALUES_PER_POINT,
            "no_value": NO_VALUE,
            "values_sha256": _sha256(values),
            "policy_manifest_sha256": manifest_sha256,
            "behavioral_fingerprint": policy.behavioral_fingerprint,
            "shards": shards,
        }
    data = (json.dumps(index, sort_keys=True, separators=(",", ":")) + "\n").encode()
    (output / "shards.json").write_bytes(data)
    return _sha256(data)


def summarize(index: dict[str, Any]) -> str:
    """State what a page would download, so a size change is visible."""
    sizes = sorted(shard["bytes"] for shard in index["shards"])
    if not sizes:
        return "0 shards"
    return (
        f"{len(sizes)} shards, {sum(sizes)} bytes in all; "
        f"median {sizes[len(sizes) // 2]}, largest {sizes[-1]} bytes"
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy-manifest", type=Path, required=True)
    parser.add_argument("--policy-manifest-sha256", required=True)
    parser.add_argument("--values", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=True)
    digest = export(
        args.policy_manifest, args.policy_manifest_sha256, args.values, args.output
    )
    print(f"shards_index_sha256={digest}")
    print(summarize(json.loads((args.output / "shards.json").read_bytes())))


if __name__ == "__main__":  # pragma: no cover
    main()
