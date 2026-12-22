"""
Predictive Delay Radar performance benchmark — ScheduleIQ 2.0 Phase 4,
item "performance and security". Synthetic, read-only: creates nothing
in the database. These are BENCHMARK SIZES, not application activity
limits.

Usage:
    python manage.py benchmark_delay_radar
    python manage.py benchmark_delay_radar --sizes 2500,5000,10000 --versions 4
"""
from __future__ import annotations

import time

from django.core.management.base import BaseCommand

from scheduler.delay_radar_engine import build_early_warnings


def _build_synthetic_versions(n: int, version_count: int) -> list:
    versions = []
    for v in range(version_count):
        activities = []
        for i in range(n):
            code = f'A{i:06d}'
            # Float declines steadily across versions for a meaningful
            # fraction of activities, so the benchmark exercises the
            # real erosion-detection code path, not just empty loops.
            base_float = 20.0 - (i % 7) * 3.0
            total_float = base_float - v * 2.0
            activities.append({
                'id': code, 'code': code, 'name': f'Synthetic Activity {i}',
                'dur': 5.0, 'remainDur': 5.0, 'pctComplete': 0.0, 'totalFloat': total_float,
                'isCritical': total_float <= 0, 'isMilestone': False,
                'predecessors': [], 'successors': [],
                'earlyStart': f'2026-01-{(v % 28) + 1:02d}', 'earlyFinish': f'2026-01-{(v % 28) + 1:02d}',
                'start': None, 'finish': None,
            })
        versions.append({
            'versionId': f'v{v}', 'versionLabel': f'Update {v}', 'dataDate': f'2026-{v + 1:02d}-01',
            'activities': activities,
        })
    return versions


class Command(BaseCommand):
    help = 'Benchmarks build_early_warnings against synthetic multi-version activity networks of the given sizes.'

    def add_arguments(self, parser):
        parser.add_argument('--sizes', type=str, default='2500,5000,10000')
        parser.add_argument('--versions', type=int, default=4)

    def handle(self, *args, **options):
        sizes = [int(s.strip()) for s in options['sizes'].split(',') if s.strip()]
        version_count = options['versions']

        for n in sizes:
            versions = _build_synthetic_versions(n, version_count)
            t0 = time.perf_counter()
            result = build_early_warnings('benchmark-project', versions)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            self.stdout.write(f'\n=== {n} activities x {version_count} versions ===')
            self.stdout.write(f'  build_early_warnings: {elapsed_ms:.1f} ms')
            self.stdout.write(f'  warningCount: {result["warningCount"]}  countsBySeverity: {result["countsBySeverity"]}')
