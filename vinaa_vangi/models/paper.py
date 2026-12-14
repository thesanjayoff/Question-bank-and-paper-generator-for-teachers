"""Domain models for Blueprints (Table of Specification) and Generated Question Papers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

from vinaa_vangi.models.question import QuestionRecord


class SectionRule(BaseModel):
    code: str  # e.g., "A", "B", "C"
    title_en: str
    title_ta: str = ""
    question_types: list[str]
    count: int = Field(ge=1)
    marks_per_question: float = Field(gt=0)
    internal_choice_count: int = 0
    internal_choice_same_chapter: bool = True
    internal_choice_same_level: bool = True
    instructions_en: str = ""
    instructions_ta: str = ""


class ChapterWeightage(BaseModel):
    chapter: str
    min_marks: float = 0.0
    max_marks: float = 100.0
    required: bool = False


class BlueprintSpec(BaseModel):
    id: str
    name: str
    subject: str
    grade: str
    board: str = "Tamil Nadu State Board"
    total_marks: float = Field(gt=0)
    duration_minutes: int = Field(default=150, ge=15)
    language_mode: Literal["bilingual_side_by_side", "bilingual_stacked", "en", "ta"] = "bilingual_side_by_side"
    calculator_allowed: bool = False
    diagrams_allowed: bool = True
    general_instructions_en: list[str] = Field(
        default_factory=lambda: [
            "All questions are compulsory unless internal choice is specified.",
            "Write neat, legible steps for numerical and long-answer questions.",
        ]
    )
    general_instructions_ta: list[str] = Field(
        default_factory=lambda: [
            "உள் தேர்வு கொடுக்கப்பட்டவை தவிர அனைத்து வினாக்களுக்கும் விடையளிக்கவும்.",
            "எண் கணக்குகள் மற்றும் நெடு வினாக்களுக்குத் தெளிவான படிநிலைகளை எழுதவும்.",
        ]
    )
    sections: list[SectionRule]
    chapter_weightages: list[ChapterWeightage] = Field(default_factory=list)
    cognitive_targets: dict[str, float] = Field(default_factory=dict)  # e.g. {"remember": 0.25, ...}
    difficulty_targets: dict[str, float] = Field(default_factory=dict)  # e.g. {"easy": 0.3, "medium": 0.5, "hard": 0.2}
    max_questions_per_author: Optional[int] = None
    exclude_question_ids: list[str] = Field(default_factory=list)
    exclude_topics: list[str] = Field(default_factory=list)
    avoid_recent_months: int = 0
    avoid_last_n_papers: int = 0
    source_reference: str = ""
    source_date: str = ""
    is_example_template: bool = True


class PaperQuestionSlot(BaseModel):
    q_number: str  # "1", "2", "11(a)", "11(b)"
    section_code: str
    question: QuestionRecord
    or_alternative: Optional[QuestionRecord] = None
    selection_reason: str = ""
    blueprint_cell: str = ""


class PaperHeaderConfig(BaseModel):
    school_name_en: str = "Government Model Higher Secondary School"
    school_name_ta: str = "அரசு மாதிரி மேல்நிலைப் பள்ளி"
    exam_title_en: str = "Summative Assessment — Question Paper"
    exam_title_ta: str = "தொகுத்தறி மதிப்பீடு — வினாத்தாள்"
    academic_year: str = "2026–2027"
    date_label: str = ""
    logo_data_uri: str = ""


class ExportOptions(BaseModel):
    layout: Literal["bilingual_side_by_side", "bilingual_stacked", "en", "ta"] = "bilingual_side_by_side"
    variant: Literal["standard", "large_print", "accessible_alt", "scribe_friendly"] = "standard"
    font_size_pt: int = Field(default=10, ge=9, le=24)
    include_watermark: bool = True
    watermark_user_id: str = "exam-1"
    watermark_user_name: str = "Meena K. (Exam Cell)"
    watermark_device: str = "School-ExamCell-PC"
    pdf_password: Optional[str] = None


class GeneratedPaper(BaseModel):
    id: str
    title: str
    blueprint_id: Optional[str] = None
    subject: str
    grade: str
    set_code: str = "A"
    parent_paper_id: Optional[str] = None
    total_marks: float
    duration_minutes: int = 150
    estimated_difficulty_score: float = 0.5  # 0 easy .. 1 hard
    estimated_time_minutes: float = 60.0
    warnings: list[str] = Field(default_factory=list)
    header: PaperHeaderConfig = Field(default_factory=PaperHeaderConfig)
    slots: list[PaperQuestionSlot]
    compliance_report: dict[str, Any] = Field(default_factory=dict)
    random_seed: int = 42
    bank_snapshot_hash: str = ""
    status: Literal["draft", "pending_second_approval", "approved", "released", "compromised"] = "draft"
    generated_by: str = "exam-1"
    approvers: list[dict[str, str]] = Field(default_factory=list)
    release_at: Optional[str] = None
    compromised: bool = False
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
