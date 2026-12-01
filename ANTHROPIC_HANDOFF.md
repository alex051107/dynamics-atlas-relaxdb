# Extraction Contract, Batch 1 Roster, and Acceptance QC Kit for Anthropic

> **Role split (updated 1 December 2026).** Gina owns the finalized scientific extraction prompt and curation decisions. This repository owns the **output JSON contract**, the **live-verified 12-protein Batch 1 list**, and the **deterministic Acceptance & Calibration QC runner (`qc-batch`)** that scores output from any prompt (Gina's core prompt included) before scaling toward the ~`8,000`-protein candidate list.

## 1. Scope for Batch 1

- **Input list:** [`data/batch1_open_proteins_draft.json`](data/batch1_open_proteins_draft.json) (`12` stratified open proteins verified on 1 December 2026 against live UniProt/BMRB sequences, zero overlap with `pilot_seeds.json`, `states.csv`, Release `0.1` pages, or `PROPOSED_RULES_20261126.md`, and PMC OA / S3 full-text availability). Includes quantitative NMR (`17881`, `7432`, `26513`), non-NMR IR/EPR/fluorescence (`17881`, `26513`), an active-site open/closed loop-pocket probe (`ATS`), `Rex`-only (`ATFKR`, `IL4`, `GPIIA`, `11080`), and qualitative/HDX entries (`17018`, `18758`, `19153`, `19189`).
- **Target content:** Capture both quantitative dynamics measurements and qualitative descriptions (dynamic regions, alternate states, state populations, cryptic or transient pockets, no-dynamics controls, suspected artefacts) with verbatim supporting quotes, experimental `method`, `timescale_band`, and exact document locators.
- **Scale gate:** Run returned Batch 1 JSON through `qc-batch` and complete Gina's spot-check and cost review before scaling toward larger candidate sets.

## 2. Output Contract and Single Prompt Reference

Gina's core prompt carries the scientific instructions. [`atlas_pipeline/ACTIVE_EXTRACTION_PROMPT.md`](atlas_pipeline/ACTIVE_EXTRACTION_PROMPT.md) (generated from [`atlas_pipeline/schema.py`](atlas_pipeline/schema.py)) defines the exact JSON output schema and deterministic validation rules her prompt's output must satisfy, plus the three proposed default boundary rules (`STATUS: PROPOSED 2026-11-26, default strict-abstain` until [`PROPOSED_RULES_20261126.md`](PROPOSED_RULES_20261126.md) is finalized).

## 3. Expected Return JSON Shape (per paper)

One paper often studies several constructs or homologs and spans both main text and Supplementary Information. UniProt identity therefore belongs on each sample, and `document_role` belongs on each measurement or observation record. Every qualitative observation also carries `method` and `timescale_band` so fast ps-ns motion, bound states, and simulations are never mis-scored against apo slow-exchange labels (see [`atlas/relaxdb_vs_literature_showcase.md`](atlas/relaxdb_vs_literature_showcase.md)).

```json
{
  "entry": "17881",
  "doi": "10.xxxx/example",
  "title": "Paper title",
  "stance": "supports | no_dynamics_in_window | unclear | artefact_suspected",
  "samples": [
    {
      "sample_id": "S1",
      "uniprot_accession": "P0DP23 (or null when absent; never 'x')",
      "isoform_version": "P0DP23-1 (or null)",
      "construct_label": "WT full-length",
      "species_relation": "target | same_protein_other_construct | homolog | unknown",
      "same_as_deposit": "yes | no | unclear",
      "ligand_state": "apo",
      "temperature_raw": "25 C",
      "ph": "6.5",
      "buffer": "20 mM HEPES",
      "field_mhz_raw": "600 MHz",
      "quote": "verbatim sample description"
    }
  ],
  "measurements": [
    {
      "row_id": "M1",
      "sample_id": "S1",
      "document_role": "main_article | supplement_si",
      "quantity": "kex | pB | Rex | R1 | R2 | NOE | S2 | delta_omega | occupancy | e_fret | deuterium_uptake | protection_factor | ...",
      "value_raw": "98",
      "unit_raw": "s^-1",
      "uncertainty_raw": "6",
      "residues_raw": "L169, N170",
      "method": "15N CEST",
      "source_role": "this_study | cited_prior_work | uncertain",
      "evidence_modality": "text | table | si_table | figure_vector | figure_raster | figure_caption",
      "measured_entity": "conformational_exchange | oligomer_or_association | other | unknown",
      "locator": "Results, p. 4",
      "quote": "verbatim text containing printed value"
    }
  ],
  "qualitative_observations": [
    {
      "obs_id": "Q1",
      "sample_id": "S1",
      "document_role": "main_article | supplement_si",
      "category": "dynamic_region | alternate_state | state_population | cryptic_pocket | no_dynamics_in_window | artefact_suspected",
      "evidence_level": "experimental | author_interpretation | simulation_or_prediction",
      "method": "15N CEST",
      "timescale_band": "ms",
      "residues_raw": "L169, N170, G236",
      "pdb_ids": ["1BTL"],
      "summary": "Short factual summary of the reported behavior",
      "locator": "Results, NMR and Simulations",
      "quote": "verbatim supporting sentence (no numeric token required)"
    }
  ],
  "alternate_states": [
    {
      "pdb_id": "1BTL",
      "state_label": "ground state",
      "relation": "target | same_protein_other_construct | homolog | unknown",
      "ligand": "apo",
      "source_role": "this_study | cited_prior_work | uncertain",
      "quote": "verbatim PDB reference"
    }
  ]
}
```

## 4. One-Command Deterministic Acceptance QC (`qc-batch`)

Run returned Anthropic Batch API JSONL (or per-request JSON files) through the manifest-bound importer before expert review or scaling:

```bash
python3 -m atlas_pipeline.cli qc-batch \
  --manifest batch1_manifest.json \
  --returns anthropic_returns.jsonl \
  --texts-dir source_texts/ \
  --out batch1_qc_out/
```

The runner outputs a lossless SQLite database (`atlas_batch.sqlite`, retaining `method`, `uncertainty_raw`, `measured_entity`, `qualitative_observations`, and `alternate_states`) plus `scorecard.json` and `scorecard.md`:

1. **Fail-closed envelope and identity checks.** Reconciles every `request_id` (`OK`, `MISSING`, `DUPLICATE`, `ERROR_ENVELOPE`, `IDENTITY_MISMATCH`, `SCHEMA_REJECTED`, `UNEXPECTED_RETURN`) so failed or mismatched returns never become empty success.
2. **Multi-SI verbatim grounding.** Merges multiple supplementary files per DOI without overwriting and verifies exact substring spans across measurements, qualitative observations, and alternate-state PDB quotes.
3. **Fail-closed quantity, unit, and entity rules.** Quarantines unregistered quantities, impossible physical unit dimensions (across NMR, X-ray occupancy, smFRET, HDX, and concentration units), invalid source roles, missing qualitative evidence levels, and oligomer fractions mislabeled as conformational `pB`.
4. **Separate metric reporting.** Reports candidates expected, papers requested/returned, full-text availability, grounded vs quarantined counts by record type, provider token usage, cost, wall time, and expert review minutes separately (`null` when absent, never `0`). Recall is reported only when an independent ground-truth denominator exists.
