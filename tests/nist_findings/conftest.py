"""Shared fixtures of the NIST finding detector tests (#65)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from bin.nist_findings.keys import Candidate
from bin.nist_findings.output import generate_candidates
from bin.nist_findings.rules import Context


@pytest.fixture(scope="session")
def ctx() -> Context:
    return Context()


@pytest.fixture(scope="session")
def candidates(ctx: Context) -> dict[str, Candidate]:
    """Every candidate the detectors produce on the bundled files, by key."""
    return {c.key: c for c in generate_candidates(ctx)}


@contextmanager
def preserved_stats(ctx: Context) -> Iterator[None]:
    """Run detectors on the shared ``ctx`` without changing what it reports as checked.

    ``candidates.json`` records these counts, and the count tests read them, so a test that
    runs a rule again must not add to them whatever order or worker the tests run on.
    """
    counts = Counter(ctx.stats.counts)
    notes = list(ctx.stats.notes)
    try:
        yield
    finally:
        ctx.stats.counts.clear()
        ctx.stats.counts.update(counts)
        ctx.stats.notes[:] = notes


def by_rule(candidates: dict[str, Candidate], family_rule: str) -> list[Candidate]:
    return [c for k, c in candidates.items() if k.startswith(f"{family_rule}:")]
