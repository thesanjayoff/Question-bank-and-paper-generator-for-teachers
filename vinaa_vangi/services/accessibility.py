"""Student-facing self-contained offline HTML practice quiz generator (no accounts, local-only)."""

from __future__ import annotations

import html
import json

from vinaa_vangi.config import APP_NAME
from vinaa_vangi.models.paper import GeneratedPaper


def export_self_contained_html_quiz(paper: GeneratedPaper) -> str:
    quiz_items = []
    for slot in paper.slots:
        q = slot.question
        quiz_items.append(
            {
                "q_no": slot.q_number,
                "en": q.stem.en,
                "ta": q.stem.ta,
                "marks": q.marks,
                "options": [{"key": o.key, "en": o.en, "ta": o.ta, "ok": o.is_correct} for o in q.options],
                "answer_en": q.correct_answer.en,
                "answer_ta": q.correct_answer.ta,
            }
        )

    items_json = json.dumps(quiz_items, ensure_ascii=False).replace("</", "<\\/")
    title = html.escape(paper.title)
    app_name = html.escape(APP_NAME)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} — {app_name} Practice Quiz</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; max-width: 780px; margin: 24px auto; padding: 0 16px; color: #050505; }}
  .card {{ border: 1px solid #eeeeee; border-radius: 8px; padding: 16px; margin-bottom: 14px; background: #fdfdfd; }}
  .opt {{ display: block; margin: 6px 0; padding: 8px 10px; border: 1px solid #dddddd; border-radius: 6px; cursor: pointer; }}
  .btn {{ background: #ffe358; border: none; border-radius: 24px; padding: 10px 20px; font-weight: 700; cursor: pointer; }}
  .feedback {{ margin-top: 8px; font-size: 13px; padding: 8px; border-radius: 6px; display: none; }}
  .ok {{ background: #f0fff7; color: #27876d; display: block; }}
  .bad {{ background: #fff6e5; color: #92400e; display: block; }}
</style>
</head>
<body>
  <h1>{title}</h1>
  <p>Offline self-check quiz ({app_name}) — Results stay on your device only. No account or tracking.</p>
  <div id="quizRoot"></div>
  <button class="btn" type="button" onclick="gradeQuiz()">Check Answers</button>
  <div id="scoreBox" style="margin-top:14px;font-weight:700;"></div>
<script>
const ITEMS = {items_json};
const root = document.getElementById('quizRoot');
root.innerHTML = ITEMS.map((it, idx) => `
  <div class="card">
    <div><strong>Q${{it.q_no}} [${{it.marks}}M].</strong> ${{it.en}}</div>
    <div style="color:#555;margin-top:4px;">${{it.ta}}</div>
    ${{it.options.length ? it.options.map(o => `
      <label class="opt">
        <input type="radio" name="q_${{idx}}" value="${{o.key}}"> (${{o.key}}) ${{o.en}} <span style="color:#666;">/ ${{o.ta}}</span>
      </label>
    `).join('') : `<input type="text" id="txt_${{idx}}" placeholder="Type your answer..." style="width:100%;padding:8px;margin-top:8px;">`}}
    <div class="feedback" id="fb_${{idx}}"></div>
  </div>
`).join('');
function gradeQuiz() {{
  let earned = 0, total = 0;
  ITEMS.forEach((it, idx) => {{
    total += it.marks;
    const fb = document.getElementById('fb_' + idx);
    if (it.options.length) {{
      const chosen = document.querySelector(`input[name="q_${{idx}}"]:checked`);
      const correct = it.options.filter(o => o.ok).map(o => o.key);
      if (chosen && correct.includes(chosen.value)) {{
        earned += it.marks;
        fb.className = 'feedback ok';
        fb.textContent = 'Correct! ' + (it.answer_en || '');
      }} else {{
        fb.className = 'feedback bad';
        fb.textContent = 'Correct option: ' + correct.join(', ') + ' — ' + (it.answer_en || '');
      }}
    }} else {{
      fb.className = 'feedback ok';
      fb.textContent = 'Model answer: ' + it.answer_en + (it.answer_ta ? ' / ' + it.answer_ta : '');
    }}
  }});
  document.getElementById('scoreBox').textContent = 'Self-Check Score (MCQ): ' + earned + ' / ' + total + ' (stored only on this device)';
}}
</script>
</body>
</html>"""
