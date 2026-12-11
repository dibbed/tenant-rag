"""Build a small, reproducible, synthetic grouped evaluation pilot.

No customer data or external model is used. This is a fixture dataset, not
independently judged relevance data. Never overwrite bilingual_corpus_v1.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

OUT = Path("evals/bilingual_corpus_v2_pilot")
# Distinct synthetic policy families: identifier, subject EN/FA, unit, values.
FAMILIES = (
    ("RET-21", "audit log retention", "نگهداری لاگ ممیزی", "days", "روز", 45, 70),
    ("BKP-32", "backup interval", "فاصله پشتیبان گیری", "hours", "ساعت", 8, 12),
    ("SES-43", "idle session timeout", "مهلت نشست غیرفعال", "minutes", "دقیقه", 20, 35),
    ("UPL-54", "attachment size limit", "سقف حجم پیوست", "MB", "مگابایت", 25, 40),
    ("SUP-65", "support response target", "مهلت پاسخ پشتیبانی", "hours", "ساعت", 4, 9),
    ("KEY-76", "API key rotation interval", "فاصله چرخش کلید API", "days", "روز", 60, 90),
    ("INV-87", "invoice dispute window", "مهلت اعتراض به فاکتور", "days", "روز", 14, 28),
    ("EXP-98", "export link lifetime", "اعتبار لینک خروجی", "minutes", "دقیقه", 15, 50),
    ("JOB-19", "job retry delay", "وقفه تلاش مجدد پردازش", "seconds", "ثانیه", 7, 18),
    ("QTA-20", "daily request allowance", "سهمیه درخواست روزانه", "requests", "درخواست", 120, 240),
    ("REC-31", "disaster recovery target", "هدف زمان بازیابی بحران", "hours", "ساعت", 3, 6),
    ("APP-42", "approval deadline", "مهلت تایید درخواست", "days", "روز", 5, 11),
)


def build() -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    docs: list[dict[str, Any]] = []
    queries: dict[str, list[dict[str, Any]]] = {"dev": [], "heldout": []}
    for i, (code, en, fa, unit, fa_unit, a, b) in enumerate(FAMILIES):
        split = "dev" if i < 8 else "heldout"
        for tenant, value in (("pilot_alpha", a), ("pilot_beta", b)):
            prefix = f"{tenant}_{code.lower()}"
            for version, number in (("2026", value), ("2025", value + 100)):
                did = f"{prefix}_{version}"
                status = "current" if version == "2026" else "archived"
                docs.append({
                    "doc_id": did, "passage_id": f"{did}_p1", "tenant_id": tenant,
                    "language": "bilingual", "title": f"{code} {version} {status}",
                    "content": (
                        f"Policy {code}, {version} ({status}): {en} is {number} {unit}. "
                        f"سیاست {code} نسخه {version}: {fa} برابر {number} {fa_unit} است."
                    ),
                    "metadata": {"family": code, "split": split, "version": version,
                                 "synthetic": True, "status": status},
                })
            cases = (
                ("en", "numeric_temporal", f"What is the {en} under policy {code} in 2026?", "2026", f"{value} {unit}"),
                ("fa", "hard_negative", f"در نسخه ۲۰۲۵ سیاست {code} مقدار {fa} چقدر بوده؟", "2025", f"{value + 100} {fa_unit}"),
                ("bilingual", "factual", f"{code} current policy: مقدار {fa} چقدر است؟", "2026", f"{value} {fa_unit}"),
                ("en", "unanswerable", f"Which named employee owns approval of {code}?", "", ""),
            )
            for j, (lang, category, query, version, answer) in enumerate(cases):
                # Query text is tenant-specific because the same policy IDs exist
                # in both tenants. Tenant is still enforced through tenant_id.
                query = f"{tenant}: {query}"
                did = f"{prefix}_{version}" if version else ""
                queries[split].append({
                    "id": f"{split}_{prefix}_{j}", "split": split, "language": lang,
                    "category": category, "difficulty": "medium", "tenant_id": tenant,
                    "query": query, "gold_answer": answer,
                    "gold_doc_ids": [did] if did else [],
                    "gold_passage_ids": [f"{did}_p1"] if did else [],
                    "required_citations": [did] if did else [],
                    "should_abstain": not bool(did), "expected_facts": [answer] if answer else [],
                    "review_status": "verified", "reviewer": "automated_synthetic_fixture_v1",
                    "reviewed_at": "2026-12-10",
                })
    return docs, queries


def main() -> None:
    docs, queries = build()
    OUT.mkdir(parents=True, exist_ok=True)
    records = {"corpus_docs.jsonl": docs, **{f"{split}_queries.jsonl": rows for split, rows in queries.items()}}
    hashes = {}
    for filename, rows in records.items():
        data = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows).encode("utf-8")
        path = OUT / filename
        if path.exists() and path.read_bytes().replace(b"\r\n", b"\n") != data:
            raise RuntimeError(f"Refusing to overwrite changed fixture: {filename}")
        path.write_bytes(data)
        hashes[filename] = hashlib.sha256(data).hexdigest()
    manifest = {
        "version": "bilingual_corpus_v2_pilot", "created_at": "2026-12-10",
        "reviewer": "automated_synthetic_fixture_v1", "license": "MIT",
        "annotation": "Generated gold labels from explicit synthetic policy values; no independent human review.",
        "counts": {"documents": len(docs), "dev_queries": len(queries["dev"]),
                   "heldout_queries": len(queries["heldout"]), "total_queries": sum(map(len, queries.values()))},
        "families": {"dev": [f[0] for f in FAMILIES[:8]], "heldout": [f[0] for f in FAMILIES[8:]]},
        "sha256": hashes,
    }
    manifest_path = OUT / "manifest.json"
    manifest_data = (json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode()
    if manifest_path.exists() and manifest_path.read_bytes().replace(b"\r\n", b"\n") != manifest_data:
        raise RuntimeError("Refusing to overwrite changed fixture manifest")
    manifest_path.write_bytes(manifest_data)
    print(json.dumps(manifest["counts"]))


if __name__ == "__main__":
    main()
