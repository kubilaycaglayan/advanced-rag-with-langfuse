# Entity card hierarchy and branches

Implementation status: Phase 1 code/prompt preparation is submitted for review in [phase-1-review.md](phase-1-review.md). Real inference, sample acceptance and full indexing remain unstarted and require explicit Phase 2 authorization.

Entities represent what exists in the story; topics organize information; relationships connect entities; claims describe them.

| Level | Purpose | Example |
|---|---|---|
| Entity card | Represents one identifiable person, organization, place, or thing | Erika Berger; Millennium |
| Topic branch | Groups information about that entity | Work |
| Relationship branch | Groups assertions about a connection | Shareholder in Millennium |
| Claim | Records a specific assertion with evidence and qualifications | Owns 30% |
| Evidence | Supports the assertion | Exact passage and quotation |

## Person topic branches

The agreed starting branches are:

- **Identity:** names, aliases, nicknames, and personal information such as birth date, age, and nationality. Keep personal information narrowly biographical so this branch does not absorb Work, Relationships, or Places.
- **Skills:** supported abilities, including languages, technical expertise, and practical skills. Distinguish explicit evidence or demonstrated ability from unsupported inference: speaking French supports a language skill; visiting France does not. Professional roles belong under Work, while demonstrated abilities belong under Skills.
- **Work:** employment, professional roles, and business ownership.
- **Relationships:** family, partners, friendships, and affiliations.
- **Places:** residences and other meaningful location connections.
- **Possessions:** belongings and assets.
- **Events:** participation in significant incidents.
- **Other:** fallback for every claim that does not fit the defined branches.

The indexing model must use the configured branches or Other. It must not invent, propose, or automatically expand the topic taxonomy. Branch changes are deliberate planning/configuration decisions by the user and implementer, not an indexing responsibility. Preserve claims assigned to Other.

Show branches only when they contain supported information. Different entity types have different branches: an organization such as Millennium may have **People, Ownership, Publications, Locations, and Events**.

Topics are views over underlying relationships and claims. A relationship can appear under multiple topics without being stored twice: a spouse who is also a colleague can appear under both Relationships and Work.

## What gets an entity card

Create a card for a distinguishable referent that we need to recognize across mentions or connect to other entities, rather than for every extracted phrase.

| Candidate | Own card? | Reason |
|---|---|---|
| Erika Berger | Yes | Identifiable person |
| Millennium | Yes | Identifiable organization |
| Erika's apartment | Sometimes | A specific place, if the narrative distinguishes it meaningfully |
| An ordinary chair | Usually no | Incidental object without a useful continuing identity |
| Work | No | Organizational topic |
| Shareholder | No | Role in a relationship |
| Erika's 30% ownership | No | Claim about Erika and Millennium |
| Erika | Same person card | Given-name mention of Erika Berger |
| A false name | Usually a name record linked to a person | Another name does not automatically mean another entity |
| A significant named incident | Potentially an event card | Has its own participants, time, place, and supporting claims |

Names alone do not determine card boundaries. Two names can identify one entity, and one name can identify several entities. For example, Millennium may refer to the organization or its magazine, depending on the passage; resolution must preserve that distinction when supported.

## Relationship parents with specific claims

Represent a general relationship as a parent branch, with specific, sourced claims underneath:

```text
Erika Berger
└── Work
    └── Shareholder in Millennium
        ├── Owns 30% — source A, source B
        └── Owns 25% — source C
```

The parent groups claims; it does not resolve their disagreement. Attach temporal qualifications when the percentages describe different times. Preserve conflicts when their scopes overlap.

## Index-time extraction

Have the index model extract structured relationships and details, then let code build the branches consistently. Use this extraction instruction:

> For each supported relationship, identify the subject, relationship type, and object. Extract specific assertions as separate atomic claims, including values, time, attribution, and supporting text. Group assertions about the same relationship under the same relationship key. Preserve differing values; do not reconcile them or invent missing qualifications.

> Extract direct properties as well as relationships: age is a property of a person; employment connects a person to an organization. Use only configured topic branches; assign everything else to Other and do not create new branches.

> **CRITICAL — preserve attribution:** A character saying, believing, alleging, or writing X does not establish X as fact. Record who asserts it, how it is presented, and any uncertainty or negation. An apparent sender is not necessarily the actual author; forged messages must not become evidence that the impersonated person authored them or adopted a false identity. Never promote an attributed assertion into an established fact.

> **Repeat this check for every extracted claim:** Does the source establish the assertion, or only establish that someone said, believed, alleged, or wrote it? Preserve that distinction and its attribution; leave unknown attribution unknown rather than guessing.

Example output:

The final model-local relationship example below uses `entity-claims-v1`. Exact source text for `p6` and the other complete examples are in [`review/schema-examples.json`](review/schema-examples.json); field rules and persisted IDs are in [`schema.md`](schema.md).

```json
{
  "schema_version": "entity-claims-v1",
  "complete": true,
  "entities": [
    {
      "id": "e1",
      "label": "Erika Berger",
      "class": "person",
      "mentions": [
        {
          "passage_id": "p1",
          "source_id": "source_0115eda45413254d1be59b8fa0dee740367cc1f50531d9a230c341306550ec73",
          "quote": "Erika Berger",
          "start": 0,
          "end": 12
        }
      ]
    },
    {
      "id": "e2",
      "label": "Millennium",
      "class": "organization",
      "mentions": [
        {
          "passage_id": "p1",
          "source_id": "source_0115eda45413254d1be59b8fa0dee740367cc1f50531d9a230c341306550ec73",
          "quote": "Millennium",
          "start": 59,
          "end": 69
        }
      ]
    },
    {
      "id": "e3",
      "label": "SMP",
      "class": "organization",
      "mentions": [
        {
          "passage_id": "p1",
          "source_id": "source_0115eda45413254d1be59b8fa0dee740367cc1f50531d9a230c341306550ec73",
          "quote": "SMP",
          "start": 23,
          "end": 26
        }
      ]
    },
    {
      "id": "e4",
      "label": "X",
      "class": "person",
      "mentions": [
        {
          "passage_id": "p1",
          "source_id": "source_0115eda45413254d1be59b8fa0dee740367cc1f50531d9a230c341306550ec73",
          "quote": "X",
          "start": 79,
          "end": 80
        }
      ]
    },
    {
      "id": "e5",
      "label": "the emails",
      "class": "object",
      "mentions": [
        {
          "passage_id": "p4",
          "source_id": "source_03425b662a5e9d9d802b0fb89a597703ff1b675212077038ccd39e66fc938a38",
          "quote": "The emails",
          "start": 0,
          "end": 10
        }
      ]
    },
    {
      "id": "e6",
      "label": "Lisbeth Salander",
      "class": "person",
      "mentions": [
        {
          "passage_id": "p2",
          "source_id": "source_cde54be3d9a321e13987144e4ac6246290a90dd8836470ce2299a00092dd60c7",
          "quote": "Lisbeth Salander",
          "start": 51,
          "end": 67
        }
      ]
    }
  ],
  "references": [
    {
      "id": "r1",
      "surface": "Erika Berger",
      "entity": "e1",
      "reason": null
    },
    {
      "id": "r2",
      "surface": "Millennium",
      "entity": "e2",
      "reason": null
    },
    {
      "id": "r3",
      "surface": "SMP",
      "entity": "e3",
      "reason": null
    },
    {
      "id": "r4",
      "surface": "X",
      "entity": "e4",
      "reason": null
    },
    {
      "id": "r5",
      "surface": "the emails",
      "entity": "e5",
      "reason": null
    },
    {
      "id": "r6",
      "surface": "Lisbeth Salander",
      "entity": "e6",
      "reason": null
    },
    {
      "id": "r7",
      "surface": "the actual author",
      "entity": null,
      "reason": "source explicitly leaves author unknown"
    },
    {
      "id": "r8",
      "surface": "Alex",
      "entity": null,
      "reason": "ambiguous names; no context distinguishes referent"
    }
  ],
  "names": [],
  "claims": [
    {
      "id": "c1",
      "kind": "relationship",
      "subject": "r1",
      "predicate": "shareholder_of",
      "object": "r2",
      "property": "ownership_share",
      "value": 30,
      "unit": "percent",
      "time": {
        "text": "2007",
        "start": "2007",
        "end": null,
        "certainty": "explicit"
      },
      "modality": "asserted",
      "negated": false,
      "attribution": {
        "mode": "narration",
        "asserted_by": null,
        "apparent_author": null,
        "established_author": null,
        "forgery": "not_applicable"
      },
      "support_assessment": {
        "status": "supported",
        "reason": "The exact passage establishes the complete atomic assertion with this attribution."
      },
      "support": [
        {
          "passage_id": "p6",
          "source_id": "source_4d25ad6c05baca4101f1f56f2a710bce894e8d6f5c9c9eb784796c93516b9b68",
          "quote": "Erika Berger owned 30 percent of Millennium in 2007.",
          "start": 0,
          "end": 52
        }
      ],
      "context_passage_ids": [],
      "topics": [
        "Work"
      ]
    }
  ]
}
```

Across extraction windows, code groups records by **subject + relationship + object**, creates the “Shareholder in Millennium” parent, and merges equivalent child claims while accumulating evidence. Equivalence must account for qualifications such as time and attribution.

Only create a parent relationship when a supported child entails it: owning 30% supports “shareholder,” whereas merely working at Millennium does not.

## Attribution is a critical correctness requirement

**Attribution must survive extraction, deduplication, parent construction, and display.** Distinguish narrative assertions, dialogue, beliefs, allegations, and document contents. Record the asserting party when known, the presentation mode, uncertainty/negation, and apparent versus established authorship where relevant. Do not treat a narrator reporting an allegation as endorsing it.

For example, forged emails signed Erika establish apparent use of her identity, not that Erika wrote the emails or used a false identity. A parent relationship supported only by an allegation must remain qualified as an allegation. Contradictory accounts remain separately attributed claims.

Display allegations alongside other claims in their relevant topic and relationship branches, clearly labeled with who made them; do not create a separate Allegations section. For example, show “X alleges Erika owns 30%” under Work and the Millennium shareholder relationship. If the asserting party is unknown, label the allegation as unattributed rather than inventing a speaker. Keep allegation labels visible, including on a parent supported only by allegations, so placement alongside established claims does not imply equal factual status.

## Direct properties and name usage

The schema must support both direct entity properties (such as age or a supported language ability) and relationships between entities. Direct properties do not require an invented object entity or relationship parent. Both forms carry qualifications, attribution, and evidence.

Keep entity class separate from name usage. Erika Berger is a person; given names, aliases, and nicknames belong under Identity and must not turn into extra entity types. First-name address alone does not establish a nickname or false identity. Represent impersonation separately from aliases adopted by the person, preserving the distinction between the impersonator and the person being impersonated.

## Conservative deduplication and provenance

Merge claims only when their meaning and relevant qualifications agree, including value, unit, time, modality, negation, and attribution. Similar wording or embedding similarity alone is insufficient. Append evidence to equivalent claims; retain differing or uncertain claims separately. In particular, a repeated allegation must not merge into an unqualified factual assertion.

Assign stable IDs to entities, relationships, claims, and evidence records. Persist direct source links and extraction provenance rather than reconstructing evidence through matching claim text. Keep IDs independent of display labels, and preserve links when wording or topic placement changes.

## Planning, indexing, validation, and rollout

Finish planning before starting indexing. During indexing, precompute topic views from the accepted claims and relationships so opening a card does not require another model call. This is planned work; no indexing run is started by this document update.

Version the extraction schema, prompts, validation/merge logic, and cache/index identities so incompatible records are not silently reused. Build and inspect an isolated sample before a full rebuild, retaining the existing index during validation.

Evaluate evidence accuracy, entity/type accuracy, false merges and missed duplicates, attribution preservation, and query/answer quality alongside index build cost and cold/warm serving latency. Include mandatory cases for conflicting ownership percentages, different times/employers, direct properties, aliases versus first names, forged sender identities, and allegations versus established assertions. Verify provenance links resolve and compare against a manually reviewed baseline before rollout.

## Scope of this planning update

Approved additions correspond to discussion items 4, 5, 8, 9, 10, and 11. Item 6 uses a fixed Other fallback with no automatic taxonomy expansion. Item 7 means precomputed views during indexing after planning is complete. The separate proposals for paragraph-range display, evidence/context presentation, and evidence-span verification (items 1–3) are not newly approved by this update.

## Approved source-evidence improvements

The subsequent approval includes all three previously pending proposals; this section supersedes the approval status for items 1–3 in “Scope of this planning update.”

1. **Paragraph ranges:** Export and display paragraph start/end and split-part boundaries where available. Label merged passages accurately (for example, paragraphs 135–137), rather than implying each passage is one paragraph. Preserve original paragraph boundaries where possible.
2. **Evidence separate from context:** Store claim-specific supporting passage IDs and spans separately from the full extraction-window membership. Open actual support first; offer surrounding context explicitly and allow expansion when support requires multiple passages. Never label every extraction-window member as evidence merely because the model saw it. The answering tools must expose this distinction as well as the visualization.
3. **Evidence verification:** Validate that cited source IDs exist and quotations/offsets match immutable source text, have the extraction model assess support for the complete atomic claim, including referents, qualifications, and attribution, within the same extraction call. Text matching alone does not prove entailment. Preserve unknown/unverified status explicitly rather than presenting unsupported output as accepted fact. Wider context may be necessary to resolve pronouns or identify forged authorship.

Paragraph ranges primarily improve inspection. Precise evidence and verification target answer correctness; reduced answer-time reading is a hypothesis to measure, not a promised speedup. Move validation to indexing where possible without denying answering tools access to context.

## Handoff context and implementation instructions

### Single-call extraction and validation

Use one extraction model call per six-passage window, apart from bounded retries for failed or incomplete responses. That call produces atomic claims, attribution, uncertainty, resolved or unresolved references, and exact supporting quotations. Do not add a separate model verifier or model adjudication stage. Code validates schema, source IDs, quotations and offsets; passing these checks establishes source integrity, not semantic correctness or independent verification. Claims may enter the accepted index after structural/source validation without individual human review, but preserve their extraction-assessed support and uncertainty and mark manual review as unreviewed unless actually performed. Uncertain claims remain visibly uncertain. Retain invalid records for inspection and exclude invalid citations from accepted evidence.

Evaluate interpretation quality against the manually reviewed frozen sample, including missed supported assertions and mandatory adversarial cases. Improve the shared prompt/schema or select a better extraction model when quality fails; retain separate claims when equivalence is uncertain rather than introducing another model call.

### Two-phase implementation and model comparison

Prepare the redesigned pipeline first, including the replacement extraction prompt, versioned schema, evidence/identity handling, card views, answering tools and visualization, plus independent model configuration and index selection. The current extraction prompt does not satisfy this plan and must be replaced for new builds. Use the same reviewed prompt/schema and implementation for gemma4:26b, qwen3.6:35b, qwen3:8b, and qwen4:35b-a3b.

Phase 1 permits code/prompt preparation and offline fixture/mocked tests only. At its completion, present the effective prompt, schema/examples, code diff, configuration, test results, proposed commands and budget sheet for the user's review. Stop before real inference, sample indexing, baseline pipeline evaluations or full re-indexing. Phase 2 requires explicit user authorization after this review and includes sample checks, separate builds and sequential pipeline evaluations while retaining the current index.

The concrete artifact-selection, isolation, retry/resume, comparison and budget decisions are in `docs/entity-cards/model-comparison/README.md`; its `matrix.json` records the four variants and phase gate. Legacy-versus-redesigned results include schema/prompt effects; comparisons among the four new indexes use one frozen contract. This phase agreement supersedes any earlier model-comparison default to the existing prompt.

### Objective and current evidence

This plan is for improving entity cards and their use by the answering pipeline: prioritize correctness with minimum measured serving latency. Read this entire plan and `docs/entity-cards/berger-investigation.md` before implementation. Later decisions in this plan supersede earlier provisional statements. The user has approved planning changes and intends indexing after planning is complete; do not treat this handoff document itself as an instruction to launch a corpus-wide indexing run before completing the remaining design and sample checks.

The motivating card is Erika Berger at localhost:8765/entity-cards. Its ownership claim is attached to six passages in book three, chapter 14. Their paragraph ranges are 125–132, 133, 134, 135–137, 138–140, and 141–144. The last passage supports the 30-percent claim; the full window is extraction context. The stored final passage was compared against EPUB paragraphs 141–144 and matched. First-name address and forged emails were incorrectly extracted as nickname/false-identity mentions and merged into Erika's person types. Do not fix this merely by hiding labels.

These findings were observed against persisted snapshot `millennium_books_6ceed065d4141e932cac_entities_068793a427c6.json`; revalidate the active snapshot and source before relying on it. Index identity and answering pipeline version are separate. No application implementation or rebuild has been performed as part of this planning work.

### Repository starting points

- `app/indexing/entities.py`: extraction, six-passage windows, extraction cache, entity/name merging, card snapshot identity and output.
- `app/prompt_templates.py` and corpus profile overrides: effective entity extraction instructions; preserve the attribution requirements in the actual effective prompt, not only this plan.
- `app/indexing/passages.py`: EPUB extraction, splitting/merging, paragraph/part boundaries and immutable source identity.
- `app/indexing/scenes.py`: ordered passage/window construction.
- `app/retrieval/entities.py` and `app/agent/tools/entities.py`: answering-time card lookup, ranking and provenance; eliminate divergent text-based source reconstruction.
- `frontends/index-visualization/server.py` and `static/entity-cards.js`: card API, source references, claim rendering, reader navigation.
- `pipelines.md`, pipeline/config resolution and index manifests: verify the target pipeline and compatible index/cache identities before changing or building artifacts.

Inspect current repository instructions and tests first. Run repository commands from its root. For one-off experiment app containers, use the Git executable bind mount and Git safe-directory environment variables mandated by AGENTS.md; leave the live app container untouched. Any pipeline diagram must visibly identify its represented catalog version. Keep the visualization home page limited to navigation links.

### Complete these design details before a full build

Produce a concrete, versioned schema and examples for relationship claims, direct properties, allegations, impersonation, conflicting values, and unknown referents. Define field types, allowed values, validation rules and null semantics. Include stable entity/relationship/claim/evidence IDs; configured topics; property/value/unit or relationship target; time and its uncertainty; modality/negation; asserting party and presentation mode; apparent versus established authorship where relevant; support spans; extraction context; and extraction provenance. Preserve raw output separately from accepted records.

The existing JSON example is illustrative and incomplete; update it to the final schema. IDs should be assigned/managed deterministically by code where appropriate rather than trusting model-generated global identities. Preserve references when labels change; explicitly handle equivalence merges and identity corrections.

Fix branch configurations for non-person types before enabling them, retaining Other for unmatched claims. Do not allow the model to invent branches. For ambiguous names, retain an unresolved mention/reference instead of guessing an entity or merging globally by name frequency. Define how later resolution updates links without losing evidence. These are remaining implementation design details, not authorization to expand the agreed scope.

### Suggested implementation sequence

1. Capture a manually reviewed baseline sample and current API/tool behavior, including the Erika cases and held-out entities.
2. Define the schema, configured taxonomy, stable identity policy and evidence contract; update extraction examples and the effective prompt. Repeat the critical attribution check in that prompt as required above.
3. Add structured extraction with source-labeled input and bounded output handling. Preserve all input context IDs separately. Detect malformed/truncated responses; retry or mark incomplete rather than silently accepting partial output as complete.
4. Add deterministic schema/source/quotation/offset validation. Assess support and attribution within the extraction call; preserve multi-passage support, pronoun context, uncertainty and unresolved references. Keep validation status separate from model-assessed support and manual review status. Retain malformed records and invalid citations for inspection, excluding them from accepted evidence.
5. Resolve identities conservatively; distinguish entity class, name usage and impersonation. Normalize claims, generate bounded deduplication candidates and merge only equivalent qualified assertions. Keep contradictions and attribution intact.
6. Persist direct provenance and precompute topic/relationship views. Build relationship parents only when supported children entail them; parents based solely on allegations retain visible attribution. Direct properties need no artificial relationship parent.
7. Update answering tools and visualization together to consume the same records, evidence/context distinction and verification status. Render paragraph ranges and open supporting evidence first. Keep context expansion available and allegation labels visible within the relevant branch.
8. Version caches/manifests/snapshots for schema, prompt, model, source content and merge/validation changes. Build an isolated sample, review the results, and only then proceed toward full indexing. Retain the prior index until the replacement passes checks.

### Acceptance and verification

Use meaningful regression tests for behavior and manually reviewed extraction fixtures. Mandatory cases include: contiguous merged paragraph ranges; ownership evidence in the final window member; support spanning passages; pronoun resolution; equivalent 30-percent claims accumulating sources; a distinct 25-percent claim; employer/time differences; age/language direct properties; fixed Other fallback; first-name address versus nickname; ambiguous names; forged sender identity; and allegations retaining speaker, modality and visible qualification through merging and parent display.

Require valid source links and exact quotation/offset matches for accepted evidence; assess entailment and attribution in the extraction call and evaluate interpretation quality through manual sample review. Do not claim that matching text proves correctness. Mandatory adversarial cases must not produce false merges, invented identities, unsupported parent relationships, or allegations promoted to facts. Review extraction coverage so stricter validation does not silently discard supported claims.

Measure cold/warm card/tool p50 and p95 latency, end-to-end answer latency and quality, model/tool calls, tokens, build duration, cache reuse, storage, and extraction/validation failure rates on the same corpus/model/hardware/query sample. Precomputed card views must require zero additional model calls at serving time. Establish baseline-dependent numerical gates before full rollout; do not invent speedup claims or universal thresholds.

At handoff completion, report changed files, schema/index versions, tests and sample commands/results, manual review findings, measured tradeoffs, unresolved issues, and whether a full indexing run was started or completed. Distinguish planning completion, implementation completion, sample acceptance and full-index readiness.
