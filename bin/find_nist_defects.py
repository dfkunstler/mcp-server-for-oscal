#!/usr/bin/env python3
"""Find defects in the bundled NIST OSCAL sources and publish the reviewed ones (#65).

Run through ``hatch run find-nist-defects``. The detectors read only the bundled Metaschema,
JSON Schema and datatypes XSD, with fixed oracles in ``data/nist_findings/``. The script:

1. writes ``data/nist_findings/candidates.json`` (detector output, no decisions);
2. joins the candidates with ``data/nist_findings/reviews.yaml`` and writes
   ``src/mcp_server_for_oscal/oscal_findings/findings.json`` (accepted findings only).

It exits 1 when a candidate has no review, a review's digest no longer matches its candidate, or
a review names no current candidate. The files are written in every case, so a reviewer can read
the new candidates. After a NIST bump, the order is (DEVELOPING.md): ``update-oscal-schemas``,
``rehash``, ``find-nist-defects``, edit ``reviews.yaml``, ``find-nist-defects``, ``rehash``.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bin.nist_findings.output import (  # noqa: E402
    CANDIDATES_FILE,
    FINDINGS_DIR,
    FINDINGS_FILE,
    REVIEWS_FILE,
    candidates_document,
    check_reviews,
    findings_document,
    generate_candidates,
    load_reviews,
    quote_problems,
    serialize,
)
from bin.nist_findings.rules import Context  # noqa: E402

logger = logging.getLogger("find_nist_defects")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")

    ctx = Context()
    candidates = generate_candidates(ctx)
    for name, count in sorted(ctx.stats.counts.items()):
        logger.info("checked %-45s %d", name, count)
    for note in sorted(ctx.stats.notes):
        logger.info("note: %s", note)

    CANDIDATES_FILE.write_text(serialize(candidates_document(ctx, candidates)), encoding="utf-8")
    reviews = load_reviews(REVIEWS_FILE)
    problems = check_reviews(candidates, reviews)
    findings = findings_document(ctx, candidates, reviews)
    FINDINGS_DIR.mkdir(parents=True, exist_ok=True)
    FINDINGS_FILE.write_text(serialize(findings), encoding="utf-8")
    logger.info(
        "%d candidates, %d reviews, %d published findings",
        len(candidates),
        len(reviews),
        len(findings["findings"]),
    )

    failed = False
    for label, keys in (
        ("unreviewed", problems.unreviewed),
        ("re-review (content changed)", problems.changed),
        ("stale review (no such candidate)", problems.stale),
        ("invalid review", problems.invalid),
        ("inexact quote", quote_problems(ctx, findings["findings"])),
    ):
        for key in keys:
            failed = True
            logger.error("%s: %s", label, key)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
