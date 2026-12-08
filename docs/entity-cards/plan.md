# Entity card plan

## Goal and status

Improve entity-card correctness and their usefulness to the answering pipeline, with low measured serving latency.

Phase 1 implementation is [submitted for review](phase-1-review.md). Real inference, sample indexing and full builds still require explicit Phase 2 authorization. This document does not authorize a run.

## Core model

| Level | Purpose |
|---|---|
| Entity | A distinguishable person, organization, place, significant object, publication or event |
| Topic | A configured view over an entity's information |
| Relationship | A connection between entities, grouping its specific claims |
| Claim | An atomic property or relationship assertion, with qualifications |
| Evidence | Exact source text supporting the claim, distinct from surrounding context |

Create cards for referents that need recognition across mentions or connections to other entities, not every phrase. Work is a topic, shareholder is a role, and an ownership percentage is a claim—not a separate entity.

Direct properties such as age or language ability need no invented target or relationship parent.

### Topics

Person branches are:

- **Identity:** names, aliases, nicknames and narrowly biographical information.
- **Skills:** supported language, technical and practical abilities; professional roles belong in Work.
- **Work:** employment, professional roles and business ownership.
- **Relationships:** family, partners, friendships and affiliations.
- **Places:** residences and meaningful location connections.
- **Possessions:** belongings and assets.
- **Events:** participation in significant incidents.
- **Other:** claims that do not fit a configured branch.

Configure branches for each non-person class before enabling it. The model must not invent or expand the taxonomy. Keep unmatched claims under Other and omit empty branches. Topics are views: a relationship can appear in more than one topic without duplicate storage.

### Identity and names

Keep entity class separate from name usage. Given names, surnames, aliases and nicknames describe a referent; they are not entity types. First-name address does not establish an adopted alias. Impersonation connects an actor to a victim; it is not an alias adopted by the victim.

Names alone do not establish identity. Preserve ambiguous referents as unresolved references instead of guessing or merging by global name frequency. Distinguish an organization from a publication with the same name.

Define how supported mentions of the same entity join across extraction windows before a full build. Source-anchored mentions alone do not provide cross-window identity. Later resolutions and identity corrections must update links without losing evidence.

## Claims and attribution

Define a versioned schema with field types, allowed values and explicit null semantics. Claims carry subject, property/value/unit or relationship/target, time and its uncertainty, modality, negation, attribution, support spans and extraction provenance. Unknown values must not become invented facts.

Preserve who asserts a claim and whether it appears as narration, dialogue, belief, allegation or document contents. Unknown attribution stays unknown. Distinguish apparent from established authorship: forged messages signed Erika do not establish that Erika wrote them or adopted a false identity.

Attribution must survive extraction, merging, relationship grouping and display. Show allegations in their relevant topics, visibly qualified with the asserting party or an unattributed label—not in a separate Allegations section. Labels must remain visible on allegation-only relationship parents.

Group relationship claims by resolved subject, relationship and object. Create a parent only when a supported child entails it: ownership supports shareholder status; employment alone does not. Speculative, negative or unresolved claims must not establish positive parents.

Merge claims only when their meaning and qualifications agree, including value, unit, time, modality, negation and attribution. Similar wording alone is insufficient. Accumulate evidence for equivalent claims; retain contradictions, different temporal scopes and uncertain equivalences separately. A relationship parent groups claims, not a reconciled “best” fact.

## Extraction and evidence

Use one extraction call per window, initially six passages, with bounded retries for failed or incomplete output. The same call assesses support for each complete claim, including referents and attribution. Put the attribution check in the effective prompt and require it for every claim. Do not add a separate model verifier or adjudication call.

Code validates structure, source IDs, exact quotations and offsets against immutable source text. These checks establish source integrity, not semantic correctness. Keep source-validation status, extraction-assessed support and human-review status separate. Preserve uncertainty visibly and mark output unreviewed unless a human actually reviewed it.

Store claim-specific support separately from full extraction-window membership. Support may span passages; referent resolution may need additional context. Retain raw output and invalid records for inspection, exclude invalid citations from accepted evidence, and never treat malformed or truncated output as empty success. Uncertain claims may enter the accepted index with valid support and visible qualifications; unsupported claims must not appear as accepted facts.

Persist stable, code-managed IDs and direct source links for entities, relationships, claims and evidence. Keep IDs independent of display labels and topics; do not reconstruct provenance by matching claim text later.

## Card views and answering

Precompute topic and relationship views during indexing. Opening a card must require no additional model call. Answering tools and visualization must consume the same records, qualifications and evidence/context distinction.

Open actual supporting evidence first and offer context expansion separately. Preserve and display existing paragraph ranges and split-part boundaries accurately; a merged passage must not be presented as a single paragraph.

## Implementation and rollout

1. Finalize the schema, effective prompt, taxonomy, cross-window identity policy and evidence contract.
2. Implement bounded extraction and deterministic validation, retaining raw and rejected output.
3. Resolve identities conservatively, merge equivalent qualified claims and precompute views.
4. Update answering tools and visualization together, with regression tests.
5. After Phase 2 approval, inspect an isolated, manually reviewed sample against the existing baseline before considering a full build.

Book indexing order is fixed by the corpus inventory: *The Girl Who Kicked the Hornet's Nest* → *The Girl Who Played with Fire* → *The Girl with the Dragon Tattoo* (3 → 2 → 1), windows 1–372, 373–695 and 696–972.

Version schema, prompt, model, source content, merge/validation logic and index/cache identities so incompatible records cannot be silently reused. Retain the existing index until the replacement passes review. Model comparisons must use the same frozen prompt/schema and implementation across variants.

## Acceptance

Regression tests and the reviewed sample must cover:

- Correct paragraph ranges, support in the final window member, multi-passage evidence and pronoun context.
- Equivalent ownership claims accumulating sources while different percentages, times or employers remain distinct.
- Age/language direct properties, fixed Other fallback and non-person branch configurations.
- First-name usage versus adopted aliases, ambiguous names, cross-window identity and forged sender identities.
- Allegations retaining speaker, modality and visible qualification through merging and parent display.

Require valid source links and exact quotation/offset matches. Review semantic correctness and missed supported assertions, not just accepted output. Adversarial cases must not produce false merges, invented identities, unsupported parents or allegations promoted to facts.

Measure entity/type and evidence accuracy, false merges and missed duplicates, attribution preservation and answer quality against a manually reviewed baseline. Measure cold/warm card/tool p50 and p95 latency, end-to-end answer latency, model/tool calls, tokens, build duration, cache reuse, storage and extraction/validation failures on the same corpus, models, hardware and query sample. Set baseline-dependent acceptance thresholds before full rollout; do not assume a speedup.
