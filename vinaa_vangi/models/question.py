"""Question bank domain models covering bilingual Tamil/English content, 13 question types,
marking schemes, math/science notation, metadata, and review workflow state.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator


class QuestionType(str, Enum):
    MCQ_SINGLE = "mcq_single"
    MCQ_MULTI = "mcq_multi"
    TRUE_FALSE = "true_false"
    FILL_BLANK = "fill_blank"
    MATCH_FOLLOWING = "match_following"
    ONE_WORD = "one_word"
    SHORT_ANSWER = "short_answer"
    LONG_ANSWER = "long_answer"
    CASE_BASED = "case_based"
    ASSERTION_REASON = "assertion_reason"
    NUMERICAL = "numerical"
    DIAGRAM_LABEL = "diagram_label"
    UNSEEN_PASSAGE = "unseen_passage"


class CognitiveLevel(str, Enum):
    REMEMBER = "remember"
    UNDERSTAND = "understand"
    APPLY = "apply"
    ANALYSE = "analyse"
    EVALUATE = "evaluate"
    CREATE = "create"


class DifficultyLevel(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class ReviewStatus(str, Enum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    RETIRED = "retired"


class SourceType(str, Enum):
    OWN = "own"
    ADAPTED = "adapted"
    PREVIOUS_PAPER = "previous_paper"
    TEXTBOOK = "textbook"
    IMPORTED = "imported"


class BilingualText(BaseModel):
    en: str = ""
    ta: str = ""


class DiagramAsset(BaseModel):
    asset_id: str = ""
    filename: str = ""
    mime_type: str = "image/svg+xml"
    data_uri: str = ""  # base64 or inline svg data URI
    alt_en: str = ""
    alt_ta: str = ""
    width_percent: int = Field(default=60, ge=10, le=100)


class QuestionOption(BaseModel):
    key: str  # "A", "B", "C", "D"
    en: str = ""
    ta: str = ""
    is_correct: bool = False
    distractor_feedback_en: str = ""
    distractor_feedback_ta: str = ""


class MatchPair(BaseModel):
    left_en: str
    left_ta: str = ""
    right_en: str
    right_ta: str = ""


class MarkingStep(BaseModel):
    step_no: int = 1
    description_en: str
    description_ta: str = ""
    marks: float = Field(gt=0)


class NumericalSpec(BaseModel):
    formula: str = ""  # e.g. "V / I" or "2*x + 3"
    variables: dict[str, float] = Field(default_factory=dict)
    expected_value: Optional[float] = None
    unit: str = ""
    tolerance: float = 0.01  # absolute or relative tolerance
    tolerance_mode: Literal["absolute", "percent"] = "absolute"


class SubPart(BaseModel):
    label: str  # "a", "b", "i", "ii"
    question_type: QuestionType = QuestionType.SHORT_ANSWER
    stem: BilingualText = Field(default_factory=BilingualText)
    options: list[QuestionOption] = Field(default_factory=list)
    marks: float = Field(default=1.0, gt=0)
    answer: BilingualText = Field(default_factory=BilingualText)
    marking_steps: list[MarkingStep] = Field(default_factory=list)


class SymbolicCheckResult(BaseModel):
    checked: bool = False
    verified: Optional[bool] = None
    method: str = ""
    computed_result: str = ""
    discrepancy: str = ""


class UsageRecord(BaseModel):
    paper_id: str
    paper_title: str = ""
    used_at: str


class EmpiricalStats(BaseModel):
    sample_size: int = 0
    difficulty_index_p: Optional[float] = None
    discrimination_d: Optional[float] = None
    point_biserial: Optional[float] = None
    omission_rate: Optional[float] = None
    derived_difficulty: Optional[DifficultyLevel] = None
    confidence: Literal["none", "low", "moderate", "high"] = "none"
    last_analyzed_at: Optional[str] = None
    history: list[dict[str, Any]] = Field(default_factory=list)


class QuestionCreate(BaseModel):
    question_type: QuestionType = QuestionType.MCQ_SINGLE
    stem: BilingualText
    passage: BilingualText = Field(default_factory=BilingualText)  # for case_based / unseen_passage
    assertion: BilingualText = Field(default_factory=BilingualText)  # for assertion_reason
    reason: BilingualText = Field(default_factory=BilingualText)
    options: list[QuestionOption] = Field(default_factory=list)
    match_pairs: list[MatchPair] = Field(default_factory=list)
    sub_parts: list[SubPart] = Field(default_factory=list)
    tables: list[list[list[str]]] = Field(default_factory=list)
    code_block: str = ""
    code_language: str = ""
    diagrams: list[DiagramAsset] = Field(default_factory=list)

    # Answer & Marking Scheme
    correct_answer: BilingualText = Field(default_factory=BilingualText)
    accepted_alternatives: list[str] = Field(default_factory=list)
    common_wrong_answers: list[dict[str, str]] = Field(default_factory=list)
    marking_steps: list[MarkingStep] = Field(default_factory=list)
    numerical_spec: Optional[NumericalSpec] = None
    math_expression: str = ""  # optional LaTeX expression for SymPy verification

    # Internal choice & optional grouping
    allow_internal_choice: bool = False
    or_alternative_question_id: Optional[str] = None
    is_optional: bool = False

    # Metadata & Tags
    subject: str = "Mathematics"
    grade: str = "Class 9"
    board: str = "Tamil Nadu State Board"
    unit: str = "Unit 1"
    chapter: str = "Algebra"
    topic: str = "Polynomials"
    learning_outcome: str = ""
    cognitive_level: CognitiveLevel = CognitiveLevel.UNDERSTAND
    marks: float = Field(default=1.0, gt=0)
    expected_time_min: float = Field(default=2.0, gt=0)
    difficulty: DifficultyLevel = DifficultyLevel.MEDIUM
    language: Literal["bilingual", "en", "ta"] = "bilingual"
    calculator_allowed: bool = False
    department: str = "General"
    bank_scope: Literal["school", "personal"] = "school"
    free_tags: list[str] = Field(default_factory=list)

    # Provenance & Copyright
    source_type: SourceType = SourceType.OWN
    source_detail: str = "Original question authored for Vinaa Vangi"
    teacher_copyright_confirmed: bool = True

    # AI metadata
    ai_generated: bool = False
    ai_model_used: str = ""

    @field_validator("stem")
    @classmethod
    def stem_must_have_content(cls, v: BilingualText) -> BilingualText:
        if not (v.en.strip() or v.ta.strip()):
            raise ValueError("Question stem must include English or Tamil text.")
        return v


class QuestionRecord(QuestionCreate):
    id: str
    status: ReviewStatus = ReviewStatus.DRAFT
    author_id: str = "teacher-1"
    author_name: str = "Anitha R."
    reviewer_id: Optional[str] = None
    reviewer_name: Optional[str] = None
    second_reviewer_id: Optional[str] = None
    second_reviewer_name: Optional[str] = None
    symbolic_check: SymbolicCheckResult = Field(default_factory=SymbolicCheckResult)
    usage_history: list[UsageRecord] = Field(default_factory=list)
    empirical_stats: EmpiricalStats = Field(default_factory=EmpiricalStats)
    linked_duplicate_ids: list[str] = Field(default_factory=list)
    frozen_due_to_leak: bool = False
    version: int = 1
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class QuestionUpdate(BaseModel):
    question_type: Optional[QuestionType] = None
    stem: Optional[BilingualText] = None
    passage: Optional[BilingualText] = None
    assertion: Optional[BilingualText] = None
    reason: Optional[BilingualText] = None
    options: Optional[list[QuestionOption]] = None
    match_pairs: Optional[list[MatchPair]] = None
    sub_parts: Optional[list[SubPart]] = None
    tables: Optional[list[list[list[str]]]] = None
    code_block: Optional[str] = None
    code_language: Optional[str] = None
    diagrams: Optional[list[DiagramAsset]] = None
    correct_answer: Optional[BilingualText] = None
    accepted_alternatives: Optional[list[str]] = None
    common_wrong_answers: Optional[list[dict[str, str]]] = None
    marking_steps: Optional[list[MarkingStep]] = None
    numerical_spec: Optional[NumericalSpec] = None
    math_expression: Optional[str] = None
    allow_internal_choice: Optional[bool] = None
    or_alternative_question_id: Optional[str] = None
    is_optional: Optional[bool] = None
    subject: Optional[str] = None
    grade: Optional[str] = None
    board: Optional[str] = None
    unit: Optional[str] = None
    chapter: Optional[str] = None
    topic: Optional[str] = None
    learning_outcome: Optional[str] = None
    cognitive_level: Optional[CognitiveLevel] = None
    marks: Optional[float] = Field(default=None, gt=0)
    expected_time_min: Optional[float] = Field(default=None, gt=0)
    difficulty: Optional[DifficultyLevel] = None
    language: Optional[Literal["bilingual", "en", "ta"]] = None
    calculator_allowed: Optional[bool] = None
    department: Optional[str] = None
    bank_scope: Optional[Literal["school", "personal"]] = None
    free_tags: Optional[list[str]] = None
    source_type: Optional[SourceType] = None
    source_detail: Optional[str] = None
    teacher_copyright_confirmed: Optional[bool] = None
    change_summary: str = "Updated question"
