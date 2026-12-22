"""The pipeline: extract claims, check them, turn failures into findings."""

from __future__ import annotations

import re
from dataclasses import astuple, dataclass, field
from pathlib import Path

from onus import claims as claims_mod
from onus import documents, images, statements, verify
from onus.evidence import Evidence
from onus.rules import RULES
from onus.settings import Settings


@dataclass
class Finding:
    code: str
    message: str
    label: str
    snippet: str
    severity: str
    confidence: float | None = None
    evidence: str | None = None  # where the deciding passage came from
    start: int | None = None  # where the number starts in the snippet: a row may hold it twice
    known_row: bool = False  # in a table row the evidence also has, so more likely a slip than a new measure


RANK = ("ONS005", "ONS102", "ONS001", "ONS002", "ONS101", "ONS003")


@dataclass
class Result:
    path: Path
    claims: list[claims_mod.Claim]
    findings: list[Finding]
    evidence_passages: int
    used_model: bool
    notes: list[str] = field(default_factory=list)
    unchecked: int = 0  # numbers for periods the evidence has no column for

    def ranked(self) -> list[Finding]:
        """Strongest first: what the evidence contradicts, then numbers it lacks, then dates and small counts;
        within a rule, a number in a row the evidence also has comes first."""
        return sorted(self.sorted(), key=lambda f: (RANK.index(f.code) if f.code in RANK else len(RANK),
                                                    not f.known_row))

    def sorted(self, top: int | None = None) -> list[Finding]:
        """In document order; only the `top` strongest, if given."""
        def order(f):
            return ([int(n) for n in re.findall(r"\d+", f.label)], f.code)
        return sorted(self.ranked()[:top] if top else self.findings, key=order)


def _finding(code, message, claim, **kw) -> Finding:
    return Finding(code, message, claim.label, claim.text, RULES[code].severity, **kw)


def _distinct(findings: list[Finding]) -> list[Finding]:
    """Without exact repeats: a Word table's cells share a label, so one number in two of them reads the same."""
    return list({astuple(f): f for f in findings}.values())


def _start(failure: verify.Failure) -> int | None:
    q, text = failure.quantity, failure.claim.text
    return q.start if q is not None and text[q.start:].startswith(q.raw) else None


def check(path: str | Path, evidence: Evidence, settings: Settings, model=None) -> Result:
    doc = documents.load(path)
    codes = settings.active_codes()
    use_model = settings.llm  # extraction and the judge; tier 1 runs either way
    model = model or settings.model
    notes = list(evidence.notes)
    if doc.figures and use_model and settings.images:
        notes += images.transcribe(doc, model, settings.concurrency)
    elif doc.figures:
        notes.append(f"images: {len(doc.figures)} not read ({'--no-images' if use_model else '--no-llm'})")

    if use_model:
        extracted = claims_mod.model_claims(doc, model)
        claims, missed, merge_notes = claims_mod.merge(doc, extracted)
        notes += merge_notes
    else:
        claims, missed = claims_mod.scan_claims(doc), []

    findings = []
    checked = []
    for claim in claims:
        failures = verify.check_numbers(claim, evidence)
        checked.append((claim, failures))

    review = statements.Review(checked, evidence)
    checked = review.run()
    unchecked = len({(f.claim.block.id, statements.position(f.claim, f.quantity))
                     for f in review.unchecked if f.quantity is not None})
    if unchecked:
        n = unchecked
        notes.append(f"{n} number{'s' if n != 1 else ''} not checked: the evidence has no column for "
                     f"{'their periods' if n != 1 else 'its period'}"
                     + ("" if "ONS006" in codes else " (--extend-select ONS006 lists them)"))

    cleared = set()
    if use_model:
        for claim, verdict in verify.judge(checked, evidence, model, settings.concurrency):
            if verdict.status == "supported":
                cleared.add(claim.id)
            elif verdict.confidence >= settings.judge_threshold and not claim.quantities:
                code = "ONS102" if verdict.status == "contradicted" else "ONS101"
                if code in codes:
                    findings.append(_finding(code, verdict.reason, claim, confidence=verdict.confidence,
                                             evidence=claim.evidence_source))

    for claim, failures in checked:
        if "ONS004" in codes:
            for working in claim.derivations:
                findings.append(_finding("ONS004", f"supported only by arithmetic: {working}", claim))
        for f in failures:
            if f.code == "ONS003" and claim.id in cleared:
                continue
            code = f.code if f.code in codes or not f.missing else f.unstated
            if code == "ONS005" and code in codes:
                findings.append(_finding("ONS005", f"{f.raw}: {f.stated}", claim, evidence=f.source,
                                         start=_start(f)))
            elif code in codes:
                what = "date" if code == "ONS002" else "count" if code == "ONS003" else "number"
                findings.append(_finding(code, f"{f.raw}: no {what} like it in the evidence", claim,
                                         start=_start(f), known_row=f.known_row))
    if "ONS006" in codes:
        findings += [_finding("ONS006", f"{f.raw}: the evidence has no column for its period", f.claim, start=_start(f))
                     for f in review.unchecked]
    if "ONS201" in codes:
        for claim in missed:
            findings.append(_finding("ONS201", "the extractor missed this number; it was checked anyway", claim))

    return Result(Path(path), claims, _distinct(findings), len(evidence.passages), use_model, notes, unchecked)
