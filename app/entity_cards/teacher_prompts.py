"""Corpus-agnostic teacher extraction prompts. No corpus-specific wording."""
from __future__ import annotations

from app.entity_cards.contract import CLASSES

PASS1_CLASS_LIMITS: dict[str, int] = {
    "person": 40,
    "organization": 15,
    "place": 15,
    "event": 15,
    "object": 10,
    "publication": 8,
    "unknown": 5,
}

PASS1_USER_PROMPT = """Extract a global canonical entity roster for one entity class using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{
  "entity_class": "person|organization|place|object|event|publication|unknown",
  "entities": [
    {
      "canonical_name": "string",
      "entity_class": "person|organization|place|object|event|publication|unknown",
      "aliases": ["string"],
      "disambiguation": "string",
      "documents": ["document title"]
    }
  ]
}
Rules:
- Include at most {max_entities} entities for the requested class, ordered from most central to least central.
- Prioritize: (1) the most frequently mentioned and plot-central entities, (2) any entity that has nicknames, aliases, titles, code names, or alternate identities (including official vs informal names), and (3) entities whose names collide with another distinct entity.
- Omit minor one-off background mentions that have no aliases, name collisions, or recurring plot role (downstream keyword/passage search handles those).
- Resolve nicknames, titles, and alternate identities to one canonical name.
- Keep distinct referents separate when names collide; explain the distinction in disambiguation.
- List every document title in which the entity appears.
- Do not infer or invent unsupported entities; omit uncertain names.
- entity_class on every row MUST equal the requested class.

Requested class: {entity_class}
"""

PASS2_USER_PROMPT = """Extract a complete, grounded entity card for the target entity below using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{
  "canonical_name": "string",
  "entity_class": "person|organization|place|object|event|publication|unknown",
  "aliases": [{"name": "string", "context": "string", "quote": "exact short verbatim quote"}],
  "claims": [
    {"topic": "Identity|Skills|Work|Relationships|Places|Possessions|Events|Other",
     "fact": "concise factual statement",
     "epistemic_status": "verified_fact|false_premise_disproven|dismissed_truth_confirmed|alleged_unverified",
     "held_by": "who believed/claimed it if not ground truth (empty string if verified_fact)",
     "resolution": "what proved it false or confirmed it true (empty string if none)",
     "document": "document title",
     "quote": "exact 3-40 word verbatim quote from the corpus",
     "resolution_quote": "optional exact 3-40 word verbatim quote establishing the reversal"}
  ],
  "relationships": [
    {"target": "canonical name of other entity",
     "relation": "short relation label",
     "qualification": "brief context/timeframe",
     "document": "document title",
     "quote": "exact 3-40 word verbatim quote from the corpus"}
  ]
}
Rules:
- Include facts and aliases across ALL documents in the corpus, resolving nicknames, titles, and alternate identities to this entity.
- Keep the card concise: at most 10 distinct aliases, at most 25 highest-value claims, and at most 15 key relationships.
- Do not emit redundant variations of the same fact. Cover core traits, work, places, and events, and include ALL major epistemic reversals or false premises.
- Distinguish established ground truth from in-universe false premises, cover stories, or dismissed truths that are later reversed; label `epistemic_status` accurately so small downstream models never confuse an early false belief with final ground truth.
- Every quote MUST be copied character-for-character from the corpus, preserving exact spelling, wording, and punctuation.
- Every alias and relationship quote MUST be an exact contiguous phrase copied directly from the corpus (never a summary or paraphrase), and every alias quote must literally contain that alias as written in the corpus.
- Never paraphrase, condense, or invent dialogue. Never use a bare document title as an alias quote.
- If an exact verbatim quote cannot be recalled, omit that alias, claim, or relationship.
- Do not infer or invent unsupported facts; omit uncertain claims.
- ENTITY ANCHORING (critical): Every `fact`, `qualification`, and `target` that names a specific person, place, organization, or event MUST have that name (or a clear alias) literally appear in the supporting `quote` OR in the sentence immediately surrounding the quote in the corpus. Do NOT attribute a fact to a named entity when the quote only uses pronouns (he/she/they/it) or refers to a different character.
- NO PRONOUN-ONLY ATTRIBUTION: Do NOT use a quote that consists primarily of first-person pronouns (I, my, me) or third-person pronouns (he, she, they) to support a claim about a named entity unless the quote also contains that entity's name or a unique identifying alias. If the quote is dialogue spoken by a character, the speaker must be identifiable as the target entity from the quote text itself or its immediate context.
- NO CROSS-ENTITY BLEED: When multiple entities share similar roles (e.g., multiple parents, multiple siblings, multiple victims), verify that the quote's context unambiguously refers to the target entity. If a quote could plausibly belong to a different entity with the same role, omit it or choose a quote that explicitly names the target entity.
- DOCUMENT MATCHING: The `document` field MUST be the title of the document from which the quote was actually taken. Verify the quote appears in that document before assigning it.

Target entity: {canonical_name} ({entity_class})
Known aliases from roster: {aliases}
"""

EPISTEMIC_STATUSES = (
    "verified_fact",
    "false_premise_disproven",
    "dismissed_truth_confirmed",
    "alleged_unverified",
)
CLAIM_TOPICS = (
    "Identity",
    "Skills",
    "Work",
    "Relationships",
    "Places",
    "Possessions",
    "Events",
    "Other",
    "People",
    "Ownership",
    "Publications",
    "Locations",
    "Organizations",
    "Participants",
    "Time",
)


def pass1_user_prompt(entity_class: str) -> str:
    if entity_class not in CLASSES:
        raise ValueError(f"unknown entity class: {entity_class}")
    max_entities = PASS1_CLASS_LIMITS[entity_class]
    return (
        PASS1_USER_PROMPT.replace("{entity_class}", entity_class)
        .replace("{max_entities}", str(max_entities))
    )


def pass2_user_prompt(canonical_name: str, entity_class: str, aliases) -> str:
    if entity_class not in CLASSES:
        raise ValueError(f"unknown entity class: {entity_class}")
    name = str(canonical_name).strip()
    if not name:
        raise ValueError("canonical_name must not be empty")
    if isinstance(aliases, str):
        alias_text = aliases
    else:
        alias_text = ", ".join(str(item).strip() for item in (aliases or []) if str(item).strip()) or "(none)"
    return (
        PASS2_USER_PROMPT.replace("{canonical_name}", name)
        .replace("{entity_class}", entity_class)
        .replace("{aliases}", alias_text)
    )


def retry_user_prompt(
    error: str,
    *,
    canonical_name: str | None = None,
    entity_class: str | None = None,
    disambiguation: str | None = None,
    instruction: str | None = None,
) -> str:
    text = (
        "The previous reply failed JSON validation: "
        + str(error)[:400]
        + ". Return the complete JSON object again and nothing else."
    )
    name = str(canonical_name or "").strip()
    requested_class = str(entity_class or "").strip()
    if name or requested_class:
        text += " Keep canonical_name and entity_class exactly as requested"
        if name:
            text += f" for {name}"
        if requested_class:
            text += f" ({requested_class})"
        text += ". Do not switch to a colliding entity of another class."
        text += (
            " Every fact, qualification, and relationship target that names a specific entity must have that name"
            " (or a clear alias) literally appear in the supporting quote or its immediate surrounding context."
            " Do not use pronoun-only quotes (I/my/he/she/they) to attribute facts to a named entity."
        )
    hint = str(disambiguation or "").strip()
    if hint:
        text += " Use this disambiguation to keep colliding names separate: " + hint
    extra = str(instruction or "").strip()
    if extra:
        text += " " + extra
    return text
