"""
Recovery Simulator performance benchmark — ScheduleIQ 2.0 Phase 3B item
"performance benchmarking". Synthetic, read-only: creates nothing in the
database, never touches a real project. These are BENCHMARK SIZES, not
application activity limits — the engine is not artificially capped at
any of these counts; this command exists only to measure how
compute_control_run/run_scenario scale, so a real project materially
larger than today's real data (Project Barn's 6,114 activities) has a
documented, measured expectation rather than an untested guess.

Usage:
    python manage.py benchmark_recovery_engine
    python manage.py benchmark_recovery_engine --sizes 2500,5000,10000
"""
from __future__ import annotations

import time
from datetime import date

from django.core.management.base import BaseCommand

from scheduler.calendar_engine import CalendarDefinition
from scheduler.recovery_engine import compute_control_run, run_scenario

FIVE_DAY = CalendarDefinition({1: True, 2: True, 3: True, 4: True, 5: True, 6: False, 7: False}, [])
SIX_DAY = CalendarDefinition({1: True, 2: True, 3: True, 4: True, 5: True, 6: True, 7: False}, [])


def _code(i: int) -> str:
    return f'A{i:06d}'


def _build_synthetic_activities(n: int) -> list:
    """A mostly-sequential chain with periodic branch/merge (every 10th
    activity fans out to two successors that merge back three activities
    later) and alternating 5-day/6-day calendars with occasional lag —
    deliberately NOT a pure straight line, since a trivial chain would
    under-represent the relationship-graph work a real schedule's CPM
    pass actually does.

    Every edge is built ONCE as a (pred, succ, relType, lag) tuple and
    then mirrored onto BOTH activities' predecessors/successors arrays —
    never declared independently on each side. An asymmetric declaration
    (an edge present in one activity's successors but missing from the
    other's predecessors) is exactly the bug class this session's real
    duplicate-Activity-Code investigation already found breaks the
    indegree-based cycle check; a benchmark fixture must not reintroduce
    it by accident."""
    edges = []  # (predIndex, succIndex, relType, lag)
    for i in range(n - 1):
        edges.append((i, i + 1, 'FS', 0))
        if i % 10 == 0 and i + 2 < n:
            edges.append((i, i + 2, 'FS', 0))
        if i % 10 == 3 and i - 2 >= 0:
            edges.append((i - 2, i, 'FS', 1))

    preds: dict = {i: [] for i in range(n)}
    succs: dict = {i: [] for i in range(n)}
    for p, s, rel, lag in edges:
        preds[s].append({'actId': _code(p), 'relType': rel, 'lagDays': lag})
        succs[p].append({'actId': _code(s), 'relType': rel, 'lagDays': lag})

    activities = []
    for i in range(n):
        cal_id = 'FIVE' if i % 2 == 0 else 'SIX'
        activities.append({
            'id': _code(i), 'code': _code(i), 'name': f'Synthetic Activity {i}',
            'dur': 5.0, 'remainDur': 5.0, 'pctComplete': 0.0,
            'totalFloat': 0.0, 'isCritical': False, 'isMilestone': False,
            'calendarId': cal_id, 'predecessors': preds[i], 'successors': succs[i],
            'earlyStart': None, 'earlyFinish': None,
        })
    return activities


class Command(BaseCommand):
    help = 'Benchmarks compute_control_run/run_scenario against synthetic activity networks of the given sizes.'

    def add_arguments(self, parser):
        parser.add_argument('--sizes', type=str, default='2500,5000,10000')

    def handle(self, *args, **options):
        sizes = [int(s.strip()) for s in options['sizes'].split(',') if s.strip()]
        data_date = date(2026, 1, 1)
        calendars = {'FIVE': FIVE_DAY, 'SIX': SIX_DAY}

        for n in sizes:
            activities = _build_synthetic_activities(n)

            t0 = time.perf_counter()
            control = compute_control_run(activities, data_date, calendars)
            control_ms = (time.perf_counter() - t0) * 1000.0

            t0 = time.perf_counter()
            scenario = run_scenario(
                activities, [{'type': 'reduce_duration', 'activityId': 'A000000', 'newDuration': 2.0}],
                data_date, calendars=calendars,
            )
            scenario_ms = (time.perf_counter() - t0) * 1000.0

            self.stdout.write(f'\n=== {n} activities ===')
            self.stdout.write(f'  compute_control_run: {control_ms:.1f} ms (engine-reported: {control["calculationExecutionTimeMs"]:.1f} ms)')
            self.stdout.write(f'  run_scenario:         {scenario_ms:.1f} ms')
            self.stdout.write(f'  unresolvedGroups: {control["unresolvedGroups"]}  overallConfidence: {control["overallConfidence"]}')
            self.stdout.write(f'  scenario available: {scenario["available"]}  recoveryDays: {scenario.get("recoveryDays")}')
