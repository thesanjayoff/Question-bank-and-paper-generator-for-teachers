"""Authoring quality checks for English and Tamil questions."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from vinaa_vangi.models.question import (
    CognitiveLevel,
    DifficultyLevel,
    QuestionCreate,
    QuestionType,
)


class QualityWarning(BaseModel):
    code: str
    severity: str  # "error", "warning", "info"
    message_en: str
    message_ta: str


GIVEAWAY_PATTERNS_EN = [
    r"\ball of the above\b",
    r"\bnone of the above\b",
    r"\bboth [a-d] and [a-d]\b",
    r"\ball the above\b",
]
GIVEAWAY_PATTERNS_TA = [
    "மேற்கண்ட அனைத்தும்",
    "மேற்கூறிய அனைத்தும்",
    "இவற்றில் எதுவுமில்லை",
    "அனைத்தும் சரி",
]
AMBIGUOUS_WORDS_EN = ["always", "never", "sometimes", "usually", "not incorrect", "except not"]
INCLUSIVE_FLAGS_EN = {
    r"\bmankind\b": "humankind / humanity",
    r"\bmanpower\b": "workforce / personnel",
    r"\bchairman\b": "chairperson",
    r"\bhe/she\b": "they",
    r"\bpoliceman\b": "police officer",
}
COMMON_TYPOS_EN = {
    "teh": "the",
    "recieve": "receive",
    "seperate": "separate",
    "occured": "occurred",
    "caluclate": "calculate",
    "equaton": "equation",
    "definaton": "definition",
}


def _estimate_reading_level_en(text: str) -> dict[str, Any]:
    words = re.findall(r"[A-Za-z]+", text)
    if not words:
        return {"word_count": 0, "avg_word_len": 0.0, "grade_hint": "n/a"}
    sentences = max(1, len(re.split(r"[.!?]+", text.strip())))
    avg_words_per_sent = len(words) / sentences
    avg_word_len = sum(len(w) for w in words) / len(words)
    level = "simple" if avg_words_per_sent <= 16 and avg_word_len <= 5.2 else (
        "moderate" if avg_words_per_sent <= 24 else "complex"
    )
    return {
        "word_count": len(words),
        "avg_sentence_words": round(avg_words_per_sent, 1),
        "avg_word_len": round(avg_word_len, 2),
        "level": level,
    }


def run_quality_checks(q: QuestionCreate) -> dict[str, Any]:
    warnings: list[QualityWarning] = []
    en = (q.stem.en or "").strip()
    ta = (q.stem.ta or "").strip()

    # 1. Missing answer or marks
    if q.marks <= 0:
        warnings.append(
            QualityWarning(
                code="missing_marks",
                severity="error",
                message_en="Question marks must be greater than zero.",
                message_ta="வினாவின் மதிப்பெண் பூஜ்ஜியத்தை விட அதிகமாக இருக்க வேண்டும்.",
            )
        )

    has_correct_option = any(o.is_correct for o in q.options)
    has_text_answer = bool((q.correct_answer.en or "").strip() or (q.correct_answer.ta or "").strip())
    has_sub_answers = bool(q.sub_parts and all((sp.answer.en or sp.answer.ta or any(o.is_correct for o in sp.options)) for sp in q.sub_parts))
    has_numerical = bool(q.numerical_spec and q.numerical_spec.expected_value is not None)
    if not (has_correct_option or has_text_answer or has_sub_answers or has_numerical or q.match_pairs):
        warnings.append(
            QualityWarning(
                code="missing_answer",
                severity="error",
                message_en="Missing correct answer, model answer, or marking key.",
                message_ta="சரியான விடை அல்லது மாதிரி விடை குறிப்பிடப்படவில்லை.",
            )
        )

    # 2. MCQ checks: duplicate options, giveaway patterns, option length balance
    if q.question_type in (QuestionType.MCQ_SINGLE, QuestionType.MCQ_MULTI):
        if len(q.options) < 3:
            warnings.append(
                QualityWarning(
                    code="too_few_options",
                    severity="warning",
                    message_en="MCQs should normally have at least 3 or 4 options.",
                    message_ta="பல்தேர்வு வினாவிற்கு குறைந்தது 3 அல்லது 4 விருப்பங்கள் இருக்க வேண்டும்.",
                )
            )
        seen_en: set[str] = set()
        seen_ta: set[str] = set()
        lengths: list[int] = []
        for opt in q.options:
            oen = opt.en.strip().lower()
            ota = opt.ta.strip()
            if oen:
                if oen in seen_en:
                    warnings.append(
                        QualityWarning(
                            code="duplicate_option",
                            severity="error",
                            message_en=f"Duplicate English option detected: '{opt.en}'.",
                            message_ta=f"ஒரே மாதிரியான ஆங்கில விருப்பம் உள்ளது: '{opt.en}'.",
                        )
                    )
                seen_en.add(oen)
                lengths.append(len(oen))
            if ota:
                if ota in seen_ta:
                    warnings.append(
                        QualityWarning(
                            code="duplicate_option_ta",
                            severity="error",
                            message_en=f"Duplicate Tamil option detected: '{opt.ta}'.",
                            message_ta=f"ஒரே மாதிரியான தமிழ் விருப்பம் உள்ளது: '{opt.ta}'.",
                        )
                    )
                seen_ta.add(ota)

            for pat in GIVEAWAY_PATTERNS_EN:
                if re.search(pat, oen):
                    warnings.append(
                        QualityWarning(
                            code="giveaway_option",
                            severity="warning",
                            message_en=f"Avoid giveaway option pattern '{opt.en}'.",
                            message_ta=f"எளிதில் ஊகிக்கக்கூடிய விருப்பத்தை தவிர்க்கவும்: '{opt.en}'.",
                        )
                    )
            for pat_ta in GIVEAWAY_PATTERNS_TA:
                if pat_ta in ota:
                    warnings.append(
                        QualityWarning(
                            code="giveaway_option_ta",
                            severity="warning",
                            message_en=f"Avoid Tamil giveaway option pattern '{opt.ta}'.",
                            message_ta=f"தவிர்க்க வேண்டிய விருப்பம்: '{opt.ta}'.",
                        )
                    )

        if len(lengths) >= 3 and min(lengths) > 0 and max(lengths) > 2.5 * (sum(lengths) / len(lengths)):
            warnings.append(
                QualityWarning(
                    code="option_length_imbalance",
                    severity="info",
                    message_en="One MCQ option is much longer than the others (possible clue).",
                    message_ta="ஒரு விருப்பம் மற்றவற்றை விட மிகவும் நீளமாக உள்ளது; சமநிலையை சரிபார்க்கவும்.",
                )
            )

    # 3. Ambiguity & clarity hints
    en_low = en.lower()
    for word in AMBIGUOUS_WORDS_EN:
        if re.search(rf"\b{re.escape(word)}\b", en_low):
            warnings.append(
                QualityWarning(
                    code="ambiguity_hint",
                    severity="info",
                    message_en=f"Ambiguous or absolute term '{word}' used in stem; verify clarity.",
                    message_ta=f"வினாவில் தெளிவற்ற சொல் '{word}' உள்ளது; தெளிவை சரிபார்க்கவும்.",
                )
            )

    # 4. Grammar & spelling checks (EN & Tamil)
    if re.search(r"\b(\w+)\s+\1\b", en_low):
        warnings.append(
            QualityWarning(
                code="repeated_word_en",
                severity="warning",
                message_en="Repeated consecutive word found in English stem.",
                message_ta="ஆங்கில வினாவில் ஒரே சொல் தொடர்ந்து இருமுறை வந்துள்ளது.",
            )
        )
    for typo, fix in COMMON_TYPOS_EN.items():
        if re.search(rf"\b{typo}\b", en_low):
            warnings.append(
                QualityWarning(
                    code="spelling_en",
                    severity="warning",
                    message_en=f"Possible misspelling '{typo}' (did you mean '{fix}'?).",
                    message_ta=f"ஆங்கில எழுத்துப்பிழை இருக்கலாம்: '{typo}' -> '{fix}'.",
                )
            )
    if "  " in en or "  " in ta:
        warnings.append(
            QualityWarning(
                code="double_spaces",
                severity="info",
                message_en="Multiple consecutive spaces found in stem.",
                message_ta="வினாவில் தேவையற்ற இரட்டை இடைவெளிகள் உள்ளன.",
            )
        )
    # Tamil Unicode validity checks (e.g., stray combining marks at word start or consecutive pulli)
    if ta and re.search(r"[\u0bcd\u0bbe-\u0bcd]{2,}", ta):
        # Allow valid pulli+consonant, flag consecutive identical vowel signs or double pulli
        if "\u0bcd\u0bcd" in ta or re.search(r"([\u0bbe-\u0bcc])\1", ta):
            warnings.append(
                QualityWarning(
                    code="tamil_orthography",
                    severity="warning",
                    message_en="Invalid repeated Tamil vowel sign or double pulli (்) detected.",
                    message_ta="தமிழ் எழுத்துகளில் தொடர்ச்சியான புள்ளி (்) அல்லது உயிர்க்குறி பிழை உள்ளது.",
                )
            )

    # 5. Difficulty vs Bloom's cognitive level mismatch
    if q.cognitive_level == CognitiveLevel.REMEMBER and q.difficulty == DifficultyLevel.HARD:
        warnings.append(
            QualityWarning(
                code="bloom_difficulty_mismatch",
                severity="warning",
                message_en="Recall ('Remember') questions are rarely 'Hard' unless multi-step; verify difficulty.",
                message_ta="'நினைவுகூர்தல்' நிலை வினா 'கடினம்' எனக் குறிக்கப்பட்டுள்ளது; சரிபார்க்கவும்.",
            )
        )
    if q.cognitive_level in (CognitiveLevel.EVALUATE, CognitiveLevel.CREATE) and q.difficulty == DifficultyLevel.EASY:
        warnings.append(
            QualityWarning(
                code="bloom_difficulty_mismatch",
                severity="warning",
                message_en=f"Higher-order '{q.cognitive_level.value}' question tagged 'Easy'; verify alignment.",
                message_ta="உயர் அறிவுநிலை வினா 'எளிமை' எனக் குறிக்கப்பட்டுள்ளது; சரிபார்க்கவும்.",
            )
        )

    # 6. Inclusive language check
    for pat, suggestion in INCLUSIVE_FLAGS_EN.items():
        if re.search(pat, en_low):
            warnings.append(
                QualityWarning(
                    code="inclusive_language",
                    severity="info",
                    message_en=f"Consider gender-inclusive phrasing: '{suggestion}'.",
                    message_ta=f"பாலின சமத்துவச் சொல்லைப் பயன்படுத்தலாம்: '{suggestion}'.",
                )
            )

    # 7. Bilingual completeness
    if q.language == "bilingual" and (not en or not ta):
        warnings.append(
            QualityWarning(
                code="missing_translation",
                severity="warning",
                message_en="Bilingual question is missing Tamil or English translation.",
                message_ta="இருமொழி வினாவில் தமிழ் அல்லது ஆங்கில மொழிபெயர்ப்பு விடுபட்டுள்ளது.",
            )
        )

    reading = _estimate_reading_level_en(en)
    if reading.get("level") == "complex" and q.grade in ("Class 6", "Class 7", "Class 8"):
        warnings.append(
            QualityWarning(
                code="reading_level_high",
                severity="info",
                message_en="Sentence structure may be complex for middle-school grade level.",
                message_ta="வாக்கிய அமைப்பு வகுப்பு நிலைக்கு சற்று கடினமாக இருக்கலாம்.",
            )
        )

    return {
        "passed": not any(w.severity == "error" for w in warnings),
        "error_count": sum(1 for w in warnings if w.severity == "error"),
        "warning_count": sum(1 for w in warnings if w.severity == "warning"),
        "reading_level": reading,
        "items": [w.model_dump() for w in warnings],
    }
