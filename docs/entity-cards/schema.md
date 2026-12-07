# Entity claims v1: implementation contract

Status: Phase 1 review candidate, not an accepted corpus index. Canonical machine schema:
[`app/entity_cards/schema.json`](../../app/entity_cards/schema.json).
Complete model-local examples and their immutable synthetic sources:
[`review/schema-examples.json`](review/schema-examples.json).
The exact effective Millennium prompt, including configured topics and JSON schema, is
[`review/effective-prompt.txt`](review/effective-prompt.txt).

## Versions and separation

| Contract | Version |
|---|---|
| Extraction schema | `entity-claims-v1` |
| Deterministic source integrity | `source-integrity-v1` |
| Qualified exact merging | `qualified-exact-v1` |
| Precomputed topic views | `entity-topics-v1` |
| Answering projection | `entity-card-view-v1` |

Schema, effective prompt, taxonomy, generation controls, source/window contents, exact model
digest, identity decisions, and implementation fingerprints participate in build identity.
The replacement prompt is **not** substituted into the legacy prompt key: retained snapshots
keep their original paths and hashes. Legacy snapshots are now read-only; attempting to build
one under the obsolete schema fails with the explicit new CLI instruction.

## Model output

Every object rejects unknown fields. Required fields must be present; `null` is not omission.
The model assigns only window-local IDs. Code rejects duplicate/dangling IDs, duplicate JSON
object keys, non-finite numbers, invalid discriminators and incomplete output.

| Field | Type and meaning |
|---|---|
| `schema_version` | Constant `entity-claims-v1` |
| `complete` | Boolean. False, missing, malformed or provider-truncated output is not empty success |
| `entities` | Array of distinguishable referents: local `id`, display `label`, `class`, nonempty exact `mentions` spans |
| `references` | Array of local `id`, source `surface`, local entity ID or null, and `reason` or null. An unresolved reference requires a reason |
| `names` | Name records: reference ID, exact name text, usage, supporting spans and `claim_id` |
| `claims` | Atomic direct-property or relationship records, below |

Entity classes are exactly `person`, `organization`, `place`, `object`, `event`, `publication`,
`unknown`. Alias, nickname and false identity are **not** entity classes. An unresolved mention
is a reference, not an invented entity. There is no global name-frequency identity rule.

Name usage is `full_name`, `given_name`, `surname`, `alias`, `nickname`, `handle`, or `unknown`.
Alias/nickname/handle records must link `claim_id` to a matching direct-property claim
(`adopted_alias`, `nickname`, `handle`) with the same subject and name value. The claim preserves
attribution, modality, negation and evidence. Ordinary surface-name records may have null
`claim_id`. Alleged, uncertain, negated or forged-source adopted names are not lookup aliases.
Given-name address is searchable as a name form but is **not** shown as an adopted alias.
Names with no property claim appear as supported name usage under Identity.

### Atomic claims

All fields below are required:

| Field | Type / allowed values / null semantics |
|---|---|
| `id` | Nonempty window-local string |
| `kind` | `property` or `relationship` |
| `subject` | Reference ID, including unresolved references |
| `predicate` | Lowercase snake-case string; relationships use a consistent predicate within the window |
| `object` | Reference ID for relationships; **null for direct properties** |
| `property` | Lowercase snake-case string, e.g. `ownership_share`, `age`, `language`, `role` |
| `value` | Finite number, string, boolean, or null when not stated/unknown. Null is not zero or false |
| `unit` | String or null if unstated/not applicable; no inferred units |
| `time` | Null if unstated, otherwise `{text, start, end, certainty}` |
| `modality` | `asserted`, `possible`, `probable`, `conditional`, `unknown` |
| `negated` | Boolean; never omitted or inferred from a missing claim |
| `attribution` | Object described below |
| `support_assessment` | `{status: supported|uncertain|unsupported, reason: nonempty string}`: the extractor's assessment, not a second verifier |
| `support` | Array of exact claim-support spans; may be empty, but then the claim cannot enter the accepted view |
| `context_passage_ids` | Distinct input IDs needed for referents or interpretation, not automatically evidence |
| `topics` | Configured topic names only; code controls final placement |

Time `text` retains the stated temporal scope. `start`/`end` are strings or null: only populate
normalizations justified by the source; relative or unresolved dates remain in `text`, with
unknown endpoints left null. No missing end date means “still employed.” `certainty` is
`explicit`, `inferred`, `uncertain`, or `unknown`. Exact merging retains the complete time
object, including its text, rather than accidentally erasing a season or relative constraint.

Attribution has `mode` (`narration`, `dialogue`, `belief`, `allegation`, `document`, `unknown`),
`asserted_by`, `apparent_author`, `established_author` (reference IDs or null), and `forgery`
(`not_applicable`, `unknown`, `suspected`, `established`). Null party means unknown, not narrator
endorsement. A document signature is not established authorship. Impersonation connects an
actor, possibly unresolved, to a victim; it does not add an alias to that victim.

### Source spans

`{passage_id, source_id, quote, start, end}` uses full input IDs and exact immutable text.
Offsets count Python/Unicode code points, zero-based and end-exclusive, **not UTF-8 bytes or
JavaScript UTF-16 code units**. Code checks IDs, bounds, and `text[start:end] == quote` without
whitespace normalization. Multi-passage support is allowed. All window members are separately
persisted as `extraction_context`; a window member is not evidence merely because the model saw it.

Passing a quotation check proves source integrity only. It does not prove the interpretation,
referent, attribution or full entailment is correct. These are assessed by the same extraction
call and evaluated against a human-reviewed corpus sample in Phase 2.

## Accepted, rejected and review statuses

* Schema-invalid/incomplete responses retain raw output and errors and receive at most three
  attempts total. Exhausted windows block complete publication. Empty, complete, valid JSON is
  a distinct success.
* Invalid citations remain inspectable and are excluded from accepted evidence. A claim with
  any invalid requested supporting span is rejected rather than pretending the remaining spans
  were independently reassessed as sufficient. `validation` is `source_valid`, `partially_invalid`
  or `unverified`.
* `accepted` requires valid support and extraction-assessed `supported` or `uncertain` status.
  Unsupported/rejected claims remain in the rejected output for coverage review.
* `manual_review` starts as `unreviewed`. Mock fixtures, source matching, successful builds and
  sample selection do not constitute human review. Human reviews are separate records tied to
  immutable artifacts; no human review has been performed on new real model output in Phase 1.
* Uncertain accepted claims remain visibly uncertain. No serving-time model calls construct views.

## Durable identities and conservative merging

IDs are full SHA-256 namespaced identifiers (`entity_…`, `reference_…`, `claim_…`,
`relationship_…`, `evidence_…`, `name_…`). Labels and topic placement are not ID inputs.

* Entity IDs use class and the minimum validated source-mention anchor. Identical anchors merge;
  repeated names alone do not. References unresolved in one window remain window-scoped.
* Explicit **reviewed source-anchored redirects** may join entity IDs across windows. The input
  mapping is part of the build contract. Cycles and joins of conflicting classes fail.
* Claims merge by exact structured subject, predicate/target, property/value/unit, complete time,
  modality, negation, attribution/authorship and extraction-support status. Numeric `30.0` and
  `30`, and the units `%`/`percentage`/`percent`, normalize exactly. No embeddings or model
  adjudication merge uncertain meanings. Evidence and extraction provenance accumulate.
* Entity corrections re-key claims/relationships and persist redirects from old IDs; evidence
  IDs and source links survive. Completed artifacts are immutable: corrections produce a new
  artifact, never overwrite an old one.
* This intentionally prioritizes merge precision. Distinct anchors for the same person may
  remain duplicate cards until reviewed identity decisions are supplied. That missed-duplicate
  rate must be measured on the corpus sample before claiming full-index readiness.

## Topics and relationship parents

The fixed configurations for all enabled classes are in `app/entity_cards/contract.py`. Person
branches are Identity, Skills, Work, Relationships, Places, Possessions, Events, Other.
Organization branches are Identity, People, Ownership, Publications, Locations, Events, Other.
Place/object/event/publication/unknown configurations are explicit there too. Unconfigured
predicates/properties go to Other; no model proposes taxonomy growth. Empty branches are absent.

Configured direct-property and relationship rules build topic views; additional Relationships
placement is supported for colleague relationships; a spouse relationship alone does not establish Work. One relationship can be referenced from
more than one view without duplicate storage.

A parent requires an accepted, supported, non-negated, asserted child with resolved endpoints.
Shareholder parents require a positive ownership share or explicit shareholder role, not
employment. Authored/sent parents require established authorship matching the subject, never
just an apparent sender. Speculative/negative/unresolved claims remain visible directly without
establishing positive parents. Parent labels retain all contributing attribution labels;
allegation-only parents say so, with an unattributed label when necessary. Contradictions and
separate employers/times remain children, never a reconciled “best” fact.

## Artifacts and answering selection

Each model has `entity-card-experiments/model-comparison-v1/<variant>/builds/<build-id>/` containing
an immutable complete manifest, exact prompt/schema, raw responses, window checkpoints, sources,
entities, references, names, claims, relationships, evidence, precomputed views, rejected/invalid
records, redirects, usage and conservative budget ledger. Partial work has no published complete
registry entry. A crash after manifest creation can finish registry publication without inference.

`entity_index` is an immutable `ec1_<build-hash>` ID, not a path. A corpus-scoped registry resolves
it; missing/incomplete, corrupt, escaped, or incompatible artifacts fail without building or
falling back. All readers share this loader. Artifact ID and manifest checksum participate in
resolved/derived pipeline identity, answer/intermediate caches, execution metadata and traces.
Omission preserves the legacy reader and legacy hashes. Released catalog blocks are unchanged.
The redesigned answering contract is marked `entity-card-view-v1` on its derived v2.19 runs.

Source inventories include paragraph/part starts and ends and immutable text. Existing newline
boundaries are preserved; missing legacy metadata is not invented. Tools and UI distinguish
support from extraction context and preserve statuses/attribution. Legacy references are honestly
labeled extraction context, not reconstructed as newly precise evidence.
