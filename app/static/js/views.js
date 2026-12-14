(function () {
  const { escapeHtml, renderMathIn, getRole, refreshBank, openPaperSlotsDialog } = window.VV || {};
  if (!escapeHtml) return;

  let blueprints = [];
  let lastPreviewItems = [];
  let currentCandidatePaper = null;

  /* ---------------- Paper Generator & ToS Grid ---------------- */
  async function loadBlueprints() {
    const sel = document.getElementById('genBlueprintSelect');
    if (!sel) return;
    const res = await fetch('/api/blueprints');
    const data = await res.json();
    blueprints = data.items || [];
    sel.innerHTML = blueprints
      .map((b) => `<option value="${escapeHtml(b.id)}">${escapeHtml(b.name)} (${b.total_marks}M • ${b.subject})</option>`)
      .join('');
    if (blueprints.length > 0) {
      await loadTosGrid(sel.value);
    }
  }

  async function loadTosGrid(bpId) {
    const panel = document.getElementById('tosGridPanel');
    if (!panel || !bpId) return;
    const res = await fetch(`/api/blueprints/${encodeURIComponent(bpId)}/grid`);
    if (!res.ok) return;
    const grid = await res.json();

    const tag = document.getElementById('activeBlueprintTag');
    if (tag) tag.textContent = grid.blueprint_id.slice(0, 10).toUpperCase();

    const gapsHtml = (grid.coverage_gaps || []).length
      ? `<div class="notice-bar notice-warn" style="margin-top:10px;">
           <strong>Topics needing more approved questions:</strong>
           ${grid.coverage_gaps.map((g) => `${escapeHtml(g.chapter)} (need ${g.needed_marks}m, have ${g.available_marks}m)`).join('; ')}
         </div>`
      : `<div class="notice-bar notice-mint" style="margin-top:10px;">Approved pool ready (${grid.approved_pool_count} questions available for this blueprint).</div>`;

    const rowsHtml = (grid.rows || []).map((r) => `
      <tr>
        <td>${escapeHtml(r.chapter)}</td>
        <td>${r.min_marks}–${r.max_marks}m</td>
        <td>${r.available_count}</td>
        <td>${r.available_marks}m</td>
      </tr>
    `).join('');

    panel.innerHTML = `
      <h2 class="sub-title">Table of Specification Coverage (${escapeHtml(grid.name)})</h2>
      <div class="table-scroll" tabindex="0" role="region" aria-label="Blueprint coverage grid">
        <table class="mini-table">
          <caption class="visually-hidden">Chapter availability vs blueprint requirements</caption>
          <thead>
            <tr><th scope="col">Chapter</th><th scope="col">Target Marks</th><th scope="col">Approved Qs</th><th scope="col">Available Marks</th></tr>
          </thead>
          <tbody>${rowsHtml || '<tr><td colspan="4">No chapter constraints specified.</td></tr>'}</tbody>
        </table>
      </div>
      ${gapsHtml}
    `;
  }

  async function solvePaperFromUi(overrides = {}) {
    const bpId = document.getElementById('genBlueprintSelect')?.value;
    if (!bpId) return;
    const resultPanel = document.getElementById('genResultPanel');
    resultPanel.innerHTML = '<div class="notice-bar notice-ice">Solving Table of Specification constraints with OR-Tools CP-SAT...</div>';

    const payload = {
      blueprint_id: bpId,
      candidate_count: parseInt(document.getElementById('genCandidateCount')?.value || '2', 10),
      base_seed: parseInt(document.getElementById('genSeed')?.value || '42', 10),
      allow_in_review: Boolean(document.getElementById('genAllowReview')?.checked || overrides.allow_in_review),
      ignore_repeat_window: Boolean(document.getElementById('genIgnoreRepeat')?.checked || overrides.ignore_repeat_window),
      relax_internal_choice: Boolean(document.getElementById('genRelaxChoice')?.checked || overrides.relax_internal_choice),
      generated_by: getRole() === 'exam_cell' ? 'exam-1' : getRole()
    };

    const res = await fetch('/api/papers/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    const data = await res.json();

    if (!data.feasible) {
      const conflicts = (data.conflicts || ['No feasible solution found']).map((c) => `<li>${escapeHtml(c)}</li>`).join('');
      const relaxBtns = (data.relaxations || []).map((rel, idx) =>
        `<button type="button" class="btn-mini btn-apply-relax" data-idx="${idx}">${escapeHtml(rel.label)}</button>`
      ).join('');
      resultPanel.innerHTML = `
        <div class="sub-card">
          <div class="notice-bar notice-warn">
            <strong>Blueprint Infeasible — Conflicts Detected:</strong>
            <ul style="margin:6px 0 0 18px;">${conflicts}</ul>
          </div>
          <div class="action-row">${relaxBtns}</div>
        </div>`;
      resultPanel.querySelectorAll('.btn-apply-relax').forEach((btn) => {
        btn.addEventListener('click', () => {
          const rel = data.relaxations[Number(btn.dataset.idx)];
          if (rel?.action === 'allow_in_review') document.getElementById('genAllowReview').checked = true;
          if (rel?.action === 'ignore_repeat_window') document.getElementById('genIgnoreRepeat').checked = true;
          if (rel?.action === 'relax_internal_choice') document.getElementById('genRelaxChoice').checked = true;
          solvePaperFromUi();
        });
      });
      return;
    }

    const candidates = data.candidates || [];
    currentCandidatePaper = candidates[0]?.paper || null;
    renderSolvedCandidates(candidates);
  }

  function renderSolvedCandidates(candidates) {
    const resultPanel = document.getElementById('genResultPanel');
    if (!candidates.length) {
      resultPanel.innerHTML = '';
      return;
    }
    const candTabs = candidates.map((c, i) => `
      <button type="button" class="btn-mini btn-pick-cand" data-cidx="${i}">
        Candidate ${i + 1} (${c.solve_ms}ms • Diff ${Math.round((c.paper.estimated_difficulty_score || 0.5) * 100)}%)
      </button>
    `).join('');

    const paper = currentCandidatePaper || candidates[0].paper;
    const slotsHtml = paper.slots.map((s, idx) => `
      <div class="slot-card">
        <div class="slot-head">
          <span><strong>Q${escapeHtml(s.q_number)}</strong> • Section ${escapeHtml(s.section_code)} • ${s.question.marks}M • ${escapeHtml(s.selection_reason)}</span>
          <button type="button" class="btn-mini btn-swap-slot" data-pid="${escapeHtml(paper.id)}" data-sidx="${idx}">Swap Question</button>
        </div>
        <div style="font-weight:600;margin-bottom:3px;">${escapeHtml(s.question.stem.en)}</div>
        <div style="font-family:'Noto Sans Tamil',sans-serif;font-size:12.5px;color:#444;" lang="ta">${escapeHtml(s.question.stem.ta)}</div>
        <div id="swap-box-${idx}" style="margin-top:6px;"></div>
      </div>
    `).join('');

    resultPanel.innerHTML = `
      <div class="sub-card">
        <div class="paper-card-top">
          <div>
            <h2 class="sub-title">${escapeHtml(paper.title)} (${paper.total_marks} Marks • ${paper.duration_minutes} min)</h2>
            <p class="sec-sub">Saved ID: <strong>${escapeHtml(paper.id)}</strong> • Hard constraints satisfied</p>
          </div>
          <div class="action-row">
            ${candTabs}
            <button type="button" class="btn-mini" id="btnGenParallelSets">Generate Parallel Sets A/B/C</button>
          </div>
        </div>
        <div id="parallelSetsOutput"></div>
        ${slotsHtml}
      </div>`;

    renderMathIn(resultPanel);

    resultPanel.querySelectorAll('.btn-pick-cand').forEach((btn) => {
      btn.addEventListener('click', async () => {
        currentCandidatePaper = candidates[Number(btn.dataset.cidx)].paper;
        await fetch(`/api/papers/${encodeURIComponent(currentCandidatePaper.id)}/save`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(currentCandidatePaper)
        });
        renderSolvedCandidates(candidates);
      });
    });

    resultPanel.querySelectorAll('.btn-swap-slot').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const pid = btn.dataset.pid;
        const sidx = btn.dataset.sidx;
        const box = document.getElementById(`swap-box-${sidx}`);
        box.textContent = 'Finding compliant replacements...';
        const res = await fetch(`/api/papers/${encodeURIComponent(pid)}/swap-suggestions/${sidx}`);
        const data = await res.json();
        const sugs = data.suggestions || [];
        if (!sugs.length) {
          box.textContent = 'No alternate questions available for this slot.';
          return;
        }
        box.innerHTML = sugs.slice(0, 4).map((sq) => `
          <div style="display:flex;justify-content:space-between;gap:8px;padding:4px 0;border-top:1px dashed var(--rule);">
            <span style="font-size:12px;">${escapeHtml(sq.stem.en).slice(0, 110)}</span>
            <button type="button" class="btn-mini btn-do-swap" data-qid="${escapeHtml(sq.id)}">Use</button>
          </div>
        `).join('');
        box.querySelectorAll('.btn-do-swap').forEach((b) => {
          b.addEventListener('click', async () => {
            const swapRes = await fetch(`/api/papers/${encodeURIComponent(pid)}/swap`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ slot_index: Number(sidx), new_question_id: b.dataset.qid })
            });
            const swapped = await swapRes.json();
            currentCandidatePaper = swapped.paper;
            candidates[0].paper = swapped.paper;
            renderSolvedCandidates(candidates);
          });
        });
      });
    });

    document.getElementById('btnGenParallelSets')?.addEventListener('click', async () => {
      const outEl = document.getElementById('parallelSetsOutput');
      outEl.innerHTML = '<div class="notice-bar notice-ice">Generating parallel equivalent forms A, B, C...</div>';
      const res = await fetch(`/api/papers/${encodeURIComponent(paper.id)}/parallel-sets`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ set_codes: ['A', 'B', 'C'], mode: 'distinct_questions', seed: 100 })
      });
      const data = await res.json();
      const comps = (data.comparisons || []).map((c) =>
        `Set ${escapeHtml(c.set_code)}: ${c.total_marks}M • Avg Diff ${c.avg_difficulty} (Δ ${c.difficulty_delta_vs_A})`
      ).join(' | ');
      outEl.innerHTML = `<div class="notice-bar notice-mint"><strong>Parallel Sets Created:</strong> ${comps}</div>`;
    });
  }

  /* ---------------- Saved Papers & Security Actions ---------------- */
  async function loadSavedPapers() {
    const listEl = document.getElementById('papersList');
    if (!listEl) return;
    const res = await fetch('/api/papers');
    const data = await res.json();
    const items = data.items || [];

    // Also keep Item Analysis dropdown synced
    const iaSel = document.getElementById('iaPaperSelect');
    if (iaSel) {
      const cur = iaSel.value;
      iaSel.innerHTML = '<option value="">Standalone CSV (use answer keys below)</option>' +
        items.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.title)} (${escapeHtml(p.id)})</option>`).join('');
      if (cur) iaSel.value = cur;
    }

    if (!items.length) {
      listEl.innerHTML = '<p class="sec-sub">No saved papers yet. Use the Paper Generator tab to generate and save one.</p>';
      return;
    }

    listEl.innerHTML = items.map((p) => `
      <article class="paper-card">
        <div class="paper-card-top">
          <div>
            <h2 class="sub-title" style="margin-bottom:2px;">${escapeHtml(p.title)} <span class="panel-tag">Set ${escapeHtml(p.set_code)}</span></h2>
            <p class="sec-sub">ID: <strong>${escapeHtml(p.id)}</strong> • Status: <span class="status-badge status-${p.compromised ? 'retired' : (p.status === 'approved' ? 'approved' : 'in_review')}">${escapeHtml(p.compromised ? 'compromised' : p.status)}</span> ${p.release_at ? `• Lock: ${escapeHtml(p.release_at)}` : ''}</p>
          </div>
          <div class="action-row">
            <button type="button" class="btn-mini btn-p-preview" data-pid="${escapeHtml(p.id)}">Preview</button>
            <button type="button" class="btn-mini btn-p-export" data-pid="${escapeHtml(p.id)}" data-fmt="pdf">PDF</button>
            <button type="button" class="btn-mini btn-p-export" data-pid="${escapeHtml(p.id)}" data-fmt="docx">DOCX</button>
            <button type="button" class="btn-mini btn-p-export" data-pid="${escapeHtml(p.id)}" data-fmt="answer_key_pdf">Key PDF</button>
            <button type="button" class="btn-mini btn-p-export" data-pid="${escapeHtml(p.id)}" data-fmt="omr_pdf">OMR</button>
            <button type="button" class="btn-mini btn-p-export" data-pid="${escapeHtml(p.id)}" data-fmt="html_quiz">HTML Quiz</button>
            <button type="button" class="btn-mini btn-p-approve" data-pid="${escapeHtml(p.id)}">Approve</button>
            <button type="button" class="btn-mini btn-p-lock" data-pid="${escapeHtml(p.id)}">Time-Lock</button>
            <button type="button" class="btn-mini btn-p-share" data-pid="${escapeHtml(p.id)}">1-Time Link</button>
            <button type="button" class="btn-mini btn-p-compromise" data-pid="${escapeHtml(p.id)}" style="color:var(--status-danger);">Mark Compromised</button>
          </div>
        </div>
        <div id="paper-msg-${escapeHtml(p.id)}"></div>
      </article>
    `).join('');

    listEl.querySelectorAll('.btn-p-preview').forEach((b) => {
      b.addEventListener('click', async () => {
        const res = await fetch(`/api/papers/${encodeURIComponent(b.dataset.pid)}`);
        const d = await res.json();
        if (d.paper) openPaperSlotsDialog(d.paper);
      });
    });

    listEl.querySelectorAll('.btn-p-export').forEach((b) => {
      b.addEventListener('click', () => {
        const layout = document.getElementById('exportLayoutSelect')?.value || 'bilingual_side_by_side';
        const variant = document.getElementById('exportVariantSelect')?.value || 'standard';
        const role = getRole();
        const url = `/api/papers/${encodeURIComponent(b.dataset.pid)}/export?format=${encodeURIComponent(b.dataset.fmt)}&layout=${encodeURIComponent(layout)}&variant=${encodeURIComponent(variant)}&actor_role=${encodeURIComponent(role)}`;
        window.open(url, '_blank', 'noopener');
      });
    });

    listEl.querySelectorAll('.btn-p-approve').forEach((b) => {
      b.addEventListener('click', async () => {
        const role = getRole();
        const actorId = prompt('Approver User ID (two-person approval requires distinct IDs):', role === 'reviewer' ? 'reviewer-1' : 'reviewer-2');
        if (!actorId) return;
        const res = await fetch(`/api/papers/${encodeURIComponent(b.dataset.pid)}/approve`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ actor_id: actorId, actor_name: actorId, actor_role: role === 'author' ? 'reviewer' : role })
        });
        const msgEl = document.getElementById(`paper-msg-${b.dataset.pid}`);
        const d = await res.json();
        if (!res.ok) {
          msgEl.innerHTML = `<div class="notice-bar notice-warn">${escapeHtml(d.detail || 'Approval failed')}</div>`;
          return;
        }
        await loadSavedPapers();
      });
    });

    listEl.querySelectorAll('.btn-p-lock').forEach((b) => {
      b.addEventListener('click', async () => {
        const iso = prompt('Set release ISO timestamp (leave blank to unlock):', new Date(Date.now() + 3600000).toISOString());
        if (iso === null) return;
        await fetch(`/api/papers/${encodeURIComponent(b.dataset.pid)}/time-lock`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ release_at: iso.trim() || null, actor_role: getRole() })
        });
        await loadSavedPapers();
      });
    });

    listEl.querySelectorAll('.btn-p-share').forEach((b) => {
      b.addEventListener('click', async () => {
        const res = await fetch(`/api/papers/${encodeURIComponent(b.dataset.pid)}/share-link`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ actor_role: getRole() })
        });
        const d = await res.json();
        const msgEl = document.getElementById(`paper-msg-${b.dataset.pid}`);
        if (!res.ok) {
          msgEl.innerHTML = `<div class="notice-bar notice-warn">${escapeHtml(d.detail || 'Cannot create link')}</div>`;
          return;
        }
        msgEl.innerHTML = `<div class="notice-bar notice-mint">One-time link: <code>/api/security/share/${escapeHtml(d.token)}</code> (expires ${escapeHtml(d.expires_at)})</div>`;
      });
    });

    listEl.querySelectorAll('.btn-p-compromise').forEach((b) => {
      b.addEventListener('click', async () => {
        if (!confirm('Mark this paper COMPROMISED, freeze its questions, and generate a zero-overlap emergency alternate?')) return;
        const res = await fetch(`/api/papers/${encodeURIComponent(b.dataset.pid)}/compromise`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ actor_role: getRole() })
        });
        const d = await res.json();
        const msgEl = document.getElementById(`paper-msg-${b.dataset.pid}`);
        if (!res.ok) {
          msgEl.innerHTML = `<div class="notice-bar notice-warn">${escapeHtml(d.detail || 'Action denied')}</div>`;
          return;
        }
        await loadSavedPapers();
        const freshMsg = document.getElementById(`paper-msg-${b.dataset.pid}`);
        if (freshMsg) {
          freshMsg.innerHTML = `<div class="notice-bar notice-warn"><strong>Incident Response Executed:</strong><br>${(d.checklist || []).map(escapeHtml).join('<br>')}</div>`;
        }
      });
    });
  }

  /* ---------------- Import / Export ---------------- */
  function setupIO() {
    document.querySelectorAll('.btn-bank-export').forEach((btn) => {
      btn.addEventListener('click', () => {
        window.open(`/api/io/export?format=${encodeURIComponent(btn.dataset.fmt)}`, '_blank', 'noopener');
      });
    });

    document.getElementById('ioImportForm')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const fileInput = document.getElementById('ioImportFile');
      if (!fileInput.files.length) return;
      const fd = new FormData();
      fd.append('format', document.getElementById('ioImportFormat').value);
      fd.append('subject', document.getElementById('ioImportSubject').value);
      fd.append('grade', document.getElementById('ioImportGrade').value);
      fd.append('file', fileInput.files[0]);

      const previewEl = document.getElementById('ioPreviewResult');
      previewEl.innerHTML = '<div class="notice-bar notice-ice">Validating &amp; parsing file safely...</div>';
      const res = await fetch('/api/io/import/preview', { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) {
        previewEl.innerHTML = `<div class="notice-bar notice-warn">${escapeHtml(data.detail || 'Import rejected')}</div>`;
        return;
      }
      lastPreviewItems = data.parsed || [];
      if (!lastPreviewItems.length) {
        previewEl.innerHTML = '<div class="notice-bar notice-warn">No questions detected in the uploaded file.</div>';
        return;
      }
      previewEl.innerHTML = `
        <div class="notice-bar notice-mint">Parsed <strong>${lastPreviewItems.length}</strong> question(s). Review below before committing.</div>
        <div style="max-height:220px;overflow:auto;border:1px solid var(--rule);border-radius:6px;padding:10px;margin-bottom:10px;">
          ${lastPreviewItems.slice(0, 15).map((q, i) => `<div style="padding:4px 0;border-bottom:1px solid var(--rule);font-size:12.5px;"><strong>#${i + 1}</strong> ${escapeHtml(q.stem?.en || '')}</div>`).join('')}
        </div>
        <label class="check-inline" style="margin-bottom:10px;">
          <input type="checkbox" id="ioConfirmCopyright"> I confirm all imported items respect copyright and have teacher authorization.
        </label>
        <div><button type="button" class="btn-pill-black" id="btnCommitImport">Commit ${lastPreviewItems.length} Question(s) to Bank</button></div>
      `;
      document.getElementById('btnCommitImport')?.addEventListener('click', async () => {
        const ok = document.getElementById('ioConfirmCopyright')?.checked;
        const commitRes = await fetch('/api/io/import/commit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ items: lastPreviewItems, copyright_confirmed: Boolean(ok) })
        });
        const cd = await commitRes.json();
        if (!commitRes.ok) {
          alert(cd.detail || 'Commit failed');
          return;
        }
        previewEl.innerHTML = `<div class="notice-bar notice-mint">Successfully imported <strong>${cd.imported_count}</strong> question(s) into the bank.</div>`;
        if (refreshBank) await refreshBank();
      });
    });
  }

  /* ---------------- Item Analysis ---------------- */
  function renderAnalysisReport(report) {
    const panel = document.getElementById('iaReportPanel');
    const ts = report.test_stats || {};
    const rows = (report.items || []).map((it) => `
      <tr>
        <td><strong>${escapeHtml(it.col)}</strong>${it.question_id ? `<br><span class="sec-sub">${escapeHtml(it.question_id)}</span>` : ''}</td>
        <td>${it.difficulty_index_p}</td>
        <td>${it.discrimination_d}</td>
        <td>${it.point_biserial}</td>
        <td>${Math.round((it.omission_rate || 0) * 100)}%</td>
        <td><span class="cog-tag">${escapeHtml(it.derived_difficulty)}</span></td>
        <td>${(it.flags || []).length ? it.flags.map((f) => `<span class="status-badge status-retired">${escapeHtml(f)}</span>`).join(' ') : '<span class="status-badge status-approved">OK</span>'}</td>
      </tr>
    `).join('');

    panel.innerHTML = `
      <div class="sub-card">
        <h2 class="sub-title">${escapeHtml(report.title)} (n = ${report.sample_size} anonymized responses)</h2>
        <div class="stat-grid">
          <div class="bp-stat"><div class="bp-stat-label">Mean Score</div><div class="bp-stat-value">${ts.mean} / ${report.max_total_marks}</div></div>
          <div class="bp-stat"><div class="bp-stat-label">Std Dev</div><div class="bp-stat-value">${ts.std_dev}</div></div>
          <div class="bp-stat"><div class="bp-stat-label">Pass Rate (≥35%)</div><div class="bp-stat-value">${ts.pass_rate_percent}%</div></div>
          <div class="bp-stat"><div class="bp-stat-label">Reliability (KR-20 / α)</div><div class="bp-stat-value">${ts.reliability_alpha_kr20 ?? 'N/A'}</div></div>
        </div>
        <div class="table-scroll" tabindex="0" role="region" aria-label="Per-item psychometric table">
          <table class="mini-table">
            <caption class="visually-hidden">Per-item difficulty, discrimination, and flags</caption>
            <thead>
              <tr>
                <th scope="col">Item</th><th scope="col">Difficulty (p)</th><th scope="col">Discrim (D)</th>
                <th scope="col">Point-Biserial</th><th scope="col">Omission</th><th scope="col">Derived Diff</th><th scope="col">Flags</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </div>`;
  }

  async function loadAnalysisHistory() {
    const histEl = document.getElementById('iaHistoryPanel');
    if (!histEl) return;
    const res = await fetch('/api/analysis/runs');
    const data = await res.json();
    const runs = data.items || [];
    if (!runs.length) {
      histEl.innerHTML = '<h2 class="sub-title">Saved Item Analysis Runs</h2><p class="sec-sub">No post-exam analysis runs stored yet.</p>';
      return;
    }
    histEl.innerHTML = `
      <h2 class="sub-title">Saved Item Analysis Runs (Encrypted, Auto-Expiring per DPDP)</h2>
      <div class="table-scroll" tabindex="0" role="region" aria-label="Saved item analysis runs">
        <table class="mini-table">
          <thead><tr><th scope="col">Run ID</th><th scope="col">Title</th><th scope="col">Sample</th><th scope="col">Expires</th><th scope="col">Actions</th></tr></thead>
          <tbody>
            ${runs.map((r) => `
              <tr>
                <td>${escapeHtml(r.id)}</td>
                <td>${escapeHtml(r.title)}</td>
                <td>${r.sample_size}</td>
                <td>${escapeHtml((r.retention_expires_at || '').slice(0, 10))}</td>
                <td>
                  <button type="button" class="btn-mini btn-ia-view" data-rid="${escapeHtml(r.id)}">View</button>
                  <button type="button" class="btn-mini btn-ia-del" data-rid="${escapeHtml(r.id)}">Delete</button>
                </td>
              </tr>`).join('')}
          </tbody>
        </table>
      </div>`;
    histEl.querySelectorAll('.btn-ia-view').forEach((b) => {
      b.addEventListener('click', async () => {
        const r = await fetch(`/api/analysis/runs/${encodeURIComponent(b.dataset.rid)}`);
        if (r.ok) renderAnalysisReport(await r.json());
      });
    });
    histEl.querySelectorAll('.btn-ia-del').forEach((b) => {
      b.addEventListener('click', async () => {
        await fetch(`/api/analysis/runs/${encodeURIComponent(b.dataset.rid)}?actor_role=${encodeURIComponent(getRole())}`, { method: 'DELETE' });
        await loadAnalysisHistory();
      });
    });
  }

  function setupAnalysis() {
    document.getElementById('btnDownloadSampleCsv')?.addEventListener('click', () => {
      const pid = document.getElementById('iaPaperSelect')?.value;
      const url = pid ? `/api/analysis/sample-csv?paper_id=${encodeURIComponent(pid)}` : '/api/analysis/sample-csv';
      window.open(url, '_blank', 'noopener');
    });

    document.getElementById('btnRunDemoAnalysis')?.addEventListener('click', async () => {
      const pid = document.getElementById('iaPaperSelect')?.value;
      const csvRes = await fetch(pid ? `/api/analysis/sample-csv?paper_id=${encodeURIComponent(pid)}` : '/api/analysis/sample-csv');
      const csvBlob = await csvRes.blob();
      const fd = new FormData();
      fd.append('title', document.getElementById('iaTitle').value);
      if (pid) fd.append('paper_id', pid);
      fd.append('answer_keys_csv', document.getElementById('iaAnswerKeys').value);
      fd.append('actor_role', getRole());
      fd.append('file', new File([csvBlob], 'sample.csv', { type: 'text/csv' }));
      const res = await fetch('/api/analysis/run-csv', { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) {
        alert(data.detail || 'Analysis failed');
        return;
      }
      renderAnalysisReport(data);
      await loadAnalysisHistory();
    });

    document.getElementById('analysisCsvForm')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const f = document.getElementById('iaCsvFile').files[0];
      if (!f) {
        alert('Choose a CSV file first or click "Run Instant Sample Analysis".');
        return;
      }
      const pid = document.getElementById('iaPaperSelect')?.value;
      const fd = new FormData();
      fd.append('title', document.getElementById('iaTitle').value);
      if (pid) fd.append('paper_id', pid);
      fd.append('answer_keys_csv', document.getElementById('iaAnswerKeys').value);
      fd.append('actor_role', getRole());
      fd.append('file', f);
      const res = await fetch('/api/analysis/run-csv', { method: 'POST', body: fd });
      const data = await res.json();
      if (!res.ok) {
        alert(data.detail || 'CSV analysis failed');
        return;
      }
      renderAnalysisReport(data);
      await loadAnalysisHistory();
    });

    document.getElementById('btnPurgeExpiredAnalysis')?.addEventListener('click', async () => {
      const res = await fetch(`/api/analysis/purge-expired?actor_role=${encodeURIComponent(getRole())}`, { method: 'POST' });
      const d = await res.json();
      alert(`Purged ${d.purged_count || 0} expired analysis run(s).`);
      await loadAnalysisHistory();
    });
  }

  /* ---------------- Security, Audit & Eval Harness ---------------- */
  async function loadAuditLog() {
    const panel = document.getElementById('auditLogPanel');
    if (!panel) return;
    const res = await fetch(`/api/security/audit?actor_role=${encodeURIComponent(getRole())}`);
    if (!res.ok) {
      const err = await res.json();
      panel.innerHTML = `<div class="notice-bar notice-warn">${escapeHtml(err.detail || 'Audit log restricted to Exam Cell / Admin roles.')}</div>`;
      return;
    }
    const data = await res.json();
    const chain = data.chain_status || {};
    const alertsHtml = (data.alerts || []).map((a) =>
      `<div class="notice-bar notice-warn"><strong>[${escapeHtml(a.severity).toUpperCase()}]</strong> ${escapeHtml(a.message)}</div>`
    ).join('');
    const rowsHtml = (data.logs || []).slice(0, 40).map((l) => `
      <tr>
        <td>${escapeHtml((l.timestamp || '').replace('T', ' ').slice(0, 19))}</td>
        <td>${escapeHtml(l.user_name)} <span class="sec-sub">(${escapeHtml(l.role)})</span></td>
        <td><strong>${escapeHtml(l.action)}</strong></td>
        <td>${escapeHtml(l.resource_type)}:${escapeHtml(l.resource_id)}</td>
        <td><code>${escapeHtml((l.entry_hash || '').slice(0, 12))}…</code></td>
      </tr>
    `).join('');

    panel.innerHTML = `
      <div class="sub-card">
        <div class="notice-bar ${chain.valid ? 'notice-mint' : 'notice-warn'}">
          Hash-Chained Audit Integrity: <strong>${chain.valid ? 'VERIFIED VALID' : 'BROKEN'}</strong> (${chain.checked_entries || 0} entries checked)
        </div>
        ${alertsHtml}
        <div class="table-scroll" tabindex="0" role="region" aria-label="Audit log entries">
          <table class="mini-table">
            <caption class="visually-hidden">Tamper-evident audit trail</caption>
            <thead><tr><th scope="col">Timestamp (UTC)</th><th scope="col">Actor</th><th scope="col">Action</th><th scope="col">Target</th><th scope="col">Entry Hash</th></tr></thead>
            <tbody>${rowsHtml || '<tr><td colspan="5">No audit entries recorded yet.</td></tr>'}</tbody>
          </table>
        </div>
      </div>`;
  }

  function setupSecurity() {
    document.getElementById('btnRefreshAudit')?.addEventListener('click', loadAuditLog);
    document.getElementById('btnDownloadBackup')?.addEventListener('click', () => {
      window.open(`/api/security/backup?actor_role=${encodeURIComponent(getRole())}`, '_blank', 'noopener');
    });

    document.getElementById('btnRunEval')?.addEventListener('click', async () => {
      const box = document.getElementById('evalHarnessPanel');
      box.style.display = 'block';
      box.innerHTML = '<div class="notice-bar notice-ice">Running offline evaluation harness (bank coverage, solver benchmarks, PDF/DOCX export)...</div>';
      const res = await fetch('/api/eval/run');
      const d = await res.json();
      const bm = d.bank_metrics || {};
      const ex = d.export_smoke_test || {};
      box.innerHTML = `
        <h2 class="sub-title">Offline Evaluation Report (${d.eval_ms} ms) — ${d.all_passed ? 'ALL PASSED' : 'ISSUES FOUND'}</h2>
        <div class="stat-grid">
          <div class="bp-stat"><div class="bp-stat-label">Questions</div><div class="bp-stat-value">${bm.total_questions} (${bm.approved_questions} approved)</div></div>
          <div class="bp-stat"><div class="bp-stat-label">Bilingual Coverage</div><div class="bp-stat-value">${bm.bilingual_coverage_percent}%</div></div>
          <div class="bp-stat"><div class="bp-stat-label">SymPy Verified</div><div class="bp-stat-value">${bm.sympy_verified} / ${bm.sympy_checked}</div></div>
          <div class="bp-stat"><div class="bp-stat-label">Export Smoke</div><div class="bp-stat-value">PDF ${ex.pdf_bytes || 0}B • DOCX ${ex.docx_bytes || 0}B</div></div>
        </div>
      `;
    });

    document.getElementById('watermarkVerifyForm')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const f = document.getElementById('wmVerifyFile').files[0];
      if (!f) return;
      const fd = new FormData();
      fd.append('file', f);
      const res = await fetch('/api/papers/verify-watermark', { method: 'POST', body: fd });
      const d = await res.json();
      const box = document.getElementById('wmVerifyResult');
      if (d.found && d.payload) {
        const p = d.payload;
        box.innerHTML = `<div class="notice-bar ${d.verified ? 'notice-mint' : 'notice-warn'}"><strong>Watermark ${d.verified ? 'Verified' : 'Signature Mismatch'}:</strong> ID <code>${escapeHtml(p.wm_id || p.watermark_id || '')}</code> • User: ${escapeHtml(p.user || p.user_name || p.uid || '')} • Paper: ${escapeHtml(p.paper_id || '')}</div>`;
      } else {
        box.innerHTML = '<div class="notice-bar notice-warn">No embedded Vinaa Vangi traceable watermark found in this PDF.</div>';
      }
    });
  }

  function initViews() {
    document.getElementById('genBlueprintSelect')?.addEventListener('change', (e) => loadTosGrid(e.target.value));
    document.getElementById('btnRefreshToS')?.addEventListener('click', () => loadTosGrid(document.getElementById('genBlueprintSelect')?.value));
    document.getElementById('btnSolvePaper')?.addEventListener('click', () => solvePaperFromUi());
    document.getElementById('btnRefreshPapers')?.addEventListener('click', loadSavedPapers);

    setupIO();
    setupAnalysis();
    setupSecurity();

    window.addEventListener('vv:viewchange', (ev) => {
      const view = ev.detail?.view;
      if (view === 'generator') loadBlueprints();
      if (view === 'papers') loadSavedPapers();
      if (view === 'analysis') {
        loadSavedPapers();
        loadAnalysisHistory();
      }
      if (view === 'security') loadAuditLog();
    });
  }

  document.addEventListener('DOMContentLoaded', initViews);
})();
