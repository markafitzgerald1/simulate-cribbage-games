# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Golden regression suite and generator for ``simulate_cribbage_games.py``.

Each case executes ``simulate_cribbage_games.py`` in a fresh temporary working
directory with an empty tally shelf, ``PYTHONHASHSEED=0``, and a fixed
``random.seed(12345)`` wrapper matching ``scratch/verify_upgrade.py``. A case
with ``GOLDEN_SETUP`` commands runs them first, seeded the same way, in the
same directory; only the case's own output is compared.

Case F uses simulation-based discard and play with incomplete-game estimates.
It tallies 2,000 games first so some lookups hit. The golden records misses
and game-point statistics. A separate check asserts the estimated win rates.

These golden files record what the legacy simulator does now, not what it should
do. They exist to catch unintended changes, and they are not evidence that
the recorded behavior is correct. Correctness belongs in unit tests that
assert the rules. A golden that changes because a bug was fixed is
regenerated, and its diff is reviewed. Comparison is exact after normalizing
timing figures in the simulator's performance lines and trailing newlines.

Two rollout fixes changed these snapshots:
- #267 passes scores in the current hand's pone-dealer order. Cases B, C
  and E changed. Case F also reaches even-numbered hands with swapped roles.
- #268 starts play rollouts from the hand-start scores, so replaying the
  starter and earlier pegging counts those points once. Cases B and E
  changed. Case F also uses simulation-based play.

README smoke-test coverage. Case names carry the README line number each
command had when the suite was written (2026-11-26):
- Commands with ``--process-count 2`` (readme_533, readme_547b) run with one
  process, because spawned workers under ``runpy.run_path`` hang on macOS and
  cannot share the parent's random seed deterministically. Their golden files
  match the default-worker cases readme_532 and readme_547a and say nothing
  about multi-process behavior. Commands with ``--infinite-game-count`` run a
  small finite count.
- Not covered: the two interactive play-against commands. Case E covers the
  interactive play coach instead: first pone's plays come from a scripted card
  cycle, and the game reaches a hand with swapped roles near 121.
"""

from __future__ import annotations

import argparse
import contextlib
import difflib
import fcntl
from multiprocessing import synchronize
import os
from pathlib import Path
import re
import select
import shelve
import signal
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent
SIMULATOR_SCRIPT = REPO_ROOT / "simulate_cribbage_games.py"
GOLDEN_DIR = REPO_ROOT / "tests" / "golden" / "legacy"
TALLY_SHELF_NAME = "start_of_hand_position_results_tallies_shelf"
CASE_TIMEOUT_SECONDS = 120
PERFORMANCE_LINE = re.compile(
    r"^(Simulated [0-9]+ games(?: with [0-9]+ worker processes)? at )"
    r"-?[0-9]+\.[0-9]{3} games/s \(-?[0-9]+ ns/game\) in "
    r"-?[0-9]+(?:\.[0-9]+)?(?:e[+-][0-9]+)? s$",
    re.MULTILINE,
)

SEED_PREFIX = (
    "import random; random.seed(12345); import sys; "
    "sys.argv = ['simulate_cribbage_games.py'] + {args}; "
    "import runpy; runpy.run_path({script_path}, run_name='__main__')"
)

GOLDEN_CASES: dict[str, list[str]] = {
    "readme_526_basic_hands": ["--game-count", "10"],
    "readme_527_basic_games": ["--game-count", "10", "--unlimited-hands-per-game"],
    "readme_528_summary_hands": [
        "--game-count",
        "50",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
    ],
    "readme_529_summary_games": [
        "--game-count",
        "20",
        "--games-per-update",
        "10",
        "--unlimited-hands-per-game",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
    ],
    "readme_530_random_pone": [
        "--game-count",
        "20",
        "--games-per-update",
        "10",
        "--unlimited-hands-per-game",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--first-pone-keep-random",
        "--first-pone-play-random",
    ],
    "readme_531_random_dealer": [
        "--game-count",
        "20",
        "--games-per-update",
        "10",
        "--unlimited-hands-per-game",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--first-dealer-keep-random",
        "--first-dealer-play-random",
    ],
    "readme_532_fixed_pone": [
        "--first-pone-dealt-cards",
        "AC,2D,3H,4S,5C,6D",
        "--first-pone-kept-cards",
        "2D,3H,4S,5C",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "50",
    ],
    "readme_533_fixed_pone_single_process": [
        "--first-pone-dealt-cards",
        "AC,2D,3H,4S,5C,6D",
        "--first-pone-kept-cards",
        "2D,3H,4S,5C",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "50",
        "--process-count",
        "1",
    ],
    "readme_534_fixed_dealer": [
        "--first-dealer-dealt-cards",
        "AC,2D,3H,4S,5C,6D",
        "--first-dealer-kept-cards",
        "AC,2D,3H,4S",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "50",
    ],
    "readme_535_all_pone_keeps": [
        "--first-pone-dealt-cards",
        "AC,2D,3H,4S,5C,6D",
        "--first-pone-select-each-possible-kept-hand",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--games-per-update",
        "30",
        "--game-count",
        "30",
    ],
    "readme_536_all_dealer_keeps": [
        "--first-dealer-dealt-cards",
        "AC,2D,3H,4S,5C,6D",
        "--first-dealer-select-each-possible-kept-hand",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--games-per-update",
        "30",
        "--game-count",
        "30",
    ],
    "readme_537_dealer_keeps_late_score": [
        "--first-dealer-dealt-cards",
        "JH,TS,6S,6C,4C,AD",
        "--first-dealer-select-each-possible-kept-hand",
        "--initial-pone-score",
        "105",
        "--initial-dealer-score",
        "117",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "30",
        "--games-per-update",
        "30",
    ],
    "readme_538_pone_leads_known_starter": [
        "--first-pone-dealt-cards",
        "JH,TS,6S,6C,4C,AD",
        "--first-pone-kept-cards",
        "TS,6S,4C,AD",
        "--initial-starter",
        "2S",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "40",
        "--games-per-update",
        "20",
    ],
    "readme_539_pone_leads_fixed_dealt": [
        "--first-pone-dealt-cards",
        "JH,TS,6S,6C,4C,AD",
        "--first-pone-kept-cards",
        "TS,6S,4C,AD",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "40",
        "--games-per-update",
        "20",
    ],
    "readme_540a_pone_leads_kept_only": [
        "--first-pone-kept-cards",
        "TS,6S,4C,AD",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "40",
        "--games-per-update",
        "20",
    ],
    "readme_540b_pone_leads_run_hand": [
        "--first-pone-kept-cards",
        "6c,7d,8h,9s",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "40",
        "--games-per-update",
        "20",
    ],
    "readme_541_pone_leads_partial_kept": [
        "--first-pone-kept-cards",
        "4C,AD",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "40",
        "--games-per-update",
        "20",
    ],
    "readme_542_pone_mid_play_known_discard": [
        "--first-pone-dealt-cards",
        "KC,QD,TC,8S,4D,AH",
        "--first-pone-kept-cards",
        "QD,TC,4D,AH",
        "--initial-play-actions",
        "4D,8H",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "30",
        "--games-per-update",
        "15",
    ],
    "readme_543_pone_mid_play_unknown_discard": [
        "--first-pone-kept-cards",
        "QD,TC,4D,AH",
        "--initial-play-actions",
        "4D,8H",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "30",
        "--games-per-update",
        "15",
    ],
    "readme_544_pone_mid_play_late_game": [
        "--first-pone-kept-cards",
        "6s,6h,7c,ks",
        "--select-each-post-initial-play",
        "--game-count",
        "30",
        "--games-per-update",
        "15",
        "--unlimited-hands-per-game",
        "--initial-pone-score",
        "106",
        "--initial-dealer-score",
        "106",
        "--initial-play-actions",
        "6s,ts",
        "--hide-play-actions",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
    ],
    "readme_545_dealer_mid_play_known_discard": [
        "--first-dealer-dealt-cards",
        "8C,4D,TH,9S,KC,KD",
        "--first-dealer-kept-cards",
        "8C,4D,TH,9S",
        "--initial-play-actions",
        "4C",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "40",
        "--games-per-update",
        "20",
    ],
    "readme_546_dealer_mid_play_unknown_discard": [
        "--first-dealer-kept-cards",
        "8C,4D,TH,9S",
        "--initial-play-actions",
        "4C",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "40",
        "--games-per-update",
        "20",
    ],
    "readme_547a_pone_non_default_initial_play": [
        "--first-pone-dealt-cards",
        "2s,4h,9s,9c,7c,qh",
        "--first-pone-kept-cards",
        "2s,4h,9s,9c",
        "--initial-play-actions",
        "9c,qs",
        "--select-each-post-initial-play",
        "--game-count",
        "30",
        "--games-per-update",
        "15",
        "--hide-play-actions",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
    ],
    "readme_547b_pone_non_default_single_process": [
        "--first-pone-dealt-cards",
        "2s,4h,9s,9c,7c,qh",
        "--first-pone-kept-cards",
        "2s,4h,9s,9c",
        "--initial-play-actions",
        "9c,qs",
        "--select-each-post-initial-play",
        "--game-count",
        "30",
        "--games-per-update",
        "15",
        "--hide-play-actions",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--process-count",
        "1",
    ],
    "readme_548_dealer_non_default_discard": [
        "--first-dealer-dealt-cards",
        "2d,3h,6h,8d,9d,qc",
        "--first-dealer-kept-cards",
        "2d,3h,8d,qc",
        "--initial-play-actions",
        "4c,8d,kd",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "30",
        "--games-per-update",
        "15",
    ],
    "readme_549_dealer_second_sequence_go": [
        "--first-dealer-kept-cards",
        "tc,3s,8c,9h",
        "--initial-play-actions",
        "th,tc,td,go,ac,go,go",
        "--select-each-post-initial-play",
        "--game-count",
        "40",
        "--games-per-update",
        "20",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
    ],
    "readme_550_dealer_keeps_third_leg_game": [
        "--first-dealer-dealt-cards",
        "AC,2S,6C,TD,JD,KC",
        "--first-dealer-select-each-possible-kept-hand",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--unlimited-hands-per-game",
        "--game-count",
        "30",
        "--initial-pone-score",
        "87",
        "--initial-dealer-score",
        "85",
        "--games-per-update",
        "30",
    ],
    "readme_551_single_hand_sim_discard": [
        "--process-count",
        "1",
        "--game-count",
        "1",
        "--first-pone-discard-based-on-simulations",
        "20",
        "--first-dealer-discard-based-on-simulations",
        "20",
    ],
    "readme_552_single_hand_sim_discard_and_play": [
        "--process-count",
        "1",
        "--game-count",
        "1",
        "--first-pone-discard-based-on-simulations",
        "10",
        "--first-dealer-discard-based-on-simulations",
        "10",
        "--first-pone-play-based-on-simulations",
        "20",
        "--first-dealer-play-based-on-simulations",
        "20",
    ],
    "case_a_known_issue_2023_02_12": [
        "--first-dealer-dealt-cards",
        "9♦,T♠,7♦,5♥,J♥,A♥",
        "--first-dealer-kept-cards",
        "T♠,5♥,J♥,A♥",
        "--initial-play-actions",
        "K♥",
        "--select-each-post-initial-play",
        "--hide-first-pone-hands",
        "--hide-first-dealer-hands",
        "--hide-play-actions",
        "--game-count",
        "40",
        "--games-per-update",
        "20",
        "--initial-pone-score",
        "118",
        "--initial-dealer-score",
        "119",
    ],
    "case_b_multi_hand_sim_play": [
        "--process-count",
        "1",
        "--game-count",
        "2",
        "--unlimited-hands-per-game",
        "--first-pone-play-based-on-simulations",
        "30",
        "--first-dealer-play-based-on-simulations",
        "30",
    ],
    "case_c_multi_hand_sim_discard": [
        "--process-count",
        "1",
        "--game-count",
        "2",
        "--unlimited-hands-per-game",
        "--first-pone-discard-based-on-simulations",
        "10",
        "--first-dealer-discard-based-on-simulations",
        "10",
    ],
    "case_d_single_hand_sim_play": [
        "--process-count",
        "1",
        "--game-count",
        "1",
        "--first-pone-play-based-on-simulations",
        "30",
        "--first-dealer-play-based-on-simulations",
        "30",
    ],
    "case_d_single_hand_sim_discard": [
        "--process-count",
        "1",
        "--game-count",
        "1",
        "--first-pone-discard-based-on-simulations",
        "10",
        "--first-dealer-discard-based-on-simulations",
        "10",
    ],
    "case_e_multi_hand_coach_play": [
        "--process-count",
        "1",
        "--game-count",
        "1",
        "--unlimited-hands-per-game",
        "--first-pone-play-user-entered",
        "--coach-play-simulated-hand-count",
        "10",
        "--initial-pone-score",
        "100",
        "--initial-dealer-score",
        "100",
    ],
    "case_f_multi_hand_sim_estimates": (
        "--process-count 1 --game-count 1 --unlimited-hands-per-game "
        "--first-pone-discard-based-on-simulations 4 --first-pone-play-based-on-simulations 10 "
        "--first-dealer-discard-based-on-simulations 4 --first-dealer-play-based-on-simulations 10 "
        "--estimate-first-pone-incomplete-game-wins-and-game-points "
        "--estimate-first-dealer-incomplete-game-wins-and-game-points --hide-play-actions"
    ).split(),
}

# The simulator tallies with one process, default strategies, zero initial
# scores and no fixed cards.
GOLDEN_SETUP: dict[str, list[list[str]]] = {
    "case_f_multi_hand_sim_estimates": [
        (
            "--process-count 1 --game-count 2000 --unlimited-hands-per-game "
            "--tally-start-of-hand-position-results "
            "--hide-first-pone-hands --hide-first-dealer-hands --hide-play-actions"
        ).split(),
    ],
}

# Scripted stdin for interactive cases. The simulator re-prompts until it reads
# a playable card, so cycling through every card plays the first legal card in
# this order and keeps the run deterministic.
CARD_CYCLE_INPUT = (
    "\n".join(
        [rank + suit for rank in "A23456789TJQK" for suit in ("C", "D", "H", "S")] * 400
    )
    + "\n"
)
GOLDEN_STDIN: dict[str, str] = {
    "case_e_multi_hand_coach_play": CARD_CYCLE_INPUT,
}


def sanitize_output(output: str) -> str:
    """Normalize timing fields in complete simulator performance lines."""
    return PERFORMANCE_LINE.sub(
        r"\g<1><SPEED> games/s (<TIME> ns/game) in <ELAPSED> s", output
    )


def format_golden_record(returncode: int, stdout: str, stderr: str) -> str:
    """Format exit code, normalized stdout, and normalized stderr for comparison."""
    return (
        f"EXIT_CODE: {returncode}\n"
        "--- STDOUT ---\n"
        f"{sanitize_output(stdout).removesuffix('\n')}\n"
        "--- STDERR ---\n"
        f"{sanitize_output(stderr).removesuffix('\n')}\n"
        "--- END ---\n"
    )


def run_in_process_group(
    command: list[str],
    *,
    cwd: str,
    env: dict[str, str],
    input_text: str | None,
    timeout: float,
) -> subprocess.CompletedProcess[str]:
    """Run a command in its own POSIX session and clean it up on failure."""
    handler = signal.getsignal(signal.SIGINT)
    pending = []
    defer = callable(handler) and threading.current_thread() is threading.main_thread()
    stdin = subprocess.DEVNULL if input_text is None else subprocess.PIPE
    with contextlib.ExitStack() as stack:
        process = None
        try:
            # A terminal Ctrl-C can arrive after fork but before Popen returns.
            if defer:
                signal.signal(signal.SIGINT, lambda *args: pending.append(args))
            try:
                process = stack.enter_context(
                    subprocess.Popen(
                        command,
                        cwd=cwd,
                        env=env,
                        encoding="utf-8",
                        stdin=stdin,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        start_new_session=True,
                    )
                )
            finally:
                if defer:
                    signal.signal(signal.SIGINT, handler)
            if callable(handler):
                for args in pending:
                    handler(*args)
            stdout, stderr = process.communicate(input_text, timeout=timeout)
        except BaseException:
            if process is not None:
                stop_process_group(process)
            raise
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def stop_process_group(process: subprocess.Popen[str]) -> None:
    """Allow the resource tracker to unlink semaphores before forcing exit."""
    try:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        # The tracker ignores SIGTERM and holds stderr open until it cleans up.
        with contextlib.suppress(Exception):
            process.communicate(timeout=2)
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            # macOS can still find the group after its last process has exited.
            if process.poll() is None:
                raise
        process.wait()


def _run_seeded_simulator_in_directory(
    args: list[str], cwd: str, input_text: str | None, label: str
) -> subprocess.CompletedProcess[str]:
    """Run the simulator once with the fixed seed in ``cwd``."""
    env = os.environ.copy()
    env["PYTHONHASHSEED"] = "0"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    code = SEED_PREFIX.format(script_path=repr(str(SIMULATOR_SCRIPT)), args=repr(args))
    try:
        return run_in_process_group(
            [sys.executable, "-c", code],
            cwd=cwd,
            env=env,
            input_text=input_text,
            timeout=CASE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        raise AssertionError(
            f"{label} timed out after {CASE_TIMEOUT_SECONDS} s"
        ) from None


def run_simulator_case(case_name: str) -> tuple[int, str]:
    """Run the seeded setup and case in one directory, recording only the case."""
    return run_seeded_simulator(
        GOLDEN_CASES[case_name], GOLDEN_STDIN.get(case_name), case_name=case_name
    )


def run_seeded_simulator(
    args: list[str], scripted_input: str | None = None, *, case_name: str | None = None
) -> tuple[int, str]:
    """Run with an isolated tally shelf, populated first when the case requires it."""
    with tempfile.TemporaryDirectory(prefix="legacy_golden_") as temp_dir:
        shelf_path = os.path.join(temp_dir, TALLY_SHELF_NAME)
        with shelve.open(shelf_path, flag="c"):
            pass

        if case_name is not None:
            for step, setup_args in enumerate(GOLDEN_SETUP.get(case_name, []), 1):
                label = f"Setup step {step} of golden case {case_name}"
                setup = _run_seeded_simulator_in_directory(
                    setup_args, temp_dir, None, label
                )
                if setup.returncode != 0:
                    raise AssertionError(
                        f"{label} exited with {setup.returncode}:\n"
                        f"{format_golden_record(setup.returncode, setup.stdout, setup.stderr)}"
                    )

        label = (
            f"Golden case {case_name}"
            if case_name is not None
            else f"Simulator run {args}"
        )
        result = _run_seeded_simulator_in_directory(
            args, temp_dir, scripted_input, label
        )
        return (
            result.returncode,
            format_golden_record(result.returncode, result.stdout, result.stderr),
        )


class TestPlayRolloutScores(unittest.TestCase):
    def test_dealer_takes_immediate_win_after_heels(self) -> None:
        args = [
            "--game-count",
            "1",
            "--initial-pone-score",
            "119",
            "--initial-dealer-score",
            "117",
            "--initial-starter",
            "JC",
            "--first-dealer-kept-cards",
            "TS,5H,9H,AH",
            "--initial-play-actions",
            "KH",
        ]
        for play_args, scripted_input in (
            (["--first-dealer-play-based-on-simulations", "10"], None),
            (
                [
                    "--first-dealer-play-user-entered",
                    "--coach-play-simulated-hand-count",
                    "10",
                ],
                "5H\n",
            ),
        ):
            with self.subTest(play_args=play_args):
                returncode, output = run_seeded_simulator(
                    args + play_args, scripted_input
                )
                self.assertEqual(returncode, 0, output)
                self.assertRegex(output, r"His heels/nibs for 2 for Dealer \[119-119\]")
                # The rollout must score two for heels and two for fifteen.
                self.assertRegex(
                    output,
                    r"5♥ first play:\s+-1\.000 ±\s+0\.000 game points;"
                    r"\s+-4\.000 ±\s+0\.000 Δ-peg",
                )
                self.assertRegex(output, r"A♥ first play:\s+(?!-1\.000\b)[+-]\d+\.\d+")
                if scripted_input:
                    self.assertRegex(
                        output,
                        r"\(Dynamic play coach would have played the same card"
                        r" as user did\.\)",
                    )
                self.assertRegex(output, r"Dealer plays 5♥ for 15\b")
                self.assertRegex(output, r"!15 for 2 points for Dealer\. \[119-121\]")

    def test_dealer_reaches_candidate_after_scoring_prefix(self) -> None:
        args = [
            "--game-count",
            "1",
            "--initial-pone-score",
            "117",
            "--initial-dealer-score",
            "115",
            "--initial-starter",
            "QC",
            "--first-pone-kept-cards",
            "7C,8C,2S,3H",
            "--first-dealer-kept-cards",
            "8D,8H,AH,5H",
            "--initial-play-actions",
            "7C",
        ]
        for play_args, scripted_input in (
            (["--first-dealer-play-based-on-simulations", "10"], None),
            (
                [
                    "--first-dealer-play-user-entered",
                    "--coach-play-simulated-hand-count",
                    "10",
                ],
                "8D\n8H\n",
            ),
        ):
            with self.subTest(play_args=play_args):
                returncode, output = run_seeded_simulator(
                    args + play_args, scripted_input
                )
                self.assertEqual(returncode, 0, output)
                before_pair, pair, after_pair = output.partition(
                    "!Pair for 2 points for Pone. [119-117]"
                )
                self.assertTrue(pair, output)
                self.assertRegex(
                    before_pair, r"!15 for 2 points for Dealer\. \[117-117\]"
                )
                # Replaying the pair from 119 would put Pone out before
                # Dealer could peg the winning six points with the 8H.
                self.assertRegex(
                    after_pair,
                    r"8♥ first play:\s+-1\.000 ±\s+0\.000 game points;"
                    r"\s+-4\.000 ±\s+0\.000 Δ-peg",
                )
                if scripted_input:
                    self.assertRegex(
                        after_pair,
                        r"\(Dynamic play coach would have played the same card"
                        r" as user did\.\)",
                    )
                self.assertRegex(after_pair, r"Dealer plays 8♥ for 31\b")
                self.assertRegex(after_pair, r"for 6 points for Dealer\. \[119-121\]")

    def test_pone_coach_reaches_candidate_after_scoring_prefix(self) -> None:
        returncode, output = run_seeded_simulator(
            [
                "--game-count",
                "1",
                "--initial-pone-score",
                "113",
                "--initial-dealer-score",
                "110",
                "--initial-starter",
                "QC",
                "--first-pone-kept-cards",
                "2C,2D,3H,9D",
                "--first-dealer-kept-cards",
                "2H,6C,5H,AH",
                "--initial-play-actions",
                "2C,2H,2D,6C",
                "--first-pone-play-user-entered",
                "--coach-play-simulated-hand-count",
                "4",
            ],
            "3H\n",
        )
        self.assertEqual(returncode, 0, output)
        _, triple, after_triple = output.partition("for 6 points for Pone. [119-112]")
        self.assertTrue(triple, output)
        # Pone pegs six for the triple and two for the winning fifteen.
        # Dealer pegs two for the pair.
        self.assertRegex(
            after_triple,
            r"3♥ first play:\s+\+1\.000 ±\s+0\.000 game points;"
            r"\s+\+6\.000 ±\s+0\.000 Δ-peg",
        )
        self.assertRegex(
            after_triple,
            r"\(Dynamic play coach would have played the same card as user did\.\)",
        )
        self.assertRegex(after_triple, r"Pone\s+plays 3♥ for 15\b")
        self.assertRegex(after_triple, r"!15 for 2 points for Pone\. \[121-112\]")

    def test_dealer_rollouts_use_scores_from_completed_hands(self) -> None:
        args = [
            "--game-count",
            "1",
            "--initial-pone-score",
            "75",
            "--initial-dealer-score",
            "103",
            "--unlimited-hands-per-game",
        ]
        for play_args, scripted_input in (
            (["--first-dealer-play-based-on-simulations", "4"], None),
            (
                [
                    "--first-dealer-play-user-entered",
                    "--coach-play-simulated-hand-count",
                    "4",
                ],
                # Use the same plays as the automated run, including Go prompts.
                "9S\nAH\nAD\n\n5D\n" "QD\nQS\n\nTD\nKC\n\n" "AH\nKD\n",
            ),
        ):
            with self.subTest(play_args=play_args):
                returncode, output = run_seeded_simulator(
                    args + play_args, scripted_input
                )
                self.assertEqual(returncode, 0, output)
                _, second_hand_end, third_hand = output.partition(
                    "Game score is [107-119] for first pone and first dealer"
                    " after 2 hands played."
                )
                self.assertTrue(second_hand_end, output)
                # The third hand restores the original seat order. Pone scores
                # two for fifteen and Dealer pairs the king to win from 119.
                self.assertRegex(
                    third_hand,
                    r"!15 for 2 points for Pone\. \[109-119\]\n"
                    r"(?:Enter the card to play[^\n]*\n)?"
                    r"Simulating each of the 3 possible dealer plays[^\n]*\n"
                    r"K♦ first play:\s+-1\.000 ±\s+0\.000 game points;"
                    r"\s+\+0\.000 ±\s+0\.000 Δ-peg",
                )
                self.assertRegex(
                    third_hand, r"!Pair for 2 points for Dealer\. \[109-121\]"
                )

    def test_automated_play_stays_within_31(self) -> None:
        args = [
            "--game-count",
            "1",
            "--unlimited-hands-per-game",
            "--initial-pone-score",
            "104",
            "--initial-dealer-score",
            "74",
            "--first-pone-play-based-on-simulations",
            "3",
            "--first-dealer-play-based-on-simulations",
            "3",
        ]
        # With this seed a rollout that counts earlier points again ends the game
        # before it tries its candidate, so an illegal card can rank first.
        with patch(
            f"{__name__}.SEED_PREFIX",
            SEED_PREFIX.replace("random.seed(12345)", "random.seed(523)"),
        ):
            returncode, output = run_seeded_simulator(args)
        self.assertEqual(returncode, 0, output)
        counts = [int(count) for count in re.findall(r" plays \S+ for (\d+)", output)]
        self.assertTrue(counts, output)
        self.assertLessEqual(max(counts), 31, output)


def assert_case_matches_golden(test_case: unittest.TestCase, case_name: str) -> None:
    """Assert that running ``case_name`` matches its committed golden file."""
    golden_path = GOLDEN_DIR / f"{case_name}.txt"
    test_case.assertTrue(golden_path.is_file(), f"Missing golden file: {golden_path}")
    _, actual = run_simulator_case(case_name)
    expected = golden_path.read_text(encoding="utf-8")
    if actual != expected:
        diff = "".join(
            difflib.unified_diff(
                expected.splitlines(True),
                actual.splitlines(True),
                str(golden_path),
                f"actual:{case_name}",
            )
        )
        test_case.fail(f"Golden output mismatch for {case_name}:\n{diff}")


class TestPositionTallies(unittest.TestCase):
    def test_discard_rollouts_leave_unvisited_position_unchanged(self) -> None:
        from simulate_cribbage_games import GameScoreResultsTallies, Tally

        args = [
            "--game-count",
            "1",
            "--unlimited-hands-per-game",
            "--first-pone-discard-based-on-simulations",
            "1",
            "--first-dealer-discard-based-on-simulations",
            "1",
            "--tally-start-of-hand-position-results",
        ]
        untouched_position = "109-117[D]"
        original_tally = GameScoreResultsTallies(Tally(1), Tally(0), Tally(1), Tally(0))
        with tempfile.TemporaryDirectory() as temp_dir:
            shelf_path = os.path.join(temp_dir, TALLY_SHELF_NAME)
            with shelve.open(shelf_path, flag="c") as shelf:
                shelf[untouched_position] = original_tally
            code = SEED_PREFIX.format(
                script_path=repr(str(SIMULATOR_SCRIPT)), args=args
            )
            result = subprocess.run(
                [sys.executable, "-c", code],
                cwd=temp_dir,
                env={**os.environ, "PYTHONHASHSEED": "0", "PYTHONPATH": str(REPO_ROOT)},
                encoding="utf-8",
                capture_output=True,
                check=False,
                timeout=CASE_TIMEOUT_SECONDS,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            # Only outer hands show the starter. Count writes even for zero tallies.
            hands_played = result.stdout.count("Cut/starter card is:")
            # The CLI pickles new tallies under its __main__ module.
            with (
                patch.object(
                    sys.modules["__main__"],
                    "GameScoreResultsTallies",
                    GameScoreResultsTallies,
                    create=True,
                ),
                shelve.open(shelf_path, flag="r") as shelf,
            ):
                self.assertEqual(shelf[untouched_position], original_tally)
                self.assertEqual(sum(shelf["117[D]-109"][:2]), 1)
                self.assertEqual(len(shelf), hands_played + 1)
            self.assertEqual(
                result.stdout.count("game results tallies incremented to"),
                hands_played,
            )


class TestReadmeSmokeGoldenOutputsPart1(unittest.TestCase):
    """Golden checks for the first half of the README smoke tests."""

    def test_readme_526_basic_hands(self) -> None:
        assert_case_matches_golden(self, "readme_526_basic_hands")

    def test_readme_527_basic_games(self) -> None:
        assert_case_matches_golden(self, "readme_527_basic_games")

    def test_readme_528_summary_hands(self) -> None:
        assert_case_matches_golden(self, "readme_528_summary_hands")

    def test_readme_529_summary_games(self) -> None:
        assert_case_matches_golden(self, "readme_529_summary_games")

    def test_readme_530_random_pone(self) -> None:
        assert_case_matches_golden(self, "readme_530_random_pone")

    def test_readme_531_random_dealer(self) -> None:
        assert_case_matches_golden(self, "readme_531_random_dealer")

    def test_readme_532_fixed_pone(self) -> None:
        assert_case_matches_golden(self, "readme_532_fixed_pone")

    def test_readme_533_fixed_pone_single_process(self) -> None:
        assert_case_matches_golden(self, "readme_533_fixed_pone_single_process")

    def test_readme_534_fixed_dealer(self) -> None:
        assert_case_matches_golden(self, "readme_534_fixed_dealer")

    def test_readme_535_all_pone_keeps(self) -> None:
        assert_case_matches_golden(self, "readme_535_all_pone_keeps")

    def test_readme_536_all_dealer_keeps(self) -> None:
        assert_case_matches_golden(self, "readme_536_all_dealer_keeps")

    def test_readme_537_dealer_keeps_late_score(self) -> None:
        assert_case_matches_golden(self, "readme_537_dealer_keeps_late_score")

    def test_readme_538_pone_leads_known_starter(self) -> None:
        assert_case_matches_golden(self, "readme_538_pone_leads_known_starter")

    def test_readme_539_pone_leads_fixed_dealt(self) -> None:
        assert_case_matches_golden(self, "readme_539_pone_leads_fixed_dealt")


class TestReadmeSmokeGoldenOutputsPart2(unittest.TestCase):
    """Golden checks for the second half of the README smoke tests."""

    def test_readme_540a_pone_leads_kept_only(self) -> None:
        assert_case_matches_golden(self, "readme_540a_pone_leads_kept_only")

    def test_readme_540b_pone_leads_run_hand(self) -> None:
        assert_case_matches_golden(self, "readme_540b_pone_leads_run_hand")

    def test_readme_541_pone_leads_partial_kept(self) -> None:
        assert_case_matches_golden(self, "readme_541_pone_leads_partial_kept")

    def test_readme_542_pone_mid_play_known_discard(self) -> None:
        assert_case_matches_golden(self, "readme_542_pone_mid_play_known_discard")

    def test_readme_543_pone_mid_play_unknown_discard(self) -> None:
        assert_case_matches_golden(self, "readme_543_pone_mid_play_unknown_discard")

    def test_readme_544_pone_mid_play_late_game(self) -> None:
        assert_case_matches_golden(self, "readme_544_pone_mid_play_late_game")

    def test_readme_545_dealer_mid_play_known_discard(self) -> None:
        assert_case_matches_golden(self, "readme_545_dealer_mid_play_known_discard")

    def test_readme_546_dealer_mid_play_unknown_discard(self) -> None:
        assert_case_matches_golden(self, "readme_546_dealer_mid_play_unknown_discard")

    def test_readme_547a_pone_non_default_initial_play(self) -> None:
        assert_case_matches_golden(self, "readme_547a_pone_non_default_initial_play")

    def test_readme_547b_pone_non_default_single_process(self) -> None:
        assert_case_matches_golden(self, "readme_547b_pone_non_default_single_process")

    def test_readme_548_dealer_non_default_discard(self) -> None:
        assert_case_matches_golden(self, "readme_548_dealer_non_default_discard")

    def test_readme_549_dealer_second_sequence_go(self) -> None:
        assert_case_matches_golden(self, "readme_549_dealer_second_sequence_go")

    def test_readme_550_dealer_keeps_third_leg_game(self) -> None:
        assert_case_matches_golden(self, "readme_550_dealer_keeps_third_leg_game")

    def test_readme_551_single_hand_sim_discard(self) -> None:
        assert_case_matches_golden(self, "readme_551_single_hand_sim_discard")

    def test_readme_552_single_hand_sim_discard_and_play(self) -> None:
        assert_case_matches_golden(self, "readme_552_single_hand_sim_discard_and_play")


class TestSeatFlipAndKnownIssueGoldenOutputs(unittest.TestCase):
    """Golden checks for the 2023-02-12 known issue and dynamic seat-flip cases."""

    def test_case_a_known_issue_2023_02_12(self) -> None:
        assert_case_matches_golden(self, "case_a_known_issue_2023_02_12")

    def test_case_b_multi_hand_sim_play(self) -> None:
        assert_case_matches_golden(self, "case_b_multi_hand_sim_play")

    def test_case_c_multi_hand_sim_discard(self) -> None:
        assert_case_matches_golden(self, "case_c_multi_hand_sim_discard")

    def test_case_d_single_hand_sim_play(self) -> None:
        assert_case_matches_golden(self, "case_d_single_hand_sim_play")

    def test_case_d_single_hand_sim_discard(self) -> None:
        assert_case_matches_golden(self, "case_d_single_hand_sim_discard")

    def test_case_e_multi_hand_coach_play(self) -> None:
        assert_case_matches_golden(self, "case_e_multi_hand_coach_play")

    def test_case_f_multi_hand_sim_estimates(self) -> None:
        assert_case_matches_golden(self, "case_f_multi_hand_sim_estimates")

    def test_incomplete_game_win_rates_in_discard_and_play_statistics(self) -> None:
        # Each key is the next-hand score from the seeded one-hand scenario.
        cases = {
            "11[D]-23": "--first-pone-kept-cards TS,6S,4C,AD --select-each-post-initial-play",
            "15[D]-22": "--first-pone-dealt-cards AC,2D,3H,4S,5C,6D --first-pone-select-each-possible-kept-hand",
        }
        tally = SimpleNamespace(
            first_pone_wins=1,
            first_dealer_wins=3,
            first_pone_game_points=2,
            first_dealer_game_points=6,
        )
        flags = (
            "--process-count 1 --game-count 1 --hide-play-actions "
            "--estimate-first-pone-incomplete-game-wins-and-game-points"
        )
        for score, selection in cases.items():
            with self.subTest(score=score), tempfile.TemporaryDirectory() as cwd:
                with shelve.open(str(Path(cwd, TALLY_SHELF_NAME))) as shelf:
                    shelf[score] = tally
                result = _run_seeded_simulator_in_directory(
                    flags.split() + selection.split(), cwd, None, selection
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                for player, rate in (("Pone", "25000"), ("Dealer", "75000")):
                    pattern = rf"First {player} +Game  wins  : +\+0\.{rate}\b"
                    self.assertRegex(result.stdout, pattern)


def regenerate_golden_outputs(case_names: list[str]) -> None:
    """Regenerate the explicitly selected cases after all runs succeed."""
    if not case_names:
        raise ValueError("Specify at least one golden case to regenerate")
    for case_name in case_names:
        if case_name not in GOLDEN_CASES:
            raise ValueError(f"Unknown golden case: {case_name}")

    outputs = {}
    for case_name in case_names:
        returncode, output_text = run_simulator_case(case_name)
        if returncode != 0:
            raise RuntimeError(
                f"Case {case_name} exited with {returncode}:\n{output_text}"
            )
        outputs[case_name] = output_text

    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    for case_name, output_text in outputs.items():
        golden_path = GOLDEN_DIR / f"{case_name}.txt"
        golden_path.write_text(output_text, encoding="utf-8")
        print(f"Wrote {golden_path}", flush=True)


class TestGoldenHarness(unittest.TestCase):
    """Check normalization and failure handling for the golden harness."""

    def test_normalization_preserves_diagnostics(self) -> None:
        timing = "Simulated 10 games at 1.234 games/s (810000000 ns/game) in 8.1 s"
        diagnostics = f"Warning: {timing}\n{timing} (estimate only)\n\n"
        self.assertEqual(
            sanitize_output(diagnostics + timing + "\n"),
            diagnostics
            + "Simulated 10 games at <SPEED> games/s (<TIME> ns/game) in <ELAPSED> s\n",
        )

    def test_timeout_names_the_case(self) -> None:
        with patch(
            f"{__name__}.run_in_process_group",
            side_effect=subprocess.TimeoutExpired("python", 120),
        ) as run:
            with self.assertRaisesRegex(
                AssertionError,
                "Golden case readme_526_basic_hands timed out after 120 s",
            ):
                run_simulator_case("readme_526_basic_hands")
        options = run.call_args.kwargs
        self.assertEqual(options["timeout"], 120)
        self.assertIsNone(options["input_text"])
        self.assertEqual(options["env"]["PYTHONHASHSEED"], "0")
        self.assertEqual(options["env"]["PYTHONIOENCODING"], "utf-8")
        self.assertEqual(options["env"]["PYTHONUTF8"], "1")

    def test_interactive_case_receives_scripted_stdin(self) -> None:
        with patch(
            f"{__name__}.run_in_process_group",
            side_effect=subprocess.TimeoutExpired("python", 120),
        ) as run:
            with self.assertRaises(AssertionError):
                run_simulator_case("case_e_multi_hand_coach_play")
        scripted_input = run.call_args.kwargs["input_text"]
        self.assertTrue(scripted_input.startswith("AC\nAD\nAH\nAS\n2C\n"))
        self.assertEqual(scripted_input.count("\n"), 52 * 400)

    def test_process_group_runner_feeds_stdin(self) -> None:
        command = [sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"]
        for input_text, stdin, expected in (
            ("typed\n", subprocess.PIPE, "'typed\\n'\n"),
            (None, subprocess.DEVNULL, "''\n"),
        ):
            with (
                self.subTest(input_text=input_text),
                patch.object(subprocess, "Popen", wraps=subprocess.Popen) as popen,
            ):
                result = run_in_process_group(
                    command,
                    cwd=str(REPO_ROOT),
                    env=os.environ.copy(),
                    input_text=input_text,
                    timeout=30,
                )
                self.assertEqual((result.returncode, result.stdout), (0, expected))
                # An inherited empty stdin reads like DEVNULL, so check the argument.
                self.assertEqual(popen.call_args.kwargs["stdin"], stdin)

    def fail_after_child_reports_ready(
        self, code: str, cwd: str, error: BaseException
    ) -> tuple[subprocess.Popen[str], str]:
        communicate = subprocess.Popen.communicate
        observations: list[tuple[subprocess.Popen[str], str]] = []

        def fail_once(process, input_text=None, *, timeout):
            if observations:
                return communicate(process, input_text, timeout=timeout)
            self.assertTrue(select.select([process.stdout], [], [], timeout)[0])
            observations.append((process, process.stdout.readline().strip()))
            if isinstance(error, subprocess.TimeoutExpired):
                return communicate(process, input_text, timeout=0.1)
            raise error

        with (
            patch.object(subprocess.Popen, "communicate", fail_once),
            patch.object(
                subprocess.Popen,
                "wait",
                autospec=True,
                side_effect=subprocess.Popen.wait,
            ) as wait,
            self.assertRaises(type(error)),
        ):
            run_in_process_group(
                [sys.executable, "-c", code],
                cwd=cwd,
                env=os.environ.copy(),
                input_text=None,
                timeout=50,
            )
        child, ready = observations[0]
        # On Ctrl-C the context manager only calls wait with a timeout.
        wait.assert_any_call(child)
        return child, ready

    def test_failure_kills_the_whole_process_group(self) -> None:
        # Hold the lock until death and force the SIGKILL fallback.
        grandchild = """import fcntl, pathlib, signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
with open('alive.lock', 'w') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    print('ready', flush=True)
    time.sleep(60)
    pathlib.Path('exited').touch()
"""
        parent = (
            "import subprocess, sys, time; "
            f"subprocess.Popen([sys.executable, '-c', {grandchild!r}]); time.sleep(60)"
        )
        for error in (
            subprocess.TimeoutExpired("child", 0),
            KeyboardInterrupt(),
            RuntimeError(),
        ):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as cwd:
                child, ready = self.fail_after_child_reports_ready(parent, cwd, error)
                self.assertEqual(ready, "ready")
                with open(Path(cwd, "alive.lock"), encoding="utf-8") as lock:
                    deadline = time.monotonic() + 10
                    while True:
                        try:
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                os.killpg(child.pid, signal.SIGKILL)
                                self.fail("grandchild survived")
                            time.sleep(0.05)
                self.assertFalse(
                    Path(cwd, "exited").exists(), "grandchild was not killed"
                )
                self.assertLess(child.returncode, 0)

    def test_interrupt_during_launch_reaps_the_child(self) -> None:
        popen = subprocess.Popen
        launched: list[subprocess.Popen[str]] = []
        with contextlib.ExitStack() as cleanup:

            def interrupt_after_spawn(*args, **kwargs):
                child = cleanup.enter_context(popen(*args, **kwargs))
                launched.append(child)
                cleanup.callback(child.kill)
                signal.raise_signal(signal.SIGINT)
                return child

            with (
                patch.object(subprocess, "Popen", side_effect=interrupt_after_spawn),
                self.assertRaises(KeyboardInterrupt),
            ):
                run_in_process_group(
                    [sys.executable, "-c", "import time; time.sleep(60)"],
                    cwd=str(REPO_ROOT),
                    env=os.environ.copy(),
                    input_text=None,
                    timeout=30,
                )
            self.assertIsNotNone(launched[0].returncode)

    def test_timeout_unlinks_a_tracked_semaphore(self) -> None:
        code = (
            "from multiprocessing import get_context; import time; "
            "lock = get_context('spawn').Lock(); "
            "print(lock._semlock.name, flush=True); time.sleep(60)"
        )
        _, name = self.fail_after_child_reports_ready(
            code, str(REPO_ROOT), subprocess.TimeoutExpired("child", 0)
        )
        self.assertTrue(name.startswith("/"))
        with self.assertRaises(FileNotFoundError):
            vars(synchronize)["sem_unlink"](name)

    def test_setup_runs_first_in_the_case_directory(self) -> None:
        done = subprocess.CompletedProcess([], 0, "", "")
        with (
            patch.dict(GOLDEN_SETUP, {"readme_526_basic_hands": [["a"], ["b"]]}),
            patch(
                f"{__name__}._run_seeded_simulator_in_directory", return_value=done
            ) as run,
        ):
            run_simulator_case("readme_526_basic_hands")
        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [["a"], ["b"], GOLDEN_CASES["readme_526_basic_hands"]],
        )
        self.assertEqual(len({call.args[1] for call in run.call_args_list}), 1)

    def test_failed_setup_fails_the_case_before_it_runs(self) -> None:
        failed = subprocess.CompletedProcess([], 3, "", "shelf broke")
        with (
            patch.dict(GOLDEN_SETUP, {"readme_526_basic_hands": [["a"]]}),
            patch(
                f"{__name__}._run_seeded_simulator_in_directory", return_value=failed
            ) as run,
            self.assertRaisesRegex(
                AssertionError,
                "(?s)Setup step 1 of golden case readme_526_basic_hands"
                " exited with 3.*shelf broke",
            ),
        ):
            run_simulator_case("readme_526_basic_hands")
        run.assert_called_once()

    def test_every_setup_belongs_to_a_case(self) -> None:
        self.assertLessEqual(set(GOLDEN_SETUP), set(GOLDEN_CASES))

    def test_regeneration_rejects_unknown_case_before_running(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "fixtures"
            with (
                patch(f"{__name__}.GOLDEN_DIR", output_dir),
                patch(f"{__name__}.run_simulator_case", return_value=(0, "ok")) as run,
                self.assertRaisesRegex(ValueError, "Unknown golden case"),
            ):
                regenerate_golden_outputs(["readme_526_basic_hands", "unknown"])
            run.assert_not_called()
            self.assertFalse(output_dir.exists())

    def test_regeneration_waits_for_all_cases_to_succeed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            fixture = output_dir / "readme_526_basic_hands.txt"
            fixture.write_text("original", encoding="utf-8")
            with (
                patch(f"{__name__}.GOLDEN_DIR", output_dir),
                patch(
                    f"{__name__}.run_simulator_case",
                    side_effect=[(0, "new"), (1, "bad")],
                ),
                self.assertRaisesRegex(RuntimeError, "readme_527_basic_games"),
            ):
                regenerate_golden_outputs(
                    ["readme_526_basic_hands", "readme_527_basic_games"]
                )
            self.assertEqual(fixture.read_text(encoding="utf-8"), "original")
            self.assertEqual(list(output_dir.iterdir()), [fixture])


def main() -> None:
    """CLI entrypoint supporting ``--regenerate`` or ``unittest`` execution."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--regenerate", action="store_true")
    known, remaining = parser.parse_known_args()
    if known.regenerate:
        regenerate_golden_outputs(remaining)
        return
    unittest.main(argv=[sys.argv[0], *remaining])


if __name__ == "__main__":
    main()
