"""Constraint-based question paper generator using Google OR-Tools CP-SAT.

Supports hard blueprint constraints, soft difficulty/cognitive/time/diversity targets,
multi-candidate generation, per-question selection explanations, infeasibility diagnosis
with ranked one-click relaxations, and swap suggestions.
"""

from __future__ import annotations

import hashlib
import random
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from ortools.sat.python import cp_model

from vinaa_vangi.models.paper import (
    BlueprintSpec,
    GeneratedPaper,
    PaperHeaderConfig,
    PaperQuestionSlot,
)
from vinaa_vangi.models.question import QuestionRecord, ReviewStatus
from vinaa_vangi.services.question_store import list_questions


def _diff_score(diff: str) -> float:
    return {"easy": 0.25, "medium": 0.55, "hard": 0.85}.get(diff, 0.55)


def _effective_difficulty(q: QuestionRecord) -> float:
    if q.empirical_stats.sample_size >= 15 and q.empirical_stats.difficulty_index_p is not None:
        # Higher p = easier, so difficulty = 1 - p
        return max(0.05, min(0.95, 1.0 - q.empirical_stats.difficulty_index_p))
    return _diff_score(q.difficulty.value)


def _is_recently_used(q: QuestionRecord, avoid_months: int) -> bool:
    if avoid_months <= 0 or not q.usage_history:
        return False
    cutoff = datetime.now(timezone.utc) - timedelta(days=30 * avoid_months)
    for u in q.usage_history:
        try:
            dt = datetime.fromisoformat(u.used_at.replace("Z", "+00:00"))
            if dt >= cutoff:
                return True
        except Exception:
            continue
    return False


def filter_eligible_questions(
    bp: BlueprintSpec,
    bank: list[QuestionRecord],
    allow_in_review: bool = False,
    ignore_repeat_window: bool = False,
    extra_excluded_ids: Optional[set[str]] = None,
) -> list[QuestionRecord]:
    excluded_ids = set(bp.exclude_question_ids) | (extra_excluded_ids or set())
    excluded_topics = {t.lower() for t in bp.exclude_topics}
    eligible: list[QuestionRecord] = []

    for q in bank:
        if q.frozen_due_to_leak:
            continue
        if q.id in excluded_ids:
            continue
        if q.subject != bp.subject or q.grade != bp.grade:
            continue
        allowed_statuses = {ReviewStatus.APPROVED}
        if allow_in_review:
            allowed_statuses.add(ReviewStatus.IN_REVIEW)
        if q.status not in allowed_statuses:
            continue
        if q.topic.lower() in excluded_topics:
            continue
        if not bp.calculator_allowed and q.calculator_allowed:
            continue
        if not bp.diagrams_allowed and q.diagrams:
            continue
        if not ignore_repeat_window and _is_recently_used(q, bp.avoid_recent_months):
            continue
        eligible.append(q)
    return eligible


def diagnose_infeasibility(
    bp: BlueprintSpec,
    bank: list[QuestionRecord],
    eligible: list[QuestionRecord],
) -> dict[str, Any]:
    """Explain in plain language why no compliant paper exists and propose ranked 1-click relaxations."""
    conflicts: list[str] = []
    relaxations: list[dict[str, Any]] = []

    # 1. Section demand vs supply
    for sec in bp.sections:
        needed = sec.count + sec.internal_choice_count
        matching = [
            q
            for q in eligible
            if q.question_type.value in sec.question_types and abs(q.marks - sec.marks_per_question) < 0.01
        ]
        if len(matching) < needed:
            conflicts.append(
                f"Section {sec.code} ({sec.title_en}) needs {needed} question(s) of type {sec.question_types} "
                f"with {sec.marks_per_question:g} marks, but only {len(matching)} eligible approved question(s) exist."
            )
            in_rev_cnt = sum(
                1
                for q in bank
                if q.subject == bp.subject
                and q.grade == bp.grade
                and q.status == ReviewStatus.IN_REVIEW
                and q.question_type.value in sec.question_types
                and abs(q.marks - sec.marks_per_question) < 0.01
            )
            if in_rev_cnt > 0:
                relaxations.append(
                    {
                        "id": f"include_in_review_{sec.code}",
                        "rank": 1,
                        "action": "allow_in_review_pool",
                        "label": f"Include {in_rev_cnt} In-Review question(s) for Section {sec.code} (requires review before publish)",
                        "patch": {"allow_in_review": True},
                    }
                )
            relaxations.append(
                {
                    "id": f"reduce_sec_{sec.code}",
                    "rank": 3,
                    "action": "adjust_section_count",
                    "label": f"Reduce Section {sec.code} count from {sec.count} to {max(1, len(matching))}",
                    "patch": {"section_code": sec.code, "new_count": max(1, len(matching))},
                }
            )

    # 2. Chapter weightage checks
    for cw in bp.chapter_weightages:
        ch_qs = [q for q in eligible if q.chapter == cw.chapter]
        ch_total_avail = sum(q.marks for q in ch_qs)
        if ch_total_avail < cw.min_marks:
            conflicts.append(
                f"Chapter '{cw.chapter}' requires at least {cw.min_marks:g} marks, "
                f"but only {ch_total_avail:g} marks ({len(ch_qs)} questions) are eligible."
            )
            relaxations.append(
                {
                    "id": f"widen_ch_{cw.chapter}",
                    "rank": 2,
                    "action": "widen_chapter_range",
                    "label": f"Lower '{cw.chapter}' minimum marks from {cw.min_marks:g} to {max(0.0, ch_total_avail):g}",
                    "patch": {"chapter": cw.chapter, "new_min_marks": max(0.0, ch_total_avail)},
                }
            )
        if cw.required and len(ch_qs) == 0:
            conflicts.append(f"Required chapter '{cw.chapter}' has 0 eligible questions in {bp.subject} {bp.grade}.")

    # 3. Total marks consistency check
    sec_sum = sum(s.count * s.marks_per_question for s in bp.sections)
    if abs(sec_sum - bp.total_marks) > 0.01:
        conflicts.append(
            f"Section totals sum to {sec_sum:g} marks, which does not equal blueprint total_marks ({bp.total_marks:g})."
        )
        relaxations.append(
            {
                "id": "sync_total_marks",
                "rank": 1,
                "action": "sync_total_marks",
                "label": f"Update blueprint total_marks to match section sum ({sec_sum:g})",
                "patch": {"total_marks": sec_sum},
            }
        )

    # 4. Repeat window relaxation
    if bp.avoid_recent_months > 0:
        recent_count = sum(1 for q in bank if q.subject == bp.subject and _is_recently_used(q, bp.avoid_recent_months))
        if recent_count > 0:
            relaxations.append(
                {
                    "id": "relax_repeat",
                    "rank": 2,
                    "action": "ignore_repeat_window",
                    "label": f"Relax recent-use rule ({bp.avoid_recent_months} months) to unlock {recent_count} recently used question(s)",
                    "patch": {"ignore_repeat_window": True},
                }
            )

    # 5. Author cap feasibility check
    total_needed_qs = sum(s.count + s.internal_choice_count for s in bp.sections)
    if bp.max_questions_per_author is not None:
        distinct_authors = len({q.author_id for q in eligible})
        if distinct_authors * bp.max_questions_per_author < total_needed_qs:
            conflicts.append(
                f"Author cap ({bp.max_questions_per_author} per author across {distinct_authors} author(s)) "
                f"allows at most {distinct_authors * bp.max_questions_per_author} questions, "
                f"but the blueprint needs {total_needed_qs}."
            )
            relaxations.append(
                {
                    "id": "raise_author_cap",
                    "rank": 1,
                    "action": "increase_author_cap",
                    "label": f"Increase max_questions_per_author from {bp.max_questions_per_author} to {total_needed_qs}",
                    "patch": {"max_questions_per_author": total_needed_qs},
                }
            )

    # 6. Section-to-chapter max_marks bottleneck check
    cw_max_map = {cw.chapter: cw.max_marks for cw in bp.chapter_weightages}
    for sec in bp.sections:
        sec_pool = [
            q for q in eligible if q.question_type.value in sec.question_types and abs(q.marks - sec.marks_per_question) < 0.01
        ]
        sec_chapters = {q.chapter for q in sec_pool}
        if len(sec_chapters) == 1:
            only_ch = next(iter(sec_chapters))
            forced_marks = sec.count * sec.marks_per_question
            if only_ch in cw_max_map and forced_marks > cw_max_map[only_ch]:
                conflicts.append(
                    f"Section {sec.code} forces {forced_marks:g} marks from chapter '{only_ch}', "
                    f"exceeding its max_marks ({cw_max_map[only_ch]:g})."
                )
                relaxations.append(
                    {
                        "id": f"raise_max_{only_ch}",
                        "rank": 1,
                        "action": "widen_chapter_range",
                        "label": f"Raise '{only_ch}' max_marks from {cw_max_map[only_ch]:g} to {forced_marks:g}",
                        "patch": {"chapter": only_ch, "new_max_marks": forced_marks},
                    }
                )

    # 7. Internal choice relaxation
    if any(s.internal_choice_count > 0 and (s.internal_choice_same_chapter or s.internal_choice_same_level) for s in bp.sections):
        relaxations.append(
            {
                "id": "relax_or_matching",
                "rank": 2,
                "action": "relax_internal_choice_match",
                "label": "Allow OR-choice alternatives from any chapter/level within the same marks",
                "patch": {"relax_internal_choice": True},
            }
        )

    if not conflicts:
        conflicts.append(
            "Combined constraints (chapter min/max bounds, section counts, author cap, or internal-choice pairing) "
            "have no simultaneous feasible assignment."
        )

    relaxations.sort(key=lambda r: r["rank"])
    return {"feasible": False, "conflicts": conflicts, "relaxations": relaxations}


def solve_paper(
    bp: BlueprintSpec,
    bank: Optional[list[QuestionRecord]] = None,
    seed: int = 42,
    locked_question_ids: Optional[list[str]] = None,
    extra_excluded_ids: Optional[set[str]] = None,
    allow_in_review: bool = False,
    ignore_repeat_window: bool = False,
    relax_internal_choice: bool = False,
    generated_by: str = "exam-1",
    set_code: str = "A",
    header: Optional[PaperHeaderConfig] = None,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Solve blueprint selection with Google OR-Tools CP-SAT."""
    t0 = time.perf_counter()
    full_bank = bank if bank is not None else list_questions(subject=bp.subject, grade=bp.grade, limit=5000, db_path=db_path)
    eligible = filter_eligible_questions(
        bp,
        full_bank,
        allow_in_review=allow_in_review,
        ignore_repeat_window=ignore_repeat_window,
        extra_excluded_ids=extra_excluded_ids,
    )

    if not eligible:
        return diagnose_infeasibility(bp, full_bank, eligible)

    # Deterministic seeded ordering + small noise in objective for diverse candidates
    eligible.sort(key=lambda q: q.id)
    rng = random.Random(seed)
    id_to_idx = {q.id: idx for idx, q in enumerate(eligible)}

    model = cp_model.CpModel()
    n = len(eligible)
    num_secs = len(bp.sections)

    # Decision variables:
    # x[i, s] = 1 if question i is chosen as a primary question in section s
    # y[i, s] = 1 if question i is chosen as an OR alternative in section s
    x: dict[tuple[int, int], cp_model.IntVar] = {}
    y: dict[tuple[int, int], cp_model.IntVar] = {}

    for i, q in enumerate(eligible):
        for s_idx, sec in enumerate(bp.sections):
            type_ok = q.question_type.value in sec.question_types
            marks_ok = abs(q.marks - sec.marks_per_question) < 0.01
            if type_ok and marks_ok:
                x[i, s_idx] = model.NewBoolVar(f"x_{i}_{s_idx}")
                if sec.internal_choice_count > 0:
                    y[i, s_idx] = model.NewBoolVar(f"y_{i}_{s_idx}")

    # Each question used at most once (primary OR alternative across all sections)
    used_var: list[cp_model.IntVar] = []
    for i in range(n):
        u = model.NewBoolVar(f"u_{i}")
        vars_i = [x[i, s] for s in range(num_secs) if (i, s) in x] + [
            y[i, s] for s in range(num_secs) if (i, s) in y
        ]
        if vars_i:
            model.Add(sum(vars_i) == u)
        else:
            model.Add(u == 0)
        used_var.append(u)

    # Locked questions must be included
    for lid in locked_question_ids or []:
        if lid in id_to_idx:
            model.Add(used_var[id_to_idx[lid]] == 1)

    # Section counts (primary + internal choice)
    for s_idx, sec in enumerate(bp.sections):
        sec_x = [x[i, s_idx] for i in range(n) if (i, s_idx) in x]
        if len(sec_x) < sec.count:
            return diagnose_infeasibility(bp, full_bank, eligible)
        model.Add(sum(sec_x) == sec.count)

        if sec.internal_choice_count > 0:
            sec_y = [y[i, s_idx] for i in range(n) if (i, s_idx) in y]
            if len(sec_y) < sec.internal_choice_count:
                return diagnose_infeasibility(bp, full_bank, eligible)
            model.Add(sum(sec_y) == sec.internal_choice_count)

            # Enforce same-chapter / same-cognitive-level capacity per section if requested
            if not relax_internal_choice and (sec.internal_choice_same_chapter or sec.internal_choice_same_level):
                # At least as many primary items in each chapter/level bucket as OR items in that bucket
                buckets: dict[tuple[str, str], list[int]] = {}
                for i in range(n):
                    if (i, s_idx) in y:
                        ch_key = eligible[i].chapter if sec.internal_choice_same_chapter else "*"
                        lv_key = eligible[i].cognitive_level.value if sec.internal_choice_same_level else "*"
                        buckets.setdefault((ch_key, lv_key), []).append(i)
                for b_indices in buckets.values():
                    model.Add(
                        sum(x[i, s_idx] for i in b_indices if (i, s_idx) in x)
                        >= sum(y[i, s_idx] for i in b_indices if (i, s_idx) in y)
                    )

    # Total marks (primary questions count toward paper total)
    primary_marks_terms = [
        int(round(eligible[i].marks * 10)) * x[i, s_idx]
        for (i, s_idx) in x
    ]
    model.Add(sum(primary_marks_terms) == int(round(bp.total_marks * 10)))

    # Chapter weightages (counted on primary questions)
    for cw in bp.chapter_weightages:
        ch_terms = [
            int(round(eligible[i].marks * 10)) * x[i, s_idx]
            for (i, s_idx) in x
            if eligible[i].chapter == cw.chapter
        ]
        ch_count_terms = [x[i, s_idx] for (i, s_idx) in x if eligible[i].chapter == cw.chapter]
        if cw.min_marks > 0:
            model.Add(sum(ch_terms) >= int(round(cw.min_marks * 10)))
        if cw.max_marks < bp.total_marks:
            model.Add(sum(ch_terms) <= int(round(cw.max_marks * 10)))
        if cw.required:
            model.Add(sum(ch_count_terms) >= 1)

    # Max questions per author
    if bp.max_questions_per_author is not None:
        by_author: dict[str, list[int]] = {}
        for i, q in enumerate(eligible):
            by_author.setdefault(q.author_id, []).append(i)
        for indices in by_author.values():
            model.Add(sum(used_var[i] for i in indices) <= bp.max_questions_per_author)

    # Diversity: linked near-duplicates cannot co-occur
    for i, q in enumerate(eligible):
        for dup_id in q.linked_duplicate_ids:
            j = id_to_idx.get(dup_id)
            if j is not None and j > i:
                model.Add(used_var[i] + used_var[j] <= 1)

    # Soft objective terms (scaled integer deviations)
    penalties: list[cp_model.LinearExpr] = []
    total_m_int = int(round(bp.total_marks * 10))

    # Cognitive target alignment (primary marks)
    for cog, target_frac in (bp.cognitive_targets or {}).items():
        actual_cog = sum(
            int(round(eligible[i].marks * 10)) * x[i, s_idx]
            for (i, s_idx) in x
            if eligible[i].cognitive_level.value == cog
        )
        target_int = int(round(target_frac * total_m_int))
        dev = model.NewIntVar(0, total_m_int, f"dev_cog_{cog}")
        model.AddAbsEquality(dev, actual_cog - target_int)
        penalties.append(dev * 8)

    # Difficulty target alignment (primary marks)
    for diff, target_frac in (bp.difficulty_targets or {}).items():
        actual_diff = sum(
            int(round(eligible[i].marks * 10)) * x[i, s_idx]
            for (i, s_idx) in x
            if eligible[i].difficulty.value == diff
        )
        target_int = int(round(target_frac * total_m_int))
        dev = model.NewIntVar(0, total_m_int, f"dev_diff_{diff}")
        model.AddAbsEquality(dev, actual_diff - target_int)
        penalties.append(dev * 6)

    # Time budget alignment (target ~85% of duration)
    target_time_int = int(round(bp.duration_minutes * 0.85 * 10))
    actual_time = sum(
        int(round(eligible[i].expected_time_min * 10)) * x[i, s_idx]
        for (i, s_idx) in x
    )
    time_dev = model.NewIntVar(0, 10000, "dev_time")
    model.AddAbsEquality(time_dev, actual_time - target_time_int)
    penalties.append(time_dev * 2)

    # Prefer less recently used items + small seeded diversity jitter
    for i, q in enumerate(eligible):
        use_pen = len(q.usage_history) * 15
        rel_bonus = 0 if q.empirical_stats.sample_size >= 15 else 3
        jitter = rng.randint(0, 9)
        penalties.append(used_var[i] * (use_pen + rel_bonus + jitter))

    model.Minimize(sum(penalties))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5.0
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = seed
    status = solver.Solve(model)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        diag = diagnose_infeasibility(bp, full_bank, eligible)
        diag["solve_ms"] = elapsed_ms
        return diag

    # Assemble slots by section, pairing OR alternatives cleanly
    slots: list[PaperQuestionSlot] = []
    q_counter = 1
    for s_idx, sec in enumerate(bp.sections):
        prim_qs = [eligible[i] for i in range(n) if (i, s_idx) in x and solver.Value(x[i, s_idx]) == 1]
        or_qs = [eligible[i] for i in range(n) if (i, s_idx) in y and solver.Value(y[i, s_idx]) == 1]
        prim_qs.sort(key=lambda q: (q.chapter, q.id))

        # Match OR questions to primary questions
        used_or: set[int] = set()
        paired_or: dict[int, QuestionRecord] = {}
        for o_idx, oq in enumerate(or_qs):
            best_p = None
            for p_idx, pq in enumerate(prim_qs):
                if p_idx in paired_or:
                    continue
                if sec.internal_choice_same_chapter and not relax_internal_choice and pq.chapter != oq.chapter:
                    continue
                if sec.internal_choice_same_level and not relax_internal_choice and pq.cognitive_level != oq.cognitive_level:
                    continue
                best_p = p_idx
                break
            if best_p is None:
                for p_idx in range(len(prim_qs)):
                    if p_idx not in paired_or:
                        best_p = p_idx
                        break
            if best_p is not None:
                paired_or[best_p] = oq
                used_or.add(o_idx)

        for p_idx, pq in enumerate(prim_qs):
            last_used = pq.usage_history[-1].used_at[:10] if pq.usage_history else "Never used"
            reason = (
                f"Fills Section {sec.code} ({pq.marks:g}M {pq.question_type.value}) • "
                f"Chapter: {pq.chapter} • Bloom: {pq.cognitive_level.value} • "
                f"Difficulty: {pq.difficulty.value} • Last used: {last_used}"
            )
            slots.append(
                PaperQuestionSlot(
                    q_number=str(q_counter),
                    section_code=sec.code,
                    question=pq,
                    or_alternative=paired_or.get(p_idx),
                    selection_reason=reason,
                    blueprint_cell=f"{pq.chapter} | {pq.cognitive_level.value} | {pq.question_type.value}",
                )
            )
            q_counter += 1

    # Compliance & balance metrics
    primary_items = [s.question for s in slots]
    tot_marks = sum(q.marks for q in primary_items)
    est_time = sum(q.expected_time_min for q in primary_items)
    est_diff = sum(_effective_difficulty(q) * q.marks for q in primary_items) / max(tot_marks, 1.0)

    chapter_actual: dict[str, float] = {}
    cog_actual: dict[str, float] = {}
    diff_actual: dict[str, float] = {}
    for q in primary_items:
        chapter_actual[q.chapter] = chapter_actual.get(q.chapter, 0.0) + q.marks
        cog_actual[q.cognitive_level.value] = cog_actual.get(q.cognitive_level.value, 0.0) + q.marks
        diff_actual[q.difficulty.value] = diff_actual.get(q.difficulty.value, 0.0) + q.marks

    warnings: list[str] = []
    if est_time > bp.duration_minutes * 0.95:
        warnings.append(
            f"Estimated completion time ({est_time:.0f} min) is tight for {bp.duration_minutes}-min duration."
        )
    if est_diff > 0.70:
        warnings.append("Estimated difficulty is high (>0.70); consider swapping in medium/easy items.")
    elif est_diff < 0.32:
        warnings.append("Estimated difficulty is quite easy (<0.32); verify challenge balance.")

    snapshot_src = "|".join(sorted(q.id for q in eligible))
    snapshot_hash = hashlib.sha256(snapshot_src.encode("utf-8")).hexdigest()[:16]

    paper = GeneratedPaper(
        id=f"P-{uuid.uuid4().hex[:8].upper()}",
        title=f"{bp.name}",
        blueprint_id=bp.id,
        subject=bp.subject,
        grade=bp.grade,
        set_code=set_code,
        total_marks=tot_marks,
        duration_minutes=bp.duration_minutes,
        estimated_difficulty_score=round(est_diff, 3),
        estimated_time_minutes=round(est_time, 1),
        warnings=warnings,
        header=header or PaperHeaderConfig(),
        slots=slots,
        random_seed=seed,
        bank_snapshot_hash=snapshot_hash,
        generated_by=generated_by,
        compliance_report={
            "hard_constraints_satisfied": True,
            "solver_status": "OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE",
            "solve_ms": elapsed_ms,
            "total_marks_actual": tot_marks,
            "total_marks_target": bp.total_marks,
            "chapter_marks": chapter_actual,
            "cognitive_marks": cog_actual,
            "difficulty_marks": diff_actual,
            "estimated_time_min": round(est_time, 1),
            "estimated_difficulty": round(est_diff, 3),
        },
    )
    return {"feasible": True, "solve_ms": elapsed_ms, "paper": paper}


def suggest_swap_candidates(
    paper: GeneratedPaper,
    slot_index: int,
    bp: Optional[BlueprintSpec],
    bank: list[QuestionRecord],
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Suggest ranked replacement questions for a slot that preserve blueprint compliance."""
    if slot_index < 0 or slot_index >= len(paper.slots):
        return []
    target_slot = paper.slots[slot_index]
    cur_q = target_slot.question
    used_ids = {s.question.id for s in paper.slots} | {
        s.or_alternative.id for s in paper.slots if s.or_alternative
    }

    sec_rule = None
    if bp:
        for s in bp.sections:
            if s.code == target_slot.section_code:
                sec_rule = s
                break

    candidates: list[dict[str, Any]] = []
    for q in bank:
        if q.id in used_ids or q.frozen_due_to_leak:
            continue
        if q.status != ReviewStatus.APPROVED:
            continue
        if q.subject != cur_q.subject or q.grade != cur_q.grade:
            continue
        if abs(q.marks - cur_q.marks) > 0.01:
            continue
        if sec_rule and q.question_type.value not in sec_rule.question_types:
            continue

        score = 0
        reasons = []
        if q.chapter == cur_q.chapter:
            score += 40
            reasons.append("same chapter")
        if q.cognitive_level == cur_q.cognitive_level:
            score += 30
            reasons.append("same cognitive level")
        if q.difficulty == cur_q.difficulty:
            score += 20
            reasons.append("same difficulty")
        if not q.usage_history:
            score += 10
            reasons.append("unused")
        candidates.append(
            {
                "question": q.model_dump(),
                "fit_score": score,
                "reason": ", ".join(reasons) or "matches marks & section type",
            }
        )

    candidates.sort(key=lambda c: c["fit_score"], reverse=True)
    return candidates[:limit]
