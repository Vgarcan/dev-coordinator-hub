"""Versioned, deliberately narrow assignment contract shared by worker and DCH."""

from .fixtures import BENCHMARK_CASES

PROJECT = 'ui'
STORY = 'US-124'
TASK = 'DEMO-003'
THREAD = 'THR-001'
KIND = 'diagnostic-classification.v1'
CASES = {f'case-{i:02}': case for i, case in enumerate(BENCHMARK_CASES, 1)}
ERRORS = frozenset({'provider_unavailable', 'invalid_assignment'})
