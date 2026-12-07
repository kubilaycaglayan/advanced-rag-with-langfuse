# Erika Berger investigation

## Decomposition

Investigate separately: source completeness; evidence localization; topic navigation versus claim identity; entity identity versus name usage. For each, compare observed behavior, implementation, and external practice. No pipeline changes are requested yet.

## Verified observations

Read-only requests to localhost:8765 on 2026-12-07 confirm the linked six passages cover paragraph ranges **125–132, 133, 134, 135–137, 138–140, 141–144**, consecutively in chapter 14 of book three. Their previous/next links agree. Thus paragraphs 136–137 and 139–140 are present inside merged passages. This verifies stored coverage, not an independent EPUB transcription audit.

The last passage contains the 30-percent ownership statement and the board/chairmanship/SMP context. The claim is a paraphrase with a resolved pronoun. The selected first passage is extraction context rather than the supporting passage.

Implementation: app/indexing/passages.py `_merge` stores paragraph and paragraph_end. Visualization server `references` exports only paragraph; frontend `location` labels that start as Paragraph. Indexing entities uses ENTITY_WINDOW=6 and stride=6 within a section. `_extract` concatenates passage texts without passage identifiers. `merge_entities` assigns every window member to every mention. No supporting-span localization exists.

The live card types are person, false identity, nickname. Cache records explain the contamination:

- Erika / nickname / Erika Berger: first-name conversational address.
- Erika / false identity / Berger: “Berger asked to be called Erika.”
- Erika / false identity / Erika Berger: harassing emails signed Erika.

`merge_entities` groups identical normalized names regardless of type. Person mentions make the Erika group eligible for first-name resolution; all its other mention types then join the full-name card. Types are accumulated and the three most common displayed. Relations whose canonical endpoints coincide are discarded, losing the very relationship that would explain name usage. This is more than a cosmetic label problem.

The email source begins with apparent sender erika.berger@smpost.se and signatures Erika. This supports apparent identity usage, not an inference that Erika adopted a false identity. The record's ownership direction needs scrutiny against the full window.

Facts are deduplicated by exact string only, with no topic hierarchy, structured predicates, temporal qualifiers, or semantic equivalence check. Visualization reconstructs sources by exact fact text from cache, with a member-subset check; retrieval `fact_sources` instead keeps only the first case-folded text match. Provenance reconstruction differs between readers.

## External guidance and proposed direction

[Wikidata statements](https://www.wikidata.org/wiki/Help:Statements) distinguish property/value, qualifiers, and references; [qualifiers](https://www.wikidata.org/wiki/Help:Qualifier) preserve scope such as time. [QuickStatements](https://www.wikidata.org/wiki/Help:QuickStatements) documents appending references to matching statements. These support merging equivalent statements while preserving distinct role, employer, percentage, and time. A Work branch should group claims, not collapse all employment history into one statement.

[W3C PROV-O](https://www.w3.org/TR/prov-o/) provides a provenance vocabulary. Applying the principle here means preserving extraction activity and source identity alongside a claim, instead of rebuilding source links from text equality. These sources establish modeling patterns; they do not establish latency improvements for this repository.

Recommended order: expose paragraph ranges; distinguish extraction context from evidence; store stable claim IDs and explicit source spans; separate person type from name-use relations; then add Work topic grouping and conservative equivalence merging. Perform extraction, validation, and equivalence processing at indexing time; serve precomputed cards at query time. Use deterministic normalized structured keys first, and reserve model adjudication for ambiguous candidates. Similarity alone must not merge conflicting percentages, employers, temporal scopes, or assertions by different speakers.

## Remaining verification

Inspect all offending source-window texts and current pipeline catalog/config identity; compare the EPUB paragraphs independently; complete online research on evidence localization and latency tradeoffs; define measurable evaluation gates. Recommendations above are provisional, not benchmark results.

## Completed follow-up checks

The EPUB's chapter-14 paragraphs 141–144, independently read from the ZIP/HTML, concatenate exactly to the final stored passage. The six stored ranges are contiguous; the visible numbering is not evidence of omitted paragraphs. Paragraph numbers are extraction counters within an EPUB section, not printed page numbers.

All three anomalous name-use extraction windows were read through the passage API. The first has conversational first-name address. The second explicitly says “Call me Erika.” Neither establishes a nickname or deceptive identity. The third contains both the apparent sender/signatures and Berger's explanation that the sender address can be faked. Therefore that window already supplies the distinction the extraction missed: impersonation of Berger versus an alias adopted by Berger. This is an extraction error amplified by merging, not missing contextual input.

The catalog's released v2.19 agent exposes entity_card and read_passage among its tools. The visualization reads a specific persisted card snapshot (default collection millennium_books_6ceed065d4141e932cac, cards suffix 068793a427c6). Its content must not be attributed to whichever answering pipeline is newest: answering configuration and persisted index identity are separate. The runtime API and current source were both inspected; no indexing experiment or rebuild was run.

## Three-part answers and priorities

1. **Missing paragraphs?** The question is about completeness. Implementation merges consecutive paragraphs and drops end ranges from references. Use visible ranges and retain original paragraph boundaries. No model call is required. The primary remedy is honest source presentation; a provenance model such as PROV supports retaining source identity rather than presenting a chunk as one paragraph.
2. **Fact at the end?** The question is about evidence precision. Implementation attaches all six input passages and opens the first selected member. Label that set extraction context; store supporting passage IDs plus exact quotations/offsets separately, open the earliest actual support, and allow surrounding context expansion. Support may span passages: do not force a single citation. Validate offsets against immutable source text. [ALCE](https://aclanthology.org/2023.emnlp-main.398/) evaluates correctness and citation quality separately, a useful basis for measuring this change.
3. **Several work claims?** The question combines organization and equivalence. Implementation has neither topics nor structured claim equivalence. Add Work as a view over role, employment, ownership, and board claims. Represent subject, predicate, object/value, organization, time, modality, and attribution; attach many evidence records to one equivalent claim. “Owns 30 percent,” “works at SMP,” and “chair until August” remain distinct. Split compound extraction before deduplicating. Wikidata's property/value/qualifier/reference model is the closest researched pattern here. Keep conflicting claims with their sources rather than picking the most common phrasing.
4. **Identity tags?** The question concerns ontology and trust. These are entity types, accumulated from model mentions. Separate entity class (person) from mention form (given name, surname, nickname), adopted alias, and impersonation relationship. Preserve the raw extraction and reject unsupported interpretations from the accepted view. Do not merely hide the two labels: the wrong relation and facts also require correction. Name matching should use context and ambiguity checks; the existing 70-percent global name-frequency rule does not establish identity on its own.

## Correctness with minimum latency

The preferred design is a precise evidence index plus precomputed card projections. Extract structured claims and support IDs in the existing index-time call, validate quotations deterministically, normalize and hash fully scoped claims, then append evidence on exact semantic-key matches. Use embeddings only to nominate potential paraphrase pairs within compatible subjects/predicates; adjudicate uncertain pairs offline and cache decisions. Retain separate claims when equivalence is uncertain. Bound candidate sets; avoid comparing every claim with every other claim.

[Microsoft GraphRAG output documentation](https://github.com/microsoft/graphrag/blob/main/docs/index/outputs.md) retains text-unit links and aggregated descriptions. Aggregation is useful for browsing, but should not replace claim-level evidence. [Anthropic's contextual retrieval research](https://www.anthropic.com/research/contextual-retrieval) motivates retaining context around chunks for retrieval. It does not imply that every contextual chunk supports every extracted claim. These are complementary requirements: wide context for interpretation, narrow verified evidence for display.

This recommendation adds indexing work and storage to avoid a query-time model call for grouping, evidence localization, or deduplication. It is a design hypothesis, not a measured speedup. A larger structured output may increase extraction time or truncation risk (the current extraction caps generation at 1500 tokens); measure parse failures and missed claims before rollout. Shrinking the six-passage window alone may lose pronoun resolution and will not fix type confusion.

## Evaluation and rollout

First make range/context labeling accurate without rebuilding. Then introduce a versioned extraction schema and evidence-preserving card format, with cache keys covering source content, prompt, model, schema and validation/merge version. Do not silently mix old and new records. Rebuild an isolated sample before corpus-wide work; keep the existing index available.

Use a manually reviewed set spanning repeated work paraphrases, different employers/times, ownership percentages, pronouns, name ambiguity, impersonation, and claims crossing chunk boundaries. Include Erika's example as a mandatory case, plus held-out entities. Measure:

- Evidence validity: IDs/offsets resolve and quoted text matches exactly; all accepted claims have support or an explicit unverified status.
- Citation correctness/completeness: human review of whether evidence entails each atomic claim and whether all parts are supported.
- Merge precision/recall: false merges and missed duplicates against annotated pairs; prioritize avoiding false merges.
- Entity resolution and type accuracy, including keeping impersonation separate from the victim's person type.
- Retrieval/answer quality on entity questions and conflicts, not only card appearance.
- Cold/warm card API p50/p95 latency, end-to-end answer p50/p95, tool/model calls, input tokens, index build time, cache reuse, storage and extraction failure/truncation rate.

Compare the same corpus, model, hardware and query set. Require all deterministic provenance checks to pass and no false merges on the mandatory adversarial cases; choose broader numerical quality/latency thresholds after measuring the baseline. Serving grouped cards should add zero model calls. Report tradeoffs rather than claiming a universal optimum.

This completes the investigation scope. No application behavior, index, or live container was modified; the deliverables are the verbatim prompt and this analysis.
