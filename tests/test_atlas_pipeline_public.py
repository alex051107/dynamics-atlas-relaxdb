#!/usr/bin/env python3
"""Self-contained public regression suite for `atlas_pipeline` (zero local PDF or private file dependencies).

Run from repository root:
    python3 tests/test_atlas_pipeline_public.py
    python3 -O tests/test_atlas_pipeline_public.py
"""
from __future__ import annotations

import csv
import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from atlas_pipeline.cards import render_html
from atlas_pipeline.compare import run_self_test
from atlas_pipeline.extract import (
    PayloadEnvelopeError,
    PayloadIdentityError,
    build_batch_request,
    canonical_system_prompt,
    load_and_ground_payload,
)
from atlas_pipeline.ingest import IngestedDocument
from atlas_pipeline.schema import (
    ACTIVE_PROMPT_PATH,
    SEALED_ENTRIES,
    MeasurementRow,
    PhysicalValidationError,
    QualitativeObservation,
    SampleSpec,
    canonical_prompt_rules,
)
from atlas_pipeline.store import write_store


class CheckFailed(AssertionError):
    pass


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise CheckFailed(msg)


def test_unified_prompt_and_active_file() -> None:
    rules = canonical_prompt_rules()
    sys_prompt = canonical_system_prompt()
    active_txt = ACTIVE_PROMPT_PATH.read_text(encoding="utf-8")
    check(rules in sys_prompt, "canonical_system_prompt diverged from canonical_prompt_rules")
    check("STATUS: PROPOSED 2026-11-26, default strict-abstain" in active_txt, "proposed rule status missing in ACTIVE_EXTRACTION_PROMPT.md")
    check("QualitativeObservation" in active_txt, "QualitativeObservation schema missing in ACTIVE_EXTRACTION_PROMPT.md")
    check("state_population" in active_txt, "state_population category missing in ACTIVE_EXTRACTION_PROMPT.md")
    check("uniprot_accession" in active_txt, "sample-level uniprot_accession missing in ACTIVE_EXTRACTION_PROMPT.md")

    doc = IngestedDocument(
        doc_id="synth_prompt", path="synthetic.pdf", format="pdf", reader="synthetic", sha256="0" * 64,
        document_role="main_article", text="Synthetic text for batch prompt test.", identity_ok=True, identity_reason="synthetic",
    )
    req = build_batch_request("batch_1", "16392", "10.1073/pnas.2106473118", "TEM-1", {"main_article": doc})
    check(req["params"]["system"] == sys_prompt, "build_batch_request truncated or modified canonical_system_prompt")
    check("Proposed Rule P3" in req["params"]["system"], "Proposed Rule P3 missing from batch system prompt")


def test_sample_uniprot_validation() -> None:
    s_none = SampleSpec(sample_id="S0", uniprot_accession="  ", isoform_version=" ")
    check(s_none.uniprot_accession is None and s_none.isoform_version is None, f"blank fields did not normalize to None: {s_none}")
    s_ok = SampleSpec(sample_id="S1", uniprot_accession="P62593", isoform_version="P62593-1")
    check(s_ok.uniprot_accession == "P62593" and s_ok.isoform_version == "P62593-1", f"valid UniProt failed: {s_ok}")
    for bad in ("x", "unknown", "N/A", "not_a_uniprot"):
        rejected = False
        try:
            SampleSpec(sample_id="SBAD", uniprot_accession=bad)
        except Exception:
            rejected = True
        check(rejected, f"invalid UniProt placeholder {bad!r} was accepted")


def test_fail_closed_quantity_registry_and_multimodal_units() -> None:
    # Unregistered junk quantity must fail closed
    for qty, unit in [("banana", "furlong"), ("e_fret", "kg"), ("occupancy", "MHz"), ("kd", "s^-1")]:
        rejected = False
        try:
            MeasurementRow(
                row_id="M_BAD", sample_id="S1", quantity=qty, value_raw="0.4", unit_raw=unit,
                source_role="this_study", evidence_modality="text", quote="observed 0.4 in experiment",
            )
        except Exception:
            rejected = True
        check(rejected, f"invalid/unregistered quantity+unit ({qty!r}, {unit!r}) was silently accepted")

    # Valid non-NMR and concentration quantities pass with dimension checks
    for qty, val, unit in [
        ("e_fret", "0.62", ""),
        ("occupancy", "40", "%"),
        ("deuterium_uptake", "35", "%"),
        ("protection_factor", "120", ""),
        ("kd", "50", "nM"),
        ("rmsd", "0.5", "nm"),
        ("Ea", "12.5", "kcal/mol"),
    ]:
        row = MeasurementRow(
            row_id="M_OK", sample_id="S1", quantity=qty, value_raw=val, unit_raw=unit,
            source_role="this_study", evidence_modality="text", quote=f"measured {val} {unit}",
        )
        check(row.quantity_canonical != "", f"empty canonical quantity for {qty}")

    # state_population qualitative category accepted with method + timescale_band
    q = QualitativeObservation(
        obs_id="Q_POP", sample_id="S1", category="state_population", evidence_level="experimental",
        method="15N CEST", timescale_band="ms", summary="Minor state population observed",
        quote="Minor state population was detected in the catalytic loop.",
    )
    check(q.category == "state_population" and q.timescale_band == "ms", f"unexpected qualitative obs: {q}")


def test_fail_closed_envelope_identity_and_coercion_guards() -> None:
    doc = IngestedDocument(
        doc_id="synth_guard", path="synthetic.pdf", format="pdf", reader="synthetic", sha256="2" * 64,
        document_role="main_article",
        text="T83 showed Rex = 7.0 s-1 in apo state. Crystal structure 1BTL shows the ground state.",
        identity_ok=True, identity_reason="synthetic",
    )
    # 1. Error envelope must raise PayloadEnvelopeError (never become empty supports success)
    env_rejected = False
    try:
        load_and_ground_payload("16392", "10.1073/pnas.2106473118", "TEM-1", {"error": "rate_limit"}, {"main_article": doc})
    except PayloadEnvelopeError:
        env_rejected = True
    check(env_rejected, "error envelope was not rejected with PayloadEnvelopeError")

    # 2. Entry/DOI mismatch must raise PayloadIdentityError
    id_rejected = False
    try:
        load_and_ground_payload(
            "16392", "10.1073/pnas.2106473118", "TEM-1",
            {"entry": "17881", "doi": "10.1038/other", "stance": "supports", "samples": []},
            {"main_article": doc},
        )
    except PayloadIdentityError:
        id_rejected = True
    check(id_rejected, "mismatched entry/doi payload was not rejected with PayloadIdentityError")

    # 3. Invalid source_role, missing qualitative evidence_level, and ungrounded alternate_state quote must be quarantined
    raw = {
        "stance": "supports",
        "samples": [{"sample_id": "S1", "construct_label": "WT", "ligand_state": "apo"}],
        "measurements": [
            {"row_id": "M_BAD_ROLE", "sample_id": "S1", "quantity": "Rex", "value_raw": "7.0", "unit_raw": "s-1",
             "source_role": "bogus_role", "evidence_modality": "text", "quote": "T83 showed Rex = 7.0 s-1"},
        ],
        "qualitative_observations": [
            {"obs_id": "Q_NO_LVL", "sample_id": "S1", "category": "dynamic_region",
             "summary": "Missing evidence level", "quote": "T83 showed Rex = 7.0 s-1"},
        ],
        "alternate_states": [
            {"pdb_id": "1BTL", "state_label": "fabricated", "quote": "This quote does not exist anywhere in paper"},
            {"pdb_id": "1BTL", "state_label": "ground state", "source_role": "this_study",
             "quote": "Crystal structure 1BTL shows the ground state."},
        ],
    }
    res = load_and_ground_payload("16392", "10.1073/pnas.2106473118", "TEM-1", raw, {"main_article": doc},
                                  auth={"anthropic_sdk_auth": "TEST", "claude_cli_auth": "TEST"})
    check(len(res.record.measurements) == 0, f"invalid source_role was silently coerced: {res.record.measurements}")
    check(len(res.record.qualitative_observations) == 0, f"missing evidence_level defaulted to experimental: {res.record.qualitative_observations}")
    check(len(res.record.alternate_states) == 1 and res.record.alternate_states[0].state_label == "ground state",
          f"ungrounded alternate state was accepted: {res.record.alternate_states}")
    check(len(res.rejected_rows) == 3, f"expected 3 quarantined rows, got {res.rejected_rows}")


def test_qualitative_cryptic_pocket_dimer_guard_and_lossless_store() -> None:
    doc = IngestedDocument(
        doc_id="synth_tem1_plexin", path="synthetic.pdf", format="pdf", reader="synthetic", sha256="1" * 64,
        document_role="main_article",
        text=(
            "The population of the excited state was determined to be 1.05 +/- 0.03% (kex = 98 +/- 6 s-1) "
            "around the Omega-loop pocket (L169, N170). Since approximately 90% of the protein is in its dimeric state, "
            "T83 showed Rex = 7.0 +/- 0.4 s-1 by 15N CPMG. Flexible 80s loop opens transiently without a reported rate constant. "
            "Ground state PDB 1BTL was compared against the excited state."
        ),
        identity_ok=True, identity_reason="synthetic",
    )
    raw = {
        "stance": "supports",
        "samples": [
            {"sample_id": "S1", "uniprot_accession": "P62593", "isoform_version": "P62593-1",
             "construct_label": "WT", "ligand_state": "apo", "temperature_raw": "25 C"}
        ],
        "measurements": [
            {"row_id": "M_DIMER_BLOCK", "sample_id": "S1", "quantity": "pB", "value_raw": "90", "unit_raw": "%",
             "measured_entity": "oligomer_or_association", "source_role": "this_study", "evidence_modality": "text",
             "document_role": "main_article", "quote": "Since approximately 90% of the protein is in its dimeric state"},
            {"row_id": "M_REX_KEEP", "sample_id": "S1", "quantity": "Rex", "value_raw": "7.0", "unit_raw": "s-1",
             "uncertainty_raw": "0.4", "method": "15N CPMG", "residues_raw": "T83",
             "measured_entity": "conformational_exchange", "source_role": "this_study",
             "evidence_modality": "text", "document_role": "main_article", "quote": "T83 showed Rex = 7.0 +/- 0.4 s-1 by 15N CPMG"},
        ],
        "qualitative_observations": [
            {"obs_id": "Q1", "sample_id": "S1", "document_role": "main_article", "category": "cryptic_pocket",
             "evidence_level": "experimental", "method": "15N CEST", "timescale_band": "ms", "residues_raw": "L169, N170",
             "summary": "Omega-loop pocket excited state observed by CEST", "locator": "Results",
             "quote": "around the Omega-loop pocket (L169, N170)"},
            {"obs_id": "Q2", "sample_id": "S1", "document_role": "main_article", "category": "dynamic_region",
             "evidence_level": "author_interpretation", "residues_raw": "80s loop",
             "summary": "Transient loop opening without printed rate", "locator": "Discussion",
             "quote": "Flexible 80s loop opens transiently without a reported rate constant."},
        ],
        "alternate_states": [
            {"pdb_id": "1BTL", "state_label": "ground state", "relation": "target", "ligand": "apo",
             "source_role": "this_study", "quote": "Ground state PDB 1BTL was compared against the excited state."},
        ],
    }
    res = load_and_ground_payload(
        "16392", "10.1073/pnas.2106473118", "TEM-1", raw, {"main_article": doc},
        auth={"anthropic_sdk_auth": "TEST", "claude_cli_auth": "TEST"},
    )
    check([m.row_id for m in res.record.measurements] == ["M_REX_KEEP"], f"unexpected kept rows: {res.record.measurements}")
    check(len(res.rejected_rows) == 1 and "OLIGOMER_FRACTION_AS_POPULATION" in res.rejected_rows[0]["reason"],
          f"expected dimer fraction rejection: {res.rejected_rows}")
    check(len(res.record.qualitative_observations) == 2, f"expected 2 qualitative observations: {res.record.qualitative_observations}")

    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "public_e2e.sqlite"
        info = write_store(dbp, [res.record], {"10.1073/pnas.2106473118": {"main_article": doc.text}})
        check(info["integrity_check"] == "ok", f"integrity failed: {info}")
        check(info["row_counts"]["qualitative_observations"] == 2, f"wrong qualitative row count: {info}")
        check(info["row_counts"]["alternate_states"] == 1, f"wrong alternate_states row count: {info}")
        con = sqlite3.connect(dbp)
        try:
            mrow = con.execute("SELECT method, uncertainty_raw, measured_entity FROM measurements WHERE row_id='M_REX_KEEP'").fetchone()
            qrows = con.execute(
                "SELECT obs_id, category, evidence_level, method, timescale_band, grounding_ok FROM qualitative_observations ORDER BY obs_id"
            ).fetchall()
            arow = con.execute("SELECT pdb_id, state_label, grounding_ok FROM alternate_states").fetchone()
            srow = con.execute("SELECT uniprot_accession, isoform_version FROM samples").fetchone()
        finally:
            con.close()
        check(mrow == ("15N CPMG", "0.4", "conformational_exchange"), f"lossless measurement columns dropped: {mrow}")
        check(qrows == [
            ("Q1", "cryptic_pocket", "experimental", "15N CEST", "ms", 1),
            ("Q2", "dynamic_region", "author_interpretation", "", "", 1),
        ], f"unexpected sqlite qualitative rows: {qrows}")
        check(arow == ("1BTL", "ground state", 1), f"unexpected sqlite alternate_states row: {arow}")
        check(srow == ("P62593", "P62593-1"), f"unexpected sqlite sample uniprot: {srow}")


def test_qc_batch_cli_multi_si_and_reconciliation() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        texts = root / "texts"
        texts.mkdir()
        (texts / "main.txt").write_text("Alpha-L6 loop closes with kex = 120 s-1 in apo state.", encoding="utf-8")
        (texts / "si1.txt").write_text("SI Table 1 reports T183 Rex = 8.5 s-1 at 25 C.", encoding="utf-8")
        (texts / "si2.txt").write_text("SI Table 2 shows alternate closed state PDB 1BKS in complex.", encoding="utf-8")

        manifest = {
            "batch_id": "synth_batch1_test",
            "candidates": ["ATS", "7432", "IL4"],
            "requests": [
                {
                    "request_id": "req_ok_multi_si",
                    "entry": "ATS",
                    "doi": "10.1000/ats.2026",
                    "title": "Synthetic ATS Multi-SI",
                    "documents": [
                        {"doc_id": "main", "role": "main_article", "path": "main.txt"},
                        {"doc_id": "si_1", "role": "supplement_si", "path": "si1.txt"},
                        {"doc_id": "si_2", "role": "supplement_si", "path": "si2.txt"},
                    ],
                },
                {
                    "request_id": "req_errored",
                    "entry": "7432",
                    "doi": "10.1000/iscu.2026",
                    "title": "Synthetic Errored",
                    "documents": [{"doc_id": "main", "role": "main_article", "path": "main.txt"}],
                },
                {
                    "request_id": "req_missing",
                    "entry": "IL4",
                    "doi": "10.1000/il4.2026",
                    "title": "Synthetic Missing",
                    "documents": [],
                },
            ],
        }
        (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

        returns_lines = [
            {
                "custom_id": "req_ok_multi_si",
                "usage": {"input_tokens": 1200, "output_tokens": 350},
                "payload": {
                    "entry": "ATS",
                    "doi": "10.1000/ats.2026",
                    "stance": "supports",
                    "samples": [{"sample_id": "S1", "uniprot_accession": "P00929", "construct_label": "WT", "ligand_state": "apo"}],
                    "measurements": [
                        {"row_id": "M1", "sample_id": "S1", "quantity": "kex", "value_raw": "120", "unit_raw": "s-1",
                         "method": "15N CPMG", "source_role": "this_study", "evidence_modality": "text",
                         "document_role": "main_article", "quote": "Alpha-L6 loop closes with kex = 120 s-1 in apo state."},
                        {"row_id": "M2_SI1", "sample_id": "S1", "quantity": "Rex", "value_raw": "8.5", "unit_raw": "s-1",
                         "method": "15N CPMG", "source_role": "this_study", "evidence_modality": "si_table",
                         "document_role": "supplement_si", "quote": "SI Table 1 reports T183 Rex = 8.5 s-1 at 25 C."},
                    ],
                    "alternate_states": [
                        {"pdb_id": "1BKS", "state_label": "closed state", "source_role": "this_study",
                         "quote": "SI Table 2 shows alternate closed state PDB 1BKS in complex."},
                    ],
                },
            },
            {
                "custom_id": "req_errored",
                "result": {"type": "errored", "error": {"type": "api_error", "message": "overloaded"}},
            },
            {
                "custom_id": "req_rogue_extra",
                "payload": {"stance": "supports", "samples": []},
            },
        ]
        (root / "returns.jsonl").write_text("\n".join(json.dumps(x) for x in returns_lines) + "\n", encoding="utf-8")
        out_dir = root / "out"
        proc = subprocess.run(
            [sys.executable, "-m", "atlas_pipeline.cli", "qc-batch",
             "--manifest", str(root / "manifest.json"),
             "--returns", str(root / "returns.jsonl"),
             "--texts-dir", str(texts),
             "--out", str(out_dir)],
            cwd=str(REPO), capture_output=True, text=True, check=False,
        )
        check(proc.returncode == 0, f"qc-batch CLI failed ({proc.returncode}): {proc.stderr}")
        sc = json.loads((out_dir / "scorecard.json").read_text(encoding="utf-8"))
        check(sc["papers_ok"] == 1, f"expected 1 OK paper: {sc['papers_by_status']}")
        check(sc["papers_by_status"].get("ERROR_ENVELOPE") == 1, f"failed request became success: {sc['papers_by_status']}")
        check(sc["papers_by_status"].get("MISSING") == 1, f"missing request not counted: {sc['papers_by_status']}")
        check(sc["papers_by_status"].get("UNEXPECTED_RETURN") == 1, f"unexpected return not flagged: {sc['papers_by_status']}")
        check(sc["measurements_grounded"] == 2, f"multi-SI measurement grounding lost SI1: {sc}")
        check(sc["alternate_states_grounded"] == 1, f"multi-SI alternate state grounding lost SI2: {sc}")
        check(sc["cost_usd"] is None and sc["expert_review_minutes"] is None, f"missing cost/review became non-null: {sc}")
        check(sc["provider_input_tokens"] == 1200 and sc["provider_output_tokens"] == 350, f"token counts wrong: {sc}")
        check((out_dir / "scorecard.md").is_file() and (out_dir / "atlas_batch.sqlite").is_file(), "missing output files")


def test_five_tuple_attribution_self_test() -> None:
    st = run_self_test()
    check(st["passed"], f"five-tuple self-test failed: {st}")


def test_public_safe_html_emits_no_inline_images() -> None:
    card = [{
        "entry": "TEST", "protein": "Synthetic Enzyme", "uniprot": "P62593", "twin_entries": [],
        "evidence_tier": "synthetic", "sequence_length": 100, "n_rows": 0, "rows_by_source": {},
        "dois": ["10.1000/synthetic"], "verbatim_span_counts": {},
        "q1": {"n_positive": 0, "n_positive_strict": 0, "positive_ranges": "", "label_class_counts": {},
               "label_source_dois": [], "recall_label_source": None, "recall_independent": None,
               "recall_provenance_unknown": None, "independent_agreement": None, "papers": []},
        "q2": {"n": 0, "band": "none"}, "q3": [],
        "q4": {"methods": [], "comparison_status_counts": {}, "comparisons": []},
        "q5": [], "n_figures_in_manifest": 1,
        "figures": [{
            "figure_id": "F1", "caption_label": "Fig 1", "caption": "Synthetic plot",
            "classification": "VECTOR_PLOT", "document_role": "main_article", "page": 1,
            "doi": "10.1000/synthetic", "permission": "UNKNOWN_RESTRICTED", "png_path": "crop.png",
            "thumb": "data:image/jpeg;base64,/9j/FAKEJPEG",
            "digitized_ok": [{"n_points": 4, "alignment": 1.0, "x_scale": "linear", "y_scale": "linear",
                              "overlay": "data:image/png;base64,FAKEPNG"}],
            "digitize_abstain": [],
        }],
        "s3_links": [],
    }]
    pub_html = render_html(card, {"generated_at": "2026-11-26", "label_alphabet_provenance": "synthetic"}, public_safe=True)
    check("data:image" not in pub_html, "public_safe=True HTML still contained embedded data:image URI")


def test_batch1_open_proteins_draft_hygiene() -> None:
    p = REPO / "data/batch1_open_proteins_draft.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    entries = data["entries"]
    check(len(entries) == 12, f"expected 12 Batch 1 entries, got {len(entries)}")
    names = [e["entry"].upper() for e in entries]
    check(len(names) == len(set(names)), "duplicate entries in batch1_open_proteins_draft.json")
    leaked = set(names) & SEALED_ENTRIES
    check(not leaked, f"sealed entries leaked into Batch 1 draft: {leaked}")
    # Also enforce zero overlap with pilot_seeds.json, states.csv, or Release 0.1 atlas/proteins/
    r01 = {f.stem.upper() for f in (REPO / "atlas/proteins").glob("*.md")}
    check(not (set(names) & r01), f"Release 0.1 entries leaked into untuned Batch 1: {set(names) & r01}")
    states_entries = set()
    with open(REPO / "data/states.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("entry"):
                states_entries.add(row["entry"].upper())
    check(not (set(names) & states_entries), f"states.csv pilot entries leaked into Batch 1: {set(names) & states_entries}")
    for e in entries:
        check(str(e.get("uniprot_status", "")).startswith("verified_"), f"unverified uniprot_status on {e}")
        SampleSpec(sample_id="CHK", uniprot_accession=e.get("uniprot"))


TESTS = [
    test_unified_prompt_and_active_file,
    test_sample_uniprot_validation,
    test_fail_closed_quantity_registry_and_multimodal_units,
    test_fail_closed_envelope_identity_and_coercion_guards,
    test_qualitative_cryptic_pocket_dimer_guard_and_lossless_store,
    test_qc_batch_cli_multi_si_and_reconciliation,
    test_five_tuple_attribution_self_test,
    test_public_safe_html_emits_no_inline_images,
    test_batch1_open_proteins_draft_hygiene,
]


def main() -> int:
    failed = 0
    for fn in TESTS:
        try:
            fn()
            print(f"PASS: {fn.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL: {fn.__name__} -> {exc}")
    print(f"\nSummary: {len(TESTS) - failed}/{len(TESTS)} passed, {failed} failed (python -O: {bool(sys.flags.optimize)}).")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
