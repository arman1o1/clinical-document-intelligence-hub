"""Additional unit and regression tests for CLI, reasoning rules, robustness, and packaging."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import cdi
from cdi.cli import main as cli_main
from cdi.extract import Extractor, get_extractor
from cdi.ingest import load_bytes
from cdi.inject import measure
from cdi.reason import Queue, Severity, evaluate, next_step
from cdi.schema import DocumentType, ExtractedField, FieldStatus, PatientRecord

ROOT = Path(__file__).resolve().parent.parent
DEMO_TXT = ROOT / "data" / "demo" / "DEMO_discharge_summary.txt"


def _ext(value, confidence: float = 0.95) -> ExtractedField:
    return ExtractedField(
        value=value,
        evidence=str(value),
        confidence=confidence,
        status=FieldStatus.EXTRACTED,
    )


def test_public_package_exports():
    assert cdi.__version__ == "0.2.0"
    assert hasattr(cdi, "PatientRecord")
    assert hasattr(cdi, "load_document")
    assert hasattr(cdi, "evaluate")


def test_get_extractor_rejects_unknown_arm():
    with pytest.raises(ValueError, match="Unknown extractor arm"):
        get_extractor("nonexistent")


def test_extract_handles_non_dict_field_cells():
    class MalformedCells(Extractor):
        name = "malformed"

        def raw(self, text: str, sample_idx: int = 0) -> dict:
            return {
                "document_type": "discharge_summary",
                "patient_name": "Margaret Ellison",  # bare string instead of {value, evidence}
                "age": 71,
                "diagnoses": ["CHF"],
            }

    rec = MalformedCells().extract("BAD", "Patient Name : Margaret Ellison")
    assert rec.document_type is DocumentType.DISCHARGE
    assert rec.patient_name.status is FieldStatus.NOT_PRESENT
    assert rec.age.status is FieldStatus.NOT_PRESENT


def test_clinical_rules_med_safety_and_routing():
    rec = PatientRecord(
        doc_id="MED1",
        document_type=DocumentType.DISCHARGE,
        labs=_ext(
            [
                {"name": "Potassium", "value": 5.6, "unit": "mmol/L"},
                {"name": "eGFR", "value": 45.0, "unit": "mL/min/1.73m2"},
            ]
        ),
        medications=_ext(
            [
                {"name": "Lisinopril", "dose": "10 mg", "frequency": "OD"},
                {"name": "Ibuprofen", "dose": "400 mg", "frequency": "TDS"},
                {"name": "Apixaban", "dose": "5 mg", "frequency": "BD"},
            ]
        ),
    )
    flags, urgency, queue = evaluate(rec)
    ids = {f.rule_id for f in flags}
    assert "MED.nsaid_ckd" in ids
    assert "MED.acei_hyperkalaemia" in ids
    assert "MED.anticoag_nsaid" in ids
    assert queue is Queue.PHARMACY
    assert urgency > 0
    assert "pharmacist" in next_step(queue, flags).lower()


def test_clinical_rules_routine_record_and_vitals():
    rec = PatientRecord(
        doc_id="VIT1",
        document_type=DocumentType.NOTE,
        vitals={
            "spo2": _ext(88),
            "heart_rate": _ext(132),
            "temp_f": _ext(101.8),
        },
    )
    flags, urgency, queue = evaluate(rec)
    ids = {f.rule_id for f in flags}
    assert "VITAL.hypoxaemia" in ids
    assert "VITAL.rate_abnormal" in ids
    assert "VITAL.febrile" in ids
    assert queue is Queue.IMMEDIATE
    assert urgency >= 70
    assert "Escalate to on-call clinician" in next_step(queue, flags)

    clean = PatientRecord(doc_id="CLEAN", document_type=DocumentType.NOTE)
    c_flags, c_urgency, c_queue = evaluate(clean)
    assert c_flags == []
    assert c_urgency == 0
    assert c_queue is Queue.ROUTINE
    assert "standard administrative queue" in next_step(c_queue, c_flags)


def test_clinical_rules_high_risk_discharge_followup_toggle():
    base = PatientRecord(
        doc_id="DC1",
        document_type=DocumentType.DISCHARGE,
        diagnoses=_ext(["Congestive Heart Failure"]),
    )
    flags_no_fu, _, queue_no_fu = evaluate(base)
    assert any(f.rule_id == "CARE.no_followup_highrisk" for f in flags_no_fu)
    assert queue_no_fu is Queue.COORDINATION
    assert "care coordination" in next_step(queue_no_fu, flags_no_fu).lower()

    with_fu = base.model_copy(update={"follow_up_days": _ext(7)})
    flags_with_fu, _, _ = evaluate(with_fu)
    assert not any(f.rule_id == "CARE.no_followup_highrisk" for f in flags_with_fu)


def test_load_bytes_text_and_unsupported_suffix():
    ing = load_bytes(b"Patient Name : Alice Smith\n", "note.txt")
    assert ing.source_kind == "text"
    assert not ing.ocr_used
    assert "Alice Smith" in ing.text

    with pytest.raises(ValueError, match="Unsupported file type"):
        load_bytes(b"print('hi')", "script.py")


def test_fault_injection_is_deterministic_and_catches_fabrications():
    res1 = measure(rate=0.25, seed=7, limit=6)
    res2 = measure(rate=0.25, seed=7, limit=6)
    assert res1 == res2
    assert res1["faults_injected"] > 0
    assert res1["catch_rate"] >= 0.8
    assert res1["false_block_rate"] == 0.0


def test_cli_summarize_and_json(capsys):
    rc = cli_main(["summarize", str(DEMO_TXT), "--json"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "PATIENT SUMMARY CARD" in out
    assert "IMMEDIATE CLINICAL REVIEW" in out
    assert "--- STRUCTURED RECORD ---" in out
    json_blob = out.split("--- STRUCTURED RECORD ---", 1)[1].strip()
    payload = json.loads(json_blob)
    assert payload["doc_id"] == "DEMO_discharge_summary"


def test_cli_eval_writes_reports(tmp_path: Path, capsys):
    rc = cli_main(["eval", "--arm", "baseline", "--limit", "3", "--out", str(tmp_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "[baseline]" in out
    assert "[injection]" in out
    assert (tmp_path / "eval_baseline.json").exists()
    assert (tmp_path / "eval_baseline.md").exists()
    assert (tmp_path / "eval_injection.json").exists()
    assert Severity.CRITICAL.value == "critical"


def test_extract_handles_non_dict_raw_payload():
    class NonDictRaw(Extractor):
        name = "nondict"

        def raw(self, text: str, sample_idx: int = 0) -> dict:
            return None  # type: ignore[return-value]

    rec = NonDictRaw().extract("NONE", "Patient Name : Alice Smith", k=2)
    assert rec.document_type is DocumentType.UNKNOWN
    assert rec.patient_name.status is FieldStatus.NOT_PRESENT


def test_numeric_present_rejects_non_finite_values():
    from cdi.verify import _numeric_present

    assert _numeric_present(float("nan"), "maintenance therapy") == 0.0
    assert _numeric_present(float("inf"), "info sheet") == 0.0
    assert _numeric_present(float("-inf"), "info sheet") == 0.0


def test_load_bytes_rejects_invalid_and_ads_suffixes():
    with pytest.raises(ValueError, match="Unsupported file type"):
        load_bytes(b"hello", "note.txt:stream")


def test_reason_handles_malformed_labs_meds_and_vitals():
    rec = PatientRecord(
        doc_id="BAD",
        document_type=DocumentType.NOTE,
        labs=_ext(["not-a-dict", {"name": "Potassium", "value": float("nan")}, {"name": "eGFR", "value": True}]),
        medications=_ext(["ibuprofen-string", {"name": "Lisinopril"}]),
        vitals={"bp_systolic": _ext("180/100"), "spo2": _ext(True), "heart_rate": _ext(float("inf"))},
    )
    flags, urgency, queue = evaluate(rec)
    assert flags == []
    assert urgency == 0
    assert queue is Queue.ROUTINE


def test_anthropic_extractor_uses_latest_sonnet_and_omits_deprecated_params(monkeypatch):
    import sys
    import types

    captured: dict = {}

    class _FakeMessages:
        def create(self, **kwargs):
            captured.update(kwargs)
            block = types.SimpleNamespace(type="tool_use", input={"document_type": "physician_note"})
            return types.SimpleNamespace(content=[block])

    fake_anthropic = types.ModuleType("anthropic")
    fake_anthropic.Anthropic = lambda: types.SimpleNamespace(messages=_FakeMessages())  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "anthropic", fake_anthropic)
    monkeypatch.setenv("CDI_MODEL", "")

    ex = get_extractor("anthropic")
    assert ex.model == "claude-sonnet-5-6"  # type: ignore[attr-defined]
    out = ex.raw("Patient Name : Alice Smith", sample_idx=1)
    assert out == {"document_type": "physician_note"}
    assert "temperature" not in captured
    assert captured["tool_choice"] == {"type": "auto"}
