"""Duplicate and near-duplicate detection across English, Tamil, and bilingual questions."""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from vinaa_vangi.models.question import QuestionRecord, ReviewStatus
from vinaa_vangi.services.question_store import get_question, list_questions, save_question_record

# Cross-lingual STEM concept map to detect EN <-> Tamil semantic equivalents
BILINGUAL_CONCEPT_MAP: dict[str, str] = {
    "newton": "c_newton",
    "நியூட்டன்": "c_newton",
    "inertia": "c_inertia",
    "நிலைமம்": "c_inertia",
    "force": "c_force",
    "விசை": "c_force",
    "mass": "c_mass",
    "நிறை": "c_mass",
    "acceleration": "c_accel",
    "முடுக்கம்": "c_accel",
    "velocity": "c_velocity",
    "திசைவேகம்": "c_velocity",
    "speed": "c_speed",
    "வேகம்": "c_speed",
    "momentum": "c_momentum",
    "உந்தம்": "c_momentum",
    "pressure": "c_pressure",
    "அழுத்தம்": "c_pressure",
    "density": "c_density",
    "அடர்த்தி": "c_density",
    "current": "c_current",
    "மின்னோட்டம்": "c_current",
    "voltage": "c_voltage",
    "மின்னழுத்தம்": "c_voltage",
    "resistance": "c_resistance",
    "மின்தடை": "c_resistance",
    "ohm": "c_ohm",
    "ஓம்": "c_ohm",
    "polynomial": "c_poly",
    "பல்லுறுப்புக்கோவை": "c_poly",
    "quadratic": "c_quad",
    "இருபடி": "c_quad",
    "equation": "c_eq",
    "சமன்பாடு": "c_eq",
    "roots": "c_roots",
    "மூலங்கள்": "c_roots",
    "triangle": "c_tri",
    "முக்கோணம்": "c_tri",
    "circle": "c_circle",
    "வட்டம்": "c_circle",
    "area": "c_area",
    "பரப்பளவு": "c_area",
    "volume": "c_vol",
    "கனஅளவு": "c_vol",
    "perimeter": "c_perim",
    "சுற்றளவு": "c_perim",
    "ratio": "c_ratio",
    "விகிதம்": "c_ratio",
    "probability": "c_prob",
    "நிகழ்தகவு": "c_prob",
    "mean": "c_mean",
    "சராசரி": "c_mean",
    "median": "c_median",
    "இடைநிலை": "c_median",
    "atom": "c_atom",
    "அணு": "c_atom",
    "acid": "c_acid",
    "அமிலம்": "c_acid",
    "base": "c_base",
    "காரம்": "c_base",
    "cell": "c_cell",
    "செல்": "c_cell",
    "mitochondria": "c_mito",
    "மைட்டோகாண்ட்ரியா": "c_mito",
    "photosynthesis": "c_photo",
    "ஒளிச்சேர்க்கை": "c_photo",
    "refraction": "c_refract",
    "ஒளிவிலகல்": "c_refract",
    "reflection": "c_reflect",
    "ஒளிஎதிரொளிப்பு": "c_reflect",
    "heat": "c_heat",
    "வெப்பம்": "c_heat",
    "temperature": "c_temp",
    "வெப்பநிலை": "c_temp",
    "set": "c_set",
    "கணம்": "c_set",
    "complement": "c_comp",
    "நிரப்பி": "c_comp",
}

STOPWORDS = {
    "the", "a", "an", "is", "are", "of", "in", "to", "and", "or", "for", "with", "on", "at",
    "find", "state", "what", "which", "calculate", "define", "write", "explain", "if", "then",
    "என்ன", "எது", "கூறுக", "காண்க", "எழுதுக", "விளக்குக", "எனில்", "மற்றும்", "ஒரு",
}


def _tokenize_text(text: str) -> list[str]:
    clean = (text or "").lower().replace("$", " ").replace("\\", " ")
    # Extract English words, Tamil words, and math/numeric tokens
    raw_tokens = re.findall(r"[\u0b80-\u0bff]+|[a-z0-9]+(?:\.[0-9]+)?", clean)
    tokens: list[str] = []
    for tok in raw_tokens:
        if tok in STOPWORDS:
            continue
        # Map Tamil inflected stems by prefix match against concept map
        mapped = BILINGUAL_CONCEPT_MAP.get(tok)
        if not mapped and any("\u0b80" <= ch <= "\u0bff" for ch in tok):
            for k, v in BILINGUAL_CONCEPT_MAP.items():
                if any("\u0b80" <= ch <= "\u0bff" for ch in k) and (tok.startswith(k) or k.startswith(tok[:4])):
                    mapped = v
                    break
        tokens.append(mapped or tok)
    return tokens


def _char_trigrams(text: str) -> Counter[str]:
    norm = re.sub(r"\s+", " ", (text or "").lower().strip())
    if len(norm) < 3:
        return Counter([norm]) if norm else Counter()
    return Counter(norm[i : i + 3] for i in range(len(norm) - 2))


def _cosine_counter(c1: Counter[str], c2: Counter[str]) -> float:
    if not c1 or not c2:
        return 0.0
    common = set(c1.keys()) & set(c2.keys())
    dot = sum(c1[k] * c2[k] for k in common)
    if dot == 0:
        return 0.0
    n1 = math.sqrt(sum(v * v for v in c1.values()))
    n2 = math.sqrt(sum(v * v for v in c2.values()))
    return dot / (n1 * n2)


def compute_question_similarity(q1: QuestionRecord, q2: QuestionRecord) -> dict[str, Any]:
    """Compute EN, Tamil, and cross-lingual semantic similarity between two questions."""
    en_tri_sim = _cosine_counter(_char_trigrams(q1.stem.en), _char_trigrams(q2.stem.en))
    ta_tri_sim = _cosine_counter(_char_trigrams(q1.stem.ta), _char_trigrams(q2.stem.ta))

    tok1 = Counter(_tokenize_text(f"{q1.stem.en} {q1.stem.ta} {q1.math_expression} {q1.correct_answer.en}"))
    tok2 = Counter(_tokenize_text(f"{q2.stem.en} {q2.stem.ta} {q2.math_expression} {q2.correct_answer.en}"))
    sem_sim = _cosine_counter(tok1, tok2)

    # Exact math expression match boosts confidence
    math_match = bool(
        q1.math_expression.strip()
        and q2.math_expression.strip()
        and re.sub(r"\s+", "", q1.math_expression) == re.sub(r"\s+", "", q2.math_expression)
    )

    score = max(en_tri_sim, ta_tri_sim, sem_sim)
    if math_match and score >= 0.4:
        score = min(1.0, score + 0.2)

    match_kind = "semantic_bilingual"
    if en_tri_sim >= max(ta_tri_sim, sem_sim):
        match_kind = "english_text"
    elif ta_tri_sim >= max(en_tri_sim, sem_sim):
        match_kind = "tamil_text"

    return {
        "score": round(score, 3),
        "en_similarity": round(en_tri_sim, 3),
        "ta_similarity": round(ta_tri_sim, 3),
        "semantic_similarity": round(sem_sim, 3),
        "match_kind": match_kind,
    }


def find_duplicates_for_question(
    target: QuestionRecord,
    candidates: Optional[list[QuestionRecord]] = None,
    threshold: float = 0.62,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    pool = candidates if candidates is not None else list_questions(limit=2000, db_path=db_path)
    matches = []
    for cand in pool:
        if cand.id == target.id:
            continue
        if cand.subject != target.subject and target.subject and cand.subject:
            continue
        sim = compute_question_similarity(target, cand)
        if sim["score"] >= threshold:
            matches.append(
                {
                    "question_id": cand.id,
                    "stem_en": cand.stem.en,
                    "stem_ta": cand.stem.ta,
                    "status": cand.status.value,
                    "chapter": cand.chapter,
                    **sim,
                }
            )
    matches.sort(key=lambda m: m["score"], reverse=True)
    return matches[:15]


def scan_bank_duplicates(
    threshold: float = 0.72,
    subject: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    pool = list_questions(subject=subject, limit=2000, db_path=db_path)
    # Inverted index on concept/word tokens for fast candidate pairing
    token_buckets: dict[str, list[int]] = {}
    q_tokens: list[set[str]] = []
    for idx, q in enumerate(pool):
        toks = set(_tokenize_text(f"{q.stem.en} {q.stem.ta} {q.math_expression}"))
        q_tokens.append(toks)
        for t in toks:
            token_buckets.setdefault(t, []).append(idx)

    seen_pairs: set[tuple[int, int]] = set()
    results: list[dict[str, Any]] = []
    for i, q1 in enumerate(pool):
        cand_indices: set[int] = set()
        for t in q_tokens[i]:
            bucket = token_buckets.get(t, [])
            if len(bucket) <= 40:
                cand_indices.update(bucket)
        for j in cand_indices:
            if j <= i:
                continue
            if (i, j) in seen_pairs:
                continue
            seen_pairs.add((i, j))
            q2 = pool[j]
            if q1.subject != q2.subject:
                continue
            sim = compute_question_similarity(q1, q2)
            if sim["score"] >= threshold:
                results.append(
                    {
                        "question_a": q1.id,
                        "question_b": q2.id,
                        "stem_a_en": q1.stem.en,
                        "stem_b_en": q2.stem.en,
                        "stem_a_ta": q1.stem.ta,
                        "stem_b_ta": q2.stem.ta,
                        **sim,
                    }
                )
    results.sort(key=lambda r: r["score"], reverse=True)
    return results


def resolve_duplicate(
    primary_id: str,
    duplicate_id: str,
    action: Literal["link", "merge"] = "link",
    actor_name: str = "HOD",
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    primary = get_question(primary_id, db_path=db_path)
    dup = get_question(duplicate_id, db_path=db_path)
    if not primary or not dup:
        raise ValueError("One or both questions not found.")

    now = datetime.now(timezone.utc).isoformat()
    if duplicate_id not in primary.linked_duplicate_ids:
        primary.linked_duplicate_ids.append(duplicate_id)
    if primary_id not in dup.linked_duplicate_ids:
        dup.linked_duplicate_ids.append(primary_id)

    if action == "merge":
        if not primary.stem.ta and dup.stem.ta:
            primary.stem.ta = dup.stem.ta
        if not primary.stem.en and dup.stem.en:
            primary.stem.en = dup.stem.en
        primary.free_tags = list(dict.fromkeys([*primary.free_tags, *dup.free_tags]))
        dup.status = ReviewStatus.RETIRED
        dup.version += 1
        dup.updated_at = now
        save_question_record(
            dup,
            edited_by=actor_name,
            change_summary=f"Merged into {primary_id} and retired",
            db_path=db_path,
        )
    else:
        dup.version += 1
        dup.updated_at = now
        save_question_record(
            dup,
            edited_by=actor_name,
            change_summary=f"Linked as duplicate variant of {primary_id}",
            db_path=db_path,
        )

    primary.version += 1
    primary.updated_at = now
    save_question_record(
        primary,
        edited_by=actor_name,
        change_summary=f"{action.title()}ed duplicate {duplicate_id}",
        db_path=db_path,
    )
    return {"action": action, "primary_id": primary_id, "duplicate_id": duplicate_id, "dup_status": dup.status.value}
