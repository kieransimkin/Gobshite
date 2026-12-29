"""Private operator-adjudicated research basis; not legal verification."""
from __future__ import annotations

from . import synthesis_qualification as q
from .synthesis_corpus import RESEARCH_PURPOSE, sha_bytes, text, utc

EVIDENCE = ("lawful_access", "source_and_acknowledgement", "legal_assessment",
            "privacy", "retention", "synthesis", "transfer_restrictions")
BINDINGS = ("source_pcm_sha256", "capture_receipt_sha256", "group_sha256")
RESTRICTIONS = {"commercial_use": False, "public_redistribution": False}
FIELDS = {"purpose", "jurisdiction", "legal_provision", "reviewer",
          "review_until_utc", *BINDINGS, *RESTRICTIONS}


def _common(basis):
    if basis["purpose"] != RESEARCH_PURPOSE or any(
            basis[k] is not v for k, v in RESTRICTIONS.items()):
        raise PermissionError("Require exclusively non-commercial restricted research")
    for field in ("jurisdiction", "legal_provision"):
        text(basis[field], 200)
    for key in BINDINGS:
        q.sha(basis[key])


def validate_basis(basis):
    """Validate explicit operator evidence and return only digest-bound metadata.

    Does not decide whether an exception applies. Evidence must independently
    support the actual acquisition, retention and proposed synthesis research.
    The caller must privately retain the exact reviewed input for later audit.
    """
    if not isinstance(basis, dict) or set(basis) != FIELDS | {"evidence"}:
        raise ValueError("Require complete research basis and restrictions")
    _common(basis)
    evidence = basis["evidence"]
    if not isinstance(evidence, dict) or set(evidence) != set(EVIDENCE):
        raise ValueError("Require separate research evidence for every operation")
    hashes = {key + "_evidence_sha256": sha_bytes(q.attested(evidence[key]).encode())
              for key in EVIDENCE}
    result = {key: basis[key] for key in FIELDS - {"reviewer", "review_until_utc"}}
    result.update(hashes, reviewer_evidence_sha256=sha_bytes(q.attested(basis["reviewer"]).encode()),
                  review_until_utc=utc(basis["review_until_utc"]),
                  basis_sha256=q.digest(basis), rights_basis="documented-exception")
    validate_summary(result)
    return result


def validate_summary(summary):
    keys = ((FIELDS - {"reviewer"}) | {"rights_basis", "basis_sha256", "reviewer_evidence_sha256"}
            | {key + "_evidence_sha256" for key in EVIDENCE})
    if not isinstance(summary, dict) or set(summary) != keys:
        raise ValueError("Invalid research basis summary")
    _common(summary)
    if summary["rights_basis"] != "documented-exception":
        raise PermissionError("Research grant must retain distinct exception basis")
    if utc(summary["review_until_utc"]) != summary["review_until_utc"]:
        raise ValueError("Noncanonical research review date")
    for key in keys:
        if key.endswith("_sha256"):
            q.sha(summary[key])
    return summary
