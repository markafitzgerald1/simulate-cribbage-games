"""Export the synthetic fixture bundle and read the shards back."""

import contextlib
import functools
import gzip
import hashlib
import io
import json
import mmap
from pathlib import Path
import random
import struct
import unittest
from unittest import mock

from artifact_pipeline import export_policy_shards
from artifact_pipeline.export_policy_shards import (
    check_values,
    encode_shard,
    export,
    hand_key,
    main,
    summarize,
)
from artifact_pipeline.pegging import ROLES, PolicyView, get_canonical_hands
from artifact_pipeline.six_layer_policy import SixLayerPolicy, verified_component
from artifact_pipeline.test_fixed_policy_fixtures import FIXTURE, bind, make_bundle
from artifact_pipeline.test_six_layer_policy import temporary_directory

NONE = 65535


def pack(*costs: int) -> bytes:
    return struct.pack(f"<{len(costs)}H", *costs)


def fixture_values() -> bytes:
    """Costs for the checked-in rows: distinct where a row has support.

    The first is 255, an ordinary cost that would mean no value in one byte.
    """
    values = b""
    for index, row in enumerate(json.loads(FIXTURE.read_text())["rows"]):
        costs = (255 + index, 0, 2060 + index) if row["support"] else (NONE,) * 3
        values += pack(*costs)
    return values


def write_values(folder: Path, manifest_path: Path, **changes: str) -> None:
    """Write what `cfr-inputs values` would for the bundle, and its pins."""
    folder.mkdir(exist_ok=True)
    manifest = json.loads(manifest_path.read_text())
    hands = get_canonical_hands()
    menus = {
        (menu["role"], tuple(menu["own_hand"])): menu for menu in manifest["menus"]
    }
    lines = [
        menus.get((role, hand), {"sha256": hashlib.sha256().hexdigest()})["sha256"]
        for role in ROLES
        for hand in hands
    ]
    digests = {
        "menus": hashlib.sha256("".join(f"{x}\n" for x in lines).encode()).hexdigest(),
        "trees": "7" * 64,
        "offsets": manifest["offsets"]["sha256"],
    }
    (folder / "pins.json").write_text(json.dumps({"reproducible": digests}))
    values = fixture_values()
    record = {
        **digests,
        "prior": manifest["prior"]["sha256"],
        "policy": manifest["probabilities"]["sha256"],
        "values": hashlib.sha256(values).hexdigest(),
        **changes,
    }
    (folder / "values.bin").write_bytes(values)
    (folder / "values.json").write_text(
        json.dumps({f"{name}_sha256": digest for name, digest in record.items()})
    )


def decode_shard(payload: bytes, magic: bytes = b"CPS2") -> list[tuple]:
    """Read the documented columns back into rows, each with its costs."""
    if payload[:4] != magic:
        raise ValueError("magic")
    (count,) = struct.unpack_from("<I", payload, 4)
    position = 8
    deltas = struct.unpack_from(f"<{count}Q", payload, position)
    position += 8 * count
    ranks = payload[position : position + 4 * count]
    position += 4 * count
    widths = payload[position : position + count]
    support = payload[position + count : position + 2 * count]
    position += 2 * count
    values = payload[position + 2 * sum(widths) :]
    rows, history, action = [], 0, 0
    for index, width in enumerate(widths):
        history += deltas[index]
        rows.append(
            (
                history,
                tuple(ranks[4 * index : 4 * index + width]),
                struct.unpack_from(f"<{width}H", payload, position + 2 * action),
                bool(support[index]),
                struct.unpack_from(f"<{width}H", values, 2 * action),
            )
        )
        action += width
    if len(values) != 2 * action:
        raise ValueError("trailing bytes")
    return rows


class BundleTestCase(unittest.TestCase):
    """Give each test the fixture bundle, its values and its pins."""

    def setUp(self):
        self.root = Path(self.enterContext(temporary_directory()))
        (self.root / "bundle").mkdir()
        self.manifest = make_bundle(self.root / "bundle")
        self.original = self.manifest.read_bytes()
        self.digest = hashlib.sha256(self.original).hexdigest()
        self.values = self.root / "values"
        write_values(self.values, self.manifest)
        self.enterContext(
            mock.patch.object(
                export_policy_shards, "PINNED_DIGESTS", self.values / "pins.json"
            )
        )


class ExportTest(BundleTestCase):
    def test_layout_is_pinned_byte_for_byte(self):
        rows = [(0, (2, 5), (1000, 0), True), (0x31, (0, 3, 9), (250, 0, 750), False)]
        columns = (
            b""
            + struct.pack("<I", 2)
            + struct.pack("<2Q", 0, 0x31)
            + bytes([2, 5, 0, 0, 0, 3, 9, 0])
            + bytes([2, 3])
            + bytes([1, 0])
            + struct.pack("<5H", 1000, 0, 250, 0, 750)
        )
        costs = bytes([0, 0, 12, 8, 255, 255, 255, 255, 255, 255])
        payload = encode_shard(rows, costs)
        # Version 1 was these columns under its own magic, so everything but
        # the magic and the new last column is unchanged.
        self.assertEqual(payload, b"CPS2" + columns + costs)
        self.assertEqual(
            decode_shard(payload),
            [(*rows[0], (0, 2060)), (*rows[1], (65535, 65535, 65535))],
        )
        with self.assertRaisesRegex(ValueError, "magic"):
            decode_shard(payload, magic=b"CPS1")

    def test_hand_key_spells_ranks_like_the_app(self):
        self.assertEqual(hand_key((0, 9, 10, 12)), "A_T_J_K")

    def test_every_menu_row_round_trips_and_is_bound(self):
        index_digest = export(
            self.manifest, self.digest, self.values, self.root / "out"
        )
        index_bytes = (self.root / "out" / "shards.json").read_bytes()
        self.assertEqual(index_digest, hashlib.sha256(index_bytes).hexdigest())
        index = json.loads(index_bytes)
        self.assertEqual(list(index), sorted(index))
        self.assertEqual(index["schema"], "pegging-policy-shards.v2")
        self.assertEqual(index["policy_manifest_sha256"], self.digest)
        source = json.loads(self.manifest.read_text())
        self.assertEqual(len(index["shards"]), len(source["menus"]))
        hands = get_canonical_hands()
        with SixLayerPolicy(self.manifest) as policy:
            self.assertEqual(
                index["behavioral_fingerprint"], policy.behavioral_fingerprint
            )
            for shard in index["shards"]:
                data = (self.root / "out" / shard["file"]).read_bytes()
                self.assertEqual(shard["bytes"], len(data))
                self.assertEqual(shard["sha256"], hashlib.sha256(data).hexdigest())
                payload = gzip.decompress(data)
                self.assertEqual(
                    shard["payload_sha256"], hashlib.sha256(payload).hexdigest()
                )
                key = ROLES.index(shard["role"]) * len(hands) + hands.index(
                    tuple(shard["own_hand"])
                )
                rows = decode_shard(payload)
                self.assertEqual([row[:4] for row in rows], policy.menu_rows(key))
                costs = [cost for row in rows for cost in row[4]]
                every_cost = struct.unpack("<12H", fixture_values())
                self.assertEqual(costs, list(every_cost[policy.menu_slots(key)]))
                self.assertEqual(shard["rows"], len(rows))
                self.assertEqual(
                    shard["file"],
                    f"{shard['role'].lower()}/{hand_key(shard['own_hand'])}.bin.gz",
                )

    def test_rows_match_the_checked_in_fixture_under_mask_two(self):
        # Expected rows come from the fixture's readable JSON, not the reader.
        # Mask 2 with bytes 2 and 1 tells the mask apart from a hard-coded 1.
        bundle = self.root / "bundle"
        fixture = json.loads(FIXTURE.read_text())["rows"]
        (bundle / "support.bin").write_bytes(
            bytes(2 if row["support"] else 1 for row in fixture)
        )
        manifest = json.loads(self.manifest.read_text())
        manifest["support"] = {**bind(bundle, "support.bin"), "mask": 2}
        self.manifest.write_text(json.dumps(manifest))
        digest = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        write_values(self.values, self.manifest)
        export(self.manifest, digest, self.values, self.root / "out")
        exported = {}
        for shard in json.loads((self.root / "out" / "shards.json").read_text())[
            "shards"
        ]:
            payload = gzip.decompress((self.root / "out" / shard["file"]).read_bytes())
            for row in decode_shard(payload):
                exported[(shard["role"], tuple(shard["own_hand"]), row[0])] = row[1:4]
        expected = {
            (
                row["role"],
                tuple(row["own_hand"]),
                sum((rank + 1) << (4 * i) for i, rank in enumerate(row["history"])),
            ): (tuple(row["actions"]), tuple(row["counts"]), bool(row["support"]))
            for row in fixture
        }
        self.assertEqual(exported, expected)

    def test_index_order_denominator_and_gzip_time_are_fixed(self):
        export(self.manifest, self.digest, self.values, self.root / "out")
        index = json.loads((self.root / "out" / "shards.json").read_text())
        self.assertEqual(index["probability_denominator"], 1000)
        self.assertEqual(index["values_per_point"], 100)
        self.assertEqual(index["no_value"], 65535)
        self.assertNotIn("value_cap", index)
        self.assertEqual(
            index["values_sha256"], hashlib.sha256(fixture_values()).hexdigest()
        )
        for limit in ("this policy only", "as well as possible", "discards"):
            self.assertRegex(index["description"], limit)
        hands = get_canonical_hands()
        keys = [
            (ROLES.index(shard["role"]), hands.index(tuple(shard["own_hand"])))
            for shard in index["shards"]
        ]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(len(set(keys)), len(keys))
        for shard in index["shards"]:
            header = (self.root / "out" / shard["file"]).read_bytes()[:8]
            self.assertEqual(header[4:8], b"\0\0\0\0")

    def test_rejects_a_manifest_swapped_while_loading(self):
        # A changed field, and the same fields in other bytes: only the exact
        # approved bytes may be loaded, since equal-looking JSON can differ.
        changed = json.loads(self.manifest.read_text())
        changed["support"]["mask"] = 2
        same = json.loads(self.manifest.read_text())
        load = SixLayerPolicy
        for swapped in (json.dumps(changed), json.dumps(same, indent=1)):

            def swap_then_load(path, text=swapped, **options):
                Path(path).write_text(text, encoding="utf-8")
                return load(path, **options)

            with self.subTest(swapped=swapped[:40]), mock.patch(
                "artifact_pipeline.export_policy_shards.SixLayerPolicy",
                side_effect=swap_then_load,
            ):
                self.manifest.write_bytes(self.original)
                with self.assertRaisesRegex(ValueError, "approved digest"):
                    export(self.manifest, self.digest, self.values, self.root / "out")

    def test_a_later_legacy_edit_does_not_block_the_export(self):
        # The shards hold no fallback. Playing the same bundle still needs the
        # engine it was made with, so only the export may skip that check.
        manifest = json.loads(self.original)
        manifest["fallback"]["source_sha256"] = "0" * 64
        self.manifest.write_text(json.dumps(manifest))
        digest = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        export(self.manifest, digest, self.values, self.root / "out")
        with self.assertRaisesRegex(ValueError, "Fallback identity"):
            SixLayerPolicy(self.manifest)

    def test_export_is_byte_reproducible(self):
        first = export(self.manifest, self.digest, self.values, self.root / "first")
        second = export(self.manifest, self.digest, self.values, self.root / "second")
        self.assertEqual(first, second)

    def test_rejects_a_manifest_other_than_the_approved_one(self):
        with self.assertRaisesRegex(ValueError, "approved digest"):
            export(self.manifest, "0" * 64, self.values, self.root / "out")

    def test_rejects_values_computed_from_anything_else(self):
        # One changed digest at a time; each names the input that differs.
        for name in ("policy", "prior", "offsets", "menus", "trees", "values"):
            write_values(self.values, self.manifest, **{name: "0" * 64})
            with self.subTest(name=name), self.assertRaisesRegex(
                ValueError, f"other bytes: {name}"
            ):
                export(self.manifest, self.digest, self.values, self.root / "out")

    def test_rejects_a_bundle_made_from_other_menus_or_offsets(self):
        # The values and the pins agree, but the bundle holds other rows.
        for name in ("menus", "offsets"):
            write_values(self.values, self.manifest, **{name: "0" * 64})
            pins = json.loads((self.values / "pins.json").read_text())
            pins["reproducible"][name] = "0" * 64
            (self.values / "pins.json").write_text(json.dumps(pins))
            with self.subTest(name=name), self.assertRaisesRegex(
                ValueError, f"other bytes: {name}"
            ):
                export(self.manifest, self.digest, self.values, self.root / "out")

    def test_rejects_inputs_other_than_the_pinned_ones(self):
        # The bundle and the values agree, but not with this source's pins.
        for name in ("menus", "offsets", "trees"):
            write_values(self.values, self.manifest)
            pins = json.loads((self.values / "pins.json").read_text())
            pins["reproducible"][name] = "0" * 64
            (self.values / "pins.json").write_text(json.dumps(pins))
            with self.subTest(name=name), self.assertRaisesRegex(
                ValueError, f"other bytes: {name}"
            ):
                export(self.manifest, self.digest, self.values, self.root / "out")

    def test_rejects_values_of_another_length(self):
        # The last is what a run from before the costs took two bytes wrote.
        right = fixture_values()
        for wrong in (right[:-1], right + b"\0", right[:-2], right[::2]):
            digest = hashlib.sha256(wrong).hexdigest()
            write_values(self.values, self.manifest, values=digest)
            (self.values / "values.bin").write_bytes(wrong)
            with self.subTest(size=len(wrong)), self.assertRaisesRegex(
                ValueError, "two bytes per policy action"
            ):
                export(self.manifest, self.digest, self.values, self.root / "out")

    def test_rejects_values_that_disagree_with_support(self):
        # The second row is wrong, so a check that never advances passes it.
        first = (0, (2, 5), (1000, 0), True)
        for supported, costs in (
            (True, (NONE, NONE, NONE)),
            (True, (0, NONE, 3)),
            (True, (1, 2, 3)),
            (True, (256, 512, 768)),
            (False, (0, 1, 2)),
            (False, (7, NONE, NONE)),
            (False, (255, 255, 255)),
        ):
            row = (0x31, (0, 3, 9), (250, 0, 750), supported)
            with self.subTest(supported=supported, costs=costs):
                with self.assertRaisesRegex(ValueError, "history 0x31"):
                    check_values([first, row], pack(4, 0, *costs))

    def test_output_folder_must_be_empty(self):
        (self.root / "out").mkdir()
        (self.root / "out" / "stale").write_text("")
        with self.assertRaisesRegex(ValueError, "must be empty"):
            export(self.manifest, self.digest, self.values, self.root / "out")

    def test_main_prints_the_index_digest(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            main(
                [
                    "--policy-manifest",
                    str(self.manifest),
                    "--policy-manifest-sha256",
                    self.digest,
                    "--values",
                    str(self.values),
                    "--output",
                    str(self.root / "out"),
                ]
            )
        index = (self.root / "out" / "shards.json").read_bytes()
        digest = hashlib.sha256(index).hexdigest()
        first, second = output.getvalue().splitlines()
        self.assertEqual(first, f"shards_index_sha256={digest}")
        self.assertEqual(second, summarize(json.loads(index)))

    def test_summary_of_no_shards_says_so(self):
        self.assertEqual(summarize({"shards": []}), "0 shards")

    def test_summary_names_count_total_median_and_largest(self):
        index = {"shards": [{"bytes": size} for size in (30, 10, 20, 40)]}
        self.assertEqual(
            summarize(index),
            "4 shards, 100 bytes in all; median 30, largest 40 bytes",
        )


class MenuRowsTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(temporary_directory()))
        self.manifest = make_bundle(root)

    def test_a_hand_without_a_menu_yields_nothing(self):
        source = json.loads(self.manifest.read_text())
        hands = get_canonical_hands()
        listed = {
            ROLES.index(menu["role"]) * len(hands)
            + hands.index(tuple(menu["own_hand"]))
            for menu in source["menus"]
        }
        missing = next(key for key in range(2 * len(hands)) if key not in listed)
        with SixLayerPolicy(self.manifest) as policy:
            self.assertEqual(policy.menu_rows(missing), [])

    def test_menu_slots_cover_every_action_once_in_order(self):
        with SixLayerPolicy(self.manifest) as policy:
            end = 0
            for key in range(2 * len(get_canonical_hands())):
                slots = policy.menu_slots(key)
                self.assertEqual(slots.start, end)
                rows = policy.menu_rows(key)
                end = slots.start + sum(len(row[1]) for row in rows)
                self.assertEqual(slots.stop, end)
            self.assertEqual(end, 12)

    def test_rows_taken_do_not_block_closing_or_eviction(self):
        source = json.loads(self.manifest.read_text())
        hands = get_canonical_hands()
        keys = [
            ROLES.index(menu["role"]) * len(hands)
            + hands.index(tuple(menu["own_hand"]))
            for menu in source["menus"]
        ]
        policy = SixLayerPolicy(self.manifest, cache_limit=1)
        rows = [policy.menu_rows(key) for key in keys]
        policy.close()
        self.assertTrue(all(rows))

    def test_a_policy_opened_for_its_rows_never_chooses_a_card(self):
        view = PolicyView(
            role="Pone",
            own_remaining=(0, 0, 1, 8),
            count=0,
            sequence=(),
            public_history=(),
            opponent_remaining_count=4,
            passed_roles=(),
        )
        with SixLayerPolicy(self.manifest) as policy:
            self.assertLessEqual({policy.select_rank(view, random.Random(0))}, {0, 8})
        with SixLayerPolicy(self.manifest, rows_only=True) as policy:
            with self.assertRaisesRegex(RuntimeError, "rows only"):
                policy.select_rank(view, random.Random(0))

    def test_a_closed_policy_yields_no_rows(self):
        for rows_only in (False, True):
            policy = SixLayerPolicy(self.manifest, rows_only=rows_only)
            buffers = vars(policy)["_buffers"]
            self.assertTrue(buffers)
            policy.close()
            # The copies are about 0.4 GB for the full policy.
            self.assertFalse(buffers)
            for read in (policy.menu_rows, policy.menu_slots):
                with self.subTest(rows_only=rows_only, read=read.__name__):
                    with self.assertRaisesRegex(RuntimeError, "closed"):
                        read(0)


class ChangedFilesTest(BundleTestCase):
    """Use only the bytes that were checked, whatever the files become."""

    def test_a_file_changed_during_the_export_never_reaches_a_shard(self):
        # One test for a change that stays and one that is put back at once:
        # checking the files again at the end would miss the second.
        export(self.manifest, self.digest, self.values, self.root / "clean")
        clean = self.contents(self.root / "clean")
        read_rows = SixLayerPolicy.menu_rows
        changes = {
            "probabilities.bin": struct.pack("<3H", 0, 500, 500),
            "support.bin": b"\0",
        }
        for name, data in changes.items():
            path = self.root / "bundle" / name
            original = path.read_bytes()
            self.assertNotEqual(original[: len(data)], data)

            def read_changed(policy, key, *, put_back, files=(path, data, original)):
                with files[0].open("r+b") as file:
                    file.write(files[1])
                rows = read_rows(policy, key)
                if put_back:
                    files[0].write_bytes(files[2])
                return rows

            for put_back in (True, False):
                out = self.root / f"{name}-{put_back}"
                with self.subTest(name=name, put_back=put_back), mock.patch.object(
                    SixLayerPolicy,
                    "menu_rows",
                    functools.partialmethod(read_changed, put_back=put_back),
                ):
                    export(self.manifest, self.digest, self.values, out)
                    self.assertEqual(self.contents(out), clean)
            path.write_bytes(original)

    def test_a_menu_changed_during_the_export_is_refused(self):
        # Menus are read again when their rows are, so a changed one must fail.
        menu = self.root / "bundle" / json.loads(self.original)["menus"][0]["file"]
        data = menu.read_bytes()

        def change_then_load(folder, policy, load=export_policy_shards.load_values):
            menu.write_bytes(bytes([data[0] ^ 1]) + data[1:])
            return load(folder, policy)

        with mock.patch.object(export_policy_shards, "load_values", change_then_load):
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                export(self.manifest, self.digest, self.values, self.root / "out")
        self.assertFalse((self.root / "out" / "shards.json").exists())

    def test_every_component_is_used_as_it_was_when_checked(self):
        # Each file is wrong whenever it is not being checked.
        export(self.manifest, self.digest, self.values, self.root / "clean")
        checked = set()

        def check_then_change(root, spec, copy=False, *, real=verified_component):
            path = root / spec["file"]
            data = path.read_bytes()
            path.write_bytes(originals.setdefault(path, data))
            result = real(root, spec, copy)
            if data:
                checked.add(path.name)
                with path.open("r+b") as file:
                    file.write(bytes(byte ^ 1 for byte in originals[path]))
            return result

        originals = {}
        with mock.patch(
            "artifact_pipeline.six_layer_policy.verified_component", check_then_change
        ):
            export(self.manifest, self.digest, self.values, self.root / "out")
        self.assertEqual(
            self.contents(self.root / "out"), self.contents(self.root / "clean")
        )
        manifest = json.loads(self.original)
        names = {Path(menu["file"]).name for menu in manifest["menus"]}
        names |= {"probabilities.bin", "offsets.bin", "support.bin", "prior.bin"}
        self.assertEqual(checked, names)

    def contents(self, folder):
        """Return every file's bytes by its name in the folder."""
        return {
            str(path.relative_to(folder)): path.read_bytes()
            for path in folder.rglob("*")
            if path.is_file()
        }

    def test_playing_maps_the_files_so_that_workers_share_them(self):
        self.assertEqual(self.held_types(rows_only=False), {mmap.mmap})
        self.assertEqual(self.held_types(rows_only=True), {bytes})

    def held_types(self, **options):
        """Return the types of all file data a policy loads, and of what it holds."""
        types = set()

        def record(*args):
            data = verified_component(*args)
            types.add(type(data))
            return data

        with mock.patch(
            "artifact_pipeline.six_layer_policy.verified_component", record
        ), SixLayerPolicy(self.manifest, **options) as policy:
            policy.menu_rows(self.first_key())
            held = vars(policy)
            self.assertTrue(held["_buffers"] and held["_cache"])
            for name in ("_buffers", "_cache"):
                types.update(map(type, held[name].values()))
        return types

    def first_key(self):
        """Return the first own hand that has a menu."""
        menu = json.loads(self.original)["menus"][0]
        hand = get_canonical_hands().index(tuple(menu["own_hand"]))
        return ROLES.index(menu["role"]) * 1820 + hand


if __name__ == "__main__":
    unittest.main()
