"""A single validation finding attached to a row, feature or file."""
from __future__ import annotations

from dataclasses import asdict, dataclass

# Where a rule comes from, so reviewers can tell official schema rules from our own.
#   schema           - the official JSON schema in Data_Pack/schemas
#   competition_rule - stated in the problem statement PDF or Data_Pack README
#   referential      - cross-file consistency (e.g. dma_id must exist in dma_master)
#   consistency      - logical checks we added (documented in docs/INGESTION.md)
#   structure        - malformed CSV/JSON structure
#   duplicate        - key collisions
SOURCES = ("schema", "competition_rule", "referential", "consistency", "structure", "duplicate")


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    field: str | None = None
    source: str = "schema"
    severity: str = "error"  # "error" rejects the record; "warning" keeps it

    @property
    def is_error(self) -> bool:
        return self.severity == "error"

    def to_dict(self) -> dict:
        return asdict(self)


def error(code: str, message: str, field: str | None = None, source: str = "schema") -> Issue:
    return Issue(code, message, field, source, "error")


def warning(code: str, message: str, field: str | None = None, source: str = "consistency") -> Issue:
    return Issue(code, message, field, source, "warning")
