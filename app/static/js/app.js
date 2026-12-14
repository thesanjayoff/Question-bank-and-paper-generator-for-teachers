(function () {
  const state = {
    lang: 'en',
    i18n: {},
    questions: [],
    counts: { all: 0, approved: 0, in_review: 0, draft: 0, retired: 0 },
    selectedIds: new Set(),
    activeFilter: 'all',
    activeView: 'bank',
    role: 'exam_cell'
  };

  function getNested(obj, path) {
    return path.split('.').reduce((acc, k) => (acc && acc[k] !== undefined ? acc[k] : null), obj);
  }

  function t(path, fallback = '') {
    return getNested(state.i18n, path) || fallback || path;
  }

  function escapeHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function renderMathIn(el) {
    if (window.renderMathInElement && el) {
      window.renderMathInElement(el, {
        delimiters: [
          { left: '$$', right: '$$', display: true },
          { left: '$', right: '$', display: false }
        ],
        throwOnError: false
      });
    }
  }

  async function loadTranslations(lang) {
    state.lang = lang;
    document.documentElement.lang = lang === 'ta' ? 'ta' : 'en';
    const res = await fetch(`/api/i18n/${lang}`);
    state.i18n = await res.json();

    document.querySelectorAll('[data-i18n]').forEach((el) => {
      const key = el.dataset.i18n;
      const val = t(key, el.textContent);
      if (val) el.textContent = val;
    });

    const brandEl = document.getElementById('brandWordmark');
    if (brandEl && state.i18n.app_name) {
      brandEl.textContent = state.i18n.app_name;
    }

    const qTypeSelect = document.getElementById('qType');
    if (qTypeSelect && state.i18n.question_types) {
      const cur = qTypeSelect.value || 'mcq_single';
      qTypeSelect.innerHTML = Object.entries(state.i18n.question_types)
        .map(([k, label]) => `<option value="${k}">${escapeHtml(label)}</option>`)
        .join('');
      qTypeSelect.value = cur;
    }

    const filterType = document.getElementById('filterType');
    if (filterType && state.i18n.question_types) {
      const cur = filterType.value;
      filterType.innerHTML = `<option value="">${lang === 'ta' ? 'அனைத்து வகைகள்' : 'All Types'}</option>` +
        Object.entries(state.i18n.question_types)
          .map(([k, label]) => `<option value="${k}">${escapeHtml(label)}</option>`)
          .join('');
      filterType.value = cur;
    }

    updateCountsUI();
    updateSelectionSummary();
  }

  function updateCountsUI() {
    const chipAll = document.getElementById('chipAll');
    if (chipAll) {
      const labelAll = t('filters.all', 'All');
      chipAll.textContent = `${labelAll} (${state.counts.all || 0})`;
    }
  }

  async function fetchQuestions() {
    const params = new URLSearchParams();
    if (state.activeFilter && state.activeFilter !== 'all') params.set('status', state.activeFilter);
    const q = document.getElementById('searchInput')?.value.trim();
    const subject = document.getElementById('filterSubject')?.value;
    const cog = document.getElementById('filterCog')?.value;
    const qtype = document.getElementById('filterType')?.value;
    const scope = document.getElementById('filterScope')?.value;
    if (q) params.set('q', q);
    if (subject) params.set('subject', subject);
    if (cog) params.set('cognitive_level', cog);
    if (qtype) params.set('question_type', qtype);
    if (scope) params.set('bank_scope', scope);

    const res = await fetch(`/api/questions?${params.toString()}`);
    const data = await res.json();
    state.questions = data.items || [];
    state.counts = data.counts || state.counts;

    populateSubjectFilter();
    updateCountsUI();
    renderQuestionTable();
  }

  function populateSubjectFilter() {
    const sel = document.getElementById('filterSubject');
    if (!sel) return;
    const current = sel.value;
    const subjects = Array.from(new Set(state.questions.map((q) => q.subject))).sort();
    if (subjects.length > 0) {
      const opts = subjects.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('');
      sel.innerHTML = `<option value="">${state.lang === 'ta' ? 'அனைத்து பாடங்கள்' : 'All Subjects'}</option>${opts}`;
      if (subjects.includes(current)) sel.value = current;
    }
  }

  function renderQuestionTable() {
    const tbody = document.getElementById('qTableBody');
    if (!tbody) return;
    if (state.questions.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--muted-1);padding:28px;">No questions match the current filter. Click "Add Question" to author one.</td></tr>`;
      updateSelectionSummary();
      return;
    }

    tbody.innerHTML = state.questions.map((q, idx) => {
      const checked = state.selectedIds.has(q.id);
      const statusLabel = t(`status.${q.status}`, q.status);
      const cogLabel = t(`blooms.${q.cognitive_level}`, q.cognitive_level);
      const diffLabel = t(`difficulty.${q.difficulty}`, q.difficulty);
      const symBadge = q.symbolic_check?.checked
        ? (q.symbolic_check.verified === true
            ? '<span class="status-badge status-approved" style="margin-left:6px;">SymPy OK</span>'
            : q.symbolic_check.verified === false
              ? '<span class="status-badge status-retired" style="margin-left:6px;">Math Flag</span>'
              : '')
        : '';
      const aiBadge = q.ai_generated ? '<span class="status-badge status-in_review" style="margin-left:6px;">AI Draft</span>' : '';

      return `<tr class="${checked ? 'is-selected' : ''}" data-qid="${escapeHtml(q.id)}">
        <td class="col-check">
          <input type="checkbox" class="q-checkbox row-check" data-qid="${escapeHtml(q.id)}" ${checked ? 'checked' : ''} aria-label="Select ${escapeHtml(q.id)}">
        </td>
        <td class="col-sno">${String(idx + 1).padStart(2, '0')}</td>
        <td>
          <div class="bilingual-cell">
            <div class="lang-en">
              ${escapeHtml(q.stem.en || '—')}
              <span class="q-topic">${escapeHtml(q.subject)} • ${escapeHtml(q.chapter)} • ${escapeHtml(q.topic)} ${symBadge}${aiBadge}</span>
              <div class="row-actions">
                <button type="button" class="btn-mini btn-edit-q" data-qid="${escapeHtml(q.id)}">Edit</button>
                <button type="button" class="btn-mini btn-dup-q" data-qid="${escapeHtml(q.id)}">Duplicate</button>
                ${q.status === 'draft' ? `<button type="button" class="btn-mini btn-wf-q" data-qid="${escapeHtml(q.id)}" data-target="in_review">Submit</button>` : ''}
                ${q.status === 'in_review' ? `<button type="button" class="btn-mini btn-wf-q" data-qid="${escapeHtml(q.id)}" data-target="approved">Approve</button>` : ''}
                ${q.status === 'approved' ? `<button type="button" class="btn-mini btn-wf-q" data-qid="${escapeHtml(q.id)}" data-target="retired">Retire</button>` : ''}
              </div>
            </div>
            <div class="lang-ta" lang="ta">${escapeHtml(q.stem.ta || '—')}</div>
          </div>
        </td>
        <td><span class="cog-tag">${escapeHtml(cogLabel)}</span></td>
        <td class="marks-val">${q.marks}</td>
        <td class="diff-val">${escapeHtml(diffLabel)}</td>
        <td><span class="status-badge status-${escapeHtml(q.status)}">${escapeHtml(statusLabel)}</span></td>
      </tr>`;
    }).join('');

    renderMathIn(tbody);

    tbody.querySelectorAll('.row-check').forEach((cb) => {
      cb.addEventListener('change', (e) => {
        const qid = e.target.dataset.qid;
        if (e.target.checked) state.selectedIds.add(qid);
        else state.selectedIds.delete(qid);
        e.target.closest('tr').classList.toggle('is-selected', e.target.checked);
        updateSelectionSummary();
      });
    });

    tbody.querySelectorAll('.btn-edit-q').forEach((btn) => {
      btn.addEventListener('click', () => openQuestionEditor(btn.dataset.qid));
    });

    tbody.querySelectorAll('.btn-dup-q').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await fetch(`/api/questions/${btn.dataset.qid}/duplicate`, { method: 'POST' });
        await fetchQuestions();
      });
    });

    tbody.querySelectorAll('.btn-wf-q').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const res = await fetch(`/api/questions/${btn.dataset.qid}/workflow`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            target_status: btn.dataset.target,
            actor_id: 'reviewer-1',
            actor_name: 'Dr. Kavitha S. (HOD)',
            actor_role: document.getElementById('activeRoleSelect')?.value || 'reviewer'
          })
        });
        if (!res.ok) {
          const err = await res.json();
          alert(err.detail || 'Workflow transition denied');
        }
        await fetchQuestions();
      });
    });

    updateSelectionSummary();
  }

  function updateSelectionSummary() {
    const selected = state.questions.filter((q) => state.selectedIds.has(q.id));
    const totalMarks = selected.reduce((sum, q) => sum + (Number(q.marks) || 0), 0);
    const cogs = { remember: 0, understand: 0, apply: 0, analyse: 0 };
    selected.forEach((q) => {
      const m = Number(q.marks) || 0;
      if (q.cognitive_level === 'remember') cogs.remember += m;
      else if (q.cognitive_level === 'understand') cogs.understand += m;
      else if (q.cognitive_level === 'apply') cogs.apply += m;
      else cogs.analyse += m;
    });

    document.getElementById('bpMarks').textContent = totalMarks;
    document.getElementById('bpCount').textContent = selected.length;

    const metaEl = document.getElementById('selectionMeta');
    if (metaEl) {
      metaEl.innerHTML = state.lang === 'ta'
        ? `<strong>${selected.length}</strong> தேர்வு • <strong>${totalMarks}</strong> மதிப்பெண்கள்`
        : `<strong>${selected.length}</strong> selected • <strong>${totalMarks}</strong> marks`;
    }

    const denom = Math.max(totalMarks, 1);
    const map = [
      ['remember', 'Remember'],
      ['understand', 'Understand'],
      ['apply', 'Apply'],
      ['analyse', 'Analyse']
    ];
    map.forEach(([key, suffix]) => {
      const labelEl = document.getElementById('cog' + suffix);
      const barEl = document.getElementById('bar' + suffix);
      if (labelEl) labelEl.textContent = `${cogs[key]}m`;
      if (barEl) barEl.style.width = `${Math.round((cogs[key] / denom) * 100)}%`;
    });
  }

  function updateMathLivePreview() {
    const en = document.getElementById('qStemEn').value;
    const ta = document.getElementById('qStemTa').value;
    const box = document.getElementById('mathLivePreview');
    box.innerHTML = `<div><strong>EN:</strong> ${escapeHtml(en || '—')}</div><div style="margin-top:4px;font-family:'Noto Sans Tamil',sans-serif;" lang="ta"><strong>தமிழ்:</strong> ${escapeHtml(ta || '—')}</div>`;
    renderMathIn(box);
  }

  function parseOptionsLines(text) {
    return text
      .split('\n')
      .map((l) => l.trim())
      .filter(Boolean)
      .map((line, i) => {
        const parts = line.split('|');
        return {
          key: (parts[0] || String.fromCharCode(65 + i)).trim(),
          en: (parts[1] || '').trim(),
          ta: (parts[2] || '').trim(),
          is_correct: (parts[3] || '').trim().toLowerCase() === 'true'
        };
      });
  }

  async function openQuestionEditor(qid = null) {
    const dialog = document.getElementById('questionDialog');
    const form = document.getElementById('questionForm');
    form.reset();
    document.getElementById('qEditId').value = qid || '';
    document.getElementById('sympyCheckStatus').style.display = 'none';

    if (qid) {
      const q = state.questions.find((item) => item.id === qid);
      if (q) {
        document.getElementById('qType').value = q.question_type;
        document.getElementById('qSubject').value = q.subject;
        document.getElementById('qGrade').value = q.grade;
        document.getElementById('qChapter').value = q.chapter;
        document.getElementById('qTopic').value = q.topic;
        document.getElementById('qCog').value = q.cognitive_level;
        document.getElementById('qDiff').value = q.difficulty;
        document.getElementById('qMarks').value = q.marks;
        document.getElementById('qTime').value = q.expected_time_min;
        document.getElementById('qStemEn').value = q.stem.en;
        document.getElementById('qStemTa').value = q.stem.ta;
        document.getElementById('qMathExpr').value = q.math_expression || '';
        document.getElementById('qAnsEn').value = q.correct_answer?.en || '';
        document.getElementById('qAnsTa').value = q.correct_answer?.ta || '';
        document.getElementById('qSourceType').value = q.source_type || 'own';
        document.getElementById('qOptionsJson').value = (q.options || [])
          .map((o) => `${o.key}|${o.en}|${o.ta}|${o.is_correct}`)
          .join('\n');
      }
    }
    updateMathLivePreview();
    dialog.showModal();
  }

  function setupEvents() {
    document.getElementById('btnEn').addEventListener('click', async () => {
      document.getElementById('btnEn').classList.add('active');
      document.getElementById('btnTa').classList.remove('active');
      document.getElementById('btnEn').setAttribute('aria-pressed', 'true');
      document.getElementById('btnTa').setAttribute('aria-pressed', 'false');
      await loadTranslations('en');
      renderQuestionTable();
    });

    document.getElementById('btnTa').addEventListener('click', async () => {
      document.getElementById('btnTa').classList.add('active');
      document.getElementById('btnEn').classList.remove('active');
      document.getElementById('btnTa').setAttribute('aria-pressed', 'true');
      document.getElementById('btnEn').setAttribute('aria-pressed', 'false');
      await loadTranslations('ta');
      renderQuestionTable();
    });

    document.querySelectorAll('.nav-tab').forEach((tab) => {
      tab.addEventListener('click', () => {
        document.querySelectorAll('.nav-tab').forEach((t) => {
          t.classList.remove('active');
          t.setAttribute('aria-current', 'false');
        });
        tab.classList.add('active');
        tab.setAttribute('aria-current', 'page');
        const view = tab.dataset.view;
        state.activeView = view;
        document.querySelectorAll('.view-panel').forEach((p) => {
          p.classList.remove('active');
          p.hidden = true;
        });
        const activePanel = document.getElementById('view-' + view);
        if (activePanel) {
          activePanel.classList.add('active');
          activePanel.hidden = false;
        }
        window.dispatchEvent(new CustomEvent('vv:viewchange', { detail: { view } }));
      });
    });

    document.querySelectorAll('.filter-chip').forEach((chip) => {
      chip.addEventListener('click', () => {
        document.querySelectorAll('.filter-chip').forEach((c) => c.classList.remove('active'));
        chip.classList.add('active');
        state.activeFilter = chip.dataset.filter;
        fetchQuestions();
      });
    });

    ['searchInput', 'filterSubject', 'filterCog', 'filterType', 'filterScope'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener(id === 'searchInput' ? 'input' : 'change', fetchQuestions);
    });

    document.getElementById('btnBulkTag')?.addEventListener('click', async () => {
      const ids = Array.from(state.selectedIds);
      if (ids.length === 0) {
        alert('Select one or more questions first to bulk edit tags.');
        return;
      }
      const tag = prompt(`Add tag to ${ids.length} selected question(s) (e.g. Term-1, Important):`);
      if (!tag || !tag.trim()) return;
      await fetch('/api/questions/bulk-tags', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question_ids: ids, add_tags: [tag.trim()] })
      });
      await fetchQuestions();
    });

    document.getElementById('btnScanDup')?.addEventListener('click', async () => {
      const panel = document.getElementById('dupPanel');
      panel.style.display = 'block';
      panel.textContent = 'Scanning English, Tamil, and bilingual concepts for near-duplicates...';
      const res = await fetch('/api/duplicates/scan?threshold=0.75');
      const data = await res.json();
      const matches = (data.matches || []).slice(0, 8);
      if (matches.length === 0) {
        panel.className = 'notice-bar notice-mint';
        panel.textContent = 'No high-similarity duplicates found at threshold 0.75.';
        return;
      }
      panel.className = 'notice-bar notice-warn';
      panel.innerHTML = `<strong>${data.matches.length} near-duplicate pair(s) detected:</strong>` +
        matches.map((m) => `
          <div style="margin-top:6px;display:flex;justify-content:space-between;gap:8px;align-items:center;">
            <span><strong>${escapeHtml(m.question_a)}</strong> ↔ <strong>${escapeHtml(m.question_b)}</strong> (${Math.round(m.score * 100)}% • ${escapeHtml(m.match_kind)})</span>
            <span>
              <button type="button" class="btn-mini btn-dup-resolve" data-a="${escapeHtml(m.question_a)}" data-b="${escapeHtml(m.question_b)}" data-act="link">Link</button>
              <button type="button" class="btn-mini btn-dup-resolve" data-a="${escapeHtml(m.question_a)}" data-b="${escapeHtml(m.question_b)}" data-act="merge">Merge</button>
            </span>
          </div>
        `).join('');
      panel.querySelectorAll('.btn-dup-resolve').forEach((b) => {
        b.addEventListener('click', async () => {
          await fetch('/api/duplicates/resolve', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ primary_id: b.dataset.a, duplicate_id: b.dataset.b, action: b.dataset.act })
          });
          await fetchQuestions();
          document.getElementById('btnScanDup').click();
        });
      });
    });

    document.getElementById('selectAll').addEventListener('change', (e) => {
      state.questions.forEach((q) => {
        if (e.target.checked) state.selectedIds.add(q.id);
        else state.selectedIds.delete(q.id);
      });
      renderQuestionTable();
    });

    document.getElementById('btnNewQ').addEventListener('click', () => openQuestionEditor(null));
    document.getElementById('btnCloseQDialog').addEventListener('click', () => document.getElementById('questionDialog').close());
    document.getElementById('btnCancelQ').addEventListener('click', () => document.getElementById('questionDialog').close());

    document.getElementById('qStemEn').addEventListener('input', updateMathLivePreview);
    document.getElementById('qStemTa').addEventListener('input', updateMathLivePreview);

    document.getElementById('btnQualityCheck')?.addEventListener('click', async () => {
      const payload = {
        question_type: document.getElementById('qType').value,
        subject: document.getElementById('qSubject').value.trim(),
        grade: document.getElementById('qGrade').value.trim(),
        chapter: document.getElementById('qChapter').value.trim(),
        topic: document.getElementById('qTopic').value.trim(),
        cognitive_level: document.getElementById('qCog').value,
        difficulty: document.getElementById('qDiff').value,
        marks: parseFloat(document.getElementById('qMarks').value || '1'),
        expected_time_min: parseFloat(document.getElementById('qTime').value || '2'),
        stem: {
          en: document.getElementById('qStemEn').value.trim(),
          ta: document.getElementById('qStemTa').value.trim()
        },
        correct_answer: {
          en: document.getElementById('qAnsEn').value.trim(),
          ta: document.getElementById('qAnsTa').value.trim()
        },
        options: parseOptionsLines(document.getElementById('qOptionsJson').value)
      };
      const res = await fetch('/api/questions/quality-check', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      const box = document.getElementById('qualityCheckResults');
      box.style.display = 'block';
      if (data.items.length === 0) {
        box.className = 'notice-bar notice-mint';
        box.textContent = 'Quality checks passed with no warnings.';
      } else {
        box.className = data.error_count > 0 ? 'notice-bar notice-warn' : 'notice-bar notice-ice';
        box.innerHTML = data.items
          .map((w) => `<div>• <strong>[${w.severity.toUpperCase()}]</strong> ${escapeHtml(state.lang === 'ta' ? w.message_ta : w.message_en)}</div>`)
          .join('');
      }
    });

    document.getElementById('btnVerifyMath').addEventListener('click', async () => {
      const expr = document.getElementById('qMathExpr').value;
      const ans = document.getElementById('qAnsEn').value;
      const res = await fetch('/api/questions/verify-math', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ math_expression: expr, claimed_answer: ans })
      });
      const data = await res.json();
      const box = document.getElementById('sympyCheckStatus');
      box.style.display = 'block';
      if (data.verified === true) {
        box.className = 'notice-bar notice-mint';
        box.textContent = `SymPy Verified (${data.method}): ${data.computed_result}`;
      } else if (data.verified === false) {
        box.className = 'notice-bar notice-warn';
        box.textContent = `SymPy Discrepancy: ${data.discrepancy}`;
      } else {
        box.className = 'notice-bar notice-ice';
        box.textContent = data.discrepancy || `SymPy output: ${data.computed_result || 'Enter a math expression first.'}`;
      }
    });

    document.getElementById('questionForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const editId = document.getElementById('qEditId').value;
      const payload = {
        question_type: document.getElementById('qType').value,
        subject: document.getElementById('qSubject').value.trim(),
        grade: document.getElementById('qGrade').value.trim(),
        chapter: document.getElementById('qChapter').value.trim(),
        topic: document.getElementById('qTopic').value.trim(),
        cognitive_level: document.getElementById('qCog').value,
        difficulty: document.getElementById('qDiff').value,
        marks: parseFloat(document.getElementById('qMarks').value),
        expected_time_min: parseFloat(document.getElementById('qTime').value),
        stem: {
          en: document.getElementById('qStemEn').value.trim(),
          ta: document.getElementById('qStemTa').value.trim()
        },
        math_expression: document.getElementById('qMathExpr').value.trim(),
        correct_answer: {
          en: document.getElementById('qAnsEn').value.trim(),
          ta: document.getElementById('qAnsTa').value.trim()
        },
        source_type: document.getElementById('qSourceType').value,
        teacher_copyright_confirmed: document.getElementById('qCopyrightOk').checked,
        options: parseOptionsLines(document.getElementById('qOptionsJson').value)
      };

      const url = editId ? `/api/questions/${editId}` : '/api/questions';
      const method = editId ? 'PATCH' : 'POST';
      await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      document.getElementById('questionDialog').close();
      await fetchQuestions();
    });

    const paperDialog = document.getElementById('paperDialog');
    const openPreview = () => {
      const selected = state.questions.filter((q) => state.selectedIds.has(q.id));
      const total = selected.reduce((sum, q) => sum + (Number(q.marks) || 0), 0);
      document.getElementById('paperDialogMeta').textContent = `${selected.length} Questions • ${total} Marks`;
      const body = document.getElementById('paperDialogQuestions');
      if (selected.length === 0) {
        body.innerHTML = '<p class="sec-sub">Select at least one question from the bank to preview.</p>';
      } else {
        body.innerHTML = selected.map((q, i) => `
          <div style="padding:10px 0;border-bottom:1px solid #eeeeee;">
            <div style="display:flex;justify-content:space-between;font-weight:600;margin-bottom:4px;">
              <span>Q${i + 1}. ${escapeHtml(q.stem.en)}</span>
              <span style="white-space:nowrap;margin-left:12px;">[${q.marks}M]</span>
            </div>
            <div style="font-family:'Noto Sans Tamil',sans-serif;font-size:12.5px;color:#444444;" lang="ta">${escapeHtml(q.stem.ta)}</div>
          </div>
        `).join('');
        renderMathIn(body);
      }
      paperDialog.showModal();
    };
    document.getElementById('btnGenerate').addEventListener('click', openPreview);
    document.getElementById('btnPdf').addEventListener('click', async () => {
      const ids = Array.from(state.selectedIds);
      if (ids.length === 0) {
        alert('Select at least one question from the bank first.');
        return;
      }
      const res = await fetch('/api/papers/quick-export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: 'Vinaa Vangi Bilingual Assessment',
          question_ids: ids,
          format: 'pdf',
          layout: 'bilingual_side_by_side',
          user_name: document.getElementById('activeRoleSelect')?.value || 'Exam Cell'
        })
      });
      if (!res.ok) {
        alert('PDF export failed');
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'vinaa-vangi-paper.pdf';
      a.click();
      URL.revokeObjectURL(url);
    });
    document.getElementById('btnClosePaperDialog').addEventListener('click', () => paperDialog.close());

    // Safari fallback for closedby="any"
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      const outside = (ev, d) => {
        const r = d.getBoundingClientRect();
        return ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom;
      };
      let pressed = false;
      paperDialog.addEventListener('pointerdown', (ev) => { pressed = outside(ev, paperDialog); });
      paperDialog.addEventListener('pointerup', (ev) => { if (pressed && outside(ev, paperDialog)) paperDialog.close(); });
    }

    document.getElementById('toggleTimeLock').addEventListener('change', (e) => {
      document.getElementById('lockStatusText').textContent = e.target.checked
        ? 'Encrypted until exam release'
        : 'Unlocked (Immediate release)';
    });
  }

  function openPaperSlotsDialog(paper) {
    const paperDialog = document.getElementById('paperDialog');
    document.getElementById('paperDialogTitle').textContent = paper.title || 'Bilingual Paper Preview';
    document.getElementById('paperDialogMeta').textContent =
      `${paper.slots.length} Questions • ${paper.total_marks} Marks • Set ${paper.set_code || 'A'} • ${paper.status || 'draft'}`;
    document.getElementById('paperDialogLock').textContent = paper.compromised
      ? 'COMPROMISED'
      : (paper.release_at ? `LOCKED UNTIL ${paper.release_at}` : 'UNLOCKED');
    const body = document.getElementById('paperDialogQuestions');
    body.innerHTML = paper.slots.map((s) => `
      <div style="padding:10px 0;border-bottom:1px solid #eeeeee;">
        <div style="display:flex;justify-content:space-between;font-weight:600;margin-bottom:4px;">
          <span>Q${escapeHtml(s.q_number)}. ${escapeHtml(s.question.stem.en)}</span>
          <span style="white-space:nowrap;margin-left:12px;">[${s.question.marks}M]</span>
        </div>
        <div style="font-family:'Noto Sans Tamil',sans-serif;font-size:12.5px;color:#444444;" lang="ta">${escapeHtml(s.question.stem.ta)}</div>
      </div>
    `).join('');
    renderMathIn(body);
    paperDialog.showModal();
  }

  window.VV = {
    escapeHtml,
    renderMathIn,
    getRole: () => document.getElementById('activeRoleSelect')?.value || 'exam_cell',
    refreshBank: fetchQuestions,
    openPaperSlotsDialog
  };

  async function init() {
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js').catch(() => null);
    }
    setupEvents();
    await loadTranslations('en');
    await fetchQuestions();
  }

  document.addEventListener('DOMContentLoaded', init);
})();
