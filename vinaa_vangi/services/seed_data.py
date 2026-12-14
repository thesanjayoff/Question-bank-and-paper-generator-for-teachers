"""Original 400-question bilingual Class 9 Mathematics & Science seed bank and demo users.

All questions are 100% original content authored specifically for Vinaa Vangi
(no third-party textbook or board paper text).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from vinaa_vangi.database import db_session, encrypt_text
from vinaa_vangi.models.question import (
    BilingualText,
    CognitiveLevel,
    DiagramAsset,
    DifficultyLevel,
    MarkingStep,
    MatchPair,
    NumericalSpec,
    QuestionOption,
    QuestionRecord,
    QuestionType,
    ReviewStatus,
    SourceType,
    SubPart,
)
from vinaa_vangi.services.math_verifier import verify_symbolic_answer
from vinaa_vangi.services.question_store import _build_search_text


def _hash_password(password: str) -> str:
    salt = "vinaa-vangi-salt-2026"
    return hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()


def seed_demo_users(db_path: Optional[Path] = None) -> None:
    now = datetime.now(timezone.utc).isoformat()
    users = [
        ("teacher-1", "anitha", "Anitha R. (Math Teacher)", "author", "Mathematics", "vinaa123", "", 0),
        ("teacher-2", "karthik", "Karthik V. (Science Teacher)", "author", "Science", "vinaa123", "", 0),
        ("reviewer-1", "kavitha", "Dr. Kavitha S. (HOD)", "reviewer", "Mathematics", "vinaa123", "", 0),
        ("exam-1", "meena", "Meena K. (Exam Cell)", "exam_cell", "Examination Cell", "vinaa123", "JBSWY3DPEHPK3PXP", 1),
        ("admin-1", "principal", "Dr. Sundar M. (Principal / Admin)", "admin", "Administration", "vinaa123", "JBSWY3DPEHPK3PXQ", 1),
        ("viewer-1", "observer", "Academic Observer", "read_only", "General", "vinaa123", "", 0),
    ]
    with db_session(db_path) as conn:
        for uid, uname, dname, role, dept, pw, totp, totp_en in users:
            conn.execute(
                """
                INSERT OR IGNORE INTO users (id, username, display_name, role, department, password_hash, totp_secret, totp_enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (uid, uname, dname, role, dept, _hash_password(pw), totp, totp_en, now),
            )


def _triangle_svg(a: int, b: int) -> DiagramAsset:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 140">'
        '<polygon points="30,115 180,115 30,25" fill="none" stroke="#050505" stroke-width="2"/>'
        '<rect x="30" y="103" width="12" height="12" fill="none" stroke="#050505" stroke-width="1.5"/>'
        f'<text x="95" y="132" font-size="12" fill="#050505">b = {b} cm</text>'
        f'<text x="4" y="75" font-size="12" fill="#050505">a = {a} cm</text>'
        '</svg>'
    )
    import base64

    uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return DiagramAsset(
        asset_id=f"diag-{a}-{b}",
        filename="right_triangle.svg",
        mime_type="image/svg+xml",
        data_uri=uri,
        alt_en=f"Right-angled triangle with base {b} cm and height {a} cm",
        alt_ta=f"அடிப்பக்கம் {b} செ.மீ மற்றும் உயரம் {a} செ.மீ கொண்ட செங்கோண முக்கோணம்",
        width_percent=45,
    )


def _circuit_svg(v: int, r: int) -> DiagramAsset:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 120">'
        '<rect x="30" y="25" width="180" height="70" fill="none" stroke="#050505" stroke-width="2"/>'
        '<rect x="95" y="16" width="50" height="18" fill="#ffffff" stroke="#050505" stroke-width="2"/>'
        f'<text x="103" y="29" font-size="11" fill="#050505">{r} Ω</text>'
        f'<text x="102" y="112" font-size="11" fill="#050505">{v} V</text>'
        '</svg>'
    )
    import base64

    uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return DiagramAsset(
        asset_id=f"circ-{v}-{r}",
        filename="simple_circuit.svg",
        mime_type="image/svg+xml",
        data_uri=uri,
        alt_en=f"Simple series circuit with {v} V battery and {r} ohm resistor",
        alt_ta=f"{v} V மின்கலன் மற்றும் {r} ஓம் மின்தடை கொண்ட எளிய மின்சுற்று",
        width_percent=50,
    )


def _build_math_questions() -> list[QuestionRecord]:
    questions: list[QuestionRecord] = []
    now = datetime.now(timezone.utc).isoformat()

    def add_q(idx: int, **kwargs) -> None:
        status = (
            ReviewStatus.APPROVED
            if idx % 10 < 8
            else (ReviewStatus.IN_REVIEW if idx % 10 == 8 else ReviewStatus.DRAFT)
        )
        sym = verify_symbolic_answer(
            math_expression=kwargs.get("math_expression", ""),
            claimed_answer=kwargs["correct_answer"].en,
            numerical_spec=kwargs.get("numerical_spec"),
        )
        qid = f"VV-M9-{idx:03d}"
        rec = QuestionRecord(
            id=qid,
            subject="Mathematics",
            grade="Class 9",
            board="Tamil Nadu State Board",
            department="Mathematics",
            author_id="teacher-1",
            author_name="Anitha R.",
            reviewer_id="reviewer-1" if status == ReviewStatus.APPROVED else None,
            reviewer_name="Dr. Kavitha S. (HOD)" if status == ReviewStatus.APPROVED else None,
            status=status,
            source_type=SourceType.OWN,
            source_detail="Original Class 9 Mathematics item authored for Vinaa Vangi",
            teacher_copyright_confirmed=True,
            symbolic_check=sym,
            created_at=now,
            updated_at=now,
            **kwargs,
        )
        questions.append(rec)

    # 1-40: Algebra Polynomials & Factorisation (MCQ Single, Short, Numerical)
    for i in range(1, 41):
        a = (i % 6) + 2
        b = ((i * 3) % 7) + 1
        sum_r = a + b
        prod_r = a * b
        if i <= 20:
            add_q(
                i,
                unit="Unit 3",
                chapter="Algebra",
                topic="Quadratic Polynomials",
                question_type=QuestionType.MCQ_SINGLE,
                cognitive_level=CognitiveLevel.APPLY if i % 2 == 0 else CognitiveLevel.UNDERSTAND,
                difficulty=DifficultyLevel.EASY if i <= 10 else DifficultyLevel.MEDIUM,
                marks=1.0,
                expected_time_min=1.5,
                stem=BilingualText(
                    en=f"Find the zeros of the polynomial $p(x) = x^2 - {sum_r}x + {prod_r}$.",
                    ta=f"$p(x) = x^2 - {sum_r}x + {prod_r}$ என்ற பல்லுறுப்புக்கோவையின் பூச்சியங்களைக் காண்க.",
                ),
                math_expression=f"x^2 - {sum_r}*x + {prod_r} = 0",
                correct_answer=BilingualText(en=f"{a}, {b}", ta=f"{a}, {b}"),
                options=[
                    QuestionOption(key="A", en=f"{a}, {b}", ta=f"{a}, {b}", is_correct=True),
                    QuestionOption(key="B", en=f"-{a}, -{b}", ta=f"-{a}, -{b}", is_correct=False),
                    QuestionOption(key="C", en=f"{a + 1}, {b}", ta=f"{a + 1}, {b}", is_correct=False),
                    QuestionOption(key="D", en=f"{sum_r}, {prod_r}", ta=f"{sum_r}, {prod_r}", is_correct=False),
                ],
                free_tags=["algebra", "polynomials"],
            )
        else:
            c1 = (i % 4) + 2
            c2 = (i % 5) + 1
            val = c1 * 2 + c2
            add_q(
                i,
                unit="Unit 3",
                chapter="Algebra",
                topic="Linear Equations",
                question_type=QuestionType.SHORT_ANSWER,
                cognitive_level=CognitiveLevel.APPLY,
                difficulty=DifficultyLevel.MEDIUM,
                marks=2.0,
                expected_time_min=3.0,
                stem=BilingualText(
                    en=f"Evaluate $P(2)$ for the polynomial $P(x) = {c1}x^2 - {c2}x + {a}$ and find the remainder when divided by $(x - 2)$.",
                    ta=f"$P(x) = {c1}x^2 - {c2}x + {a}$ எனில் $P(2)$ மதிப்பைக் கண்டு $(x - 2)$-ஆல் வகுக்கும்போது கிடைக்கும் மீதியைக் காண்க.",
                ),
                math_expression=f"{c1}*2^2 - {c2}*2 + {a}",
                correct_answer=BilingualText(
                    en=str(c1 * 4 - c2 * 2 + a),
                    ta=f"மீதி = {c1 * 4 - c2 * 2 + a}",
                ),
                marking_steps=[
                    MarkingStep(step_no=1, description_en="Substitute x = 2 into P(x)", description_ta="x = 2 என பிரதியிட", marks=1.0),
                    MarkingStep(step_no=2, description_en=f"Remainder = {c1 * 4 - c2 * 2 + a}", description_ta=f"மீதி = {c1 * 4 - c2 * 2 + a}", marks=1.0),
                ],
                free_tags=["remainder-theorem", f"val-{val}"],
            )

    # 41-70: Set Language (MCQ Multi, Fill Blank, True/False, Short Answer)
    for i in range(41, 71):
        n_a = 12 + (i % 8)
        n_b = 10 + (i % 6)
        n_inter = 4 + (i % 3)
        n_union = n_a + n_b - n_inter
        qtype = [QuestionType.FILL_BLANK, QuestionType.TRUE_FALSE, QuestionType.MCQ_MULTI, QuestionType.SHORT_ANSWER][i % 4]
        if qtype == QuestionType.TRUE_FALSE:
            add_q(
                i,
                unit="Unit 1",
                chapter="Set Language",
                topic="De Morgan's Laws",
                question_type=QuestionType.TRUE_FALSE,
                cognitive_level=CognitiveLevel.REMEMBER,
                difficulty=DifficultyLevel.EASY,
                marks=1.0,
                expected_time_min=1.0,
                stem=BilingualText(
                    en=f"State True or False: For any two sets A and B (Case {i}), $(A \\cup B)' = A' \\cap B'$.",
                    ta=f"சரி அல்லது தவறு கூறுக (வகை {i}): இரு கணங்கள் A மற்றும் B-க்கு $(A \\cup B)' = A' \\cap B'$.",
                ),
                correct_answer=BilingualText(en="True", ta="சரி"),
                options=[
                    QuestionOption(key="A", en="True", ta="சரி", is_correct=True),
                    QuestionOption(key="B", en="False", ta="தவறு", is_correct=False),
                ],
            )
        elif qtype == QuestionType.MCQ_MULTI:
            add_q(
                i,
                unit="Unit 1",
                chapter="Set Language",
                topic="Subsets & Power Set",
                question_type=QuestionType.MCQ_MULTI,
                cognitive_level=CognitiveLevel.UNDERSTAND,
                difficulty=DifficultyLevel.MEDIUM,
                marks=2.0,
                expected_time_min=2.0,
                stem=BilingualText(
                    en=f"For set $S = \\{{1, 2, {i}\\}}$, select all statements that are true.",
                    ta=f"$S = \\{{1, 2, {i}\\}}$ என்ற கணத்திற்குப் பொருந்தும் சரியான கூற்றுகளைத் தேர்ந்தெடுக்கவும்.",
                ),
                correct_answer=BilingualText(en="n(S)=3 and n(P(S))=8", ta="n(S)=3 மற்றும் n(P(S))=8"),
                options=[
                    QuestionOption(key="A", en="The cardinal number n(S) = 3", ta="ஆதி எண் n(S) = 3", is_correct=True),
                    QuestionOption(key="B", en="Number of subsets n(P(S)) = 8", ta="உட்கணங்களின் எண்ணிக்கை 8", is_correct=True),
                    QuestionOption(key="C", en="Number of proper subsets = 8", ta="தகு உட்கணங்களின் எண்ணிக்கை 8", is_correct=False),
                    QuestionOption(key="D", en="S is an empty set", ta="S ஒரு வெற்றுக் கணம்", is_correct=False),
                ],
            )
        else:
            add_q(
                i,
                unit="Unit 1",
                chapter="Set Language",
                topic="Cardinality Formula",
                question_type=qtype,
                cognitive_level=CognitiveLevel.APPLY,
                difficulty=DifficultyLevel.EASY if qtype == QuestionType.FILL_BLANK else DifficultyLevel.MEDIUM,
                marks=1.0 if qtype == QuestionType.FILL_BLANK else 2.0,
                expected_time_min=2.0,
                stem=BilingualText(
                    en=f"If $n(A) = {n_a}$, $n(B) = {n_b}$ and $n(A \\cap B) = {n_inter}$, find $n(A \\cup B)$.",
                    ta=f"$n(A) = {n_a}$, $n(B) = {n_b}$ மற்றும் $n(A \\cap B) = {n_inter}$ எனில் $n(A \\cup B)$ காண்க.",
                ),
                math_expression=f"{n_a} + {n_b} - {n_inter}",
                correct_answer=BilingualText(en=str(n_union), ta=str(n_union)),
            )

    # 71-100: Real Numbers & Mensuration (Numerical, Diagram Labelling, Long Answer)
    for i in range(71, 101):
        r = (i % 7) + 3
        h = (i % 5) + 4
        if i % 3 == 0:
            add_q(
                i,
                unit="Unit 7",
                chapter="Mensuration",
                topic="Right Triangle & Pythagoras",
                question_type=QuestionType.DIAGRAM_LABEL,
                cognitive_level=CognitiveLevel.APPLY,
                difficulty=DifficultyLevel.MEDIUM,
                marks=3.0,
                expected_time_min=4.0,
                stem=BilingualText(
                    en=f"Observe the right-angled triangle (Case {i}) with legs {r} cm and {h} cm. Label the hypotenuse and compute the area.",
                    ta=f"படத்தில் உள்ள {r} செ.மீ மற்றும் {h} செ.மீ பக்கங்களைக் கொண்ட செங்கோண முக்கோணத்தின் (வகை {i}) கர்ணத்தைக் குறித்து பரப்பளவு காண்க.",
                ),
                diagrams=[_triangle_svg(r, h)],
                math_expression=f"0.5 * {r} * {h}",
                correct_answer=BilingualText(en=f"{0.5 * r * h:g} sq.cm", ta=f"{0.5 * r * h:g} ச.செ.மீ"),
                marking_steps=[
                    MarkingStep(step_no=1, description_en="Identify base and height", description_ta="அடிப்பக்கம் மற்றும் உயரம் குறித்தல்", marks=1.0),
                    MarkingStep(step_no=2, description_en="Area = 1/2 × b × h", description_ta="பரப்பளவு = 1/2 × b × h", marks=2.0),
                ],
            )
        elif i % 3 == 1:
            vol = round(3.14 * r * r * h, 2)
            add_q(
                i,
                unit="Unit 7",
                chapter="Mensuration",
                topic="Volume of Cylinder",
                question_type=QuestionType.NUMERICAL,
                cognitive_level=CognitiveLevel.APPLY,
                difficulty=DifficultyLevel.MEDIUM,
                marks=3.0,
                expected_time_min=4.5,
                stem=BilingualText(
                    en=f"Calculate the volume of a solid cylinder of radius $r = {r}$ cm and height $h = {h}$ cm (take $\\pi = 3.14$).",
                    ta=f"ஆரம் $r = {r}$ செ.மீ மற்றும் உயரம் $h = {h}$ செ.மீ கொண்ட திண்ம உருளையின் கனஅளவைக் காண்க ($\\pi = 3.14$).",
                ),
                numerical_spec=NumericalSpec(
                    formula="3.14 * r^2 * h",
                    variables={"r": float(r), "h": float(h)},
                    expected_value=vol,
                    unit="cm^3",
                    tolerance=0.2,
                ),
                correct_answer=BilingualText(en=f"{vol} cm^3", ta=f"{vol} க.செ.மீ"),
            )
        else:
            add_q(
                i,
                unit="Unit 2",
                chapter="Real Numbers",
                topic="Surds & Rationalisation",
                question_type=QuestionType.LONG_ANSWER,
                cognitive_level=CognitiveLevel.ANALYSE,
                difficulty=DifficultyLevel.HARD,
                marks=5.0,
                expected_time_min=8.0,
                stem=BilingualText(
                    en=f"Rationalise the denominator of $\\frac{{{r}}}{{\\sqrt{{{h + 2}}} - \\sqrt{{{h}}}}}$ and simplify completely.",
                    ta=f"$\\frac{{{r}}}{{\\sqrt{{{h + 2}}} - \\sqrt{{{h}}}}}$ என்ற முறுடின் பகுதியை விகிதமுறு எண்ணாக்கிச் சுருக்குக.",
                ),
                correct_answer=BilingualText(
                    en=f"({r}/2)*(sqrt({h + 2}) + sqrt({h}))",
                    ta=f"({r}/2)*(√{h + 2} + √{h})",
                ),
                marking_steps=[
                    MarkingStep(step_no=1, description_en="Identify conjugate surd", description_ta="இணை முறுடைக் காணுதல்", marks=1.5),
                    MarkingStep(step_no=2, description_en="Multiply numerator & denominator", description_ta="தொகுதி மற்றும் பகுதியைப் பெருக்குதல்", marks=2.0),
                    MarkingStep(step_no=3, description_en="Final simplified result", description_ta="இறுதிச் சுருக்கப்பட்ட விடை", marks=1.5),
                ],
            )

    # 101-140: Geometry & Coordinate Geometry (Assertion-Reason, Match Following, Case-Based, Long)
    for i in range(101, 141):
        x1, y1 = (i % 5) + 1, (i % 4) + 2
        x2, y2 = x1 + 3, y1 + 4
        if i <= 115:
            add_q(
                i,
                unit="Unit 5",
                chapter="Coordinate Geometry",
                topic="Distance Formula",
                question_type=QuestionType.NUMERICAL,
                cognitive_level=CognitiveLevel.APPLY,
                difficulty=DifficultyLevel.MEDIUM,
                marks=2.0,
                expected_time_min=3.0,
                stem=BilingualText(
                    en=f"Find the distance between points $A({x1}, {y1})$ and $B({x2}, {y2})$.",
                    ta=f"$A({x1}, {y1})$ மற்றும் $B({x2}, {y2})$ ஆகிய புள்ளிகளுக்கு இடைப்பட்ட தொலைவைக் காண்க.",
                ),
                numerical_spec=NumericalSpec(
                    formula="sqrt((x2 - x1)^2 + (y2 - y1)^2)",
                    variables={"x1": float(x1), "y1": float(y1), "x2": float(x2), "y2": float(y2)},
                    expected_value=5.0,
                    unit="units",
                    tolerance=0.01,
                ),
                correct_answer=BilingualText(en="5 units", ta="5 அலகுகள்"),
            )
        elif i <= 125:
            add_q(
                i,
                unit="Unit 4",
                chapter="Geometry",
                topic="Triangle Angle Properties",
                question_type=QuestionType.ASSERTION_REASON,
                cognitive_level=CognitiveLevel.EVALUATE,
                difficulty=DifficultyLevel.MEDIUM,
                marks=1.0,
                expected_time_min=2.0,
                stem=BilingualText(
                    en=f"Examine the Assertion and Reason regarding triangle properties (Item {i}).",
                    ta=f"முக்கோணப் பண்புகள் தொடர்பான கூற்று மற்றும் காரணத்தை ஆராய்க (வினா {i}).",
                ),
                assertion=BilingualText(
                    en=f"In a triangle with interior angles {50 + (i % 10)}° and {60 - (i % 10)}°, the third angle is 70°.",
                    ta=f"ஒரு முக்கோணத்தின் இரு கோணங்கள் {50 + (i % 10)}° மற்றும் {60 - (i % 10)}° எனில் மூன்றாவது கோணம் 70° ஆகும்.",
                ),
                reason=BilingualText(
                    en="The sum of the three interior angles of any Euclidean triangle is 180°.",
                    ta="ஒரு முக்கோணத்தின் மூன்று உட்கோணங்களின் கூடுதல் 180° ஆகும்.",
                ),
                correct_answer=BilingualText(en="Both A and R are true and R explains A", ta="கூற்று, காரணம் இரண்டும் சரி; காரணம் கூற்றை விளக்குகிறது"),
                options=[
                    QuestionOption(key="A", en="Both A and R are true, and R is the correct explanation of A", ta="கூற்றும் காரணமும் சரி; காரணம் சரியான விளக்கம்", is_correct=True),
                    QuestionOption(key="B", en="Both A and R are true, but R is not the correct explanation of A", ta="இரண்டும் சரி; ஆனால் காரணம் சரியான விளக்கமல்ல", is_correct=False),
                    QuestionOption(key="C", en="A is true, but R is false", ta="கூற்று சரி, காரணம் தவறு", is_correct=False),
                    QuestionOption(key="D", en="A is false, but R is true", ta="கூற்று தவறு, காரணம் சரி", is_correct=False),
                ],
            )
        elif i <= 133:
            add_q(
                i,
                unit="Unit 4",
                chapter="Geometry",
                topic="Cyclic Quadrilaterals & Circles",
                question_type=QuestionType.MATCH_FOLLOWING,
                cognitive_level=CognitiveLevel.UNDERSTAND,
                difficulty=DifficultyLevel.EASY,
                marks=4.0,
                expected_time_min=4.0,
                stem=BilingualText(
                    en=f"Match the geometric terms in Column A with their properties in Column B (Set {i}).",
                    ta=f"பொருத்துக (தொகுப்பு {i}): வடிவியல் உறுப்புகளை அவற்றின் பண்புகளுடன் பொருத்துக.",
                ),
                match_pairs=[
                    MatchPair(left_en="Chord", left_ta="நாண்", right_en="Line joining two points on a circle", right_ta="வட்டத்தின் இரு புள்ளிகளை இணைக்கும் கோடு"),
                    MatchPair(left_en="Diameter", left_ta="விட்டம்", right_en="Longest chord passing through centre", right_ta="மையம் வழிச் செல்லும் மிகப்பெரிய நாண்"),
                    MatchPair(left_en="Cyclic quadrilateral", left_ta="வட்ட நாற்கரம்", right_en="Opposite angles sum to 180°", right_ta="எதிர்கோணங்களின் கூடுதல் 180°"),
                    MatchPair(left_en="Centroid", left_ta="நடுக்கோட்டு மையம்", right_en="Intersection of medians (2:1)", right_ta="நடுக்கோடுகளின் சந்திக்கும் புள்ளி"),
                ],
                correct_answer=BilingualText(en="1-a, 2-b, 3-c, 4-d", ta="1-அ, 2-ஆ, 3-இ, 4-ஈ"),
            )
        else:
            side = (i % 5) + 4
            add_q(
                i,
                unit="Unit 5",
                chapter="Coordinate Geometry",
                topic="Midpoint & Parallelogram",
                question_type=QuestionType.CASE_BASED,
                cognitive_level=CognitiveLevel.CREATE,
                difficulty=DifficultyLevel.HARD,
                marks=4.0,
                expected_time_min=6.0,
                passage=BilingualText(
                    en=f"A school garden plot #{i} has corners at P(0,0), Q({side},0), R({side},{side}), and S(0,{side}) in metres.",
                    ta=f"பள்ளித் தோட்டம் #{i}-ன் மூலைகள் P(0,0), Q({side},0), R({side},{side}), S(0,{side}) மீட்டர் அளவுகளில் உள்ளன.",
                ),
                stem=BilingualText(
                    en="Answer the following sub-questions based on the coordinate map.",
                    ta="ஆயத்தொலை வரைபடத்தின் அடிப்படையில் கீழ்க்காணும் துணை வினாக்களுக்கு விடையளிக்கவும்.",
                ),
                sub_parts=[
                    SubPart(
                        label="a",
                        question_type=QuestionType.ONE_WORD,
                        stem=BilingualText(en="Find the midpoint of diagonal PR.", ta="PR மூலைவிட்டத்தின் நடுப்புள்ளியைக் காண்க."),
                        marks=2.0,
                        answer=BilingualText(en=f"({side / 2:g}, {side / 2:g})", ta=f"({side / 2:g}, {side / 2:g})"),
                    ),
                    SubPart(
                        label="b",
                        question_type=QuestionType.SHORT_ANSWER,
                        stem=BilingualText(en="Calculate the area of the garden plot.", ta="தோட்டத்தின் பரப்பளவைக் காண்க."),
                        marks=2.0,
                        answer=BilingualText(en=f"{side * side} sq.m", ta=f"{side * side} ச.மீ"),
                    ),
                ],
                correct_answer=BilingualText(en=f"Midpoint ({side/2:g},{side/2:g}), Area {side*side} sq.m", ta=f"நடுப்புள்ளி ({side/2:g},{side/2:g}), பரப்பு {side*side} ச.மீ"),
            )

    # 141-200: Trigonometry & Statistics/Probability
    for i in range(141, 201):
        if i <= 170:
            n = 20 + (i % 10)
            fav = 4 + (i % 5)
            add_q(
                i,
                unit="Unit 8",
                chapter="Statistics & Probability",
                topic="Empirical Probability",
                question_type=QuestionType.ONE_WORD if i % 2 == 0 else QuestionType.SHORT_ANSWER,
                cognitive_level=CognitiveLevel.APPLY if i % 2 == 1 else CognitiveLevel.REMEMBER,
                difficulty=DifficultyLevel.EASY if i % 2 == 0 else DifficultyLevel.MEDIUM,
                marks=1.0 if i % 2 == 0 else 2.0,
                expected_time_min=2.0,
                stem=BilingualText(
                    en=f"A bag has {n} numbered tokens, of which {fav} are prime-numbered green tokens. Find the probability of drawing a green token.",
                    ta=f"ஒரு பையில் {n} எண்ணிடப்பட்ட வில்லைகள் உள்ளன; அவற்றில் {fav} பச்சை வில்லைகள். ஒரு பச்சை வில்லை எடுப்பதற்கான நிகழ்தகவு என்ன?",
                ),
                math_expression=f"{fav}/{n}",
                correct_answer=BilingualText(en=f"{fav}/{n}", ta=f"{fav}/{n}"),
            )
        else:
            k = (i % 4) + 1
            add_q(
                i,
                unit="Unit 6",
                chapter="Trigonometry",
                topic="Trigonometric Ratios",
                question_type=QuestionType.SHORT_ANSWER if i <= 190 else QuestionType.LONG_ANSWER,
                cognitive_level=CognitiveLevel.ANALYSE if i > 190 else CognitiveLevel.APPLY,
                difficulty=DifficultyLevel.HARD if i > 190 else DifficultyLevel.MEDIUM,
                marks=2.0 if i <= 190 else 5.0,
                expected_time_min=3.5 if i <= 190 else 7.0,
                stem=BilingualText(
                    en=f"Given $\\sin\\theta = \\frac{{3}}{{5}}$ (Variant {i}), evaluate ${k}\\cos\\theta + \\tan\\theta$.",
                    ta=f"$\\sin\\theta = \\frac{{3}}{{5}}$ (வகை {i}) எனில், ${k}\\cos\\theta + \\tan\\theta$ மதிப்பைக் காண்க.",
                ),
                math_expression=f"{k}*(4/5) + (3/4)",
                correct_answer=BilingualText(en=f"{(k * 16 + 15)}/20", ta=f"{(k * 16 + 15)}/20"),
            )

    return questions


def _build_science_questions() -> list[QuestionRecord]:
    questions: list[QuestionRecord] = []
    now = datetime.now(timezone.utc).isoformat()

    def add_s(idx: int, **kwargs) -> None:
        status = (
            ReviewStatus.APPROVED
            if idx % 10 < 8
            else (ReviewStatus.IN_REVIEW if idx % 10 == 8 else ReviewStatus.DRAFT)
        )
        sym = verify_symbolic_answer(
            math_expression=kwargs.get("math_expression", ""),
            claimed_answer=kwargs["correct_answer"].en,
            numerical_spec=kwargs.get("numerical_spec"),
        )
        qid = f"VV-S9-{idx:03d}"
        rec = QuestionRecord(
            id=qid,
            subject="Science",
            grade="Class 9",
            board="Tamil Nadu State Board",
            department="Science",
            author_id="teacher-2",
            author_name="Karthik V.",
            reviewer_id="reviewer-1" if status == ReviewStatus.APPROVED else None,
            reviewer_name="Dr. Kavitha S. (HOD)" if status == ReviewStatus.APPROVED else None,
            status=status,
            source_type=SourceType.OWN,
            source_detail="Original Class 9 Science item authored for Vinaa Vangi",
            teacher_copyright_confirmed=True,
            symbolic_check=sym,
            created_at=now,
            updated_at=now,
            **kwargs,
        )
        questions.append(rec)

    # 1-50: Motion, Force & Electricity (Physics)
    for i in range(1, 51):
        if i <= 20:
            v = 6 + (i % 6) * 2
            r = 2 + (i % 4)
            ans = round(v / r, 2)
            add_s(
                i,
                unit="Unit 4",
                chapter="Electric Charge & Current",
                topic="Ohm's Law",
                question_type=QuestionType.NUMERICAL if i % 2 == 0 else QuestionType.DIAGRAM_LABEL,
                cognitive_level=CognitiveLevel.APPLY,
                difficulty=DifficultyLevel.MEDIUM,
                marks=2.0 if i % 2 == 0 else 3.0,
                expected_time_min=3.0,
                stem=BilingualText(
                    en=f"Using Ohm's law, calculate the electric current when potential difference $V = {v}\\text{{ V}}$ and resistance $R = {r}\\ \\Omega$.",
                    ta=f"ஓம் விதியின்படி மின்னழுத்த வேறுபாடு $V = {v}\\text{{ V}}$ மற்றும் மின்தடை $R = {r}\\ \\Omega$ எனில் மின்னோட்டத்தைக் கணக்கிடுக.",
                ),
                diagrams=[_circuit_svg(v, r)] if i % 2 == 1 else [],
                numerical_spec=NumericalSpec(
                    formula="V / R",
                    variables={"V": float(v), "R": float(r)},
                    expected_value=ans,
                    unit="A",
                    tolerance=0.05,
                ),
                correct_answer=BilingualText(en=f"{ans} A", ta=f"{ans} A"),
            )
        elif i <= 35:
            m = 2 + (i % 5)
            a = 3 + (i % 4)
            f_val = m * a
            add_s(
                i,
                unit="Unit 2",
                chapter="Motion",
                topic="Newton's Laws of Motion",
                question_type=QuestionType.MCQ_SINGLE,
                cognitive_level=CognitiveLevel.APPLY if i % 2 == 0 else CognitiveLevel.REMEMBER,
                difficulty=DifficultyLevel.EASY,
                marks=1.0,
                expected_time_min=1.5,
                stem=BilingualText(
                    en=f"An object of mass {m} kg accelerates at {a} m/s². What is the net force acting on it?",
                    ta=f"{m} கிகி நிறையுள்ள பொருள் {a} மீ/வி² முடுக்கம் பெற்றால், அதன் மீது செயல்படும் விசை என்ன?",
                ),
                numerical_spec=NumericalSpec(
                    formula="m * a",
                    variables={"m": float(m), "a": float(a)},
                    expected_value=float(f_val),
                    unit="N",
                    tolerance=0.01,
                ),
                correct_answer=BilingualText(en=f"{f_val} N", ta=f"{f_val} N"),
                options=[
                    QuestionOption(key="A", en=f"{f_val} N", ta=f"{f_val} N", is_correct=True),
                    QuestionOption(key="B", en=f"{m + a} N", ta=f"{m + a} N", is_correct=False),
                    QuestionOption(key="C", en=f"{f_val + 2} N", ta=f"{f_val + 2} N", is_correct=False),
                    QuestionOption(key="D", en=f"{max(1, f_val - 2)} N", ta=f"{max(1, f_val - 2)} N", is_correct=False),
                ],
            )
        else:
            u = (i % 4) * 5
            acc = 2
            t = 4 + (i % 3)
            v_fin = u + acc * t
            add_s(
                i,
                unit="Unit 2",
                chapter="Motion",
                topic="Equations of Motion",
                question_type=QuestionType.SHORT_ANSWER,
                cognitive_level=CognitiveLevel.APPLY,
                difficulty=DifficultyLevel.MEDIUM,
                marks=2.0,
                expected_time_min=3.0,
                stem=BilingualText(
                    en=f"A vehicle starts with initial velocity $u = {u}$ m/s and uniform acceleration $a = {acc}$ m/s² for $t = {t}$ s. Find its final velocity $v$.",
                    ta=f"ஒரு வாகனம் தொடக்க திசைவேகம் $u = {u}$ மீ/வி மற்றும் சீரான முடுக்கம் $a = {acc}$ மீ/வி² உடன் $t = {t}$ வினாடிகள் இயங்கினால் இறுதி திசைவேகம் $v$ காண்க.",
                ),
                numerical_spec=NumericalSpec(
                    formula="u + a * t",
                    variables={"u": float(u), "a": float(acc), "t": float(t)},
                    expected_value=float(v_fin),
                    unit="m/s",
                    tolerance=0.01,
                ),
                correct_answer=BilingualText(en=f"{v_fin} m/s", ta=f"{v_fin} மீ/வி"),
            )

    # 51-100: Light, Heat, Fluids, Measurement
    for i in range(51, 101):
        if i <= 68:
            c_temp = 20 + (i % 15) * 5
            k_temp = c_temp + 273
            add_s(
                i,
                unit="Unit 7",
                chapter="Heat",
                topic="Temperature Scales",
                question_type=QuestionType.FILL_BLANK if i % 2 == 0 else QuestionType.ONE_WORD,
                cognitive_level=CognitiveLevel.UNDERSTAND,
                difficulty=DifficultyLevel.EASY,
                marks=1.0,
                expected_time_min=1.5,
                stem=BilingualText(
                    en=f"Convert {c_temp}°C into the Kelvin scale (use $K = °C + 273$).",
                    ta=f"{c_temp}°C வெப்பநிலையை கெல்வின் அளவீட்டிற்கு மாற்றுக ($K = °C + 273$).",
                ),
                math_expression=f"{c_temp} + 273",
                correct_answer=BilingualText(en=f"{k_temp} K", ta=f"{k_temp} K"),
            )
        elif i <= 84:
            f_cm = 10 + (i % 5) * 5
            p_d = round(100.0 / f_cm, 2)
            add_s(
                i,
                unit="Unit 6",
                chapter="Light",
                topic="Power of Lens",
                question_type=QuestionType.SHORT_ANSWER,
                cognitive_level=CognitiveLevel.APPLY,
                difficulty=DifficultyLevel.MEDIUM,
                marks=2.0,
                expected_time_min=3.0,
                stem=BilingualText(
                    en=f"Find the power of a convex lens of focal length $f = {f_cm}$ cm.",
                    ta=f"குவியத்தொலைவு $f = {f_cm}$ செ.மீ கொண்ட குவிலென்சின் திறனைக் காண்க.",
                ),
                numerical_spec=NumericalSpec(
                    formula="1 / (f / 100)",
                    variables={"f": float(f_cm)},
                    expected_value=p_d,
                    unit="D",
                    tolerance=0.05,
                ),
                correct_answer=BilingualText(en=f"+{p_d} D", ta=f"+{p_d} D"),
            )
        else:
            mass = 150 + (i % 6) * 50
            vol = 50 + (i % 3) * 25
            dens = round(mass / vol, 2)
            add_s(
                i,
                unit="Unit 3",
                chapter="Fluids",
                topic="Density & Archimedes Principle",
                question_type=QuestionType.LONG_ANSWER if i > 94 else QuestionType.SHORT_ANSWER,
                cognitive_level=CognitiveLevel.ANALYSE if i > 94 else CognitiveLevel.APPLY,
                difficulty=DifficultyLevel.HARD if i > 94 else DifficultyLevel.MEDIUM,
                marks=5.0 if i > 94 else 2.0,
                expected_time_min=7.0 if i > 94 else 3.0,
                stem=BilingualText(
                    en=f"A block of mass {mass} g displaces {vol} cm³ of water. Calculate its density and state whether it floats or sinks.",
                    ta=f"{mass} கி நிறையுள்ள ஒரு பொருள் {vol} க.செ.மீ நீரை இடப்பெயர்ச்சி செய்கிறது. அதன் அடர்த்தியைக் கண்டு அது மிதக்குமா மூழ்குமா எனக் கூறுக.",
                ),
                numerical_spec=NumericalSpec(
                    formula="m / v",
                    variables={"m": float(mass), "v": float(vol)},
                    expected_value=dens,
                    unit="g/cm^3",
                    tolerance=0.05,
                ),
                correct_answer=BilingualText(
                    en=f"{dens} g/cm^3 ({'sinks' if dens > 1 else 'floats'})",
                    ta=f"{dens} கி/க.செ.மீ ({'மூழ்கும்' if dens > 1 else 'மிதக்கும்'})",
                ),
            )

    # 101-150: Chemistry (Atomic Structure, Periodic Table, Acids/Bases, Bonding)
    elements = [
        ("Hydrogen", "ஹைட்ரஜன்", "H", 1, 1),
        ("Helium", "ஹீலியம்", "He", 2, 4),
        ("Lithium", "லித்தியம்", "Li", 3, 7),
        ("Carbon", "கார்பன்", "C", 6, 12),
        ("Nitrogen", "நைட்ரஜன்", "N", 7, 14),
        ("Oxygen", "ஆக்சிஜன்", "O", 8, 16),
        ("Sodium", "சோடியம்", "Na", 11, 23),
        ("Magnesium", "மெக்னீசியம்", "Mg", 12, 24),
        ("Chlorine", "குளோரின்", "Cl", 17, 35),
        ("Calcium", "கால்சியம்", "Ca", 20, 40),
    ]
    for i in range(101, 151):
        el_en, el_ta, sym_c, z, a_num = elements[i % len(elements)]
        neutrons = a_num - z
        if i <= 125:
            add_s(
                i,
                unit="Unit 9",
                chapter="Atomic Structure",
                topic="Protons, Neutrons & Mass Number",
                question_type=QuestionType.MCQ_SINGLE if i % 2 == 0 else QuestionType.SHORT_ANSWER,
                cognitive_level=CognitiveLevel.REMEMBER if i % 2 == 0 else CognitiveLevel.UNDERSTAND,
                difficulty=DifficultyLevel.EASY,
                marks=1.0 if i % 2 == 0 else 2.0,
                expected_time_min=2.0,
                stem=BilingualText(
                    en=f"An atom of {el_en} ($^{{{a_num}}}_{{{z}}}\\text{{{sym_c}}}$) has atomic number {z} and mass number {a_num}. Calculate the number of neutrons (Sample {i}).",
                    ta=f"{el_ta} ($^{{{a_num}}}_{{{z}}}\\text{{{sym_c}}}$) அணுவின் அணு எண் {z}, நிறை எண் {a_num} எனில் நியூட்ரான்களின் எண்ணிக்கையைக் காண்க (மாதிரி {i}).",
                ),
                math_expression=f"{a_num} - {z}",
                correct_answer=BilingualText(en=str(neutrons), ta=str(neutrons)),
                options=[
                    QuestionOption(key="A", en=str(neutrons), ta=str(neutrons), is_correct=True),
                    QuestionOption(key="B", en=str(z), ta=str(z), is_correct=False),
                    QuestionOption(key="C", en=str(a_num), ta=str(a_num), is_correct=False),
                    QuestionOption(key="D", en=str(a_num + z), ta=str(a_num + z), is_correct=False),
                ] if i % 2 == 0 else [],
            )
        elif i <= 138:
            add_s(
                i,
                unit="Unit 12",
                chapter="Acids, Bases & Salts",
                topic="Neutralisation & pH",
                question_type=QuestionType.ASSERTION_REASON if i % 2 == 0 else QuestionType.TRUE_FALSE,
                cognitive_level=CognitiveLevel.EVALUATE,
                difficulty=DifficultyLevel.MEDIUM,
                marks=1.0,
                expected_time_min=2.0,
                stem=BilingualText(
                    en=f"Evaluate the statement on pH and neutralisation ($\\text{{H}}_2\\text{{SO}}_4 + 2\\text{{NaOH}} \\rightarrow \\text{{Na}}_2\\text{{SO}}_4 + 2\\text{{H}}_2\\text{{O}}$, Item {i}).",
                    ta=f"pH மற்றும் நடுநிலையாக்கல் வினை பற்றிய கூற்றை ஆராய்க ($\\text{{H}}_2\\text{{SO}}_4 + 2\\text{{NaOH}} \\rightarrow \\text{{Na}}_2\\text{{SO}}_4 + 2\\text{{H}}_2\\text{{O}}$, வினா {i}).",
                ),
                assertion=BilingualText(
                    en="Pure neutral water at 25°C has pH = 7.",
                    ta="25°C வெப்பநிலையில் தூய நடுநிலை நீரின் pH மதிப்பு 7 ஆகும்.",
                ),
                reason=BilingualText(
                    en="Concentrations of H+ and OH- ions are equal in pure water.",
                    ta="தூய நீரில் H+ மற்றும் OH- அயனிச் செறிவுகள் சமமாக உள்ளன.",
                ),
                correct_answer=BilingualText(en="True / Both A and R true", ta="சரி"),
                options=[
                    QuestionOption(key="A", en="True", ta="சரி", is_correct=True),
                    QuestionOption(key="B", en="False", ta="தவறு", is_correct=False),
                ],
            )
        else:
            add_s(
                i,
                unit="Unit 11",
                chapter="Chemical Bonding",
                topic="Ionic and Covalent Bonds",
                question_type=QuestionType.LONG_ANSWER,
                cognitive_level=CognitiveLevel.ANALYSE,
                difficulty=DifficultyLevel.HARD,
                marks=5.0,
                expected_time_min=7.5,
                stem=BilingualText(
                    en=f"Compare ionic and covalent bonding using {el_en} ({sym_c}) and chlorine as an illustration (Case {i}).",
                    ta=f"{el_ta} ({sym_c}) மற்றும் குளோரின் உதாரணத்துடன் அயனிப் பிணைப்பு மற்றும் சகப்பிணைப்பை ஒப்பிடுக (வகை {i}).",
                ),
                correct_answer=BilingualText(
                    en="Ionic involves electron transfer; covalent involves electron sharing.",
                    ta="அயனிப் பிணைப்பில் எலக்ட்ரான் பரிமாற்றம்; சகப்பிணைப்பில் எலக்ட்ரான் பகிர்வு.",
                ),
            )

    # 151-200: Biology & Environmental Science (Tissues, Kingdoms, Unseen Passage, Case-Based, Match)
    for i in range(151, 201):
        if i <= 170:
            add_s(
                i,
                unit="Unit 14",
                chapter="Organization of Tissues",
                topic="Plant & Animal Tissues",
                question_type=QuestionType.MATCH_FOLLOWING if i % 3 == 0 else QuestionType.SHORT_ANSWER,
                cognitive_level=CognitiveLevel.UNDERSTAND,
                difficulty=DifficultyLevel.MEDIUM,
                marks=4.0 if i % 3 == 0 else 2.0,
                expected_time_min=3.5,
                stem=BilingualText(
                    en=f"Explain the structure and transport role of xylem and phloem in vascular plants (Item {i})."
                    if i % 3 != 0
                    else f"Match each tissue with its primary biological function (Set {i}).",
                    ta=f"தாவரங்களில் சைலம் மற்றும் புளோயம் திசுக்களின் அமைப்பு மற்றும் கடத்தல் பணியை விளக்குக (வினா {i})."
                    if i % 3 != 0
                    else f"திசுக்களை அவற்றின் முதன்மை உயிரியல் பணியுடன் பொருத்துக (தொகுப்பு {i}).",
                ),
                match_pairs=[
                    MatchPair(left_en="Xylem", left_ta="சைலம்", right_en="Water & mineral transport", right_ta="நீர் மற்றும் கனிமங்கள் கடத்தல்"),
                    MatchPair(left_en="Phloem", left_ta="புளோயம்", right_en="Food transport", right_ta="உணவு கடத்தல்"),
                    MatchPair(left_en="Parenchyma", left_ta="பாரன்கைமா", right_en="Storage & photosynthesis", right_ta="சேமிப்பு & ஒளிச்சேர்க்கை"),
                    MatchPair(left_en="Sclerenchyma", left_ta="ஸ்கிளீரன்கைமா", right_en="Mechanical strength", right_ta="உறுதித்தன்மை வழங்குதல்"),
                ] if i % 3 == 0 else [],
                correct_answer=BilingualText(
                    en="Xylem transports water upwards; phloem translocates prepared food.",
                    ta="சைலம் நீரை மேல்நோக்கிக் கடத்துகிறது; புளோயம் உணவைப் பிற பகுதிகளுக்குக் கடத்துகிறது.",
                ),
            )
        elif i <= 185:
            add_s(
                i,
                unit="Unit 15",
                chapter="Environmental Science",
                topic="Water Conservation & Carbon Cycle",
                question_type=QuestionType.UNSEEN_PASSAGE,
                cognitive_level=CognitiveLevel.EVALUATE,
                difficulty=DifficultyLevel.MEDIUM,
                marks=4.0,
                expected_time_min=6.0,
                passage=BilingualText(
                    en=f"School eco-club report #{i}: Rainwater harvesting raised groundwater levels in a local campus by 1.8 metres over two monsoons while reducing runoff loss.",
                    ta=f"பள்ளிச் சுற்றுச்சூழல் மன்ற அறிக்கை #{i}: மழைநீர் சேகரிப்பு மூலம் இரண்டு பருவமழைகளில் நிலத்தடி நீர்மட்டம் 1.8 மீட்டர் உயர்ந்துள்ளது.",
                ),
                stem=BilingualText(
                    en="Read the campus water-conservation note and answer the questions below.",
                    ta="மேற்கண்ட மழைநீர் சேகரிப்புக் குறிப்பைப் படித்து வினாக்களுக்கு விடையளிக்கவும்.",
                ),
                sub_parts=[
                    SubPart(
                        label="a",
                        question_type=QuestionType.SHORT_ANSWER,
                        stem=BilingualText(en="State one measurable benefit reported.", ta="அறிக்கையில் கூறப்பட்டுள்ள ஒரு பயனை எழுதுக."),
                        marks=2.0,
                        answer=BilingualText(en="Groundwater level rose by 1.8 m", ta="நிலத்தடி நீர்மட்டம் 1.8 மீ உயர்ந்தது"),
                    ),
                    SubPart(
                        label="b",
                        question_type=QuestionType.SHORT_ANSWER,
                        stem=BilingualText(en="Suggest one campus practice to sustain recharge.", ta="நிலத்தடி நீர் செறிவூட்டலைத் தொடர ஒரு முறையைப் பரிந்துரைக்கவும்."),
                        marks=2.0,
                        answer=BilingualText(en="Percolation pits and roof-gutter filters", ta="உறிஞ்சு குழிகள் மற்றும் கூரை வடிகட்டிகள்"),
                    ),
                ],
                correct_answer=BilingualText(en="Groundwater recharge + percolation pits", ta="நிலத்தடி நீர்மட்ட உயர்வு + உறிஞ்சு குழிகள்"),
            )
        else:
            add_s(
                i,
                unit="Unit 13",
                chapter="Animal & Plant Kingdom",
                topic="Classification & Adaptation",
                question_type=QuestionType.MCQ_MULTI if i % 2 == 0 else QuestionType.LONG_ANSWER,
                cognitive_level=CognitiveLevel.CREATE if i > 195 else CognitiveLevel.ANALYSE,
                difficulty=DifficultyLevel.HARD if i > 195 else DifficultyLevel.MEDIUM,
                marks=2.0 if i % 2 == 0 else 5.0,
                expected_time_min=3.0 if i % 2 == 0 else 7.0,
                stem=BilingualText(
                    en=f"Identify two key distinguishing features of Bryophytes (Item {i}).",
                    ta=f"பிரையோஃபைட்டுகளின் இரு முக்கிய சிறப்புப் பண்புகளைக் குறிப்பிடுக (வினா {i}).",
                ),
                options=[
                    QuestionOption(key="A", en="Lack true vascular tissues (xylem/phloem)", ta="உண்மையான கடத்து திசுக்கள் இல்லை", is_correct=True),
                    QuestionOption(key="B", en="Require water for fertilisation", ta="கருவுறுதலுக்கு நீர் அவசியம்", is_correct=True),
                    QuestionOption(key="C", en="Produce seeds inside fruits", ta="கனிகளுக்குள் விதைகளை உருவாக்கும்", is_correct=False),
                    QuestionOption(key="D", en="Possess flowers", ta="மலர்களைக் கொண்டிருக்கும்", is_correct=False),
                ] if i % 2 == 0 else [],
                correct_answer=BilingualText(
                    en="Non-vascular amphibians of plant kingdom requiring water for fertilisation.",
                    ta="கடத்து திசுக்களற்ற தாவர உலகின் இருவாழ்விகள்; கருவுறுதலுக்கு நீர் தேவை.",
                ),
            )

    return questions


def seed_demo_bank_if_empty(db_path: Optional[Path] = None, force: bool = False) -> dict[str, int]:
    seed_demo_users(db_path=db_path)
    with db_session(db_path) as conn:
        existing = conn.execute("SELECT COUNT(*) AS c FROM questions").fetchone()["c"]
        if existing > 0 and not force:
            return {"seeded": 0, "existing": existing}

    all_qs = _build_math_questions() + _build_science_questions()
    with db_session(db_path) as conn:
        if force:
            conn.execute("DELETE FROM questions")
        for rec in all_qs:
            enc = encrypt_text(rec.model_dump_json())
            search_text = _build_search_text(rec)
            conn.execute(
                """
                INSERT OR IGNORE INTO questions (
                    id, subject, grade, board, unit, chapter, topic,
                    question_type, cognitive_level, difficulty, marks,
                    language, status, bank_scope, department, author_id,
                    reviewer_id, second_reviewer_id, frozen_due_to_leak,
                    version, search_text, payload_enc, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id,
                    rec.subject,
                    rec.grade,
                    rec.board,
                    rec.unit,
                    rec.chapter,
                    rec.topic,
                    rec.question_type.value,
                    rec.cognitive_level.value,
                    rec.difficulty.value,
                    float(rec.marks),
                    rec.language,
                    rec.status.value,
                    rec.bank_scope,
                    rec.department,
                    rec.author_id,
                    rec.reviewer_id,
                    rec.second_reviewer_id,
                    0,
                    rec.version,
                    search_text,
                    enc,
                    rec.created_at,
                    rec.updated_at,
                ),
            )
            conn.execute(
                """
                INSERT INTO question_versions (question_id, version, edited_by, change_summary, payload_enc, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (rec.id, 1, rec.author_name, "Demo seed bank entry", enc, rec.created_at),
            )
    return {"seeded": len(all_qs), "existing": 0}
