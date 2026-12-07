"""Deterministic frozen sample selection and review template, without inference."""
from app.entity_cards.build import windows_from_sources
from app.entity_cards.contract import digest

MANDATORY = ["final_member_ownership", "conflicting_percentages", "different_times_employers", "direct_properties",
             "first_name_vs_nickname", "adopted_alias", "ambiguous_names", "forged_sender", "allegation_vs_fact",
             "multi_passage_support", "pronoun_resolution", "other_fallback", "paragraph_ranges"]


def select_sample(sources, targeted):
    """targeted: reviewed [{members:[...], cases:[...], rationale:...}], >=12 windows.

    Selection itself is offline. Corpus review/acceptance is never inferred from these labels.
    """
    windows = windows_from_sources(sources)
    inventory = {tuple(w): w for w in windows}
    if len(targeted) < 12:
        raise ValueError("sample requires at least 12 explicitly targeted windows")
    chosen, covered = {}, set()
    for record in targeted:
        key = tuple(record["members"])
        if key not in inventory or not record.get("rationale"):
            raise ValueError("targeted sample must name exact existing windows with rationale")
        if key in chosen:
            raise ValueError("duplicate targeted window")
        if set(record["cases"]) - set(MANDATORY):
            raise ValueError("unknown mandatory case label")
        covered.update(record["cases"])
        chosen[key] = record | {"selection": "targeted"}
    if covered != set(MANDATORY):
        raise ValueError("expand targeted sample to cover: " + ", ".join(sorted(set(MANDATORY) - covered)))
    remaining = [w for w in windows if tuple(w) not in chosen]
    # Deterministic, round-robin across books, ranked by immutable source/window identities.
    by_book = {}
    for window in remaining:
        by_book.setdefault(next(iter(window.values()))["book_file"], []).append(window)
    for book in by_book:
        by_book[book].sort(key=lambda w: digest([(pid, row["text_checksum"]) for pid,row in w.items()]))
    held_out = []
    while len(held_out) < 12 and any(by_book.values()):
        for book in sorted(by_book):
            if by_book[book] and len(held_out) < 12:
                held_out.append(by_book[book].pop(0))
    if len(held_out) != 12:
        raise ValueError("not enough held-out windows")
    for window in held_out:
        chosen[tuple(window)] = {"members": list(window), "cases": [], "rationale": "deterministic held-out window across books", "selection": "held_out"}
    records = list(chosen.values())
    return {"sample_id": digest(records), "windows": records, "review_status": "unreviewed",
            "review_required": {"all_claims_and_omissions": True, "baseline_labels": [], "mandatory_cases": MANDATORY}}
