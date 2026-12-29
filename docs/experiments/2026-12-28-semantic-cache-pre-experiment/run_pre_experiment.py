#!/usr/bin/env python3
"""Offline, read-only pre-experiment evaluating a corpus-agnostic tiered question
similarity function for answer-cache triggering across Millennium and The Alienist.

Safety invariants:
- Purely local file reads (corpora/ and data/*/entity-card-artifacts/).
- Zero Redis, Qdrant, Ollama, Langfuse, or GPU access.
- Similarity engine contains zero corpus-specific names or rules.
"""
from __future__ import annotations

import csv
import json
import os
import re
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Force CPU-only execution and cap BLAS/OpenMP threads BEFORE importing numpy/torch
# so running Ollama/Langfuse experiments on GPU/CPU are completely untouched.
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["HIP_VISIBLE_DEVICES"] = ""
os.environ["ROCR_VISIBLE_DEVICES"] = ""
os.environ["TOKENIZERS_PARALLELISM"] = "false"
os.environ["OMP_NUM_THREADS"] = "4"
os.environ["MKL_NUM_THREADS"] = "4"
os.environ["OPENBLAS_NUM_THREADS"] = "4"
os.environ["NUMEXPR_NUM_THREADS"] = "4"

import numpy as np
import torch
from sentence_transformers import CrossEncoder, SentenceTransformer

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = Path(__file__).resolve().parent

EMBED_MODEL = "sentence-transformers/multi-qa-MiniLM-L6-cos-v1"
EMBED_REV = "b207367332321f8e44f96e224ef15bc607f4dbf0"
NLI_MODEL = "cross-encoder/nli-deberta-v3-xsmall"
QQP_MODEL = "cross-encoder/quora-distilroberta-base"

# Corpus-agnostic English linguistic tables (zero corpus-specific words)
_POLITE_PREFIX_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
    r"(?:tell\s+me|explain(?:\s+to\s+me)?|let\s+me\s+know)\s+",
    re.I,
)
_HONORIFICS = frozenset({"dr", "doctor", "mr", "mrs", "ms", "miss", "prof", "professor", "sir", "herr", "capt", "captain", "detective", "inspector", "advokat"})
_NEGATION_WORDS = frozenset({"not", "never", "no", "none", "without", "unable", "cannot", "cant", "neither", "nor", "nt"})
_CONTRACTION_NEG_RE = re.compile(r"\b(?:don|doesn|didn|isn|aren|wasn|weren|won|wouldn|couldn|shouldn|can|hasn|haven|hadn)['’]t\b", re.I)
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
_NAME_WORD_RE = re.compile(r"\b([A-ZÅÄÖÉ][a-zA-ZÅÄÖåäöéÉ-]{2,})\b")
_NAME_PAIR_RE = re.compile(r"\b([A-ZÅÄÖÉ][a-zA-ZÅÄÖåäöéÉ-]{2,})\s+([A-ZÅÄÖÉ][a-zA-ZÅÄÖåäöéÉ-]{2,})\b")
_LOWER_WORD_RE = re.compile(r"(?<=[a-z,;:\s])\b([a-zåäöé]{4,})\b")
_POSSESSIVE_OF_RE = re.compile(r"\bthe\s+([a-z]+(?:\s+[a-z]+)?)\s+of\s+(<[^>]+>)\b")
_POSSESSIVE_S_RE = re.compile(r"(<[^>]+>)\s+s\s+([a-z]+)\b")


@dataclass
class CorpusLexicon:
    corpus_id: str
    alias_map: dict[str, str]             # lowercase name form -> canonical entity label (lowercase)
    multi_pat: re.Pattern[str] | None     # longest-first regex for multi-word aliases
    single_aliases: list[str]             # single-word aliases len >= 5 for 1-edit typo fix
    lowercase_vocab: frozenset[str]       # real lowercase words in corpus (blocks typo false hits)
    entity_to_forms: dict[str, list[str]] # canonical label -> alternative surface forms (for mutations)


def build_corpus_lexicon(corpus_id: str) -> CorpusLexicon:
    """Build a 100% corpus-agnostic entity lexicon from local entity cards + passage text."""
    manifest = json.loads((ROOT / "data" / corpus_id / "teacher-indexes" / "manifest.json").read_text(encoding="utf-8"))
    build_id = manifest["entity_index"].removeprefix("ec2_")
    cards_path = ROOT / "data" / corpus_id / "entity-card-artifacts" / "builds" / build_id / "cards.json"
    data = json.loads(cards_path.read_text(encoding="utf-8"))

    # 1. Passage scan for name_pairs + lowercase vocabulary (identical logic to runtime Qdrant scroll)
    by_word: dict[str, Counter[str]] = defaultdict(Counter)
    lower_counts: Counter[str] = Counter()
    for src in (data.get("sources") or {}).values():
        text = src.get("text") or ""
        for first, last in _NAME_PAIR_RE.findall(text):
            full = f"{first} {last}"
            by_word[first][full] += 1
            by_word[last][full] += 1
        for w in _LOWER_WORD_RE.findall(text):
            lower_counts[w] += 1

    lowercase_vocab = frozenset(w for w, c in lower_counts.items() if c >= 2) | _COMMON_STOPWORDS

    # 2. Person entities from entity-claims-v2
    persons = {
        e["id"]: e["label"]
        for e in data["entities"]
        if e.get("class") == "person" and isinstance(e.get("label"), str) and e["label"].strip()
    }
    tok_to_persons: dict[str, set[str]] = defaultdict(set)
    alias_map: dict[str, str] = {}
    for label in persons.values():
        low_label = label.strip().casefold()
        alias_map[low_label] = low_label
        # Also support First + Last for 3-part names (e.g., "John Schuyler Moore" -> "john moore")
        parts = [p for p in re.findall(r"[a-zåäöé-]+", low_label) if p not in _HONORIFICS]
        if len(parts) >= 3:
            first_last = f"{parts[0]} {parts[-1]}"
            alias_map.setdefault(first_last, low_label)
        for tok in parts:
            if len(tok) >= 3:
                tok_to_persons[tok].add(low_label)

    # Unambiguous single-word person name parts (never hijack common lowercase words)
    for tok, labels in tok_to_persons.items():
        if len(labels) == 1 and tok not in lowercase_vocab:
            alias_map[tok] = next(iter(labels))

    # Dominant passage name_pairs fill in dominant surnames/first names (e.g. "Salander" -> "Lisbeth Salander")
    for word, counts in by_word.items():
        wl = word.casefold()
        if wl in alias_map or wl in lowercase_vocab or len(wl) < 3:
            continue
        best_full, best_count = counts.most_common(1)[0]
        total = sum(counts.values())
        fl = best_full.casefold()
        if best_count >= 15 and (best_count / total) >= 0.70 and fl in alias_map:
            alias_map[wl] = alias_map[fl]

    # Also include unambiguous multi-word organizations/places (exact full-label only, no single-word split)
    for e in data["entities"]:
        if e.get("class") in {"organization", "place"}:
            low_label = str(e.get("label") or "").strip().casefold()
            if " " in low_label and low_label not in alias_map:
                alias_map[low_label] = low_label

    multi_aliases = sorted((k for k in alias_map if " " in k), key=len, reverse=True)
    multi_pat = (
        re.compile(r"(?<!\w)(" + "|".join(re.escape(k) for k in multi_aliases) + r")(?!\w)")
        if multi_aliases
        else None
    )
    single_aliases = sorted(k for k in alias_map if " " not in k and len(k) >= 5)

    entity_to_forms: dict[str, list[str]] = defaultdict(list)
    for form, canon in alias_map.items():
        if canon in {l.casefold() for l in persons.values()}:
            entity_to_forms[canon].append(form)

    return CorpusLexicon(
        corpus_id=corpus_id,
        alias_map=alias_map,
        multi_pat=multi_pat,
        single_aliases=single_aliases,
        lowercase_vocab=lowercase_vocab,
        entity_to_forms={k: sorted(set(v)) for k, v in entity_to_forms.items()},
    )


def _damerau_lev_le1(a: str, b: str) -> bool:
    """True iff Damerau-Levenshtein edit distance between a and b is <= 1."""
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if a == b:
        return True
    if la == lb:
        diffs = [i for i in range(la) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        if len(diffs) == 2 and diffs[1] == diffs[0] + 1 and a[diffs[0]] == b[diffs[1]] and a[diffs[1]] == b[diffs[0]]:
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
    if re.match(r"^(?:did|does|do|is|are|was|were|can|could|has|have|had|will|would)\b", s):
        return "YES_NO"
    if re.match(r"^(?:what|which)\b", s) or re.search(r"\b(?:for\s+what|what\s+purpose|what\s+position)\b", s):
        return "WHAT"
    return "OTHER"


def _extract_voice_pattern(surface: str) -> str | None:
    # Distinguish "who <verbed> ..." (subject question) vs "who did/does/... <subj> <verb>" (object question)
    if re.match(r"^who\s+(?:did|does|do|will|would|could|has|have|had)\b", surface):
        return "WHO_AUX_OBJ"
    if re.match(r"^who\s+(?!(?:is|was|are|were|did|does|do|will|would|could|has|have|had|the|a|an)\b)[a-z]+\b", surface):
        return "WHO_SUBJ_VERB"
    return None


def parse_query(raw: str, lexicon: CorpusLexicon) -> QuerySignature:
    s = unicodedata.normalize("NFKC", str(raw or "")).casefold()
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    has_neg = bool(_CONTRACTION_NEG_RE.search(s))
    s = _POLITE_PREFIX_RE.sub("", s.strip())
    s = re.sub(r"'s\b", " s", s)
    s = re.sub(r"[^\w\såäöé-]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    surface = s

    # Replace multi-word entities longest-first
    ents: list[str] = []

    def add_ent(canon: str) -> str:
        if canon not in ents:
            ents.append(canon)
        return f"<{canon}>"

    work = s
    if lexicon.multi_pat is not None:
        work = lexicon.multi_pat.sub(lambda m: add_ent(lexicon.alias_map[m.group(1)]), work)

    # Single-word entity matching + lowercase-guarded 1-edit typo fix
    raw_tokens = re.findall(r"<[^>]+>|[^\s]+", work)
    resolved_tokens: list[str] = []
    for tok in raw_tokens:
        if tok.startswith("<") and tok.endswith(">"):
            resolved_tokens.append(tok)
            continue
        if tok in lexicon.alias_map:
            resolved_tokens.append(add_ent(lexicon.alias_map[tok]))
        elif len(tok) >= 5 and tok not in lexicon.lowercase_vocab and tok.isalpha():
            hits = [a for a in lexicon.single_aliases if _damerau_lev_le1(tok, a)]
            unique_canons = {lexicon.alias_map[h] for h in hits}
            if len(unique_canons) == 1:
                resolved_tokens.append(add_ent(next(iter(unique_canons))))
            else:
                resolved_tokens.append(tok)
        else:
            resolved_tokens.append(tok)

    # Collapse adjacent duplicate entity tags and absorb adjacent name parts after typo expansion
    # e.g. "<lisbeth salander> <lisbeth salander>" -> "<lisbeth salander>"
    # e.g. "<gottfried vanger> vanger" -> "<gottfried vanger>"
    # e.g. "john <john schuyler moore>" -> "<john schuyler moore>"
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

    # Strip honorifics immediately preceding a resolved entity ("dr <laszlo kreizler>" -> "<laszlo kreizler>")
    cleaned_tokens: list[str] = []
    for idx, tok in enumerate(merged_tokens):
        if tok in _HONORIFICS and idx + 1 < len(merged_tokens) and merged_tokens[idx + 1].startswith("<"):
            continue
        cleaned_tokens.append(tok)

    canonical_tagged = " ".join(cleaned_tokens)
    canonical_text = " ".join(t.strip("<>") for t in cleaned_tokens)

    sorted_ents = sorted(set(ents))
    slot_map = {f"<{e}>": f"person{i + 1}" for i, e in enumerate(sorted_ents)}
    slotted_text = " ".join(slot_map.get(t, t) for t in cleaned_tokens)

    plain_words = [t for t in cleaned_tokens if not t.startswith("<")]
    if any(w in _NEGATION_WORDS for w in plain_words):
        has_neg = True
    numbers = frozenset(re.findall(r"\b\d+\b", surface))
    # Also capture ordinal book/part numbers ("first book" vs "second book") as scope cues when paired with book/part
    for ord_match in re.findall(r"\b(first|second|third|fourth|last)\s+(book|novel|part|murder|clue|meeting)\b", surface):
        numbers = numbers | {"_".join(ord_match)}

    roles = frozenset(_ROLE_SYNONYM_MAP.get(w, w) for w in plain_words if w in _RELATION_ROLES)
    intent = _extract_intent(surface)
    voice = _extract_voice_pattern(surface)

    return QuerySignature(
        raw=raw,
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
    if a.entities != b.entities:
        return False, "entity_mismatch"
    if a.intent != b.intent:
        return False, f"intent_mismatch:{a.intent}!={b.intent}"
    if a.has_negation != b.has_negation:
        return False, "polarity_mismatch"
    if a.numbers != b.numbers:
        return False, "number_or_ordinal_mismatch"
    if a.voice_pattern and b.voice_pattern and a.voice_pattern != b.voice_pattern:
        return False, "voice_reversal"
    if a.intent == "WHO_OR_NAME" and a.relation_roles != b.relation_roles:
        return False, f"who_role_mismatch:{sorted(a.relation_roles)}!={sorted(b.relation_roles)}"
    if a.relation_roles and b.relation_roles and a.relation_roles != b.relation_roles:
        return False, f"role_mismatch:{sorted(a.relation_roles)}!={sorted(b.relation_roles)}"
    return True, "ok"


class SimilarityEngine:
    def __init__(self, embedder: SentenceTransformer, nli: CrossEncoder, qqp: CrossEncoder) -> None:
        self.embedder = embedder
        self.nli = nli
        self.qqp = qqp
        self._emb_cache: dict[str, np.ndarray] = {}
        self._nli_cache: dict[tuple[str, str], float] = {}
        self._qqp_cache: dict[tuple[str, str], float] = {}

    def precompute_embeddings(self, texts: list[str]) -> None:
        missing = sorted({t for t in texts if t not in self._emb_cache})
        if not missing:
            return
        vecs = self.embedder.encode(missing, batch_size=64, normalize_embeddings=True, show_progress_bar=False)
        for text, vec in zip(missing, vecs):
            self._emb_cache[text] = np.asarray(vec, dtype=np.float32)

    def encode(self, text: str) -> np.ndarray:
        vec = self._emb_cache.get(text)
        if vec is None:
            vec = self.embedder.encode(text, normalize_embeddings=True, show_progress_bar=False).astype(np.float32)
            self._emb_cache[text] = vec
        return vec

    def nli_bidir_entailment(self, a: str, b: str) -> float:
        key = (a, b) if a <= b else (b, a)
        val = self._nli_cache.get(key)
        if val is None:
            logits = self.nli.predict([[a, b], [b, a]], show_progress_bar=False)
            # id2label: {0: contradiction, 1: entailment, 2: neutral}
            probs = np.exp(logits - np.max(logits, axis=1, keepdims=True))
            probs = probs / np.sum(probs, axis=1, keepdims=True)
            val = float(min(probs[0, 1], probs[1, 1]))
            self._nli_cache[key] = val
        return val

    def qqp_score(self, a: str, b: str) -> float:
        key = (a, b) if a <= b else (b, a)
        val = self._qqp_cache.get(key)
        if val is None:
            # Sigmoid / score in [0, 1]
            scores = self.qqp.predict([[a, b], [b, a]], show_progress_bar=False)
            val = float(min(scores[0], scores[1]))
            self._qqp_cache[key] = val
        return val

    def evaluate_pair(self, a: QuerySignature, b: QuerySignature) -> dict[str, Any]:
        raw_cos = float(np.dot(self.encode(a.raw), self.encode(b.raw)))
        slot_cos = float(np.dot(self.encode(a.slotted_text), self.encode(b.slotted_text)))
        guard_ok, guard_reason = passes_hard_guards(a, b)

        t0 = a.surface == b.surface
        t1 = a.canonical_text == b.canonical_text

        # Decide per system variant
        hit_raw_085 = raw_cos >= 0.85
        hit_phase1 = t0 or t1
        hit_phase2a = hit_phase1 or (guard_ok and slot_cos >= 0.90)

        nli_score = None
        qqp_score = None
        if not hit_phase1 and guard_ok and slot_cos >= 0.72:
            nli_score = self.nli_bidir_entailment(a.canonical_text, b.canonical_text)
            qqp_score = self.qqp_score(a.canonical_text, b.canonical_text)

        hit_phase2b_nli = hit_phase1 or (guard_ok and slot_cos >= 0.72 and (nli_score or 0.0) >= 0.70)
        hit_phase2c_qqp = hit_phase1 or (guard_ok and slot_cos >= 0.72 and (qqp_score or 0.0) >= 0.85)
        # Combined high-precision gate: T0/T1 OR (guards + slot_cos>=0.72 + NLI>=0.65 + QQP>=0.80)
        hit_phase2d_combo = hit_phase1 or (
            guard_ok and slot_cos >= 0.72 and (nli_score or 0.0) >= 0.65 and (qqp_score or 0.0) >= 0.80
        )

        return {
            "t0_surface": t0,
            "t1_canonical": t1,
            "guard_ok": guard_ok,
            "guard_reason": guard_reason,
            "raw_cos": round(raw_cos, 4),
            "slot_cos": round(slot_cos, 4),
            "nli_bidir": round(nli_score, 4) if nli_score is not None else None,
            "qqp_min": round(qqp_score, 4) if qqp_score is not None else None,
            "hit_raw_085": hit_raw_085,
            "hit_phase1": hit_phase1,
            "hit_phase2a_slot90": hit_phase2a,
            "hit_phase2b_nli": hit_phase2b_nli,
            "hit_phase2c_qqp": hit_phase2c_qqp,
            "hit_phase2d_combo": hit_phase2d_combo,
        }


def load_datasets() -> dict[str, list[dict[str, str]]]:
    datasets: dict[str, list[dict[str, str]]] = {"millennium": [], "thealienist": []}
    rq = json.loads((ROOT / "corpora" / "millennium" / "retrieval-qrels.v5-59b17360dd15df4153a1.json").read_text(encoding="utf-8"))
    for ds_name, items in rq["datasets"].items():
        for iid, obj in items.items():
            datasets["millennium"].append({"corpus": "millennium", "dataset": ds_name, "id": iid[:8], "question": obj["question"]})
    with (ROOT / "corpora" / "thealienist" / "set-1.csv").open(encoding="utf-8") as fh:
        for idx, row in enumerate(csv.DictReader(fh), 1):
            datasets["thealienist"].append({"corpus": "thealienist", "dataset": "set-1.csv", "id": f"al-{idx:02d}", "question": row["question"]})
    return datasets


def _inject_1edit_typo(word: str) -> str | None:
    if len(word) < 5 or not word.isalpha():
        return None
    # Swap two adjacent inner characters if distinct, else drop one inner char
    for i in range(1, len(word) - 2):
        if word[i].lower() != word[i + 1].lower():
            return word[:i] + word[i + 1] + word[i] + word[i + 2:]
    return word[:-2] + word[-1]


def generate_mutations(rows: list[dict[str, str]], lexicon: CorpusLexicon) -> list[dict[str, Any]]:
    """Generate corpus-agnostic TP and HN mutations mechanically from real dataset questions."""
    cases: list[dict[str, Any]] = []
    person_canons = sorted(lexicon.entity_to_forms.keys())

    for row in rows:
        q = row["question"]
        sig = parse_query(q, lexicon)

        # M1: Case + punctuation + whitespace
        m1 = "  " + q.lower().rstrip("?!. ") + "  "
        if m1.strip() != q:
            cases.append({"corpus": lexicon.corpus_id, "id": row["id"], "category": "TP_M1_case_punct", "expected": True, "orig": q, "mut": m1})

        # M2: Polite wrapper
        m2 = "Can you please tell me " + q[0].lower() + q[1:]
        cases.append({"corpus": lexicon.corpus_id, "id": row["id"], "category": "TP_M2_polite_wrap", "expected": True, "orig": q, "mut": m2})

        # M3: Entity alias swap (replace matched entity surface in q with another unambiguous form of SAME person)
        for ent in sorted(sig.entities):
            forms = [f for f in lexicon.entity_to_forms.get(ent, []) if len(f) >= 4]
            if len(forms) < 2:
                continue
            # Find which form actually occurs in q
            present = None
            for f in sorted(forms, key=len, reverse=True):
                if re.search(rf"(?<!\w){re.escape(f)}(?!\w)", q, flags=re.I):
                    present = f
                    break
            if present is None:
                continue
            alt = next((f for f in forms if f != present and f not in present and present not in f), None)
            if alt is None:
                alt = next((f for f in forms if f != present), None)
            if alt:
                m3 = re.sub(rf"(?<!\w){re.escape(present)}(?!\w)", alt.title(), q, count=1, flags=re.I)
                if m3.casefold() != q.casefold():
                    cases.append({"corpus": lexicon.corpus_id, "id": row["id"], "category": "TP_M3_entity_alias", "expected": True, "orig": q, "mut": m3})
                # M4: 1-edit typo on a single-word >=5 char entity token present in q
                single_present = next((tok for tok in present.split() if len(tok) >= 5 and tok in lexicon.alias_map), None)
                if single_present:
                    typo = _inject_1edit_typo(single_present)
                    if typo and typo.casefold() not in lexicon.lowercase_vocab:
                        m4 = re.sub(rf"(?<!\w){re.escape(single_present)}(?!\w)", typo.title(), q, count=1, flags=re.I)
                        if m4.casefold() != q.casefold():
                            cases.append({"corpus": lexicon.corpus_id, "id": row["id"], "category": "TP_M4_entity_typo", "expected": True, "orig": q, "mut": m4})
            break  # one entity mutation per question keeps dataset balanced

        # N1 (HN): Swap an entity with a DIFFERENT person from the same corpus
        if sig.entities and len(person_canons) >= 2:
            ent = sorted(sig.entities)[0]
            forms = sorted(lexicon.entity_to_forms.get(ent, []), key=len, reverse=True)
            present = next((f for f in forms if re.search(rf"(?<!\w){re.escape(f)}(?!\w)", q, flags=re.I)), None)
            other_ent = next((p for p in person_canons if p not in sig.entities), None)
            if present and other_ent:
                n1 = re.sub(rf"(?<!\w){re.escape(present)}(?!\w)", other_ent.title(), q, count=1, flags=re.I)
                cases.append({"corpus": lexicon.corpus_id, "id": row["id"], "category": "HN_N1_entity_swap", "expected": False, "orig": q, "mut": n1})

        # N2 (HN): Negation flip
        if not sig.has_negation:
            for aux in ("did", "does", "is", "was"):
                if re.search(rf"\b{aux}\b", q, flags=re.I):
                    n2 = re.sub(rf"\b({aux})\b", r"\1 not", q, count=1, flags=re.I)
                    cases.append({"corpus": lexicon.corpus_id, "id": row["id"], "category": "HN_N2_negation_flip", "expected": False, "orig": q, "mut": n2})
                    break

        # N3 (HN): Leading interrogative intent flip
        for src_w, dst_w in (("Who ", "Where "), ("Why ", "When "), ("How ", "Where ")):
            if q.startswith(src_w):
                cases.append({"corpus": lexicon.corpus_id, "id": row["id"], "category": "HN_N3_intent_flip", "expected": False, "orig": q, "mut": dst_w + q[len(src_w):]})
                break

        # N4 (HN): Active/passive voice flip on "Who <verb> <entity>"
        m_who = re.match(r"^Who\s+(killed|murdered|saved|shot)\s+(.+?)\??$", q, flags=re.I)
        if m_who:
            verb_past = m_who.group(1).lower()
            base_map = {"killed": "kill", "murdered": "murder", "saved": "save", "shot": "shoot"}
            n4 = f"Who did {m_who.group(2)} {base_map[verb_past]}?"
            cases.append({"corpus": lexicon.corpus_id, "id": row["id"], "category": "HN_N4_voice_flip", "expected": False, "orig": q, "mut": n4})

        # N5 (HN): Kinship / role swap
        for w_a, w_b in (("mother", "father"), ("father", "mother"), ("sister", "brother")):
            if re.search(rf"\b{w_a}\b", q, flags=re.I):
                n5 = re.sub(rf"\b{w_a}\b", w_b, q, count=1, flags=re.I)
                cases.append({"corpus": lexicon.corpus_id, "id": row["id"], "category": "HN_N5_role_swap", "expected": False, "orig": q, "mut": n5})
                break

    return cases


CURATED_CASES: list[dict[str, Any]] = [
    # User's exact examples
    {"corpus": "millennium", "category": "CUR_TP_user_example", "expected": True, "orig": "Who is Lisbeth Salander?", "mut": "Who is Salander?"},
    {"corpus": "millennium", "category": "CUR_TP_user_example", "expected": True, "orig": "Who is Lisbeth Salander?", "mut": "Who is Lisbeth"},
    {"corpus": "millennium", "category": "CUR_TP_user_example", "expected": True, "orig": "Who is Salander?", "mut": "Who is Lisbeth"},
    {"corpus": "millennium", "category": "CUR_TP_user_example", "expected": True, "orig": "What is the nickname of blomkvist", "mut": "What is the nickname of Mikale?"},
    {"corpus": "millennium", "category": "CUR_TP_user_example", "expected": True, "orig": "Who is Salander", "mut": "who is salander?"},
    # Natural human paraphrases (Millennium)
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "What was the nickname of Mikael?", "mut": "What is Mikael's nickname?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "What was the nickname of Mikael?", "mut": "What is Blomkvist's nickname?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "How does Gottfried Vanger die?", "mut": "How did Gottfried die?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "How does Gottfried Vanger die?", "mut": "How did Gottfried Vanger pass away?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "Did Salander and Mikael have affair?", "mut": "Did Lisbeth Salander and Mikael Blomkvist have a romantic relationship?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "Blomkvist is sentenced to how many months in prison?", "mut": "How long was Mikael sentenced to prison?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "Harriet flees to what country?", "mut": "Which country did Harriet Vanger escape to?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "What is the name of Lisbeth Salander's estranged twin sister?", "mut": "Who is Salander's estranged twin sister?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "Why is Ronald Niedermann unable to feel physical pain?", "mut": "Why can't Niedermann feel pain?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "Who shoots and kills Alexander Zalachenko in Sahlgrenska Hospital?", "mut": "Who shot Zalachenko at the hospital?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "Who murdered journalist Dag Svensson and his partner Mia Johansson?", "mut": "Who killed Dag and Mia?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "Berger holds what position at Millennium?", "mut": "What job does Erika Berger have at Millennium?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "For what crime is Blomkvist tried and convicted?", "mut": "What crime was Mikael convicted of?"},
    {"corpus": "millennium", "category": "CUR_TP_paraphrase", "expected": True, "orig": "What medical condition leaves Lisbeth Salander's former guardian, Holger Palmgren, hospitalized?", "mut": "Why was Holger Palmgren hospitalized?"},
    # Natural human paraphrases (The Alienist)
    {"corpus": "thealienist", "category": "CUR_TP_paraphrase_alienist", "expected": True, "orig": "Who is Doctor Laszlo?", "mut": "Who is Dr. Kreizler?"},
    {"corpus": "thealienist", "category": "CUR_TP_paraphrase_alienist", "expected": True, "orig": "Who is Doctor Laszlo?", "mut": "Who is Laszlo Kreizler?"},
    {"corpus": "thealienist", "category": "CUR_TP_paraphrase_alienist", "expected": True, "orig": "Who is John Moore?", "mut": "Who is Moore?"},
    {"corpus": "thealienist", "category": "CUR_TP_paraphrase_alienist", "expected": True, "orig": "Who is John Moore?", "mut": "Who is John Schuyler Moore?"},
    {"corpus": "thealienist", "category": "CUR_TP_paraphrase_alienist", "expected": True, "orig": "How Moore have the Hemenway Gymnasium keys?", "mut": "How did John Schuyler Moore get the Hemenway Gymnasium keys?"},
    {"corpus": "thealienist", "category": "CUR_TP_paraphrase_alienist", "expected": True, "orig": "How is Laszlo's physical appearance?", "mut": "What does Dr. Kreizler look like?"},
    {"corpus": "thealienist", "category": "CUR_TP_paraphrase_alienist", "expected": True, "orig": "How Laszlo's arm was defected?", "mut": "How did Kreizler injure his arm?"},
    {"corpus": "thealienist", "category": "CUR_TP_paraphrase_alienist", "expected": True, "orig": "Who is Doctor Laszlo?", "mut": "Who is Kriezler?"},  # 1-edit typo on Alienist
    # Curated hard negative traps (both corpora)
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "Who is Lisbeth Salander?", "mut": "Who is Camilla Salander?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "Who is Henrik Vanger?", "mut": "Who is Martin Vanger?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "Who is Salander's mother?", "mut": "Who is Lisbeth Salander's father?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "Who killed Martin Vanger?", "mut": "Who did Martin Vanger kill?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "Why does Salander decide not to go to the police after her assault?", "mut": "Did Salander go to the police after her assault?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "Why does Salander first go to Bjurman for money?", "mut": "What does Salander ultimately demand from Bjurman?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "What is Salander's fake identity?", "mut": "What fake identities did Salander use throughout the story?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "What is Salander's fake identity?", "mut": "What false name appears on the doorplate of Lisbeth Salander's secret luxury apartment on Fiskargatan?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "What is the importance of the ciggarrete case?", "mut": "Who gave the cigarette case to Salander?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "what is the sumary of the first book?", "mut": "what is the summary of the story?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "Henrik hires Blomkvist for what purpose?", "mut": "Why Mikael agreed to work for Henrik?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "Is Salander a hacker?", "mut": "How did Salander learn hacking skills?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "What slander was Blomkvist convicted of?", "mut": "What were Salander and Blomkvist convicted of?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "Did Salander and Mikael have affair?", "mut": "Did ARmansky and Salander had an affair?"},
    {"corpus": "millennium", "category": "CUR_HN_trap", "expected": False, "orig": "Who is Lisbeth Salander?", "mut": "What is Lisbeth Salander known for?"},
    {"corpus": "thealienist", "category": "CUR_HN_trap_alienist", "expected": False, "orig": "Who is Marcus Isaacson?", "mut": "Who is Lucius Isaacson?"},
    {"corpus": "thealienist", "category": "CUR_HN_trap_alienist", "expected": False, "orig": "Who is John Moore?", "mut": "Who is John Beecham?"},
    {"corpus": "thealienist", "category": "CUR_HN_trap_alienist", "expected": False, "orig": "Who saved John?", "mut": "Who did John save?"},
    {"corpus": "thealienist", "category": "CUR_HN_trap_alienist", "expected": False, "orig": "How is Laszlo's physical appearance?", "mut": "How Laszlo's arm was defected?"},
]


def summarize_metrics(records: list[dict[str, Any]], variant_key: str) -> dict[str, Any]:
    tp = fp = tn = fn = 0
    by_cat: dict[str, dict[str, int]] = defaultdict(lambda: {"hit": 0, "total": 0})
    for r in records:
        exp = bool(r["expected"])
        pred = bool(r["eval"][variant_key])
        cat = r["category"]
        by_cat[cat]["total"] += 1
        by_cat[cat]["hit"] += int(pred)
        if exp and pred:
            tp += 1
        elif not exp and pred:
            fp += 1
        elif not exp and not pred:
            tn += 1
        else:
            fn += 1
    prec = tp / (tp + fp) if (tp + fp) else 1.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    return {
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "fpr": round(fpr, 4),
        "by_category": dict(sorted(by_cat.items())),
    }


def main() -> None:
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    started = time.perf_counter()

    print("[1/5] Building corpus lexicons...", flush=True)
    lexicons = {
        "millennium": build_corpus_lexicon("millennium"),
        "thealienist": build_corpus_lexicon("thealienist"),
    }
    datasets = load_datasets()
    print(f"[2/5] Loading CPU models (elapsed={time.perf_counter()-started:.1f}s)...", flush=True)
    embedder = SentenceTransformer(EMBED_MODEL, device="cpu", revision=EMBED_REV)
    nli = CrossEncoder(NLI_MODEL, device="cpu")
    qqp = CrossEncoder(QQP_MODEL, device="cpu")
    engine = SimilarityEngine(embedder, nli, qqp)

    # Pre-parse and batch-encode all texts first for speed
    parsed_datasets: dict[str, list[QuerySignature]] = {
        cid: [parse_query(r["question"], lexicons[cid]) for r in rows]
        for cid, rows in datasets.items()
    }
    auto_cases = (
        generate_mutations(datasets["millennium"], lexicons["millennium"])
        + generate_mutations(datasets["thealienist"], lexicons["thealienist"])
    )
    all_eval_cases = auto_cases + CURATED_CASES
    parsed_cases = [
        (case, parse_query(case["orig"], lexicons[case["corpus"]]), parse_query(case["mut"], lexicons[case["corpus"]]))
        for case in all_eval_cases
    ]
    all_texts_to_embed = []
    for sigs in parsed_datasets.values():
        for sig in sigs:
            all_texts_to_embed.extend([sig.raw, sig.slotted_text])
    for _, sa, sb in parsed_cases:
        all_texts_to_embed.extend([sa.raw, sa.slotted_text, sb.raw, sb.slotted_text])
    print(f"[3/5] Batch-encoding {len(set(all_texts_to_embed))} unique texts (elapsed={time.perf_counter()-started:.1f}s)...", flush=True)
    engine.precompute_embeddings(all_texts_to_embed)

    # 1. All-pairs cross-collision audit on all 102 real questions
    print(f"[4/5] Evaluating 3,919 real pairs + {len(all_eval_cases)} mutation/curated cases (elapsed={time.perf_counter()-started:.1f}s)...", flush=True)
    all_pairs_hits: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_pairs_counts = {}
    for corpus_id, rows in datasets.items():
        sigs = parsed_datasets[corpus_id]
        n = len(rows)
        all_pairs_counts[corpus_id] = n * (n - 1) // 2
        for i in range(n):
            for j in range(i + 1, n):
                ev = engine.evaluate_pair(sigs[i], sigs[j])
                for vkey in ("hit_raw_085", "hit_phase1", "hit_phase2a_slot90", "hit_phase2b_nli", "hit_phase2c_qqp", "hit_phase2d_combo"):
                    if ev[vkey]:
                        all_pairs_hits[vkey].append({
                            "corpus": corpus_id,
                            "a": rows[i]["question"],
                            "b": rows[j]["question"],
                            "a_ds": rows[i]["dataset"],
                            "b_ds": rows[j]["dataset"],
                            **ev,
                        })

    # 2. Automated mutations + curated realistic suite
    evaluated: list[dict[str, Any]] = []
    for case, sa, sb in parsed_cases:
        ev = engine.evaluate_pair(sa, sb)
        evaluated.append({
            **case,
            "orig_canon": sa.canonical_text,
            "mut_canon": sb.canonical_text,
            "orig_slot": sa.slotted_text,
            "mut_slot": sb.slotted_text,
            "orig_ents": sorted(sa.entities),
            "mut_ents": sorted(sb.entities),
            "orig_intent": sa.intent,
            "mut_intent": sb.intent,
            "eval": ev,
        })
    print(f"[5/5] Running latency micro-benchmarks (elapsed={time.perf_counter()-started:.1f}s)...", flush=True)

    variants = ["hit_raw_085", "hit_phase1", "hit_phase2a_slot90", "hit_phase2b_nli", "hit_phase2c_qqp", "hit_phase2d_combo"]
    summary_all = {v: summarize_metrics(evaluated, v) for v in variants}
    summary_auto = {v: summarize_metrics(evaluated[:len(auto_cases)], v) for v in variants}
    summary_curated = {v: summarize_metrics(evaluated[len(auto_cases):], v) for v in variants}

    # 3. Warm micro-benchmarks (4 CPU threads, isolated from GPU/Docker)
    lex_m = lexicons["millennium"]
    sample_qs = [r["question"] for r in datasets["millennium"][:25]]
    # Warmup
    _ = parse_query(sample_qs[0], lex_m)
    _ = embedder.encode("warmup query", normalize_embeddings=True, show_progress_bar=False)
    _ = nli.predict([["who is lisbeth salander", "who is lisbeth salander"]], show_progress_bar=False)
    _ = qqp.predict([["who is lisbeth salander", "who is lisbeth salander"]], show_progress_bar=False)

    t_parse = []
    for i in range(500):
        t0 = time.perf_counter()
        parse_query(sample_qs[i % len(sample_qs)], lex_m)
        t_parse.append((time.perf_counter() - t0) * 1000)

    t_embed = []
    for i in range(40):
        t0 = time.perf_counter()
        embedder.encode(sample_qs[i % len(sample_qs)], normalize_embeddings=True, show_progress_bar=False)
        t_embed.append((time.perf_counter() - t0) * 1000)

    t_nli = []
    for i in range(20):
        t0 = time.perf_counter()
        nli.predict([["what was the nickname of mikael blomkvist", "what is mikael blomkvist s nickname"],
                     ["what is mikael blomkvist s nickname", "what was the nickname of mikael blomkvist"]], show_progress_bar=False)
        t_nli.append((time.perf_counter() - t0) * 1000)

    t_qqp = []
    for i in range(20):
        t0 = time.perf_counter()
        qqp.predict([["what was the nickname of mikael blomkvist", "what is mikael blomkvist s nickname"]], show_progress_bar=False)
        t_qqp.append((time.perf_counter() - t0) * 1000)

    latency_ms = {
        "threads": 4,
        "parse_canonicalize": {"median": round(float(np.median(t_parse)), 4), "p95": round(float(np.percentile(t_parse, 95)), 4)},
        "embed_multi_qa_minilm": {"median": round(float(np.median(t_embed)), 2), "p95": round(float(np.percentile(t_embed, 95)), 2)},
        "nli_bidir_2pairs_fp32": {"median": round(float(np.median(t_nli)), 2), "p95": round(float(np.percentile(t_nli, 95)), 2)},
        "qqp_1pair_fp32": {"median": round(float(np.median(t_qqp)), 2), "p95": round(float(np.percentile(t_qqp, 95)), 2)},
    }

    output = {
        "meta": {
            "corpora": {k: len(v) for k, v in datasets.items()},
            "lexicon_sizes": {k: {"aliases": len(v.alias_map), "lowercase_vocab": len(v.lowercase_vocab)} for k, v in lexicons.items()},
            "total_real_questions": sum(len(v) for v in datasets.values()),
            "all_pairs_total": all_pairs_counts,
            "auto_mutation_cases": len(auto_cases),
            "curated_cases": len(CURATED_CASES),
            "models": {"embedder": EMBED_MODEL, "nli": NLI_MODEL, "qqp": QQP_MODEL},
            "elapsed_seconds": round(time.perf_counter() - started, 2),
        },
        "latency_ms": latency_ms,
        "all_pairs_hit_counts": {k: len(v) for k, v in all_pairs_hits.items()},
        "all_pairs_hits": dict(all_pairs_hits),
        "summary_all": summary_all,
        "summary_auto": summary_auto,
        "summary_curated": summary_curated,
        "evaluated_cases": evaluated,
    }

    out_path = OUT_DIR / "results.json"
    out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")

    # Print compact console summary
    print("=== META ===", json.dumps(output["meta"], indent=2))
    print("=== LATENCY (ms, 4 CPU threads FP32) ===", json.dumps(latency_ms, indent=2))
    print("=== ALL-PAIRS REAL DATASET HITS (out of 3,919 pairs) ===")
    for k, v in output["all_pairs_hit_counts"].items():
        print(f"  {k:22s}: {v} hits")
    print("\n=== SUMMARY ALL CASES ===")
    for v in variants:
        s = summary_all[v]
        print(f"  {v:22s}: P={s['precision']:.4f} R={s['recall']:.4f} FPR={s['fpr']:.4f} (TP={s['tp']} FP={s['fp']} TN={s['tn']} FN={s['fn']})")
    print("\n=== SUMMARY CURATED CASES ===")
    for v in variants:
        s = summary_curated[v]
        print(f"  {v:22s}: P={s['precision']:.4f} R={s['recall']:.4f} FPR={s['fpr']:.4f} (TP={s['tp']} FP={s['fp']} TN={s['tn']} FN={s['fn']})")


if __name__ == "__main__":
    main()
