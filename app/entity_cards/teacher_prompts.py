"""Corpus-agnostic teacher extraction prompts. No corpus-specific wording."""
from __future__ import annotations

from app.entity_cards.contract import CLASSES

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
- Include every distinct named entity of the requested class that appears in the corpus.
- Resolve nicknames, titles, and alternate identities to one canonical name.
- Keep distinct referents separate when names collide; explain the distinction in disambiguation.
- List every document title in which the entity appears.
- Do not infer or invent unsupported entities; omit uncertain names.
- entity_class on every row MUST equal the requested class.

Requested class: {entity_class}
"""

# Byte-for-byte the Stage 2 Pass-2 template from the teacher-generated plan.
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
     "quote": "exact 8-25 word verbatim quote from the corpus",
     "resolution_quote": "optional exact 8-25 word verbatim quote establishing the reversal"}
  ],
  "relationships": [
    {"target": "canonical name of other entity",
     "relation": "short relation label",
     "qualification": "brief context/timeframe",
     "document": "document title",
     "quote": "exact 8-25 word verbatim quote from the corpus"}
  ]
}
Rules:
- Include facts and aliases across ALL documents in the corpus, resolving nicknames, titles, and alternate identities to this entity.
- Distinguish established ground truth from in-universe false premises, cover stories, or dismissed truths that are later reversed; label `epistemic_status` accurately so small downstream models never confuse an early false belief with final ground truth.
- Every quote MUST appear verbatim in the corpus so it can be matched to a passage ID.
- Do not infer or invent unsupported facts; omit uncertain claims.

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
    return PASS1_USER_PROMPT.replace("{entity_class}", entity_class)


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


def retry_user_prompt(error: str) -> str:
    return (
        "The previous reply failed JSON validation: "
        + str(error)[:400]
        + ". Return the complete JSON object again and nothing else."
    )
