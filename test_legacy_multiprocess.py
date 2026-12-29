"""Acceptance test for multi-process runs of the legacy simulator.

Exact output can't be compared here, unlike the single-process golden
cases: spawned workers don't inherit the parent's random seed, and their
progress output interleaves. The test checks invariants of the final
summary and checks that both workers read populated tallies.
"""

import os
import shelve
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

LEGACY_SIMULATOR = Path(__file__).resolve().parent / "simulate_cribbage_games.py"
TALLY_SHELF = "start_of_hand_position_results_tallies_shelf"
GAME_COUNT = 200
TIMEOUT_SECONDS = 120
COMMAND = (
    "--first-pone-dealt-cards",
    "AC,2D,3H,4S,5C,6D",
    "--first-pone-kept-cards",
    "2D,3H,4S,5C",
    "--hide-first-pone-hands",
    "--hide-first-dealer-hands",
    "--hide-play-actions",
    "--game-count",
    str(GAME_COUNT),
    "--process-count",
    "2",
)


def read_tally() -> SimpleNamespace:
    # One write per read keeps the worker IDs intact on the shared pipe.
    os.write(2, f"Tally read by worker {os.getpid()}\n".encode("ascii"))
    return SimpleNamespace(first_pone_wins=1, first_dealer_wins=0)


class TallyProbe:
    """Report which worker deserializes the tally from the shelf."""

    def __reduce__(self):
        return read_tally, ()


def run_two_workers(
    working_directory: str, *options: str
) -> subprocess.CompletedProcess[str]:
    """Run COMMAND in its own session for group cleanup on failure.

    Killing only the simulator would leave its workers behind, and the
    session keeps terminal interrupts from reaching the workers directly.
    """
    with subprocess.Popen(
        [sys.executable, str(LEGACY_SIMULATOR), *COMMAND, *options],
        cwd=working_directory,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        # Unbuffered, so each worker's summary reaches the pipe while it still
        # holds the statistics lock and n = 100 cannot print after n = 200.
        # The variable, unlike -u, also reaches spawned workers.
        env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
        start_new_session=True,
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=TIMEOUT_SECONDS)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as error:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            stdout, stderr = process.communicate()
            if isinstance(error, KeyboardInterrupt):
                raise
            raise AssertionError(
                f"two-worker run hung for {TIMEOUT_SECONDS} s; stderr:\n{stderr}"
            ) from None
    return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


@unittest.skipIf(os.name == "nt", "the hang guard kills a POSIX process group")
class TestLegacyMultiprocessRun(unittest.TestCase):
    """A two-worker run completes and reports every game."""

    def assert_completes(
        self, shelf_entries: dict[str, TallyProbe], *options: str
    ) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as working_directory:
            with shelve.open(
                os.path.join(working_directory, TALLY_SHELF), flag="c"
            ) as shelf:
                shelf.update(shelf_entries)
            result = run_two_workers(working_directory, *options)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        lines = result.stdout.splitlines()
        completion = f"Simulated {GAME_COUNT} games with 2 worker processes "
        self.assertTrue(lines[-1].startswith(completion), result.stdout)
        return result

    def test_worker_failure_prevents_success_summary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with shelve.open(os.path.join(directory, TALLY_SHELF), flag="c"):
                pass
            # A fifth kept card violates the worker's replay precondition.
            result = run_two_workers(directory, "--initial-play-actions", "AC")
        self.assertRegex(result.stderr, "kept cards expected")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("games with 2 worker processes", result.stdout)

    def test_empty_shelf(self) -> None:
        # The README's setup creates an empty shelf, which compared equal to
        # the empty statistics proxy and was swapped for the shelf's path.
        result = self.assert_completes({})
        lines = result.stdout.splitlines()
        final_summary = lines[
            lines.index(
                f"Mean play statistics 95% confidence intervals (n = {GAME_COUNT}):"
            ) :
        ]
        # Pone never owns the crib, so its crib points total exactly zero.
        zero_crib = "First Pone                    Crib  points:   +0.00000 ±  0.00000"
        self.assertEqual(final_summary.count(zero_crib), 1, result.stdout)

    def test_non_empty_shelf(self) -> None:
        result = self.assert_completes(
            {"0-0[D]": TallyProbe()}, "--show-calc-cache-usage-stats"
        )
        reads = [
            line
            for line in result.stderr.splitlines()
            if line.startswith("Tally read by worker ")
        ]
        self.assertEqual(len(set(reads)), 2, result.stderr)

    def test_interrupt_kills_and_reaps_process_group(self) -> None:
        with (
            mock.patch.object(subprocess, "Popen") as popen,
            mock.patch.object(os, "killpg") as kill_group,
        ):
            process = popen.return_value.__enter__.return_value
            process.communicate.side_effect = [KeyboardInterrupt, ("", "")]
            calls = mock.Mock()
            calls.attach_mock(process.communicate, "communicate")
            calls.attach_mock(kill_group, "kill_group")
            with self.assertRaises(KeyboardInterrupt):
                run_two_workers(".")
            self.assertEqual(
                calls.mock_calls,
                [
                    mock.call.communicate(timeout=TIMEOUT_SECONDS),
                    mock.call.kill_group(process.pid, signal.SIGKILL),
                    mock.call.communicate(),
                ],
            )


if __name__ == "__main__":
    unittest.main(module="test_legacy_multiprocess")
