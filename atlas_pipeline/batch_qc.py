"""Manifest-driven offline Batch QC importer and Scorecard generator for external (Anthropic/Claude) extraction runs.

One command ingests a manifest + returned JSONL/directory + source texts, enforces sealed-entry exclusion, envelope
and identity checks, multi-SI document grounding without overwriting, physical/unit/oligomer validation, lossless
SQLite storage, and explicit-denominator Batch Scorecard reporting.

Usage:
    python3 -m atlas_pipeline.cli qc-batch --manifest manifest.json --returns returns.jsonl --texts-dir texts/ --out out/
"""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .extract import (
    PayloadEnvelopeError,
    PayloadIdentityError,
    _check_raw_payload_envelope_and_identity,
    load_and_ground_payload,
)
from .ingest import IngestedDocument, ingest_jats, ingest_pdf, ingest_xlsx
from .schema import DocumentRole, PaperRecord, PhysicalValidationError, require_open_entry
from .store import write_store


def _load_document_text(path: Path, doi: str, title: str, role: DocumentRole, doc_id: str) -> IngestedDocument:
    suffix = path.suffix.lower()
    if suffix in {".xml", ".nxml"}:
        return ingest_jats(path, doi, title, role)
    if suffix in {".xlsx", ".xlsm"}:
        return ingest_xlsx(path, doi, role)
    if suffix == ".pdf":
        return ingest_pdf(path, doi, title, role, use_docling=False)
    raw = path.read_text(encoding="utf-8")
    return IngestedDocument(
        doc_id=doc_id,
        path=str(path),
        format="text",
        reader="plain_text",
        sha256=sha256(raw.encode("utf-8")).hexdigest(),
        document_role=role,
        text=raw,
        pages=1,
        identity_ok=True,
        identity_reason="manifest_bound_text",
    )


def _compose_role_docs(
    req_docs: list[dict[str, Any]],
    texts_dir: Path | None,
    doi: str,
    title: str,
) -> tuple[dict[DocumentRole, IngestedDocument], list[dict[str, Any]]]:
    """Load all documents for a request; concatenate multiple files of the same role without overwriting."""
    by_role: dict[str, list[tuple[str, IngestedDocument]]] = {}
    doc_inventory: list[dict[str, Any]] = []
    for idx, dspec in enumerate(req_docs):
        role = str(dspec.get("role") or dspec.get("document_role") or "main_article")
        if role not in {"main_article", "supplement_si"}:
            role = "main_article"
        doc_id = str(dspec.get("doc_id") or f"{role}_{idx + 1}")
        raw_path = Path(str(dspec["path"]))
        path = raw_path if raw_path.is_absolute() or texts_dir is None else (texts_dir / raw_path)
        if not path.is_file():
            doc_inventory.append({"doc_id": doc_id, "role": role, "path": str(path), "available": False, "n_chars": 0})
            continue
        doc = _load_document_text(path, doi, title, role, doc_id)  # type: ignore[arg-type]
        by_role.setdefault(role, []).append((doc_id, doc))
        doc_inventory.append({"doc_id": doc_id, "role": role, "path": str(path), "available": bool(doc.usable), "n_chars": len(doc.text)})

    composed: dict[DocumentRole, IngestedDocument] = {}
    for role, items in by_role.items():
        if len(items) == 1:
            composed[role] = items[0][1]  # type: ignore[index]
            continue
        chunks: list[str] = []
        for doc_id, doc in items:
            chunks.append(f"=== DOCUMENT: {doc_id} ===\n{doc.text}")
        joined = "\n\n".join(chunks)
        composed[role] = IngestedDocument(  # type: ignore[index]
            doc_id="+".join(did for did, _ in items),
            path=";".join(doc.path for _, doc in items),
            format="composite",
            reader="composite_role_merge",
            sha256=sha256(joined.encode("utf-8")).hexdigest(),
            document_role=role,  # type: ignore[arg-type]
            text=joined,
            pages=sum(doc.pages for _, doc in items),
            identity_ok=all(doc.identity_ok for _, doc in items),
            identity_reason=";".join(f"{did}:{doc.identity_reason}" for did, doc in items),
        )
    return composed, doc_inventory


def _unwrap_return_record(item: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any], str | None]:
    """Extract (payload_dict, meta_usage, envelope_error_msg) from either direct JSON or Anthropic Batch API JSONL."""
    meta = {
        "usage": item.get("usage") if isinstance(item.get("usage"), dict) else None,
        "cost_usd": item.get("cost_usd"),
        "wall_seconds": item.get("wall_seconds"),
        "expert_review_minutes": item.get("expert_review_minutes"),
    }
    if item.get("error") not in (None, "", False, {}, []):
        return None, meta, f"envelope error: {item.get('error')!r}"

    # Anthropic Message Batches JSONL format: {"custom_id": ..., "result": {"type": "succeeded"|"errored"|..., "message": ...}}
    res = item.get("result")
    if isinstance(res, dict) and "type" in res:
        rtype = str(res.get("type") or "").lower()
        if rtype != "succeeded":
            return None, meta, f"batch result type={rtype!r}: {res.get('error')!r}"
        msg = res.get("message") or {}
        if isinstance(msg.get("usage"), dict):
            meta["usage"] = msg["usage"]
        stop_reason = str(msg.get("stop_reason") or "").lower()
        if stop_reason == "max_tokens":
            return None, meta, "truncated response (stop_reason=max_tokens)"
        text_parts = [
            str(b.get("text") or "")
            for b in (msg.get("content") or [])
            if isinstance(b, dict) and b.get("type") == "text"
        ]
        joined = "\n".join(text_parts).strip()
        if not joined:
            return None, meta, "empty message content"
        try:
            parsed = json.loads(joined)
        except json.JSONDecodeError:
            m = re.search(r"\{.*\}", joined, re.S)
            if not m:
                return None, meta, "message content contains no JSON object"
            try:
                parsed = json.loads(m.group(0))
            except json.JSONDecodeError as exc:
                return None, meta, f"invalid JSON in message content: {exc}"
        return parsed if isinstance(parsed, dict) else None, meta, None

    if "payload" in item:
        payload = item["payload"]
        if not isinstance(payload, dict):
            return None, meta, "payload field is not a JSON object"
        return payload, meta, None

    return item, meta, None


def _load_returns(returns_path: Path) -> list[tuple[str, dict[str, Any]]]:
    items: list[tuple[str, dict[str, Any]]] = []
    if returns_path.is_dir():
        for p in sorted(returns_path.glob("*.json")):
            obj = json.loads(p.read_text(encoding="utf-8"))
            rid = str(obj.get("request_id") or obj.get("custom_id") or p.stem)
            items.append((rid, obj))
        return items
    txt = returns_path.read_text(encoding="utf-8").strip()
    if not txt:
        return []
    if returns_path.suffix.lower() == ".json":
        data = json.loads(txt)
        seq = data if isinstance(data, list) else data.get("returns", [data])
        for idx, obj in enumerate(seq):
            rid = str(obj.get("request_id") or obj.get("custom_id") or f"item_{idx + 1}")
            items.append((rid, obj))
        return items
    for lineno, line in enumerate(txt.splitlines(), 1):
        s = line.strip()
        if not s:
            continue
        obj = json.loads(s)
        rid = str(obj.get("request_id") or obj.get("custom_id") or f"line_{lineno}")
        items.append((rid, obj))
    return items


def _sum_optional(values: list[float | int | None]) -> float | None:
    present = [float(v) for v in values if v is not None]
    return round(sum(present), 6) if present else None


def _render_scorecard_md(sc: dict[str, Any]) -> str:
    lines = [
        f"# Batch QC Scorecard (`{sc['batch_id']}`)",
        "",
        f"Generated: `{sc['generated_at']}`",
        "",
        "## Separate Denominators",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Candidate entries expected | `{sc['candidates_expected']}` |",
        f"| Papers requested | `{sc['papers_requested']}` |",
        f"| Papers returned (unique matched IDs) | `{sc['papers_returned_matched']}` |",
        f"| Papers passed envelope & identity (`OK`) | `{sc['papers_ok']}` |",
        f"| Papers with full text available | `{sc['papers_with_full_text']}` |",
        f"| Request status breakdown | `{json.dumps(sc['papers_by_status'], sort_keys=True)}` |",
        f"| Measurements submitted / grounded / quarantined | `{sc['measurements_submitted']}` / `{sc['measurements_grounded']}` / `{sc['measurements_quarantined']}` |",
        f"| Qualitative observations submitted / grounded / quarantined | `{sc['qualitative_submitted']}` / `{sc['qualitative_grounded']}` / `{sc['qualitative_quarantined']}` |",
        f"| Alternate states submitted / grounded / quarantined | `{sc['alternate_states_submitted']}` / `{sc['alternate_states_grounded']}` / `{sc['alternate_states_quarantined']}` |",
        f"| Provider input / output tokens | `{sc['provider_input_tokens']}` / `{sc['provider_output_tokens']}` |",
        f"| Provider cost (USD, null when absent) | `{sc['cost_usd']}` |",
        f"| Provider wall time (seconds, null when absent) | `{sc['provider_wall_seconds']}` |",
        f"| Expert review time (minutes, null when absent) | `{sc['expert_review_minutes']}` |",
        "",
        f"> **Recall rule:** {sc['recall_note']}",
        "",
    ]
    if sc["quarantine_reasons"]:
        lines.append("## Quarantine Reasons")
        lines.append("")
        for reason, count in sorted(sc["quarantine_reasons"].items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"- `{count}` x `{reason}`")
        lines.append("")
    lines.append("## Per-Request Reconciliation")
    lines.append("")
    lines.append("| request_id | entry | doi | status | meas ok/sub | qual ok/sub | alt ok/sub | detail |")
    lines.append("|---|---|---|---|---:|---:|---:|---|")
    for r in sc["requests"]:
        lines.append(
            f"| `{r['request_id']}` | `{r['entry']}` | `{r['doi']}` | `{r['status']}` | "
            f"`{r['measurements_grounded']}/{r['measurements_submitted']}` | "
            f"`{r['qualitative_grounded']}/{r['qualitative_submitted']}` | "
            f"`{r['alternate_states_grounded']}/{r['alternate_states_submitted']}` | {r.get('detail', '')} |"
        )
    return "\n".join(lines) + "\n"


def run_batch_qc(
    manifest_path: Path | str,
    returns_path: Path | str,
    out_dir: Path | str,
    *,
    texts_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Reconcile a manifest-bound batch of returned extraction payloads, build lossless SQLite, and emit Scorecard."""
    manifest_p = Path(manifest_path)
    returns_p = Path(returns_path)
    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)
    tdir = Path(texts_dir) if texts_dir is not None else manifest_p.parent

    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    batch_id = str(manifest.get("batch_id") or manifest_p.stem)
    requests = list(manifest.get("requests") or [])
    candidates = [str(c).strip() for c in (manifest.get("candidates") or []) if str(c).strip()]
    if not candidates:
        candidates = sorted({str(r["entry"]).strip() for r in requests if r.get("entry")})

    # Fail closed if any sealed entry appears anywhere in manifest candidates or requests
    for c in candidates:
        require_open_entry(c)
    expected_by_id: dict[str, dict[str, Any]] = {}
    for req in requests:
        rid = str(req["request_id"])
        require_open_entry(str(req["entry"]))
        if rid in expected_by_id:
            raise ValueError(f"duplicate request_id in manifest: {rid!r}")
        expected_by_id[rid] = req

    raw_returns = _load_returns(returns_p)
    returns_by_id: dict[str, list[dict[str, Any]]] = {}
    unexpected_returns: list[dict[str, Any]] = []
    for rid, obj in raw_returns:
        if rid not in expected_by_id:
            unexpected_returns.append({"request_id": rid, "status": "UNEXPECTED_RETURN"})
        else:
            returns_by_id.setdefault(rid, []).append(obj)

    records: list[PaperRecord] = []
    texts_by_doi_map: dict[str, dict[str, str]] = {}
    req_reports: list[dict[str, Any]] = []
    status_counts: Counter[str] = Counter()
    quarantine_reasons: Counter[str] = Counter()
    meas_sub = meas_ok = meas_quar = 0
    qual_sub = qual_ok = qual_quar = 0
    alt_sub = alt_ok = alt_quar = 0
    papers_with_text = 0
    in_tokens: list[int] = []
    out_tokens: list[int] = []
    costs: list[float | None] = []
    walls: list[float | None] = []
    expert_mins: list[float | None] = []

    for rid, req in expected_by_id.items():
        entry = str(req["entry"]).strip()
        doi = str(req["doi"]).strip().lower()
        title = str(req.get("title") or "")
        docs, doc_inv = _compose_role_docs(list(req.get("documents") or []), tdir, doi, title)
        has_text = bool(docs)
        if has_text:
            papers_with_text += 1
        matched_list = returns_by_id.get(rid, [])
        if not matched_list:
            status_counts["MISSING"] += 1
            req_reports.append({
                "request_id": rid, "entry": entry, "doi": doi, "status": "MISSING",
                "full_text_available": has_text, "documents": doc_inv,
                "measurements_submitted": 0, "measurements_grounded": 0,
                "qualitative_submitted": 0, "qualitative_grounded": 0,
                "alternate_states_submitted": 0, "alternate_states_grounded": 0,
                "detail": "no return payload for request_id",
            })
            continue
        if len(matched_list) > 1:
            status_counts["DUPLICATE"] += 1
            req_reports.append({
                "request_id": rid, "entry": entry, "doi": doi, "status": "DUPLICATE",
                "full_text_available": has_text, "documents": doc_inv,
                "measurements_submitted": 0, "measurements_grounded": 0,
                "qualitative_submitted": 0, "qualitative_grounded": 0,
                "alternate_states_submitted": 0, "alternate_states_grounded": 0,
                "detail": f"{len(matched_list)} duplicate returns for request_id",
            })
            continue

        payload, meta, env_err = _unwrap_return_record(matched_list[0])
        if meta["usage"]:
            if meta["usage"].get("input_tokens") is not None:
                in_tokens.append(int(meta["usage"]["input_tokens"]))
            if meta["usage"].get("output_tokens") is not None:
                out_tokens.append(int(meta["usage"]["output_tokens"]))
        costs.append(meta["cost_usd"])
        walls.append(meta["wall_seconds"])
        expert_mins.append(meta["expert_review_minutes"])

        if env_err or payload is None:
            status_counts["ERROR_ENVELOPE"] += 1
            quarantine_reasons[f"ENVELOPE:{env_err or 'empty'}"] += 1
            req_reports.append({
                "request_id": rid, "entry": entry, "doi": doi, "status": "ERROR_ENVELOPE",
                "full_text_available": has_text, "documents": doc_inv,
                "measurements_submitted": 0, "measurements_grounded": 0,
                "qualitative_submitted": 0, "qualitative_grounded": 0,
                "alternate_states_submitted": 0, "alternate_states_grounded": 0,
                "detail": env_err or "empty payload",
            })
            continue

        n_m_sub = len(payload.get("measurements") or []) if isinstance(payload.get("measurements"), list) else 0
        n_q_sub = len(payload.get("qualitative_observations") or []) if isinstance(payload.get("qualitative_observations"), list) else 0
        n_a_sub = len(payload.get("alternate_states") or []) if isinstance(payload.get("alternate_states"), list) else 0
        meas_sub += n_m_sub
        qual_sub += n_q_sub
        alt_sub += n_a_sub

        try:
            _check_raw_payload_envelope_and_identity(payload, entry, doi)
            run_res = load_and_ground_payload(
                entry, doi, title, payload, docs,
                backend="offline_batch_qc",
                model=str(matched_list[0].get("model") or "external_batch"),
                auth={"anthropic_sdk_auth": "OFFLINE_QC", "claude_cli_auth": "OFFLINE_QC"},
            )
        except PayloadIdentityError as exc:
            status_counts["IDENTITY_MISMATCH"] += 1
            quarantine_reasons["IDENTITY_MISMATCH"] += 1
            meas_quar += n_m_sub
            qual_quar += n_q_sub
            alt_quar += n_a_sub
            req_reports.append({
                "request_id": rid, "entry": entry, "doi": doi, "status": "IDENTITY_MISMATCH",
                "full_text_available": has_text, "documents": doc_inv,
                "measurements_submitted": n_m_sub, "measurements_grounded": 0,
                "qualitative_submitted": n_q_sub, "qualitative_grounded": 0,
                "alternate_states_submitted": n_a_sub, "alternate_states_grounded": 0,
                "detail": str(exc),
            })
            continue
        except PayloadEnvelopeError as exc:
            status_counts["ERROR_ENVELOPE"] += 1
            quarantine_reasons["ERROR_ENVELOPE"] += 1
            meas_quar += n_m_sub
            qual_quar += n_q_sub
            alt_quar += n_a_sub
            req_reports.append({
                "request_id": rid, "entry": entry, "doi": doi, "status": "ERROR_ENVELOPE",
                "full_text_available": has_text, "documents": doc_inv,
                "measurements_submitted": n_m_sub, "measurements_grounded": 0,
                "qualitative_submitted": n_q_sub, "qualitative_grounded": 0,
                "alternate_states_submitted": n_a_sub, "alternate_states_grounded": 0,
                "detail": str(exc),
            })
            continue
        except (ValidationError, PhysicalValidationError, ValueError, PermissionError) as exc:
            status_counts["SCHEMA_REJECTED"] += 1
            quarantine_reasons["SCHEMA_REJECTED"] += 1
            meas_quar += n_m_sub
            qual_quar += n_q_sub
            alt_quar += n_a_sub
            req_reports.append({
                "request_id": rid, "entry": entry, "doi": doi, "status": "SCHEMA_REJECTED",
                "full_text_available": has_text, "documents": doc_inv,
                "measurements_submitted": n_m_sub, "measurements_grounded": 0,
                "qualitative_submitted": n_q_sub, "qualitative_grounded": 0,
                "alternate_states_submitted": n_a_sub, "alternate_states_grounded": 0,
                "detail": str(exc)[:200],
            })
            continue

        rec = run_res.record
        records.append(rec)
        texts_by_doi_map[rec.doi] = {role: doc.text for role, doc in docs.items() if doc.usable}
        n_m_ok = len(rec.measurements)
        n_q_ok = len(rec.qualitative_observations)
        n_a_ok = len(rec.alternate_states)
        meas_ok += n_m_ok
        qual_ok += n_q_ok
        alt_ok += n_a_ok
        meas_quar += max(0, n_m_sub - n_m_ok)
        qual_quar += max(0, n_q_sub - n_q_ok)
        alt_quar += max(0, n_a_sub - n_a_ok)
        for rej in run_res.rejected_rows:
            quarantine_reasons[str(rej.get("reason") or "REJECTED")[:120]] += 1
        for rej_s in run_res.rejected_samples:
            quarantine_reasons[f"SAMPLE:{str(rej_s.get('reason') or 'REJECTED')[:100]}"] += 1
        status_counts["OK"] += 1
        req_reports.append({
            "request_id": rid, "entry": entry, "doi": doi, "status": "OK",
            "full_text_available": has_text, "documents": doc_inv,
            "measurements_submitted": n_m_sub, "measurements_grounded": n_m_ok,
            "qualitative_submitted": n_q_sub, "qualitative_grounded": n_q_ok,
            "alternate_states_submitted": n_a_sub, "alternate_states_grounded": n_a_ok,
            "rejected_rows": run_res.rejected_rows,
            "rejected_samples": run_res.rejected_samples,
            "detail": f"{len(run_res.rejected_rows)} rejected rows, {len(run_res.rejected_samples)} rejected samples",
        })

    if unexpected_returns:
        status_counts["UNEXPECTED_RETURN"] += len(unexpected_returns)

    db_info = write_store(out_p / "atlas_batch.sqlite", records, texts_by_doi_map)
    scorecard: dict[str, Any] = {
        "batch_id": batch_id,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "candidates_expected": len(candidates),
        "papers_requested": len(expected_by_id),
        "papers_returned_matched": len(returns_by_id),
        "papers_ok": status_counts["OK"],
        "papers_with_full_text": papers_with_text,
        "papers_by_status": dict(status_counts),
        "unexpected_returns": unexpected_returns,
        "measurements_submitted": meas_sub,
        "measurements_grounded": meas_ok,
        "measurements_quarantined": meas_quar,
        "qualitative_submitted": qual_sub,
        "qualitative_grounded": qual_ok,
        "qualitative_quarantined": qual_quar,
        "alternate_states_submitted": alt_sub,
        "alternate_states_grounded": alt_ok,
        "alternate_states_quarantined": alt_quar,
        "quarantine_reasons": dict(quarantine_reasons),
        "provider_input_tokens": sum(in_tokens) if in_tokens else None,
        "provider_output_tokens": sum(out_tokens) if out_tokens else None,
        "cost_usd": _sum_optional(costs),
        "provider_wall_seconds": _sum_optional(walls),
        "expert_review_minutes": _sum_optional(expert_mins),
        "recall_note": "Recall is reported only when an independent ground-truth denominator exists; grounding rate is not recall.",
        "store": db_info,
        "requests": req_reports,
    }
    (out_p / "scorecard.json").write_text(json.dumps(scorecard, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_p / "scorecard.md").write_text(_render_scorecard_md(scorecard), encoding="utf-8")
    return scorecard
