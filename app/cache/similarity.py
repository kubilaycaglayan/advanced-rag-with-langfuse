"""Corpus-agnostic tiered query canonicalization, structural guards, and similarity verification."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
import logging
import os
import re
import threading
from typing import Any, Callable, Iterable
import unicodedata

import numpy as np

logger = logging.getLogger(__name__)

SIGNATURE_VERSION = 1
VALID_MODES = frozenset({"off", "phase1", "phase2a", "phase2b_shadow", "phase2b"})
DEFAULT_SEMANTIC_MODE = "phase2a"
DEFAULT_SLOT_COS_THRESHOLD = 0.90
DEFAULT_NLI_CANDIDATE_THRESHOLD = 0.72
DEFAULT_NLI_ENTAILMENT_THRESHOLD = 0.70
DEFAULT_NLI_MODEL = "cross-encoder/nli-deberta-v3-xsmall"

# Corpus-agnostic English linguistic tables (zero corpus-specific words).
_POLITE_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
    r"(?:tell\s+me|explain(?:\s+to\s+me)?|let\s+me\s+know)\s+",
    re.I,
)
_HONORIFICS = frozenset({
    "dr", "doctor", "mr", "mrs", "ms", "miss", "prof", "professor",
    "sir", "herr", "capt", "captain", "detective", "inspector", "advokat",
})
_NEGATION_WORDS = frozenset({
    "not", "never", "no", "none", "without", "unable",
    "cannot", "cant", "neither", "nor", "nt",
})
_CONTRACTION_NEG_RE = re.compile(
    r"\b(?:don|doesn|didn|isn|aren|wasn|weren|won|wouldn|couldn|shouldn|can|hasn|haven|hadn)['’]t\b",
    re.I,
)
_RELATION_ROLES = frozenset({
    "mother", "father", "mom", "dad", "sister", "brother", "twin", "wife", "husband",
    "daughter", "son", "uncle", "aunt", "cousin", "grandfather", "grandmother",
    "grandniece", "grandnephew", "niece", "nephew", "guardian", "lawyer", "boss",
    "partner", "lover", "friend", "enemy", "killer", "murderer", "victim",
})
_ROLE_SYNONYM_MAP = {"mom": "mother", "dad": "father", "murderer": "killer"}
_COMMON_STOPWORDS = frozenset(
    "a an the of to in on and or is was were be been being are did does do how what who whom whose why when where which "
    "that this these those with for by at from as into about after before between under over during through against "
    "her his she he it its their they them him my your our we you i me us "
    "has have had will would could should can may might must shall "
    "first second third last next other another same different many much some any all most more less very really "
    "book books story novel novels chapter part end start beginning name names called known "
    "people person man woman girl boy family house home room place country city town".split()
)

# Unicode-friendly Latin name-pair and lowercase word patterns (corpus-agnostic).
_NAME_PAIR_RE = re.compile(
    r"\b([A-Z\u00C0-\u00D6\u00D8-\u00DE][a-zA-Z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u00FF-]{2,})"
    r"\s+([A-Z\u00C0-\u00D6\u00D8-\u00DE][a-zA-Z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u00FF-]{2,})\b"
)
_LOWER_WORD_RE = re.compile(
    r"(?<=[a-z\u00DF-\u00F6\u00F8-\u00FF,;:\s])\b([a-z\u00DF-\u00F6\u00F8-\u00FF]{4,})\b"
)
_ALPHA_TOKEN_RE = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
_ENTITY_SLOT_RE = re.compile(r"\bperson\d+\b")
_PASSIVE_WHO_AUX_RE = re.compile(
    r"^who\s+(?:is|was|are|were|got|gets|(?:has|have|had)\s+been)\b"
)
_ORDINAL_TOKEN_RE = re.compile(
    r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|final|\d+(?:st|nd|rd|th))\b"
)
_ORDINAL_NORM_MAP = {
    "1st": "first",
    "2nd": "second",
    "3rd": "third",
    "4th": "fourth",
    "5th": "fifth",
    "6th": "sixth",
    "7th": "seventh",
    "8th": "eighth",
    "9th": "ninth",
    "10th": "tenth",
}

_LEXICON_LOCK = threading.Lock()
_LEXICON_CACHE: dict[tuple[str, str, str, str], CorpusLexicon] = {}
_LEXICON_CACHE_MAX = 16

_NLI_LOCK = threading.Lock()


def _parse_float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        logger.warning("Invalid %s=%r; using default %.3f", name, raw, default)
        return default


def semantic_mode() -> str:
    raw = os.getenv("ANSWER_CACHE_SEMANTIC_MODE", DEFAULT_SEMANTIC_MODE).strip().lower()
    if not raw:
        return DEFAULT_SEMANTIC_MODE
    if raw not in VALID_MODES:
        logger.warning("Invalid ANSWER_CACHE_SEMANTIC_MODE=%r; disabling semantic cache", raw)
        return "off"
    return raw


def slot_cos_threshold() -> float:
    return _parse_float_env("ANSWER_CACHE_SLOT_THRESHOLD", DEFAULT_SLOT_COS_THRESHOLD)


def nli_candidate_threshold() -> float:
    return _parse_float_env("ANSWER_CACHE_NLI_CANDIDATE_THRESHOLD", DEFAULT_NLI_CANDIDATE_THRESHOLD)


def nli_threshold() -> float:
    return _parse_float_env("ANSWER_CACHE_NLI_THRESHOLD", DEFAULT_NLI_ENTAILMENT_THRESHOLD)


@dataclass(frozen=True)
class CorpusLexicon:
    alias_map: dict[str, str]
    multi_pat: re.Pattern[str] | None
    single_aliases: tuple[str, ...]
    lowercase_vocab: frozenset[str]


EMPTY_LEXICON = CorpusLexicon(
    alias_map={},
    multi_pat=None,
    single_aliases=(),
    lowercase_vocab=_COMMON_STOPWORDS,
)


def build_lexicon(
    *,
    entities: Iterable[dict[str, Any]],
    texts: Iterable[str] = (),
    name_pair_stats: dict[str, tuple[str, int, int]] | None = None,
    min_pair_count: int = 15,
    min_pair_share: float = 0.70,
) -> CorpusLexicon:
    """Build a corpus-agnostic entity alias & lowercase-vocabulary lexicon."""
    by_word: dict[str, Counter[str]] = defaultdict(Counter)
    lower_counts: Counter[str] = Counter()
    for text in texts:
        if not text:
            continue
        for first, last in _NAME_PAIR_RE.findall(text):
            full = f"{first} {last}"
            by_word[first][full] += 1
            by_word[last][full] += 1
        for word in _LOWER_WORD_RE.findall(text):
            lower_counts[word] += 1

    lowercase_vocab = frozenset(w for w, c in lower_counts.items() if c >= 2) | _COMMON_STOPWORDS

    entity_list = list(entities)
    persons: list[str] = []
    other_multi: list[str] = []
    for entity in entity_list:
        if not isinstance(entity, dict):
            continue
        label = str(entity.get("label") or entity.get("name") or "").strip()
        if not label:
            continue
        entity_class = str(entity.get("class") or "").strip().lower()
        if not entity_class:
            types = [str(t).strip().lower() for t in (entity.get("types") or ())]
            if "person" in types:
                entity_class = "person"
            elif "organization" in types or "org" in types:
                entity_class = "organization"
            elif "place" in types or "location" in types:
                entity_class = "place"
        if entity_class == "person":
            persons.append(label)
        elif entity_class in {"organization", "place"}:
            other_multi.append(label)

    tok_to_persons: dict[str, set[str]] = defaultdict(set)
    alias_map: dict[str, str] = {}
    for label in persons:
        low_label = " ".join(unicodedata.normalize("NFKC", label).casefold().split())
        if not low_label:
            continue
        alias_map[low_label] = low_label
        parts = [p for p in _ALPHA_TOKEN_RE.findall(low_label) if p not in _HONORIFICS]
        if len(parts) >= 3:
            first_last = f"{parts[0]} {parts[-1]}"
            alias_map.setdefault(first_last, low_label)
        for tok in parts:
            if len(tok) >= 3:
                tok_to_persons[tok].add(low_label)

    for tok, labels in tok_to_persons.items():
        if len(labels) == 1 and tok not in lowercase_vocab:
            alias_map[tok] = next(iter(labels))

    # Dominant passage name pairs resolve frequent unambiguous surnames/given names
    # when multiple relatives share a surname (e.g. a protagonist dominating mentions).
    pair_candidates: list[tuple[str, str, int, int]] = []
    for word, counts in by_word.items():
        if not counts:
            continue
        best_full, best_count = counts.most_common(1)[0]
        pair_candidates.append((word, best_full, best_count, sum(counts.values())))
    if name_pair_stats:
        for word, (best_full, best_count, total) in name_pair_stats.items():
            pair_candidates.append((word, best_full, int(best_count), int(total)))

    for word, best_full, best_count, total in pair_candidates:
        wl = unicodedata.normalize("NFKC", word).casefold()
        if wl in alias_map or wl in lowercase_vocab or len(wl) < 3 or total <= 0:
            continue
        fl = " ".join(unicodedata.normalize("NFKC", best_full).casefold().split())
        if best_count >= min_pair_count and (best_count / total) >= min_pair_share and fl in alias_map:
            alias_map[wl] = alias_map[fl]

    for label in other_multi:
        low_label = " ".join(unicodedata.normalize("NFKC", label).casefold().split())
        if " " in low_label and low_label not in alias_map:
            alias_map[low_label] = low_label

    multi_aliases = sorted((k for k in alias_map if " " in k), key=len, reverse=True)
    multi_pat = (
        re.compile(r"(?<!\w)(" + "|".join(re.escape(k) for k in multi_aliases) + r")(?!\w)")
        if multi_aliases
        else None
    )
    single_aliases = tuple(sorted(k for k in alias_map if " " not in k and len(k) >= 5))

    return CorpusLexicon(
        alias_map=alias_map,
        multi_pat=multi_pat,
        single_aliases=single_aliases,
        lowercase_vocab=lowercase_vocab,
    )


def build_lexicon_from_cards(cards_data: dict[str, Any] | None) -> CorpusLexicon:
    """Build a CorpusLexicon from loaded entity cards data (entity-claims-v2 or legacy)."""
    if not isinstance(cards_data, dict):
        return EMPTY_LEXICON
    if cards_data.get("format") == "entity-claims-v2":
        raw_data = cards_data.get("data") or {}
        entities = raw_data.get("entities") or []
        sources = raw_data.get("sources") or {}
        texts = [
            src.get("text") or ""
            for src in sources.values()
            if isinstance(src, dict) and src.get("text")
        ]
        return build_lexicon(entities=entities, texts=texts)
    cards = cards_data.get("cards")
    if isinstance(cards, list) and cards:
        return build_lexicon(entities=cards)
    return EMPTY_LEXICON


def clear_lexicon_cache() -> None:
    with _LEXICON_LOCK:
        _LEXICON_CACHE.clear()


def lexicon_for(collection: str | None, config: Any | None, *, corpus_id: str | None = None) -> CorpusLexicon:
    """Load and cache the corpus-agnostic entity lexicon for a collection/config; fail open."""
    if not collection or config is None:
        return EMPTY_LEXICON
    entity_index = getattr(config, "entity_index", None) or ""
    entity_checksum = getattr(config, "entity_index_checksum", None) or ""
    cid = str(corpus_id or os.getenv("CORPUS_ID", "millennium"))
    cache_key = (cid, str(collection), str(entity_index), str(entity_checksum))
    with _LEXICON_LOCK:
        cached = _LEXICON_CACHE.get(cache_key)
    if cached is not None:
        return cached
    try:
        from app.entity_cards.readers import _selected_cards

        cards_data = _selected_cards(collection, config)
        lexicon = build_lexicon_from_cards(cards_data)
    except Exception as exc:
        logger.warning("Semantic cache lexicon load failed for %s: %s", collection, exc)
        return EMPTY_LEXICON
    with _LEXICON_LOCK:
        if len(_LEXICON_CACHE) >= _LEXICON_CACHE_MAX:
            _LEXICON_CACHE.pop(next(iter(_LEXICON_CACHE)))
        _LEXICON_CACHE[cache_key] = lexicon
    return lexicon


def _damerau_lev_le1(a: str, b: str) -> bool:
    """Return True iff the Damerau-Levenshtein edit distance between a and b is <= 1."""
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if a == b:
        return True
    if la == lb:
        diffs = [i for i in range(la) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        if (
            len(diffs) == 2
            and diffs[1] == diffs[0] + 1
            and a[diffs[0]] == b[diffs[1]]
            and a[diffs[1]] == b[diffs[0]]
        ):
            return True
        return False
    short, long = (a, b) if la < lb else (b, a)
    i = j = 0
    skipped = False
    while i < len(short) and j < len(long):
        if short[i] == long[j]:
            i += 1
            j += 1
        elif not skipped:
            skipped = True
            j += 1
        else:
            return False
    return True


@dataclass(frozen=True)
class QuerySignature:
    raw: str
    surface: str
    canonical_text: str
    slotted_text: str
    entities: frozenset[str]
    intent: str
    has_negation: bool
    numbers: frozenset[str]
    voice_pattern: str | None
    relation_roles: frozenset[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "v": SIGNATURE_VERSION,
            "surface": self.surface,
            "canonical_text": self.canonical_text,
            "slotted_text": self.slotted_text,
            "entities": sorted(self.entities),
            "intent": self.intent,
            "has_negation": self.has_negation,
            "numbers": sorted(self.numbers),
            "voice_pattern": self.voice_pattern,
            "relation_roles": sorted(self.relation_roles),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, raw: str = "") -> QuerySignature:
        return cls(
            raw=raw,
            surface=str(data["surface"]),
            canonical_text=str(data["canonical_text"]),
            slotted_text=str(data["slotted_text"]),
            entities=frozenset(str(e) for e in (data.get("entities") or ())),
            intent=str(data.get("intent") or "OTHER"),
            has_negation=bool(data.get("has_negation", False)),
            numbers=frozenset(str(n) for n in (data.get("numbers") or ())),
            voice_pattern=(str(data["voice_pattern"]) if data.get("voice_pattern") else None),
            relation_roles=frozenset(str(r) for r in (data.get("relation_roles") or ())),
        )


def _extract_intent(surface: str) -> str:
    s = surface.strip()
    if re.match(r"^(?:what\s+(?:is|was)\s+the\s+name\s+of|who\b|whom\b)", s):
        return "WHO_OR_NAME"
    if re.search(r"\bhow\s+(?:many|long|much|old)\b", s):
        return "HOW_MANY"
    if re.match(r"^how\b", s):
        return "HOW"
    if re.match(r"^why\b", s):
        return "WHY"
    if re.match(r"^where\b", s) or re.search(r"\b(?:what|which)\s+(?:country|city|place|location|island)\b", s):
        return "WHERE"
    if re.match(r"^when\b", s):
        return "WHEN"
    if re.match(
        r"^(?:did|does|do|is|are|was|were|can|could|has|have|had|will|would|"
        r"didn|doesn|don|isn|aren|wasn|weren|couldn|hasn|haven|hadn|won|wouldn|shouldn)\b",
        s,
    ):
        return "YES_NO"
    if re.match(r"^(?:what|which)\b", s) or re.search(r"\b(?:for\s+what|what\s+purpose|what\s+position)\b", s):
        return "WHAT"
    return "OTHER"


def _extract_voice_pattern(surface: str) -> str | None:
    if _PASSIVE_WHO_AUX_RE.match(surface) and re.search(r"\bby\b", surface):
        if re.search(r"\bby\s*$", surface):
            return "WHO_SUBJ_VERB"
        return "WHO_AUX_OBJ"
    if re.match(r"^who\s+(?:did|does|do|will|would|could|has|have|had)\b", surface):
        return "WHO_AUX_OBJ"
    if re.match(r"^who\s+(?!(?:is|was|are|were|did|does|do|will|would|could|has|have|had|the|a|an)\b)[a-z]+\b", surface):
        return "WHO_SUBJ_VERB"
    return None


def _extract_numbers_and_ordinals(surface: str) -> frozenset[str]:
    nums = set(re.findall(r"\b\d+\b", surface))
    for tok in _ORDINAL_TOKEN_RE.findall(surface):
        nums.add(_ORDINAL_NORM_MAP.get(tok, tok))
    return frozenset(nums)


def _entity_slot_order(slotted_text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_ENTITY_SLOT_RE.findall(slotted_text or "")))


def parse_query(raw: str, lexicon: CorpusLexicon | None = None) -> QuerySignature:
    """Normalize a question, resolve corpus entities/1-edit typos, and extract structural guards."""
    lex = lexicon if lexicon is not None else EMPTY_LEXICON
    s = unicodedata.normalize("NFKC", str(raw or "")).casefold()
    s = (
        s.replace("’", "'")
        .replace("‘", "'")
        .replace("“", '"')
        .replace("”", '"')
        .replace("–", "-")
        .replace("—", "-")
    )
    has_neg = bool(_CONTRACTION_NEG_RE.search(s))
    s = _POLITE_PREFIX_RE.sub("", s.strip())
    s = re.sub(r"'s\b", " s", s)
    s = re.sub(r"[^\w\s-]|_", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    surface = s

    ents: list[str] = []

    def add_ent(canon: str) -> str:
        if canon not in ents:
            ents.append(canon)
        return f"<{canon}>"

    work = s
    if lex.multi_pat is not None:
        work = lex.multi_pat.sub(lambda m: add_ent(lex.alias_map[m.group(1)]), work)

    raw_tokens = re.findall(r"<[^>]+>|[^\s]+", work)
    resolved_tokens: list[str] = []
    for tok in raw_tokens:
        if tok.startswith("<") and tok.endswith(">"):
            resolved_tokens.append(tok)
            continue
        if tok in lex.alias_map:
            resolved_tokens.append(add_ent(lex.alias_map[tok]))
        elif len(tok) >= 5 and tok not in lex.lowercase_vocab and tok.isalpha():
            hits = [a for a in lex.single_aliases if _damerau_lev_le1(tok, a)]
            unique_canons = {lex.alias_map[h] for h in hits}
            if len(unique_canons) == 1:
                resolved_tokens.append(add_ent(next(iter(unique_canons))))
            else:
                resolved_tokens.append(tok)
        else:
            resolved_tokens.append(tok)

    # Merge adjacent duplicate entity tags and absorb neighboring name parts left over
    # after a 1-edit typo expanded one half of a multi-part name.
    merged_tokens: list[str] = []
    for tok in resolved_tokens:
        if merged_tokens and tok.startswith("<") and merged_tokens[-1] == tok:
            continue
        if merged_tokens and not tok.startswith("<") and merged_tokens[-1].startswith("<"):
            prev_parts = set(merged_tokens[-1].strip("<>").split())
            if tok in prev_parts:
                continue
        if merged_tokens and tok.startswith("<") and not merged_tokens[-1].startswith("<"):
            curr_parts = set(tok.strip("<>").split())
            if merged_tokens[-1] in curr_parts:
                merged_tokens[-1] = tok
                continue
        merged_tokens.append(tok)

    # Drop honorifics immediately preceding a resolved entity.
    cleaned_tokens: list[str] = []
    for idx, tok in enumerate(merged_tokens):
        if tok in _HONORIFICS and idx + 1 < len(merged_tokens) and merged_tokens[idx + 1].startswith("<"):
            continue
        cleaned_tokens.append(tok)

    canonical_text = " ".join(t.strip("<>") for t in cleaned_tokens)

    sorted_ents = sorted(set(ents))
    slot_map = {f"<{e}>": f"person{i + 1}" for i, e in enumerate(sorted_ents)}
    slotted_text = " ".join(slot_map.get(t, t) for t in cleaned_tokens)

    plain_words = [t for t in cleaned_tokens if not t.startswith("<")]
    if any(w in _NEGATION_WORDS for w in plain_words):
        has_neg = True

    numbers = _extract_numbers_and_ordinals(surface)

    roles = frozenset(_ROLE_SYNONYM_MAP.get(w, w) for w in plain_words if w in _RELATION_ROLES)
    intent = _extract_intent(surface)
    voice = _extract_voice_pattern(surface)

    return QuerySignature(
        raw=str(raw or ""),
        surface=surface,
        canonical_text=canonical_text,
        slotted_text=slotted_text,
        entities=frozenset(sorted_ents),
        intent=intent,
        has_negation=has_neg,
        numbers=numbers,
        voice_pattern=voice,
        relation_roles=roles,
    )


def passes_hard_guards(a: QuerySignature, b: QuerySignature) -> tuple[bool, str]:
    """Enforce zero-false-positive structural invariants between two candidate questions."""
    if a.entities != b.entities:
        return False, "entity_mismatch"
    a_order = _entity_slot_order(a.slotted_text)
    b_order = _entity_slot_order(b.slotted_text)
    if len(a_order) >= 2 and a_order != b_order:
        return False, "entity_order_mismatch"
    if a.intent != b.intent:
        return False, f"intent_mismatch:{a.intent}!={b.intent}"
    if a.has_negation != b.has_negation:
        return False, "polarity_mismatch"
    a_numbers = _extract_numbers_and_ordinals(a.surface) if a.surface else a.numbers
    b_numbers = _extract_numbers_and_ordinals(b.surface) if b.surface else b.numbers
    if a_numbers != b_numbers:
        return False, "number_or_ordinal_mismatch"
    a_voice = a.voice_pattern or _extract_voice_pattern(a.surface)
    b_voice = b.voice_pattern or _extract_voice_pattern(b.surface)
    if a_voice != b_voice:
        return False, "voice_reversal"
    if a.relation_roles != b.relation_roles:
        prefix = "who_role_mismatch" if a.intent == "WHO_OR_NAME" else "role_mismatch"
        return False, f"{prefix}:{sorted(a.relation_roles)}!={sorted(b.relation_roles)}"
    return True, "ok"


def encode_slotted(
    slotted_text: str,
    *,
    model_name: str,
    revision: str | None = None,
    onnx_runtime: Any = False,
) -> list[float]:
    """Encode an entity-slotted query with the already-loaded retrieval embedder."""
    from app.models.retrieval import embedder, retrieval_runtime

    with retrieval_runtime(onnx=onnx_runtime):
        vec = embedder(model_name, revision).encode(
            slotted_text,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
    arr = np.asarray(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    if norm > 0.0 and abs(norm - 1.0) > 1e-4:
        arr = arr / norm
    return arr.tolist()


@lru_cache(maxsize=1)
def _nli_model_unlocked(model_name: str) -> tuple[Any, int]:
    from sentence_transformers import CrossEncoder

    model = CrossEncoder(model_name, device="cpu")
    entail_idx = 1
    id2label = getattr(getattr(model, "config", None), "id2label", None) or {}
    for idx, label in id2label.items():
        if "entail" in str(label).lower():
            entail_idx = int(idx)
            break
    return model, entail_idx


def nli_model(model_name: str | None = None) -> tuple[Any, int]:
    target = model_name or os.getenv("ANSWER_CACHE_NLI_MODEL", DEFAULT_NLI_MODEL).strip() or DEFAULT_NLI_MODEL
    with _NLI_LOCK:
        return _nli_model_unlocked(target)


def nli_bidir_entailment(a_canon: str, b_canon: str, *, model_name: str | None = None) -> float:
    """Compute bidirectional NLI entailment min(P(a->b), P(b->a)) for paraphrase verification."""
    model, entail_idx = nli_model(model_name)
    logits = np.asarray(model.predict([[a_canon, b_canon], [b_canon, a_canon]], show_progress_bar=False), dtype=np.float64)
    shifted = logits - np.max(logits, axis=1, keepdims=True)
    probs = np.exp(shifted)
    probs = probs / np.sum(probs, axis=1, keepdims=True)
    return float(min(probs[0, entail_idx], probs[1, entail_idx]))


@dataclass
class SemanticContext:
    mode: str
    collection: str | None = None
    config: Any | None = None
    corpus_id: str | None = None
    embedding_model: str | None = None
    embedding_revision: str | None = None
    onnx_runtime: Any = False
    lexicon: CorpusLexicon | None = None
    slot_cos_threshold: float = DEFAULT_SLOT_COS_THRESHOLD
    nli_candidate_threshold: float = DEFAULT_NLI_CANDIDATE_THRESHOLD
    nli_threshold: float = DEFAULT_NLI_ENTAILMENT_THRESHOLD
    encoder: Callable[[str], list[float]] | None = None
    nli_scorer: Callable[[str, str], float] | None = None

    @property
    def uses_embeddings(self) -> bool:
        return self.mode in {"phase2a", "phase2b_shadow", "phase2b"}

    @property
    def uses_nli(self) -> bool:
        return self.mode in {"phase2b_shadow", "phase2b"}

    def resolve_lexicon(self) -> CorpusLexicon:
        if self.lexicon is None:
            self.lexicon = lexicon_for(self.collection, self.config, corpus_id=self.corpus_id)
        return self.lexicon

    def encode(self, slotted_text: str) -> list[float] | None:
        if self.encoder is not None:
            return self.encoder(slotted_text)
        if not self.embedding_model:
            return None
        return encode_slotted(
            slotted_text,
            model_name=self.embedding_model,
            revision=self.embedding_revision,
            onnx_runtime=self.onnx_runtime,
        )

    def score_nli(self, a_canon: str, b_canon: str) -> float:
        if self.nli_scorer is not None:
            return float(self.nli_scorer(a_canon, b_canon))
        return nli_bidir_entailment(a_canon, b_canon)


def build_semantic_context(
    resolved: Any,
    collection: str | None,
    *,
    mode: str | None = None,
) -> SemanticContext | None:
    """Create a SemanticContext from a ResolvedRun, or None when semantic caching is off."""
    active_mode = semantic_mode() if mode is None else mode.strip().lower()
    if active_mode == "off" or active_mode not in VALID_MODES:
        return None
    config = getattr(resolved, "config", None)
    emb = getattr(config, "embedding_model", None)
    return SemanticContext(
        mode=active_mode,
        collection=collection,
        config=config,
        corpus_id=getattr(resolved, "corpus_id", None),
        embedding_model=getattr(emb, "name", None),
        embedding_revision=getattr(emb, "revision", None),
        onnx_runtime=getattr(config, "onnx_retrieval_runtime", False),
        slot_cos_threshold=slot_cos_threshold(),
        nli_candidate_threshold=nli_candidate_threshold(),
        nli_threshold=nli_threshold(),
    )
