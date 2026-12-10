"""Tests for paired, seat-swapped strength-ladder matches (issue #263)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from functools import partial
from importlib.machinery import SourceFileLoader
from io import BufferedWriter, RawIOBase
import math
import multiprocessing
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess
import os
from pathlib import Path
import pickle
import random
from shutil import rmtree
import signal
import statistics
import struct
import sys
from tempfile import TemporaryDirectory, TemporaryFile, mkdtemp
from threading import Barrier, Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import artifact_pipeline
from artifact_pipeline.ladder_game import (
    GameOutcome,
    LadderPlayer,
    RandomDiscardRule,
    RandomPeggingPolicy,
    play_game,
)
from artifact_pipeline.ladder_locks import _MatchLocks, MATCH_LOCKS
from artifact_pipeline.ladder_match import (
    _collect_chunks,
    _play_pairs,
    _run_chunk,
    _start_worker,
    _write_chunk,
    IntegerMoments,
    MatchAccumulator,
    chunk_ranges,
    elo_difference,
    match_seed,
    pair_seed,
    play_pairs,
    run_ladder,
    run_match,
)
from artifact_pipeline.pegging import LegacyHeuristicPolicy
from artifact_pipeline.six_layer_policy import SixLayerPolicy
from artifact_pipeline.test_fixed_policy_fixtures import make_bundle


class CountingHeuristic(LegacyHeuristicPolicy):
    """The heuristic, counting its calls the way the CFR policy does."""

    def __init__(self) -> None:
        self.calls = 0

    def select_rank(self, view, rng):
        self.calls += 1
        return super().select_rank(view, rng)

    def reset_counts(self) -> None:
        self.calls = 0

    def decision_counts(self) -> dict[str, int]:
        return {"trained": self.calls, "missing_menu_fallback": 0}


RANDOM = LadderPlayer("random", RandomDiscardRule(), RandomPeggingPolicy())
HEURISTIC = LadderPlayer("heuristic", RandomDiscardRule(), LegacyHeuristicPolicy())
ADAPTER_NAME = "artifact_pipeline.adapter"


@contextmanager
def _fresh_adapter_import():
    # Force a real import and restore both places where Python caches the adapter.
    missing = object()
    package_attrs = vars(artifact_pipeline)
    original_adapter = sys.modules.pop(ADAPTER_NAME, missing)
    original_attr = package_attrs.pop("adapter", missing)
    try:
        yield
    finally:
        sys.modules.pop(ADAPTER_NAME, None)
        if original_adapter is not missing:
            sys.modules[ADAPTER_NAME] = original_adapter
        package_attrs.pop("adapter", None)
        if original_attr is not missing:
            package_attrs["adapter"] = original_attr


@contextmanager
def _inline_workers(check_start):
    def process(*, target, args):
        worker = Mock(start=check_start, run=partial(target, *args), exitcode=0, pid=1)
        worker.is_alive.return_value = False
        return worker

    def collect(outputs):
        # Inline workers share counters and import locks with the caller.
        # Run them after startup releases the import lock.
        with MATCH_LOCKS.serial:
            for worker in outputs:
                worker.run()
        return _collect_chunks(outputs)

    with (
        # Main's real worker exits with os._exit after writing the chunk.
        patch("artifact_pipeline.ladder_match._run_chunk", new=_write_chunk),
        patch("artifact_pipeline.ladder_match._collect_chunks", new=collect),
        patch("artifact_pipeline.ladder_match.wait"),
    ):
        yield SimpleNamespace(Process=process)


def moments_of(values, scale):
    moments = IntegerMoments(scale)
    for value in values:
        moments = moments.add(value)
    return moments


class TestIntegerMoments(unittest.TestCase):
    def test_summary_by_hand(self):
        self.assertEqual(IntegerMoments(2).summary(), {"n": 0, "mu": None, "se": None})
        self.assertEqual(moments_of([1], 2).summary(), {"n": 1, "mu": 0.5, "se": None})
        self.assertEqual(
            moments_of([1, 1], 2).summary(), {"n": 2, "mu": 0.5, "se": 0.0}
        )
        # Values 0, 1, 1: mean 2/3, sample variance 1/3, SE sqrt(1/9).
        for scaled, scale in (([0, 2, 2], 2), ([0, 1, 1], 1)):
            summary = moments_of(scaled, scale).summary()
            self.assertAlmostEqual(summary["mu"], 2 / 3)
            self.assertAlmostEqual(summary["se"], 1 / 3)

    def test_matches_the_standard_library_on_random_samples(self):
        rng = random.Random(4)
        values = [rng.randrange(-30, 31) for _ in range(500)]
        summary = moments_of(values, 2).summary()
        halves = [value / 2 for value in values]
        self.assertAlmostEqual(summary["mu"], statistics.fmean(halves))
        self.assertAlmostEqual(summary["se"], statistics.stdev(halves) / math.sqrt(500))

    def test_merge_and_affine_are_exact(self):
        rng = random.Random(5)
        left = [rng.randrange(3) for _ in range(40)]
        right = [rng.randrange(3) for _ in range(25)]
        self.assertEqual(
            moments_of(left, 2).merge(moments_of(right, 2)), moments_of(left + right, 2)
        )
        with self.assertRaisesRegex(ValueError, "different scales"):
            moments_of(left, 2).merge(moments_of(right, 1))
        for offset, sign in ((2, -1), (1, -1), (0, -1), (3, 1)):
            self.assertEqual(
                moments_of(left, 2).affine(offset, sign),
                moments_of([offset + sign * value for value in left], 2),
            )
        for sign in (0, 2):
            with self.assertRaisesRegex(ValueError, "reflection or a shift"):
                moments_of(left, 2).affine(0, sign)


class TestElo(unittest.TestCase):
    def test_known_values(self):
        elo, elo_se = elo_difference(0.5, 0.01)
        self.assertEqual(elo, 0.0)
        self.assertAlmostEqual(elo_se, 400 / math.log(10) * 0.04)
        elo, elo_se = elo_difference(0.75, 0.01)
        self.assertAlmostEqual(elo, 400 * math.log10(3))
        # d(Elo)/dp = 400 / (ln 10 * p * (1 - p)) = 926.5 at p = 0.75.
        self.assertAlmostEqual(elo_se, 9.2649, places=4)
        for undefined in ((0.0, 0.1), (1.0, 0.1), (None, None)):
            self.assertEqual(elo_difference(*undefined), (None, None))
        # One pair: the estimate exists even though its SE does not.
        self.assertEqual(elo_difference(0.75, None), (400 * math.log10(3), None))


def outcome(pone_score, dealer_score, pone_peg=0, dealer_peg=0, hands=9):
    return GameOutcome(pone_score, dealer_score, pone_peg, dealer_peg, hands)


class TestMatchAccumulator(unittest.TestCase):
    def test_add_pair_counts_from_a_side(self):
        match = MatchAccumulator()
        # A wins as first Pone by 21, and wins as first Dealer by 11.
        match.add_pair(outcome(121, 100, 30, 20, 9), outcome(110, 121, 15, 25, 8))
        # A loses as first Pone by 1 and as first Dealer by 3.
        match.add_pair(outcome(120, 121, 10, 12, 10), outcome(121, 118, 9, 7, 10))
        # A wins as first Pone only.
        match.add_pair(outcome(121, 90), outcome(121, 95))
        summary = match.summary()
        self.assertEqual(
            summary["pair_outcomes"], {"both_won": 1, "split": 1, "both_lost": 1}
        )
        self.assertEqual(summary["pairs"], 3)
        self.assertEqual(summary["games"], 6)
        self.assertAlmostEqual(summary["win_rate"]["mu"], 0.5)
        self.assertAlmostEqual(summary["won_as_first_pone"]["mu"], 2 / 3)
        self.assertAlmostEqual(summary["won_as_first_dealer"]["mu"], 1 / 3)
        # Pair means of (A's margin as Pone + A's margin as Dealer) / 2.
        self.assertAlmostEqual(
            summary["point_margin"]["mu"], ((21 + 11) + (-1 - 3) + (31 - 26)) / 6
        )
        self.assertAlmostEqual(
            summary["pegging_margin"]["mu"], ((10 + 10) + (-2 - 2) + 0) / 6
        )
        self.assertAlmostEqual(summary["hands_per_game"]["mu"], (17 + 20 + 18) / 6)
        self.assertAlmostEqual(summary["win_rate_se_as_iid_games"], math.sqrt(0.25 / 6))

    def test_empty_match_summary(self):
        summary = MatchAccumulator().summary()
        self.assertEqual(summary["pairs"], 0)
        self.assertIsNone(summary["win_rate"]["mu"])
        self.assertEqual((summary["elo"], summary["elo_se"]), (None, None))
        self.assertIsNone(summary["win_rate_se_as_iid_games"])


class TestRunMatch(unittest.TestCase):
    def test_serial_lock_is_available_without_fork_support(self):
        with patch.object(os, "register_at_fork", None, create=True):
            locks = _MatchLocks()
        self.assertTrue(locks.serial.acquire(blocking=False))
        locks.serial.release()

    def test_standard_error_is_the_spread_of_pair_results(self):
        pairs = 60
        per_pair = []
        for index in range(pairs):
            seed = pair_seed(13, index)
            first = play_game(HEURISTIC, RANDOM, seed)
            second = play_game(RANDOM, HEURISTIC, seed)
            per_pair.append(
                (int(first.first_pone_won) + int(not second.first_pone_won)) / 2
            )
        summary = run_match(HEURISTIC, RANDOM, pairs, 13).summary()
        self.assertAlmostEqual(summary["win_rate"]["mu"], statistics.fmean(per_pair))
        self.assertAlmostEqual(
            summary["win_rate"]["se"], statistics.stdev(per_pair) / math.sqrt(pairs)
        )

    def test_reversed_match_is_the_exact_inverse(self):
        forward = run_match(HEURISTIC, RANDOM, 40, 21)
        self.assertEqual(forward.inverted(), run_match(RANDOM, HEURISTIC, 40, 21))
        self.assertEqual(forward.inverted().inverted(), forward)

    def test_self_play_splits_every_pair(self):
        twin = LadderPlayer("twin", RandomDiscardRule(), RandomPeggingPolicy())
        summary = run_match(RANDOM, twin, 30, 8).summary()
        self.assertEqual(
            summary["pair_outcomes"], {"both_won": 0, "split": 30, "both_lost": 0}
        )
        self.assertEqual(summary["win_rate"], {"n": 30, "mu": 0.5, "se": 0.0})
        self.assertEqual(summary["point_margin"], {"n": 30, "mu": 0.0, "se": 0.0})
        self.assertEqual(summary["elo"], 0.0)

    def test_workers_do_not_change_the_result(self):
        serial = run_match(HEURISTIC, RANDOM, 37, 3)
        self.assertEqual(run_match(HEURISTIC, RANDOM, 37, 3, workers=3), serial)
        self.assertNotEqual(run_match(HEURISTIC, RANDOM, 37, 4), serial)

    def test_workers_started_during_serial_first_import(self):
        for player in (RANDOM, HEURISTIC):
            with self.subTest(first_import=player.name):
                self._check_concurrent_import(player)

    def _check_concurrent_import(self, player):
        timeout = 30
        importing = Event()
        release_import = Event()
        loader = SourceFileLoader.exec_module
        fork_lock = MATCH_LOCKS.fork_start

        def pause_adapter_import(source_loader, module):
            if module.__name__ == ADAPTER_NAME:
                importing.set()
                # Hold the real module lock while the other caller starts.
                self.assertTrue(
                    release_import.wait(120), "Adapter import was not released"
                )
            loader(source_loader, module)

        class ObservedForkLock:
            def __enter__(self):
                if not fork_lock.acquire(blocking=False):
                    release_import.set()
                    fork_lock.acquire()

            def __exit__(self, *_args):
                fork_lock.release()

        def check_start():
            self.assertTrue(release_import.is_set(), "Worker started during an import")

        with (
            _fresh_adapter_import(),
            patch.object(SourceFileLoader, "exec_module", new=pause_adapter_import),
            patch.object(MATCH_LOCKS, "fork_start", new=ObservedForkLock()),
            _inline_workers(check_start) as context,
            patch("multiprocessing.get_context", return_value=context),
            ThreadPoolExecutor(1) as callers,
        ):
            try:
                first = callers.submit(run_match, player, RANDOM, 2, 7)
                self.assertTrue(
                    importing.wait(timeout), "Serial match never imported adapter"
                )
                self.assertEqual(
                    run_match(player, RANDOM, 2, 7, workers=2),
                    first.result(timeout=timeout),
                )
            finally:
                release_import.set()

    def test_a_forked_chunk_plays_its_own_pairs(self):
        # Coverage does not follow forked workers, so run the worker body here.
        play_chunk = partial(_play_pairs, HEURISTIC, RANDOM, seed=3, target_score=121)
        with TemporaryFile() as output:
            with patch("artifact_pipeline.ladder_match.os._exit") as exit_worker:
                _run_chunk(play_chunk, range(2, 5), output)
                exit_worker.assert_called_once_with(0)
            output.seek(0)
            chunk = pickle.load(output)
        self.assertEqual(chunk, play_pairs(HEURISTIC, RANDOM, range(2, 5), 3))
        self.assertEqual(chunk.summary()["pairs"], 3)

    def test_a_forked_chunk_writes_the_worker_exception(self):
        def invalid_chunk(_pair_range):
            raise ValueError("invalid chunk")

        with TemporaryFile() as output:
            _write_chunk(invalid_chunk, range(1), output)
            output.seek(0)
            error = pickle.load(output)
        self.assertEqual(error.args, ("invalid chunk",))
        self.assertIsInstance(error, ValueError)


class TestForkWorkerLifecycle(unittest.TestCase):
    def test_worker_exits_after_writing_with_an_inherited_stdout_lock(self):
        self._check_worker_exit_with_locked_stdout()

    def test_worker_serialization_error_exits_with_an_inherited_stdout_lock(self):
        self._check_worker_exit_with_locked_stdout(serialization_error=True)

    def _check_worker_exit_with_locked_stdout(self, *, serialization_error=False):
        writing, release = Event(), Event()
        fork = os.fork

        class BlockedLog(RawIOBase):
            def writable(self):
                return True

            def write(self, data):
                # BufferedWriter already holds its lock when it calls raw.write().
                writing.set()
                release.wait()
                return len(data)

        with TemporaryDirectory() as directory, BufferedWriter(BlockedLog()) as log:
            write_finished = Path(directory) / "write-finished"

            def print_to_log():
                log.write(b"parent log\n")
                log.flush()

            def fork_while_logging():
                # Multiprocessing flushes the parent's streams before calling fork.
                writer = callers.submit(print_to_log)
                pid = None
                try:
                    self.assertTrue(writing.wait(2), "Parent log never held the lock")
                    pid = fork()
                    return pid
                finally:
                    if pid != 0:
                        release.set()
                        writer.result(timeout=2)

            def record_result(play_chunk, pair_range, output):
                def fail_to_serialize(_pair_range):
                    class LocalError(Exception):
                        pass

                    raise LocalError("cannot serialize a local exception class")

                try:
                    _write_chunk(
                        fail_to_serialize if serialization_error else play_chunk,
                        pair_range,
                        output,
                    )
                finally:
                    write_finished.touch()

            def deadline(*_args):
                self.assertTrue(
                    write_finished.exists(), "Worker never finished writing"
                )
                self.fail(
                    "Worker hung after failing to serialize the result"
                    if serialization_error
                    else "Worker hung after writing a complete result"
                )

            with (
                ThreadPoolExecutor(1) as callers,
                patch.object(sys, "stdout", log),
                patch.object(os, "fork", new=fork_while_logging),
                patch("artifact_pipeline.ladder_match._write_chunk", new=record_result),
            ):
                # cspell:words SIGALRM
                previous = signal.signal(signal.SIGALRM, deadline)
                signal.alarm(3)
                try:
                    if serialization_error:
                        with self.assertRaisesRegex(
                            BrokenProcessPool, "exited with status 1"
                        ):
                            run_match(RANDOM, RANDOM, 1, 7, workers=2)
                    else:
                        self.assertEqual(
                            run_match(RANDOM, RANDOM, 1, 7, workers=2),
                            run_match(RANDOM, RANDOM, 1, 7),
                        )
                finally:
                    signal.alarm(0)
                    signal.signal(signal.SIGALRM, previous)
            self.assertTrue(write_finished.exists())

    def test_interrupt_during_worker_start_reaps_the_worker(self):
        start = BaseProcess.start

        def pause_worker(*_args):
            signal.pause()

        for start_worker in (False, True):
            with self.subTest(start_worker=start_worker):
                children_before = set(multiprocessing.active_children())

                def interrupt(process, started=start_worker):
                    if started:
                        start(process)
                    signal.raise_signal(signal.SIGINT)

                try:
                    with (
                        patch.object(BaseProcess, "start", new=interrupt),
                        patch(
                            "artifact_pipeline.ladder_match._play_pairs",
                            new=pause_worker,
                        ),
                        self.assertRaises(KeyboardInterrupt),
                    ):
                        run_match(RANDOM, RANDOM, 2, 7, workers=2)
                    self.assertEqual(
                        set(multiprocessing.active_children()) - children_before, set()
                    )
                finally:
                    for worker in (
                        set(multiprocessing.active_children()) - children_before
                    ):
                        worker.kill()
                        worker.join()
                        worker.close()

    def test_interrupt_inside_worker_start_reaps_the_worker(self):
        for window in ("before popen assignment", "before sentinel assignment"):
            with self.subTest(window=window):
                self._interrupt_inside_worker_start(window)

    def _interrupt_inside_worker_start(self, window):
        # cspell:words SIGALRM waitpid WNOHANG
        fork = os.fork
        parent = os.getpid()
        child = None
        interrupted = False
        previous_trace = sys.gettrace()

        def remember_child():
            nonlocal child
            pid = fork()
            if pid:
                child = pid
            return pid

        def trace_start(frame, event, _arg):
            nonlocal interrupted
            if os.getpid() != parent or interrupted or child is None:
                return trace_start
            if window == "before popen assignment":
                in_window = (
                    frame.f_globals.get("__name__") == "multiprocessing.popen_fork"
                    and frame.f_code.co_name == "_launch"
                    and event == "return"
                )
            else:
                in_window = (
                    frame.f_code is BaseProcess.start.__code__
                    and event == "line"
                    and frame.f_locals["self"].pid is not None
                    and "_sentinel" not in vars(frame.f_locals["self"])
                )
            if in_window:
                interrupted = True
                signal.raise_signal(signal.SIGINT)
            return trace_start

        def pause_worker(*_args):
            signal.pause()

        def deadline(*_args):
            self.fail("The match did not stop after the startup SIGINT")

        previous_alarm = signal.signal(signal.SIGALRM, deadline)
        try:
            with (
                patch.object(os, "fork", new=remember_child),
                patch("artifact_pipeline.ladder_match._play_pairs", new=pause_worker),
                self.assertRaises(KeyboardInterrupt),
            ):
                sys.settrace(trace_start)
                signal.alarm(5)
                run_match(RANDOM, RANDOM, 2, 7, workers=2)
            self.assertTrue(interrupted, "SIGINT missed the startup window")
            # Check the actual child even if multiprocessing never registered it.
            with self.assertRaises(ChildProcessError):
                os.waitpid(child, os.WNOHANG)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous_alarm)
            sys.settrace(previous_trace)
            if child is not None:
                try:
                    if os.waitpid(child, os.WNOHANG)[0] == 0:
                        os.kill(child, signal.SIGKILL)
                        os.waitpid(child, 0)
                except ChildProcessError:
                    pass

    def test_start_defers_only_the_parents_signal(self):
        deliveries = []

        def handle_interrupt(_signal_number, _frame):
            deliveries.append("handled")

        def start(_process):
            # Exercise the inherited handler in-process for branch coverage.
            with patch.object(os, "getpid", return_value=os.getpid() + 1):
                signal.raise_signal(signal.SIGINT)
            self.assertEqual(deliveries, ["handled"])
            signal.raise_signal(signal.SIGINT)
            self.assertEqual(deliveries, ["handled"])

        previous = signal.signal(signal.SIGINT, handle_interrupt)
        try:
            with patch.object(BaseProcess, "start", new=start):
                _start_worker(multiprocessing.get_context("fork").Process())
            self.assertEqual(deliveries, ["handled", "handled"])
            self.assertIs(signal.getsignal(signal.SIGINT), handle_interrupt)
        finally:
            signal.signal(signal.SIGINT, previous)


class TestMatchExecution(unittest.TestCase):
    def test_abrupt_worker_exit_fails_the_match(self):
        def deadline(*_args):
            self.fail("The parent hung after a worker exited")

        # cspell:words SIGALRM
        previous = signal.signal(signal.SIGALRM, deadline)
        signal.alarm(5)
        try:
            for status in (0, 1):
                with (
                    self.subTest(status=status),
                    patch("artifact_pipeline.ladder_match.play_game") as play,
                    self.assertRaises(BrokenProcessPool),
                ):
                    play.side_effect = lambda *_args, code=status: os._exit(code)
                    run_match(HEURISTIC, RANDOM, 4, 3, workers=2)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)

    def test_worker_exit_during_result_write_fails_the_match(self):
        # cspell:words setsid killpg
        with TemporaryDirectory() as directory:
            wrote_partial_result = Path(directory) / "partial-result"

            def kill_writer():
                wrote_partial_result.touch()
                os.kill(os.getpid(), signal.SIGKILL)

            def run_in_process_group():
                os.setsid()
                parent = os.getpid()
                send_bytes = Connection._send_bytes  # pylint: disable=protected-access
                peer_is_waiting = multiprocessing.get_context("fork").Event()
                first_game = True

                def keep_peer_busy(player_a, player_b, seed, target_score):
                    nonlocal first_game
                    if first_game:
                        first_game = False
                        if seed != pair_seed(3, 0):
                            peer_is_waiting.set()
                            signal.pause()
                    return play_game(player_a, player_b, seed, target_score)

                def interrupt_result_write():
                    if not peer_is_waiting.wait(3):
                        raise AssertionError("Peer worker never started")
                    kill_writer()

                def write_result_header(connection, payload):
                    if os.getpid() != parent:
                        # The old executor reads this header from a shared pipe.
                        os.write(connection.fileno(), struct.pack("!i", len(payload)))
                        interrupt_result_write()
                    send_bytes(connection, payload)

                def write_partial_file(_result, output):
                    output.write(b"\x80")
                    output.flush()
                    interrupt_result_write()

                with (
                    patch.object(Connection, "_send_bytes", new=write_result_header),
                    patch("pickle.dump", new=write_partial_file),
                    patch(
                        "artifact_pipeline.ladder_match.play_game", new=keep_peer_busy
                    ),
                    self.assertRaises(BrokenProcessPool),
                ):
                    run_match(HEURISTIC, RANDOM, 4, 3, workers=2)
                self.assertEqual(multiprocessing.active_children(), [])

            caller = multiprocessing.get_context("fork").Process(
                target=run_in_process_group
            )
            caller.start()
            try:
                caller.join(5)
                self.assertTrue(wrote_partial_result.exists())
                self.assertEqual(caller.exitcode, 0, "Match hung or failed incorrectly")
            finally:
                if caller.is_alive():
                    os.killpg(caller.pid, signal.SIGKILL)
                    caller.join()
                caller.close()

    def test_each_pair_plays_both_seatings_on_its_own_seed(self):
        with patch("artifact_pipeline.ladder_match.play_game", wraps=play_game) as spy:
            play_pairs(HEURISTIC, RANDOM, range(3), 9, 61)
        calls = [call.args for call in spy.call_args_list]
        seeds = [pair_seed(9, index) for index in range(3)]
        self.assertEqual(len(set(seeds)), 3)
        self.assertEqual(
            calls,
            [
                args
                for seed in seeds
                for args in (
                    (HEURISTIC, RANDOM, seed, 61),
                    (RANDOM, HEURISTIC, seed, 61),
                )
            ],
        )

    def test_workers_play_to_the_given_target(self):
        short = run_match(HEURISTIC, RANDOM, 8, 3, target_score=31)
        self.assertEqual(
            run_match(HEURISTIC, RANDOM, 8, 3, workers=2, target_score=31), short
        )
        self.assertLess(
            short.summary()["hands_per_game"]["mu"],
            run_match(HEURISTIC, RANDOM, 8, 3).summary()["hands_per_game"]["mu"],
        )

    def test_rejects_two_counting_policies_with_one_name(self):
        same_a = LadderPlayer("same", RandomDiscardRule(), CountingHeuristic())
        same_b = LadderPlayer("same", RandomDiscardRule(), CountingHeuristic())
        for workers in (1, 2):
            with self.assertRaisesRegex(ValueError, "share the player name same"):
                run_match(same_a, same_b, 2, 1, workers=workers)

    def test_policy_decisions_are_collected_from_every_worker(self):
        policy = CountingHeuristic()
        counted = LadderPlayer("counted", RandomDiscardRule(), policy)
        policy.calls = 999  # stale calls from before the match are dropped
        serial = run_match(counted, RANDOM, 9, 2)
        calls = policy.calls
        self.assertGreater(calls, 9 * 2 * 8)
        decisions = {"counted": {"missing_menu_fallback": 0, "trained": calls}}
        self.assertEqual(serial.summary()["policy_decisions"], decisions)
        self.assertEqual(serial.inverted().summary()["policy_decisions"], decisions)
        self.assertEqual(run_match(counted, RANDOM, 9, 2, workers=3), serial)
        # One policy object shared by two players is counted once, under both.
        twin = LadderPlayer("twin", RandomDiscardRule(), policy)
        shared = run_match(counted, twin, 4, 2).summary()["policy_decisions"]
        self.assertEqual(list(shared), ["counted+twin"])
        self.assertEqual(shared["counted+twin"]["trained"], policy.calls)

    def test_heuristic_pegging_beats_random_pegging(self):
        summary = run_match(HEURISTIC, RANDOM, 300, 1).summary()
        win = summary["win_rate"]
        self.assertGreater(win["mu"] - 3 * win["se"], 0.5)
        self.assertLess(win["se"], summary["win_rate_se_as_iid_games"])

    def test_rejects_an_empty_match(self):
        for pairs, workers in ((0, 1), (1, 0)):
            with self.assertRaisesRegex(ValueError, "at least one"):
                run_match(HEURISTIC, RANDOM, pairs, 1, workers=workers)

    def test_summary_elo_follows_the_paired_win_rate(self):
        match = MatchAccumulator()
        # Two pairs won both, one split, one lost both: win rate 5/8.
        won_both = (outcome(121, 90), outcome(90, 121))
        match.add_pair(*won_both)
        match.add_pair(*won_both)
        match.add_pair(outcome(121, 90), outcome(121, 95))
        match.add_pair(outcome(90, 121), outcome(121, 90))
        summary = match.summary()
        win = summary["win_rate"]
        self.assertAlmostEqual(win["mu"], 5 / 8)
        self.assertEqual(
            (summary["elo"], summary["elo_se"]), elo_difference(win["mu"], win["se"])
        )
        self.assertGreater(summary["elo"], 0)
        self.assertAlmostEqual(
            summary["win_rate_se_as_iid_games"], math.sqrt(5 / 8 * 3 / 8 / 8)
        )
        inverse = match.inverted().summary()
        self.assertAlmostEqual(inverse["elo"], -summary["elo"])
        self.assertAlmostEqual(inverse["elo_se"], summary["elo_se"])

    def test_chunk_ranges_cover_every_pair_once(self):
        for pairs, chunks in ((10, 4), (3, 8), (16, 4), (1, 1)):
            ranges = chunk_ranges(pairs, chunks)
            self.assertEqual([i for r in ranges for i in r], list(range(pairs)))
            self.assertEqual(len(ranges), min(pairs, chunks))
            self.assertLessEqual(max(map(len, ranges)) - min(map(len, ranges)), 1)
        for pairs, chunks in ((0, 4), (4, 0)):
            with self.assertRaisesRegex(ValueError, "at least one pair"):
                chunk_ranges(pairs, chunks)


class TestMappedPolicyMatches(unittest.TestCase):
    def setUp(self):
        root = Path(mkdtemp())
        self.addCleanup(rmtree, root)
        policy = self.enterContext(SixLayerPolicy(make_bundle(root)))
        self.counted = LadderPlayer("CFR", RandomDiscardRule(), policy)
        self.expected = [run_match(self.counted, RANDOM, 4, seed) for seed in (3, 4)]
        self.assertNotEqual(*self.expected)

    def test_concurrent_parallel_matches_use_their_own_inputs(self):
        starting = Barrier(2, timeout=5)

        def check_start():
            self.assertTrue(
                MATCH_LOCKS.fork_start.locked(), "Worker startup was unlocked"
            )

        def start_together(_method):
            starting.wait()
            return context

        with (
            _inline_workers(check_start) as context,
            patch("multiprocessing.get_context", new=start_together),
            ThreadPoolExecutor(2) as callers,
        ):
            matches = [
                callers.submit(run_match, self.counted, RANDOM, 4, seed, workers=2)
                for seed in (3, 4)
            ]
            self.assertEqual([match.result() for match in matches], self.expected)

    def test_overlapping_forked_matches_use_their_own_workers(self):
        # A killed reader cannot leave the parent's release operation locked.
        read_end, write_end = os.pipe()
        wait_for_release = self.enterContext(os.fdopen(read_end, "rb", buffering=0))
        release = self.enterContext(os.fdopen(write_end, "wb", buffering=0))

        def play_chunk(*args, seed, **kwargs):
            if seed == 3:
                wait_for_release.read(1)
            return _play_pairs(*args, seed=seed, **kwargs)

        def collect_while_starting_another_match(outputs):
            # Keep the first match's real workers alive while the second runs.
            # Start both from this thread to avoid inheriting thread state.
            with patch(
                "artifact_pipeline.ladder_match._collect_chunks", new=_collect_chunks
            ):
                second = run_match(self.counted, RANDOM, 4, 4, workers=2)
            self.assertEqual(second, self.expected[1])
            self.assertTrue(
                all(worker.is_alive() for worker in outputs),
                "The second match stopped the first match's workers",
            )
            release.write(b"\0" * len(outputs))
            return _collect_chunks(outputs)

        def deadline(*_args):
            self.fail("Overlapping forked matches hung")

        # cspell:words SIGALRM
        previous = signal.signal(signal.SIGALRM, deadline)
        try:
            with (
                patch("artifact_pipeline.ladder_match._play_pairs", new=play_chunk),
                patch(
                    "artifact_pipeline.ladder_match._collect_chunks",
                    new=collect_while_starting_another_match,
                ),
            ):
                signal.alarm(5)
                first = run_match(self.counted, RANDOM, 4, 3, workers=2)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
        self.assertEqual(first, self.expected[0])

    def test_concurrent_serial_matches_keep_their_own_counts(self):
        playing, release = Event(), Event()

        def pause_first_game(*args):
            if not playing.is_set():
                playing.set()
                release.wait(5)
            return play_game(*args)

        with patch("artifact_pipeline.ladder_match.play_game", new=pause_first_game):
            with ThreadPoolExecutor(2) as callers:
                first = callers.submit(run_match, self.counted, RANDOM, 4, 3)
                try:
                    self.assertTrue(playing.wait(5))
                    second = callers.submit(run_match, self.counted, RANDOM, 4, 4)
                    # Without isolation, the second match finishes inside the first.
                    try:
                        second.result(timeout=1)
                    except TimeoutError:
                        pass
                finally:
                    release.set()
                self.assertEqual([first.result(), second.result()], self.expected)

    def test_fork_resets_both_held_locks_in_the_child(self):
        def child_match():
            for name in ("serial", "fork_start"):
                lock = getattr(MATCH_LOCKS, name)
                self.assertTrue(lock.acquire(blocking=False), f"Child inherited {name}")
                lock.release()
            self.assertEqual(run_match(self.counted, RANDOM, 4, 4), self.expected[1])

        child = multiprocessing.get_context("fork").Process(target=child_match)
        with MATCH_LOCKS.serial, MATCH_LOCKS.fork_start:
            child.start()
            try:
                child.join(5)
                self.assertEqual(
                    child.exitcode, 0, "Child failed to use inherited policy"
                )
            finally:
                if child.is_alive():
                    child.kill()
                    child.join()
                child.close()


class TestRunLadder(unittest.TestCase):
    def test_adjacent_rungs_and_cross_table_on_independent_deals(self):
        middle = LadderPlayer("middle", RandomDiscardRule(), LegacyHeuristicPolicy())
        players = [RANDOM, middle, HEURISTIC]
        adjacent = run_ladder(players, 12, 6)
        self.assertEqual(
            set(adjacent),
            {
                ("middle", "random"),
                ("random", "middle"),
                ("heuristic", "middle"),
                ("middle", "heuristic"),
            },
        )
        cross = run_ladder(players, 12, 6, cross_table=True, workers=2)
        self.assertEqual(len(cross), 6)
        for key, match in adjacent.items():
            self.assertEqual(cross[key], match)
        # Each match is played on its own seed, whatever else the ladder holds.
        for above, below in (
            (HEURISTIC, RANDOM),
            (HEURISTIC, middle),
            (middle, RANDOM),
        ):
            seed = match_seed(6, above.name, below.name)
            self.assertEqual(
                cross[(above.name, below.name)], run_match(above, below, 12, seed)
            )
            self.assertEqual(
                cross[(below.name, above.name)],
                cross[(above.name, below.name)].inverted(),
            )
        self.assertEqual(
            run_ladder([RANDOM, middle], 12, 6),
            {key: match for key, match in adjacent.items() if "heuristic" not in key},
        )

    def test_match_seeds_differ_by_pair_but_not_by_order(self):
        self.assertEqual(match_seed(6, "a", "b"), match_seed(6, "b", "a"))
        seeds = {
            match_seed(6, "a", "b"),
            match_seed(6, "a", "c"),
            match_seed(6, "b", "c"),
            match_seed(7, "a", "b"),
        }
        self.assertEqual(len(seeds), 4)

    def test_ladder_counts_each_match_separately(self):
        policy = CountingHeuristic()
        counted = LadderPlayer("counted", RandomDiscardRule(), policy)
        middle = LadderPlayer("middle", RandomDiscardRule(), LegacyHeuristicPolicy())
        results = run_ladder([RANDOM, middle, counted], 5, 2, cross_table=True)
        for opponent in (RANDOM, middle):
            alone = run_match(
                counted, opponent, 5, match_seed(2, "counted", opponent.name)
            )
            self.assertEqual(
                results[("counted", opponent.name)].policy_decisions,
                alone.policy_decisions,
            )
        self.assertEqual(results[("middle", "random")].policy_decisions, {})

    def test_rejects_a_ladder_without_two_named_rungs(self):
        for players in ([RANDOM], [RANDOM, RANDOM]):
            with self.assertRaisesRegex(ValueError, "two players"):
                run_ladder(players, 5, 1)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
