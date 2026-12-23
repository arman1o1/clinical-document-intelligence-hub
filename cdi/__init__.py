"""Clinical Document Intelligence Hub.

Provenance-verified extraction, deterministic clinical reasoning, and triage routing.
"""
from __future__ import annotations

from .extract import (
    AnthropicExtractor,
    BaselineExtractor,
    Extractor,
    build_tool_schema,
    get_extractor,
)
from .ingest import Ingested, load_bytes, load_document
from .reason import Flag, Queue, Severity, evaluate, next_step
from .schema import (
    LIST_FIELDS,
    SCALAR_FIELDS,
    VITAL_FIELDS,
    DocumentType,
    ExtractedField,
    FieldStatus,
    LabResult,
    Medication,
    PatientRecord,
    Vitals,
)
from .verify import adjudicate, agreement_score, grounding_score, presence_score, support_score

__version__ = "0.2.0"

__all__ = [
    "LIST_FIELDS",
    "SCALAR_FIELDS",
    "VITAL_FIELDS",
    "AnthropicExtractor",
    "BaselineExtractor",
    "DocumentType",
    "ExtractedField",
    "Extractor",
    "FieldStatus",
    "Flag",
    "Ingested",
    "LabResult",
    "Medication",
    "PatientRecord",
    "Queue",
    "Severity",
    "Vitals",
    "__version__",
    "adjudicate",
    "agreement_score",
    "build_tool_schema",
    "evaluate",
    "get_extractor",
    "grounding_score",
    "load_bytes",
    "load_document",
    "next_step",
    "presence_score",
    "support_score",
]
