"""Shared fixtures of the NIST finding detector tests (#65)."""

from __future__ import annotations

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


def by_rule(candidates: dict[str, Candidate], family_rule: str) -> list[Candidate]:
    return [c for k, c in candidates.items() if k.startswith(f"{family_rule}:")]
