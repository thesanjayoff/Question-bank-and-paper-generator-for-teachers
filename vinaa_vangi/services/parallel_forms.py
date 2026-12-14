"""Parallel Paper Forms (Set A, B, C...) & One-Click Emergency Alternate Paper."""

from __future__ import annotations

import copy
import random
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from vinaa_vangi.models.paper import BlueprintSpec, GeneratedPaper
from vinaa_vangi.models.question import QuestionRecord
from vinaa_vangi.services.paper_solver import solve_paper


def generate_parallel_sets(
    base_paper: GeneratedPaper,
    bp: BlueprintSpec,
    bank: list[QuestionRecord],
    set_codes: list[str] = ("A", "B"),
    mode: Literal["distinct_questions", "shuffled_order"] = "distinct_questions",
    seed: int = 100,
) -> dict[str, Any]:
    """Generate Set A, B, C... with matched blueprint, difficulty diff report, and answer key mapping."""
    sets: list[GeneratedPaper] = []
    excluded_so_far: set[str] = set()
    rng = random.Random(seed)

    for idx, code in enumerate(set_codes):
        if idx == 0 and base_paper.set_code == code:
            p = copy.deepcopy(base_paper)
            sets.append(p)
            excluded_so_far.update(s.question.id for s in p.slots)
            excluded_so_far.update(s.or_alternative.id for s in p.slots if s.or_alternative)
            continue

        if mode == "distinct_questions":
            res = solve_paper(
                bp,
                bank=bank,
                seed=seed + idx * 31,
                extra_excluded_ids=excluded_so_far,
                set_code=code,
                header=base_paper.header,
                generated_by=base_paper.generated_by,
            )
            if res["feasible"]:
                p: GeneratedPaper = res["paper"]
                p.parent_paper_id = base_paper.id
                sets.append(p)
                excluded_so_far.update(s.question.id for s in p.slots)
                excluded_so_far.update(s.or_alternative.id for s in p.slots if s.or_alternative)
                continue

        # Fallback or explicit shuffled_order mode: shuffle slots per section + MCQ options
        p = copy.deepcopy(base_paper)
        p.id = f"P-{uuid.uuid4().hex[:8].upper()}"
        p.set_code = code
        p.parent_paper_id = base_paper.id
        p.random_seed = seed + idx * 31
        p.created_at = datetime.now(timezone.utc).isoformat()
        p.updated_at = p.created_at

        # Group by section and shuffle order within each section
        by_sec: dict[str, list] = {}
        sec_order: list[str] = []
        for s in p.slots:
            if s.section_code not in by_sec:
                by_sec[s.section_code] = []
                sec_order.append(s.section_code)
            by_sec[s.section_code].append(s)

        new_slots = []
        q_no = 1
        for sc in sec_order:
            group = by_sec[sc]
            rng.shuffle(group)
            for s in group:
                s.q_number = str(q_no)
                if s.question.options:
                    opts = list(s.question.options)
                    rng.shuffle(opts)
                    for oi, opt in enumerate(opts):
                        opt.key = chr(65 + oi)
                    s.question.options = opts
                new_slots.append(s)
                q_no += 1
        p.slots = new_slots
        sets.append(p)

    # Answer key mapping table + difficulty comparison
    base_diff = sets[0].estimated_difficulty_score
    comparisons = []
    answer_mapping = []
    for p in sets:
        comparisons.append(
            {
                "paper_id": p.id,
                "set_code": p.set_code,
                "estimated_difficulty": p.estimated_difficulty_score,
                "difficulty_delta_vs_A": round(p.estimated_difficulty_score - base_diff, 3),
                "estimated_time_min": p.estimated_time_minutes,
                "question_overlap_with_A": len(
                    {s.question.id for s in p.slots} & {s.question.id for s in sets[0].slots}
                )
                if p.id != sets[0].id
                else len(p.slots),
            }
        )
        for s in p.slots:
            correct_opts = [o.key for o in s.question.options if o.is_correct]
            answer_mapping.append(
                {
                    "set_code": p.set_code,
                    "q_number": s.q_number,
                    "question_id": s.question.id,
                    "answer": ", ".join(correct_opts) if correct_opts else s.question.correct_answer.en,
                    "marks": s.question.marks,
                }
            )

    return {
        "sets": [p.model_dump() for p in sets],
        "comparisons": comparisons,
        "answer_mapping": answer_mapping,
    }


def generate_emergency_alternate_paper(
    compromised_paper: GeneratedPaper,
    bp: BlueprintSpec,
    bank: list[QuestionRecord],
    actor_id: str = "exam-1",
) -> dict[str, Any]:
    """Generate a compliant zero-overlap emergency alternate paper in one click."""
    excluded = {s.question.id for s in compromised_paper.slots} | {
        s.or_alternative.id for s in compromised_paper.slots if s.or_alternative
    }
    res = solve_paper(
        bp,
        bank=bank,
        seed=compromised_paper.random_seed + 991,
        extra_excluded_ids=excluded,
        set_code=f"{compromised_paper.set_code}-ALT",
        header=compromised_paper.header,
        generated_by=actor_id,
    )
    if res["feasible"]:
        alt: GeneratedPaper = res["paper"]
        alt.parent_paper_id = compromised_paper.id
        alt.title = f"{compromised_paper.title} (Emergency Alternate)"
    return res
