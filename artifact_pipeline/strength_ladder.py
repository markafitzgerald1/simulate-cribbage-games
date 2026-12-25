"""Run the issue #263 strength ladder from the command line.

Rungs differ only in pegging: random, the legacy heuristic, and a CFR+
six-layer policy loaded from a verified bundle. Every rung shares one
discard rule, either the frozen rank-only discard population bound into
that bundle's manifest or uniformly random keeps, so a rung's edge over the
one below it measures pegging alone. A --table-player instead discards as
the cribbage-trainer app advises from a crib and a play table, with any of
the three pegging policies; the report records each table's SHA-256. The
table counts the CFR policy's
calls by what it did: heuristic fallbacks (no stored menu), off-support
calls (zero opponent reach under its saved policy and prior; it still
samples its stored row), and all calls including forced ones. Results go to
stdout as a Markdown table and, optionally, to a JSON file holding every
match in both orientations.

Parallel workers are forked, so --workers above 1 needs a platform with the
fork start method. Writing --output needs directory descriptor support.

Usage:
    python -m artifact_pipeline.strength_ladder \\
        --policy-manifest <bundle>/policy.json --pairs 50000 --workers 8
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack, suppress
from dataclasses import dataclass
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import platform
import random
import re
import secrets
from stat import S_ISDIR
from typing import Any, Mapping, Sequence

# cspell:words fstat O_WRONLY O_CREAT O_RDONLY

from artifact_pipeline.fixed_play_inputs import load_fixed_discards
from artifact_pipeline.generate_play_table import DiscardPolicy
from artifact_pipeline.ladder_game import (
    TARGET_SCORE,
    DiscardRule,
    LadderPlayer,
    PhysicalCard,
    RandomDiscardRule,
    RandomPeggingPolicy,
    Split,
)
from artifact_pipeline.ladder_match import MatchAccumulator, run_ladder
from artifact_pipeline.pegging import LegacyHeuristicPolicy, PeggingPolicy
from artifact_pipeline.six_layer_policy import SixLayerPolicy, parse_manifest
from artifact_pipeline.legacy_discards import LEGACY_RULES
from artifact_pipeline.legacy_engine import LEGACY_SHA256
from artifact_pipeline.table_discards import (
    TableDiscardRule,
    load_crib_table,
    load_play_table,
)

SCHEMA = "cribbage-strength-ladder.v1"
RULES: dict[str, DiscardRule] = {
    **LEGACY_RULES,
    "hand-48": TableDiscardRule(hand_starters=48),
}
RUNGS = ("random", "heuristic", "cfr")


@dataclass(frozen=True)
class RankDiscardRule:  # pylint: disable=too-few-public-methods
    """Keep the ranks a complete rank-only discard policy names.

    Ranks fix the keep. Among cards of a kept rank, the seat's discard
    stream picks which to keep, so no suit is favoured.
    """

    policy: DiscardPolicy

    def select_discard(
        self, role: str, dealt: Sequence[PhysicalCard], rng: random.Random
    ) -> Split:
        """Return the policy's keep and the two remaining cards."""
        shuffled = sorted(dealt)
        rng.shuffle(shuffled)
        kept = self.policy.keep_physical_cards(role, shuffled)
        for card in kept:
            shuffled.remove(card)
        return tuple(sorted(kept)), tuple(sorted(shuffled))


def _validate_extras(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> dict[str, str]:
    """Check the table and rule players; return each one's pegging by name."""
    extras = [*args.table_player, *args.rule_player]
    styles = extra_pegging(args)
    if len(styles) != len(extras) or set(styles) & set(RUNGS):
        parser.error(
            f"--table-player and --rule-player names must be distinct and not in "
            f"{RUNGS}"
        )
    if set(styles.values()) - set(RUNGS):
        parser.error(f"--table-player and --rule-player pegging must be one of {RUNGS}")
    if any(player[2] not in RULES for player in args.rule_player):
        parser.error(f"--rule-player rule must be one of {sorted(RULES)}")
    missing = [
        path
        for player in args.table_player
        for path in player[2:]
        if path != "none" and not Path(path).is_file()
    ]
    if missing:
        parser.error(f"--table-player files not found: {', '.join(missing)}")
    return styles


def _validate(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    styles = _validate_extras(parser, args)
    known = set(RUNGS) | set(styles)
    names = args.rungs
    if len(names) < 2 or len(set(names)) != len(names) or set(names) - known:
        parser.error(f"--rungs needs two or more distinct names from {sorted(known)}")
    pegging = {styles.get(name, name) for name in names}
    uses_bundle_discards = bool(set(names) & set(RUNGS))
    needs_bundle = (
        args.discards == "bundle" and uses_bundle_discards
    ) or "cfr" in pegging
    if needs_bundle != bool(args.policy_manifest):
        parser.error(
            "--policy-manifest is needed for bundle discards or the cfr rung, "
            "and only then"
        )
    if min(args.pairs, args.workers, args.cache_limit) < 1:
        parser.error("--pairs, --workers and --cache-limit must be positive")
    if args.workers > 1 and "fork" not in multiprocessing.get_all_start_methods():
        parser.error("--workers above 1 needs the fork start method")
    if args.output:
        _validate_output(parser, args)


def _validate_output(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if os.open not in os.supports_dir_fd:
        parser.error("--output needs directory descriptor support")
    try:
        args.output = args.output.resolve()
        directory = args.output.parent.stat(follow_symlinks=False)
    except OSError as error:
        parser.error(f"--output directory cannot be accessed: {error.filename}")
    if not S_ISDIR(directory.st_mode):
        parser.error(f"--output directory is not a directory: {args.output.parent}")
    if args.output.is_dir():
        parser.error(f"--output must name a file: {args.output} is a directory")
    args.output_directory_stat = directory
    if args.policy_manifest and _aliases_bundle(args.output, args.policy_manifest):
        parser.error("--output must not be, or link to, a file of the bundle")
    if args.output.exists() and any(
        path != "none" and args.output.samefile(path)
        for player in args.table_player
        for path in player[2:]
    ):
        parser.error("--output must not be a table file")


def _aliases_bundle(output: Path, manifest: Path) -> bool:
    """Return whether writing output could touch a file of the bundle."""
    bundle = manifest.parent
    if output.resolve().is_relative_to(bundle):
        return True
    if not output.exists():
        return False
    target = output.stat()
    return any(
        path.is_file()
        and (path.stat().st_dev, path.stat().st_ino) == (target.st_dev, target.st_ino)
        for path in bundle.rglob("*")
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse and check the ladder's command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", maxsplit=1)[0])
    parser.add_argument("--policy-manifest", type=Path)
    parser.add_argument(
        "--policy-manifest-sha256", help="refuse a manifest with other bytes"
    )
    parser.add_argument("--discards", choices=("bundle", "random"), default="bundle")
    parser.add_argument("--rungs")
    parser.add_argument(
        "--table-player",
        nargs=4,
        action="append",
        default=[],
        metavar=("NAME", "PEGGING", "CRIB", "PLAY"),
        help="a player discarding by the app's tables; CRIB or PLAY may be none",
    )
    parser.add_argument(
        "--rule-player",
        nargs=3,
        action="append",
        default=[],
        metavar=("NAME", "PEGGING", "RULE"),
        help=f"a player discarding by an older rule: one of {', '.join(RULES)}",
    )
    parser.add_argument("--pairs", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--cache-limit", type=int, default=4096)
    parser.add_argument("--cross-table", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    args.rungs = (
        [name.strip() for name in args.rungs.split(",")]
        if args.rungs is not None
        else [
            *RUNGS,
            *(player[0] for player in [*args.rule_player, *args.table_player]),
        ]
    )
    if args.policy_manifest:
        # Load components, discards and the output guard from one directory,
        # even when the manifest path is a symbolic link.
        args.policy_manifest = args.policy_manifest.resolve()
    _validate(parser, args)
    return args


def _load_bundle(
    args: argparse.Namespace, stack: ExitStack, provenance: dict[str, Any]
) -> tuple[SixLayerPolicy | None, Mapping[str, Any]]:
    manifest_bytes = args.policy_manifest.read_bytes()
    digest = hashlib.sha256(manifest_bytes).hexdigest()
    if args.policy_manifest_sha256 not in (None, digest):
        raise ValueError(f"Policy manifest SHA-256 is {digest}, not the one given")
    provenance["policy_manifest_sha256"] = digest
    policy = None
    if needs_policy(args):
        policy = stack.enter_context(
            SixLayerPolicy(
                args.policy_manifest,
                cache_limit=args.cache_limit,
                manifest_bytes=manifest_bytes,
            )
        )
        manifest = policy.manifest
        provenance["policy_fingerprint"] = policy.behavioral_fingerprint
    else:
        manifest = parse_manifest(manifest_bytes)
    return policy, manifest


def extra_pegging(args: argparse.Namespace) -> dict[str, str]:
    """Return each table and rule player's pegging, by name."""
    return {player[0]: player[1] for player in [*args.table_player, *args.rule_player]}


def needs_policy(args: argparse.Namespace) -> bool:
    """Return whether any chosen rung pegs with the CFR policy."""
    styles = extra_pegging(args)
    return any(styles.get(name, name) == "cfr" for name in args.rungs)


def _load_table(path: str, provenance: dict[str, str], label: str) -> Any:
    if path == "none":
        return None
    data = Path(path).read_bytes()
    provenance[f"{label}_sha256"] = hashlib.sha256(data).hexdigest()
    table = json.loads(data)
    if not isinstance(table, dict):
        raise ValueError(f"{label} table is not a JSON object: {path}")
    return table


def _table_rule(player: Sequence[str], provenance: dict[str, Any]) -> DiscardRule:
    record = {"pegging": player[1]}
    provenance.setdefault("table_players", {})[player[0]] = record
    crib = _load_table(player[2], record, "crib")
    play = _load_table(player[3], record, "play")
    return TableDiscardRule(
        None if crib is None else load_crib_table(crib),
        None if play is None else load_play_table(play),
    )


def _extra_player(
    args: argparse.Namespace, name: str, provenance: dict[str, Any]
) -> tuple[DiscardRule, str, str] | None:
    """Return a table or rule player's discard rule, pegging and label."""
    for player in args.table_player:
        if player[0] == name:
            return _table_rule(player, provenance), player[1], "app-table"
    for _, style, rule in (p for p in args.rule_player if p[0] == name):
        record = {"pegging": style, "rule": rule}
        if rule in LEGACY_RULES:
            # A bundle's check can miss an edit to a keep function.
            record["simulator_sha256"] = LEGACY_SHA256
        provenance.setdefault("rule_players", {})[name] = record
        return RULES[rule], style, rule
    return None


def _aliases_component(output: Path, root: Path, manifest: Mapping[str, Any]) -> bool:
    if not output.exists():
        return False
    specs = (
        manifest["discard_population"],
        manifest["probabilities"],
        manifest["offsets"],
        manifest["support"],
        manifest["prior"],
        *manifest["menus"],
    )
    target = output.stat()
    for spec in specs:
        name = spec.get("file")
        if not isinstance(name, str) or not name:
            continue
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            continue
        component = root / relative
        if component.is_file() and os.path.samestat(target, component.stat()):
            return True
    return False


def build_players(
    args: argparse.Namespace, stack: ExitStack
) -> tuple[list[LadderPlayer], dict[str, Any]]:
    """Return the ladder's players, bottom rung first, and their provenance."""
    provenance: dict[str, Any] = {"discards": args.discards}
    policy: SixLayerPolicy | None = None
    manifest: Mapping[str, Any] = {}
    if args.policy_manifest:
        policy, manifest = _load_bundle(args, stack, provenance)
        # Also protect manifest members that this run does not load. An input
        # behind a directory symlink may be absent from the bundle walk.
        if args.output and _aliases_component(
            args.output, args.policy_manifest.parent, manifest
        ):
            raise ValueError("--output must not link to a file of the bundle")
    discard_rule: DiscardRule = RandomDiscardRule()
    if args.discards == "bundle" and set(args.rungs) & set(RUNGS):
        population = manifest["discard_population"]
        discard_rule = RankDiscardRule(
            load_fixed_discards(args.policy_manifest.parent, population)
        )
        provenance["discard_population_sha256"] = population["sha256"]
    pegging: dict[str, tuple[PeggingPolicy, str]] = {
        "random": (RandomPeggingPolicy(), "uniformly random playable card"),
        "heuristic": (LegacyHeuristicPolicy(), "legacy simulator's default play"),
    }
    if policy is not None:
        pegging["cfr"] = (policy, "CFR+ six-layer policy from the bundle")
    players = []
    for name in args.rungs:
        rule, style, discards = _extra_player(args, name, provenance) or (
            discard_rule,
            name,
            args.discards,
        )
        players.append(
            LadderPlayer(
                name,
                rule,
                pegging[style][0],
                f"{discards} discards, {pegging[style][1]}",
            )
        )
    return players, provenance


def build_report(
    args: argparse.Namespace,
    players: Sequence[LadderPlayer],
    provenance: Mapping[str, Any],
    results: Mapping[tuple[str, str], MatchAccumulator],
) -> dict[str, Any]:
    """Return the JSON report: inputs, rungs and every match both ways."""
    return {
        "schema": SCHEMA,
        "seed": args.seed,
        "pairs_per_match": args.pairs,
        "target_score": TARGET_SCORE,
        "cross_table": args.cross_table,
        "python": platform.python_version(),
        "provenance": dict(provenance),
        "rungs": [{"name": p.name, "description": p.description} for p in players],
        "matches": [
            {"player": player, "opponent": opponent, **match.summary()}
            for (player, opponent), match in sorted(results.items())
        ],
    }


def _plus_minus(value: float | None, error: float | None, scale: float = 1) -> str:
    if value is None:
        return "n/a"
    if error is None:
        return f"{scale * value:.2f}"
    return f"{scale * value:.2f} +/- {scale * error:.2f}"


def _decisions(match: Mapping[str, Any]) -> str:
    if not match["policy_decisions"]:
        return "n/a"
    totals: Counter[str] = Counter()
    for counts in match["policy_decisions"].values():
        totals.update(counts)
    return (
        f"{totals['missing_menu_fallback']:,} / {totals['off_support']:,} "
        f"/ {sum(totals.values()):,}"
    )


def _markdown_name(name: str, *, table_cell: bool = False) -> str:
    name = " ".join(name.splitlines())
    if re.search(r":[a-zA-Z0-9_+-]+:", name):
        # A bare link can absorb a code span around just the shortcode.
        fence = "`" * (max(map(len, re.findall(r"`+", name)), default=0) + 1)
        if table_cell:
            name = name.replace("|", r"\|")
        return f"{fence} {name} {fence}"
    return re.sub(r"([\\`*_\[\]<>|~&])", r"\\\1", name)


def format_summary(report: Mapping[str, Any]) -> str:
    """Return a Markdown table of each higher rung against each lower one."""
    names = [rung["name"] for rung in report["rungs"]]
    by_pair = {(m["player"], m["opponent"]): m for m in report["matches"]}
    tables = list(report["provenance"].get("table_players", {}))
    rules = list(report["provenance"].get("rule_players", {}))
    discards = (
        [f"app-table discards for {', '.join(map(_markdown_name, tables))}"]
        if tables
        else []
    )
    if rules:
        discards.insert(
            0, f"older-rule discards for {', '.join(map(_markdown_name, rules))}"
        )
    if set(names) - set(tables) - set(rules):
        discards.insert(0, f"{report['provenance']['discards']} discards")
    lines = [
        f"{report['pairs_per_match']:,} deal pairs per match, seed {report['seed']}, "
        f"{'; '.join(discards)}. Win rate and Elo are for the "
        "upper rung; +/- is one standard error over deal pairs.",
        "",
        "| Rung vs lower | Win % | Elo | Won both / split / lost both "
        "| Point margin | CFR calls: fallback / off-support / all |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for high in range(1, len(names)):
        for low in range(high):
            match = by_pair.get((names[high], names[low]))
            if match is None:
                continue
            win, outcomes = match["win_rate"], match["pair_outcomes"]
            margin = match["point_margin"]
            upper = _markdown_name(names[high], table_cell=True)
            lower = _markdown_name(names[low], table_cell=True)
            lines.append(
                f"| {upper} vs {lower} "
                f"| {_plus_minus(win['mu'], win['se'], 100)} "
                f"| {_plus_minus(match['elo'], match['elo_se'])} "
                f"| {outcomes['both_won']:,} / {outcomes['split']:,} "
                f"/ {outcomes['both_lost']:,} "
                f"| {_plus_minus(margin['mu'], margin['se'])} | {_decisions(match)} |"
            )
    return "\n".join(lines)


def _require_same_directory(directory: int, expected: os.stat_result) -> None:
    if not os.path.samestat(os.fstat(directory), expected):
        raise ValueError("--output directory changed during the run")


def _write_report(output: Path, directory: int, report: Mapping[str, Any]) -> None:
    _require_same_directory(directory, output.parent.stat(follow_symlinks=False))
    # Keep creation, replacement and cleanup in the directory opened before
    # play, even if a parent is swapped after the check above.
    temporary = f".ladder-{secrets.token_hex(16)}"
    descriptor = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(report, indent=2) + "\n")
        os.replace(temporary, output.name, src_dir_fd=directory, dst_dir_fd=directory)
    except BaseException:
        with suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=directory)
        raise


def main(argv: Sequence[str] | None = None) -> int:
    """Play the ladder, print its summary and optionally write the report."""
    args = parse_args(argv)
    with ExitStack() as output_resources:
        directory = None
        if args.output:
            directory = os.open(
                args.output.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            )
            output_resources.callback(os.close, directory)
            _require_same_directory(directory, args.output_directory_stat)
        with ExitStack() as policy_resources:
            players, provenance = build_players(args, policy_resources)
            results = run_ladder(
                players,
                args.pairs,
                args.seed,
                cross_table=args.cross_table,
                workers=args.workers,
            )
        report = build_report(args, players, provenance, results)
        try:
            if directory is not None:
                _write_report(args.output, directory, report)
        finally:
            # A failed write must not lose the whole run.
            print(format_summary(report))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
