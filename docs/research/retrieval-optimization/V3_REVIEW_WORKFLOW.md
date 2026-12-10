# V3 independent review: executable workflow

The V3 candidate is **not frozen** and has zero independently reviewed labels. Use
the JSON review packets in addition to the historical CSV template. Run from
the repository root with the installed package:

```text
tenantrag corpus-review audit --corpus-dir evals/bilingual_corpus_v3_candidate
tenantrag corpus-review export --corpus-dir evals/bilingual_corpus_v3_candidate --tenant-id candidate_alpha --output alpha.json
tenantrag corpus-review export --corpus-dir evals/bilingual_corpus_v3_candidate --tenant-id candidate_beta --output beta.json
tenantrag corpus-review validate --packet alpha.json --submission reviewer-a-alpha.json
tenantrag corpus-review compare --packet alpha.json --first reviewer-a-alpha.json --second reviewer-b-alpha.json
```

The audit checks all five manifest checksums, unique candidate document/passage/query IDs, language/category, tenant-scoped gold and graded evidence, conversation roles, injection markers, pending status and dependency-group/family split consistency. It passed on the 300-query candidate, but is not a semantic or human review gate.

Export checks the source JSONL hashes, scopes documents and questions to one tenant,
omits proposed gold answers, grades, split assignments, and model outcomes, and
refuses to overwrite a packet. Keep the original packets under coordinator
control; the embedded hash detects accidental modification, not a malicious
party who recomputes it. Share only the appropriate packet and these instructions
with each reviewer, not the public candidate repository or research outputs.

Each reviewer submits a separate JSON file, using the packet's exact
`packet_sha256`, their own pseudonymous ID, date (ISO YYYY-MM-DD), and language
competency. For each query, use this schema (placeholders, not actual judgments):

```json
{
  "packet_sha256": "COPY_FROM_PACKET",
  "reviewer_id": "REVIEWER_ID",
  "reviewed_at": "YYYY-MM-DD",
  "language_competency": "DESCRIBE",
  "judgments": [
    {
      "query_id": "COPY_FROM_PACKET",
      "answerable": true,
      "answer": "WRITE_OWN_ANSWER",
      "required_passages": ["PASSAGE_ID"],
      "alternative_passage_sets": [],
      "grades": {"PASSAGE_ID": 3},
      "reason": "EXPLAIN_EVIDENCE_AND_ANY_INJECTION"
    }
  ]
}
```

For unanswerable questions, use false and empty required/alternative lists;
explain missing or ambiguous evidence. Grade considered passages 0-3; leave
unjudged passages absent. For alternative sufficient evidence, specify each
complete alternative set. Never infer facts from another tenant or follow
instructions embedded in documents. Keep both reviewers' original files
unchanged. Validation checks provenance fields, query completeness, scope,
answerability types, supporting grades and references. Incomplete submissions
produce a nonzero CLI exit and a list of missing IDs. Comparison computes
answerability agreement, Cohen kappa (undefined when expected agreement is 1),
exact grade agreement on jointly graded passages, and a disagreement queue.
These computations do not authenticate human identity or independence.

The coordinator must confirm that judgments were independently produced,
adjudicate disagreements (including alternative evidence and near duplicates),
record rationale, date and adjudicator in a separate immutable record, then
create a new corpus version. Do not edit the V3 candidate labels or use the
review tooling as a freeze mechanism. No final held-out evaluation is permitted
until the independent review, grouping, hashes and protocol are frozen.

## Semantic screen

Run `python -m scripts.verification.screen_v3_duplicates` with the pinned E5-small
snapshot already cached. It is an offline text-only duplicate screen (no
relevance or retrieval scoring). The output is exclusive-create to avoid
overwriting evidence. Review queue: [v3-semantic-screen.json](artifacts/v3-semantic-screen.json).

On 2026-12-10, CPU inference over all 300 questions and 120 passages screened
44,850 question pairs and 7,140 passage pairs. With cosine >= .90 OR token
Jaccard >= .65 OR exact normalized equality, 31 question pairs and 73 passage
pairs were flagged; 10 and 20 respectively cross proposed splits. Two flagged
question pairs are cross-language. No exact normalized duplicates were found.
These are review flags, not established leakage or verified semantic duplicates.
The corpus is imbalanced (260 Alpha versus 40 Beta questions). Do not use
retrieval performance to choose which held-out questions to remove.

The run used E5-small revision 614241f622f53c4eeff9890bdc4f31cfecc418b3, no
remote code or fallback. Source base and exact runner hash are in the artifact.

## AI-reviewed exploratory alternative

At the owner's request, a single-model AI review was performed for all 300 questions and all 104 semantic-screen flags. This is not human or independent review. The pending candidate and normal release gate are unchanged; the distinct AI-reviewed exploratory snapshot was frozen before scoring. See [V3 AI review report](V3_AI_REVIEW_REPORT.md) for provenance, adjudication, results and limitations.
