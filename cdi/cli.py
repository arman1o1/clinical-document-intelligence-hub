"""Unified CLI for Clinical Document Intelligence Hub.

Examples:
    cdi summarize data/demo/DEMO_discharge_summary.txt
    cdi summarize data/demo/DEMO_discharge_summary.pdf --json
    cdi eval --arm baseline --limit 5
    cdi ingest-eval
    cdi app
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from .evaluate import run as run_eval_arm
from .evaluate import to_markdown as eval_to_markdown
from .extract import get_extractor
from .ingest import load_document
from .ingest_eval import run as run_ingest_eval
from .ingest_eval import to_markdown as ingest_to_markdown
from .inject import measure as measure_injection
from .reason import evaluate as evaluate_record
from .summarize import BAR, render


def _cmd_summarize(args: argparse.Namespace) -> int:
    path = Path(args.path)
    ing = load_document(path)
    rec = get_extractor(args.arm).extract(path.stem, ing.text, k=args.k)
    flags, urgency, queue = evaluate_record(rec)
    print(render(rec, flags, urgency, queue))
    if ing.source_kind != "text" or ing.notes:
        pages_suffix = f" ({ing.pages} page(s))" if ing.pages > 1 else ""
        print(f"  Ingested as: {ing.source_kind}{pages_suffix}")
        for note in ing.notes:
            print(f"  ! {note}")
        if ing.degraded:
            print("  ! Confidence scores below are measured against the OCR transcription,")
            print("    not the original document.")
        print(BAR)
    if args.json:
        print("\n--- STRUCTURED RECORD ---")
        print(rec.model_dump_json(indent=2))
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    arms = ["baseline", "anthropic"] if args.arm == "both" else [args.arm]
    for arm in arms:
        _, res = run_eval_arm(arm, args.k if arm == "anthropic" else 1, args.limit)
        (out_dir / f"eval_{arm}.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
        (out_dir / f"eval_{arm}.md").write_text(eval_to_markdown(arm, res), encoding="utf-8")
        gated = res["gated"]
        print(
            f"[{arm}] silent error {gated['silent_error_rate']:.1%} | "
            f"abstention {gated['abstention_rate']:.1%} | surfaced {gated['fields_surfaced']}"
        )
    if not args.no_injection:
        inj = measure_injection(limit=args.limit)
        (out_dir / "eval_injection.json").write_text(json.dumps(inj, indent=2), encoding="utf-8")
        print(
            f"[injection] catch rate {inj['catch_rate']:.1%} | "
            f"false blocks {inj['false_block_rate']:.1%}"
        )
    return 0


def _cmd_ingest_eval(_args: argparse.Namespace) -> int:
    rows = run_ingest_eval()
    print(ingest_to_markdown(rows))
    return 0


def _cmd_app(_args: argparse.Namespace) -> int:
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    if not app_path.exists():
        print(f"Streamlit entrypoint not found at {app_path}", file=sys.stderr)
        return 1
    cmd = [sys.executable, "-m", "streamlit", "run", str(app_path)]
    return subprocess.call(cmd)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cdi",
        description="Clinical Document Intelligence Hub CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sum = sub.add_parser("summarize", help="Extract, verify, and triage a single document.")
    p_sum.add_argument("path", help="Path to a .txt, .md, .pdf, or image document.")
    p_sum.add_argument("--arm", default="baseline", choices=["baseline", "anthropic"])
    p_sum.add_argument("--k", type=int, default=1, help="Self-consistency samples (LLM arm).")
    p_sum.add_argument("--json", action="store_true", help="Also print the structured JSON record.")
    p_sum.set_defaults(func=_cmd_summarize)

    p_eval = sub.add_parser("eval", help="Run the extraction and fault-injection benchmark.")
    p_eval.add_argument("--arm", default="baseline", choices=["baseline", "anthropic", "both"])
    p_eval.add_argument("--k", type=int, default=1, help="Self-consistency samples (LLM arm).")
    p_eval.add_argument("--limit", type=int, default=None, help="Limit number of corpus docs.")
    p_eval.add_argument("--out", default="outputs", help="Output directory for JSON/MD reports.")
    p_eval.add_argument(
        "--no-injection",
        action="store_true",
        help="Skip synthetic fault-injection benchmark.",
    )
    p_eval.set_defaults(func=_cmd_eval)

    p_ing = sub.add_parser("ingest-eval", help="Measure ingestion fidelity across text/PDF/OCR.")
    p_ing.set_defaults(func=_cmd_ingest_eval)

    p_app = sub.add_parser("app", help="Launch the interactive Streamlit dashboard.")
    p_app.set_defaults(func=_cmd_app)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
