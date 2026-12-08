# Entity-card extraction contract (v2)

The [plan](plan.md) is the scope. The model returns **entities and claims**, not the stored index.
The machine schema lives in `app/entity_cards/schema.json`; the effective prompt can be printed
with `python -m app.entity_cards contract` (no inference).

## Small model response

```json
{
  "complete": true,
  "entities": [
    {"id":"e1","name":"Erika","type":"person","evidence":[{"passage":"p6","quote":"Erika hasn’t completely left Millennium"}]},
    {"id":"e2","name":"Millennium","type":"organization","evidence":[{"passage":"p6","quote":"Millennium"}]},
    {"id":"e3","name":"Malm","type":"person","evidence":[{"passage":"p6","quote":"Malm said"}]}
  ],
  "claims": [
    {"subject":"e1","relation":"shareholder_of","object":"e2",
     "property":"ownership_share","value":30,"unit":"percent",
     "attribution":{"mode":"dialogue","speaker":"e3"},"assessment":"supported",
     "evidence":[{"passage":"p6","quote":"She owns 30 percent"}]}
  ]
}
```

This illustrates structure, not a reviewed corpus extraction. Supporting referent context may
need a longer quote or additional passage. Short labels p1–p6 map to immutable source IDs in code.
All claim endpoints/speakers/authors use the SAME entity IDs. No r-ID layer or separate name records.

## Fields and defaults

* **Entities:** required `id`, `name`, `type`, `evidence`. Types are person, organization, place,
  object, event, publication, unknown. For an ambiguous referent add `unresolved: "reason"`;
  it is retained as an unresolved mention, not a guessed card. For a resolved referent omit
  `unresolved` or use JSON `null`; placeholder strings such as `"none"` fail the window.
* **Claims:** required `subject`, `property`, `value`, `attribution`, `assessment`, `evidence`.
  Add `relation` **and** `object` for a relationship. Omit both for a direct property.
* **Optional qualifications:** `unit`; `time: {text, uncertain?}`; `modality` (asserted, possible,
  probable, conditional, unknown); `negated`; `context` (additional p-labels); `reason`.
  Omission means no qualification stated, asserted modality and non-negated. A null value means
  unknown, not zero/false. Time text is retained verbatim in equivalence keys; no invented dates.
* **Attribution:** mode is required: narration, dialogue, belief, allegation, document, unknown.
  Optional `speaker`, `apparent_author`, `author` (established author), and `forgery`
  (unknown/suspected/established). Missing party/authorship stays unknown, never narrator endorsement.
* **Assessment:** supported, uncertain or unsupported, from this extraction call. Uncertain claims
  remain qualified; unsupported claims are excluded from accepted facts. It is not independent verification.
* **Names:** use ordinary property claims: given_name, surname, adopted_alias, nickname, handle.
  They carry the same attribution/evidence as any other claim. First-name address is not an alias.
* **Evidence:** passage label plus exact quote. Code finds a unique occurrence and calculates
  Unicode-code-point offsets (end exclusive). Curly and straight quotation marks are equivalent
  when locating a span; the stored quote is the exact source substring and the model's original
  text is retained as `extraction_quote`. Missing or ambiguous quotes remain invalid; there is
  no fuzzy matching, whitespace normalization or semantic repair. Raw output and invalid citations are retained.

Code separately stores all extraction-window IDs, source-validation status, model assessment,
manual review (`unreviewed` until actually reviewed), provenance and stable IDs. Direct source links
are never recovered by matching claim text. Partial invalid support cannot silently become sufficient
support: the claim remains rejected for inspection. `complete=true` means every supplied passage was processed, even if records are uncertain.
`complete=false` means extraction actually stopped unfinished. Complete/empty responses are explicit;
malformed, truncated or duplicate-key output fails the window and receives bounded retries. A claim
that references an undeclared entity ID, or writes an entity ID as a value, is retried and on the
final attempt rejected claim-locally while the rest of the window is accepted. A window that still
cannot be validated is recorded in `failed_windows` and excluded; the artifact reports it instead of
presenting an empty success.
A retry includes a bounded validation error and re-extracts the whole window in the same extraction
call path; it does not repair records in code or invoke a separate verifier. Feedback is included
in request budgeting and retained in the raw dispatch log, and a resumed build replays the retained
failure to the retry it interrupted. A connection written with an entity ID as a literal value is
retried; if the final allowed attempt still mis-types it, that claim alone is rejected and recorded
while the window's other claims are accepted.

## Cross-window identity

Before each extraction, code may nominate at most 12 known entities using name overlap and prior
source context. Names only nominate candidates; they never merge cards. The same extraction call
may return `match: "k1"` and `match_reason` on an entity, with distinguishing context in its evidence.
Code checks candidate existence, class and valid contextual quotations; a bare name quotation cannot
establish a match. Otherwise the mention stays separate/unresolved. This is **model-assessed identity**,
not deterministic proof; false/missed joins must be checked on the reviewed sample.

An optional reviewed old-ID → canonical-ID correction map can repair identity decisions during a
new build. Corrections re-key claims/relationships and retain redirects; evidence stays linked.
No global name-frequency join, separate resolver model or adjudication call is used.

## Stored cards and serving

Code merges only equivalent qualified claims, accumulating evidence. Contradictions and uncertain
matches stay separate. It derives name usage, fixed topics (Other for unconfigured properties),
relationship parents and shared tool/UI payloads. Allegation-only parents retain visible labels;
negative/speculative/unresolved claims cannot establish positive parents. Employment alone cannot
establish shareholder status; apparent authorship cannot establish actual authorship.

One `cards.json` stores the precomputed tables. Its manifest versions schema/prompt/model/source/code
and checksums the output; raw responses and window checkpoints are separate for inspection/resume.
`entity_index` selects an immutable v2 artifact. Missing/incompatible artifacts fail without building;
omitting the selector keeps the legacy reader. All v1 records remain incompatible, not silently reused.
