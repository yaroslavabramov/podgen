/* Episode workspace: header, stage bar and the non-listening tabs. */

const recorded = e => ['review', 'accepted'].includes(e.stage);
const defaultTab = e => recorded(e) ? 'listen' : e.stage === 'plan' ? 'plan' : e.stage === 'script' ? 'script' : 'progress';

function pipeline(e) {
  const p = e.progress;
  const cur = { production: p, plan: 1, script: 4, attention: 2, stopped: p, review: 6, accepted: 8 }[e.stage];
  const names = [...STAGES.map(s => s.name), 'Listen & fix', 'Accept'];
  const node = i => {
    let st = i < cur ? 'done' : i === cur ? 'cur' : '';
    if (i === cur && e.stage === 'attention') st = 'attn';
    if (i === cur && (e.stage === 'plan' || e.stage === 'script')) st = 'plan-node';
    if (i === cur && (e.stage === 'stopped' || e.paused)) st = 'stopped-node';
    const sub = i === 1 && e.planReview ? '<div class="loop" style="color:var(--muted)">you approve</div>' : i === 4 && e.scriptReview ? '<div class="loop" style="color:var(--muted)">after your OK</div>' : '';
    return `<div class="node ${st}"><div class="bar"></div><div class="nm">${st === 'done' ? '<span class="ck">✓</span>' : ''}${names[i]}</div>${sub}</div>`;
  };
  return `<div class="card pipe">
    <div class="grp" style="grid-column:1/7">Podgen</div><div class="sep"></div><div class="grp" style="grid-column:8/10">You</div>
    ${[0, 1, 2, 3, 4, 5, 6, 7].map(node).join('')}
  </div>`;
}

function renderEpisode(id) {
  const e = epById(id); if (!e) return renderHome();
  const s = showOf(e);
  const tab = UI.tab[id] || defaultTab(e);
  const tabs = [[recorded(e) ? 'listen' : 'progress', recorded(e) ? 'Listen' : 'Progress'], ['plan', 'Plan'], ['script', 'Script'], ['sources', 'Sources'], ['history', 'History']];
  const running = e.stage === 'production';
  const actions = running ? (e.paused ? `<button class="btn white" onclick="resumeEp('${id}')">Resume</button>` : `<button class="btn" onclick="pauseEp('${id}')">Pause</button>`) + `<button class="btn ghost" onclick="stopEp('${id}')">Stop</button>`
    : e.stage === 'stopped' ? `<button class="btn white" onclick="resumeEp('${id}')">Resume</button>`
    : e.stage === 'accepted' ? `<button class="btn" onclick="UI.tab['${id}']='listen';openShare('${id}')">Share</button><button class="btn white" onclick="UI.tab['${id}']='listen';route();document.getElementById('deliver')?.scrollIntoView({behavior:'smooth'})">Download</button>` : '';
  $('#app').innerHTML = `<div class="page">
    <div class="crumbs"><a href="#/show/${s.id}">${esc(s.name)}</a><span>/</span><span>Episode</span></div>
    <div class="ep-head">
      ${coverOf(e)}
      <div style="flex:1;min-width:0">
        <h1>${esc(e.title)}</h1>
        <div class="meta">${chip(statusOf(e))}<span>${e.minutes} min</span><span>·</span><span>${esc(rolesText(epRolesOf(e)))}</span>${e.version ? `<span>·</span><span>Version ${e.version}</span>` : ''}</div>
      </div>
      <div class="row">${actions}</div>
    </div>
    ${pipeline(e)}
    <div class="ep-tabs">${tabs.map(([k, n]) => `<button class="${tab === k ? 'on' : ''}" onclick="UI.tab['${id}']='${k}';route(true)">${n}${(k === 'plan' && e.stage === 'plan') || (k === 'script' && e.stage === 'script') ? '<span class="dot-new"></span>' : ''}</button>`).join('')}</div>
    <div id="tab"></div>
  </div>`;
  ({ progress: tabProgress, listen: tabListen, plan: tabPlan, script: tabScript, sources: tabSources, history: tabHistory })[tab](e);
}

/* ---------- Progress ---------- */
function briefCard(e) {
  return `<div class="card pad">
    <div class="row" style="justify-content:space-between"><h3>Brief</h3><button class="btn sm ghost" onclick="refineBrief('${e.id}')">Refine</button></div>
    <div class="brief-q">${esc(e.question)}</div>
    ${(r => r.reactor ? `<div class="kv"><span>Tells the story</span><span>${esc(r.teller.name)}</span></div><div class="kv"><span>Reacts</span><span>${esc(r.reactor.name)}</span></div>` : `<div class="kv"><span>Host</span><span>${esc(r.teller.name)}</span></div>`)(epRolesOf(e))}
    <div class="kv"><span>Length</span><span>~${e.minutes} min${e.strict ? ' · strict' : ''}</span></div>
    <div class="kv"><span>You approve</span><span>${[e.planReview && 'Plan', e.scriptReview && 'Script'].filter(Boolean).join(' and ') || 'Only the final recording'}</span></div>
    <div class="kv"><span>Sources</span><span>${e.onlyMine ? 'Only your materials' : 'Web' + (e.materials.length ? ` + ${plural(e.materials.length, 'material')}` : '')}</span></div>
    ${e.notes ? e.notes.map(n => `<div class="small" style="margin-top:10px;color:var(--text-2)">✎ ${esc(n)}</div>`).join('') : ''}
  </div>`;
}
function spendCard(e) {
  const [lo, hi] = e.est.replace(/\$/g, '').split('–').map(Number), cap = hi + 3;
  return `<div class="card pad spend">
    <div class="row" style="justify-content:space-between"><h3>Cost so far</h3><b>${money(e.spent)}</b></div>
    <div class="track"><i style="width:${Math.min(100, e.spent / cap * 100)}%"></i><b style="left:${hi / cap * 100}%"></b></div>
    <div class="small muted">Estimate ${e.est} · capped at $${cap}. Podgen asks before going over.</div>
  </div>`;
}
function feedCard(e) {
  return `<div class="card pad"><h3 style="margin-bottom:18px">Activity</h3>
    <ul class="feed">${e.history.slice(0, 7).map(([t, , who, x]) => `<li><span class="when"><b>${esc(who)}</b>${esc(t)}</span>${esc(x)}</li>`).join('')}</ul></div>`;
}

function tabProgress(e) {
  let main;
  if (e.stage === 'attention') main = decisionCard(e);
  else if (e.stage === 'plan') main = `<div class="card hero attention" style="border-color:rgba(255,61,122,.3);background:linear-gradient(180deg,rgba(255,61,122,.08),var(--s1) 60%)">
      ${chip(['accent', 'Waiting for you'])}
      <div class="hero-title">The plan is ready</div>
      <p>Research is done and the editor has checked the plan. Writing starts when you approve it.</p>
      <button class="btn grad lg" style="margin-top:20px" onclick="UI.tab['${e.id}']='plan';route(true)">Review the plan</button></div>`;
  else if (e.stage === 'script') main = `<div class="card hero attention" style="border-color:rgba(255,61,122,.3);background:linear-gradient(180deg,rgba(255,61,122,.08),var(--s1) 60%)">
      ${chip(['accent', 'Waiting for you'])}
      <div class="hero-title">The script is ready</div>
      <p>It’s written and every claim is checked against the sources. Read it, change anything you like, then approve. Recording starts after that.</p>
      <button class="btn grad lg" style="margin-top:20px" onclick="UI.tab['${e.id}']='script';route(true)">Review the script</button></div>`;
  else if (e.stage === 'stopped') main = `<div class="card hero stopped">
      ${chip(['', 'Stopped'])}
      <div class="hero-title">Stopped on ${esc(e.updated)}</div>
      <p>Finished work is kept: ${STAGES.slice(0, e.progress).map(s => s.name.toLowerCase()).join(', ') || 'nothing yet'}. Spent ${money(e.spent)}. Resume to continue from there, without paying for it again.</p>
      <button class="btn white lg" style="margin-top:20px" onclick="resumeEp('${e.id}')">Resume</button></div>`;
  else {
    const now = NOW[e.progress];
    const bar = now.bar ? `<div class="progress"><i style="width:${now.bar[0] / now.bar[3] * 100}%;background:var(--ok)"></i><i style="width:${now.bar[1] / now.bar[3] * 100}%;background:var(--warn);opacity:.7"></i><i style="width:${now.bar[2] / now.bar[3] * 100}%;background:var(--info)"></i></div>` : '';
    main = `<div class="card hero">
      ${e.paused ? chip(['', 'Paused']) : chip(['live info', 'Now'])}
      <div class="hero-title">${e.paused ? 'Paused before the next step' : now.title}</div>
      <p>${e.paused ? 'Nothing is running and nothing is being charged. Finished work is kept.' : now.text}</p>
      ${e.paused ? `<button class="btn white" style="margin-top:18px" onclick="resumeEp('${e.id}')">Resume</button>` : `<div class="stats">${now.stats.map(([v, k]) => `<div class="stat"><b>${v}</b><span>${k}</span></div>`).join('')}</div>${bar}`}
      <div class="small muted" style="margin-top:18px">You can leave this page. Podgen keeps working and lets you know when it needs you.</div>
    </div>`;
  }
  $('#tab').innerHTML = `<div class="cols"><div class="stack">${main}${feedCard(e)}</div><div class="stack sticky">${briefCard(e)}${spendCard(e)}</div></div>`;
}

function decisionCard(e) {
  const need = e.minutes === 30 ? 38 : 56, target = e.minutes;
  return `<div class="card hero attention">
    <div class="row" style="gap:14px"><div class="icon">!</div><span class="label" style="color:var(--warn)">Production is waiting for you</span></div>
    <div class="hero-title">The story doesn’t fit ${target} minutes</div>
    <p>The brief asks for a strict length. The checked material needs about <b style="color:var(--text)">${need} minutes</b> to answer the question without skipping steps. Podgen won’t pad, cut mid-argument or speed up the voice, so it stopped. Research and plan are saved.</p>
    <div class="options">
      <div class="option"><div class="grow"><b>Allow ${need} minutes</b><div class="small muted">Keep the full story · about $2 more</div></div><button class="btn white" onclick="decide('${e.id}','Allowed ${need} minutes')">Allow</button></div>
      <div class="option"><div class="grow"><b>Narrow the question</b><div class="small muted">Focus on New York and Felixstowe, drop Rotterdam · fits ~${target} min</div></div><button class="btn" onclick="decide('${e.id}','Narrowed the question')">Narrow</button></div>
      <div class="option"><div class="grow"><b>Change the brief yourself</b><div class="small muted">Rewrite the question or pick another length</div></div><button class="btn ghost" onclick="refineBrief('${e.id}')">Edit brief</button></div>
    </div>
  </div>`;
}
function decide(id, what) { const e = epById(id); log(e, 'You', what, 'you'); e.stage = 'production'; e.progress = 2; e.auto = true; save(); toast(what + '. Continuing.'); route(true); }

function refineBrief(id) {
  const e = epById(id);
  modal(`<h2>Refine the brief</h2>
    <div class="quote">${esc(e.question)}</div>
    <span class="label" style="display:block;margin:16px 0 8px">Note for the editor</span>
    <textarea id="briefNote" placeholder="e.g. Spend less time on Young and more on how Champollion used Coptic"></textarea>
    <p class="small" style="margin-top:12px">${recorded(e) ? 'The episode is already recorded. This starts a new version; the current one stays available.' : 'Applies from the next step. If it changes the plan, the affected steps are redone.'}</p>
    <div class="foot"><button class="btn" onclick="closeModal()">Cancel</button><button class="btn white" onclick="saveBriefNote('${id}')">Send to editor</button></div>`);
}
function saveBriefNote(id) {
  const e = epById(id), v = $('#briefNote').value.trim(); if (!v) return;
  (e.notes = e.notes || []).push(v); log(e, 'You', `Note for the editor: “${v}”`, 'you');
  if (e.stage === 'attention') { e.stage = 'production'; e.progress = 1; e.auto = true; }
  closeModal(); save(); toast('Sent to the editor'); route(true);
}
function pauseEp(id) {
  const e = epById(id);
  modal(`<h2>Pause production?</h2>
    <p>Podgen finishes nothing new and charges nothing while paused. Work already done is kept: ${STAGES.slice(0, e.progress).map(s => s.name.toLowerCase()).join(', ') || 'none yet'}.</p>
    <div class="kv"><span>Spent so far</span><span>${money(e.spent)}</span></div>
    <div class="foot"><button class="btn" onclick="closeModal()">Keep going</button><button class="btn white" onclick="closeModal();const e=epById('${id}');e.paused=true;log(e,'You','Paused production','you');save();route(true)">Pause</button></div>`);
}
function stopEp(id) {
  const e = epById(id);
  modal(`<h2>Stop this episode?</h2>
    <p>The step in progress is cancelled. Everything finished so far is kept, and you can resume later without paying for it again.</p>
    <div class="kv"><span>Spent so far</span><span>${money(e.spent)}</span></div>
    <div class="kv"><span>Charged after stopping</span><span>Nothing</span></div>
    <div class="foot"><button class="btn" onclick="closeModal()">Keep going</button><button class="btn grad" onclick="closeModal();const e=epById('${id}');e.stage='stopped';e.paused=false;e.updated='today';log(e,'You','Stopped production','you');save();route(true)">Stop</button></div>`);
}
function resumeEp(id) { const e = epById(id); e.paused = false; e.auto = true; if (e.stage === 'stopped') e.stage = 'production'; log(e, 'You', 'Resumed', 'you'); save(); toast('Resumed'); route(true); }

/* ---------- Plan ---------- */
function tabPlan(e) {
  if (e.stage === 'production' && e.progress < 1 || (e.stage === 'stopped' && e.progress < 2 && !e.planApproved && e.progress < 1)) {
    $('#tab').innerHTML = `<div class="card empty">The plan appears here after research.</div>`; return;
  }
  const plan = PLANS[e.id] || PLANS.default, total = plan.acts.reduce((a, x) => a + x[2], 0);
  const badge = e.stage === 'plan' ? chip(['accent', e.planNote ? 'Revised after your note' : 'Waiting for your approval']) : e.planApproved && e.planReview ? chip(['ok', 'Approved by you']) : chip(['ok', 'Approved by the editor']);
  $('#tab').innerHTML = `<div class="cols"><div>
    <div class="card pad">
      <div class="row" style="justify-content:space-between"><span class="label">Central question</span>${badge}</div>
      <div class="plan-q">${esc(plan.question)}</div>
      <div class="divider"></div>
      ${plan.acts.map(([t, n, m], i) => `<div class="act-row"><span class="num">${String(i + 1).padStart(2, '0')}</span><div><b>${esc(t)}</b><p>${esc(n)}</p></div><span class="small muted">~${m} min</span></div>`).join('')}
      <div class="divider"></div>
      <span class="label">Where it lands</span>
      <p style="margin:8px 0 0;color:var(--text-2)">${esc(plan.ending)}</p>
    </div>
    ${e.stage === 'plan' ? `<div class="approve-bar"><div class="grow"><b>Happy with this plan?</b><div class="small muted">Writing, fact-checking and recording follow. About ${e.est} in total.</div></div>
      <button class="btn" onclick="askPlanChanges('${e.id}')">Ask for changes</button><button class="btn grad" onclick="approvePlan(epById('${e.id}'));epById('${e.id}').auto=true;save();UI.tab['${e.id}']='progress';toast('Approved. Writing has started.');route(true)">Approve and start writing</button></div>` : ''}
  </div>
  <div class="stack sticky">
    <div class="card pad"><h3>Plan at a glance</h3>
      <div class="kv" style="margin-top:10px"><span>Acts</span><span>${plan.acts.length}</span></div>
      <div class="kv"><span>Planned length</span><span>~${total} min</span></div>
      <div class="kv"><span>Hosts</span><span>${esc(rolesText(epRolesOf(e)))}</span></div>
    </div>
    ${e.planNote ? `<div class="card pad"><h3>Your note</h3><p class="small" style="margin:8px 0 0;color:var(--text-2)">${esc(e.planNote)}</p></div>` : ''}
  </div></div>`;
}
function askPlanChanges(id) {
  modal(`<h2>What should change?</h2>
    <p class="small">The planner revises the plan and the editor checks it again. Nothing is written until you approve.</p>
    <textarea id="planNote" placeholder="e.g. Start with Bletchley Park instead of the operator, and give the Polish part more room"></textarea>
    <div class="foot"><button class="btn" onclick="closeModal()">Cancel</button><button class="btn white" onclick="sendPlanNote('${id}')">Send</button></div>`);
}
function sendPlanNote(id) {
  const e = epById(id), v = $('#planNote').value.trim(); if (!v) return;
  closeModal(); e.planNote = v; log(e, 'You', `Asked for plan changes: “${v}”`, 'you'); save();
  toast('Revising the plan…');
  setTimeout(() => { log(e, 'Plan', 'Plan revised after your note and checked by the editor'); e.spent = +(e.spent + 0.2).toFixed(2); save(); toast('Revised plan is ready', id); softRender(); }, 2200);
}

/* ---------- Script ---------- */
function lineText(e, i) { return e.lineEdits[i] ?? TRANSCRIPT[i].text; }
function tabScript(e) {
  const ready = recorded(e) || e.stage === 'script' || (e.stage !== 'plan' && e.progress >= 3);
  if (!ready) { $('#tab').innerHTML = `<div class="card empty">The script appears here once the first draft is written.</div>`; return; }
  const approving = e.stage === 'script', checking = e.stage === 'production' && e.progress === 3;
  const edits = Object.keys(e.lineEdits).length, notes = Object.keys(e.lineNotes || {}).length;
  let last = -1;
  const body = TRANSCRIPT.map((l, i) => {
    const ch = chapterAt(l.t), head = ch !== last ? `<div class="ch-h">${String(ch + 1).padStart(2, '0')} · ${CHAPTERS[ch].title}</div>` : ''; last = ch;
    const cls = e.lineEdits[i] != null ? 'edited' : l.refs ? (checking && i > 6 ? 'chk' : 'ok') : '';
    const note = (e.lineNotes || {})[i];
    if (approving && UI.editLine === i) return `${head}<div class="sline"><span class="who">${l.who}</span><div>
      <textarea class="input line-edit" id="lineEdit">${esc(lineText(e, i))}</textarea>
      <div class="row" style="gap:8px;margin-top:8px"><button class="btn sm white" onclick="saveLine('${e.id}',${i})">Save</button><button class="btn sm ghost" onclick="UI.editLine=null;route(true)">Cancel</button>${e.lineEdits[i] != null ? `<button class="btn sm ghost" style="margin-left:auto" onclick="revertLine('${e.id}',${i})">Restore original</button>` : ''}</div></div></div>`;
    if (approving && UI.noteLine === i) return `${head}<div class="sline"><span class="who">${l.who}</span><div>
      <p class="${cls}">${esc(lineText(e, i))}</p>
      <input class="input" id="lineNote" style="margin-top:8px" placeholder="Note for the writer, e.g. Too long, split it" value="${attr(note || '')}" onkeydown="if(event.key==='Enter')saveNote('${e.id}',${i})">
      <div class="row" style="gap:8px;margin-top:8px"><button class="btn sm white" onclick="saveNote('${e.id}',${i})">Add note</button><button class="btn sm ghost" onclick="UI.noteLine=null;route(true)">Cancel</button></div></div></div>`;
    return `${head}<div class="sline ${approving ? 'editable' : ''}"><span class="who">${l.who}</span><div>
      <p class="${cls}">${esc(lineText(e, i))}${(l.refs || []).map(r => `<sup class="ref" onclick="showSource(${r})">${r}</sup>`).join('')}
        ${approving ? `<span class="line-acts"><button class="btn sm" onclick="UI.editLine=${i};UI.noteLine=null;route(true)">Edit</button><button class="btn sm ghost" onclick="UI.noteLine=${i};UI.editLine=null;route(true)">Note</button></span>` : ''}</p>
      ${e.lineEdits[i] != null && approving ? '<div class="line-tag">Changed by you · checked again before recording</div>' : ''}
      ${note ? `<div class="line-note">✎ ${esc(note)} <button class="link-btn" onclick="delete epById('${e.id}').lineNotes[${i}];save();route(true)">remove</button></div>` : ''}
    </div></div>`;
  }).join('');
  const side = approving ? `<div class="card pad">
      <h3>Approve the script</h3>
      <p class="small muted" style="margin:6px 0 14px">Hover a line to edit it yourself or leave a note for the writer. Recording starts after you approve.</p>
      <div class="kv"><span>Lines you changed</span><span>${edits}</span></div>
      <div class="kv"><span>Notes for the writer</span><span>${notes}</span></div>
      <div class="kv"><span>Estimated length</span><span>~29 min</span></div>
      ${e.scriptRevised ? `<div class="note ok" style="margin-top:12px">Revised after your notes and checked again.</div>` : ''}
    </div>` : `<div class="card pad">
      <h3>Reading the script</h3>
      <div class="legend" style="flex-direction:column;gap:8px;margin-top:12px"><span class="l1">Fact checked against a source</span>${checking ? '<span class="l2">Being checked now</span>' : ''}<span style="color:var(--info)">▍ Changed by you</span></div>
      <p class="small muted" style="margin-top:14px">Numbers link to the source behind a line.${recorded(e) ? ' To change a line, open Listen and click Fix on it.' : ''}</p>
    </div>`;
  $('#tab').innerHTML = `<div class="cols"><div>
      <div class="card pad">${body}</div>
      ${approving ? `<div class="approve-bar"><div class="grow"><b>${notes ? `${plural(notes, 'note')} for the writer` : edits ? `Approve with ${plural(edits, 'change')}?` : 'Happy with the script?'}</b>
        <div class="small muted">${notes ? 'The writer revises those lines, fact-check runs again, then it comes back to you.' : edits ? 'Your changes are fact-checked first, then recording starts.' : 'Recording starts next. About $1.60 of the estimate is recording.'}</div></div>
        ${notes ? `<button class="btn grad" onclick="sendScriptNotes('${e.id}')">Send notes to the writer</button>` : `<button class="btn grad" onclick="approveScriptNow('${e.id}')">Approve and record</button>`}</div>` : ''}
    </div>
    <div class="stack sticky">${side}</div></div>`;
  const ta = $('#lineEdit') || $('#lineNote'); if (ta) { ta.focus(); ta.setSelectionRange?.(ta.value.length, ta.value.length); }
}
function saveLine(id, i) {
  const e = epById(id), v = $('#lineEdit').value.trim();
  if (v && v !== TRANSCRIPT[i].text) e.lineEdits[i] = v; else delete e.lineEdits[i];
  UI.editLine = null; save(); route(true);
}
function revertLine(id, i) { delete epById(id).lineEdits[i]; UI.editLine = null; save(); route(true); }
function saveNote(id, i) {
  const e = epById(id), v = $('#lineNote').value.trim();
  e.lineNotes = e.lineNotes || {}; if (v) e.lineNotes[i] = v; else delete e.lineNotes[i];
  UI.noteLine = null; save(); route(true);
}
function sendScriptNotes(id) {
  const e = epById(id), n = Object.keys(e.lineNotes).length;
  log(e, 'You', `Sent ${plural(n, 'note')} on the script`, 'you'); save();
  toast('The writer is revising those lines…');
  setTimeout(() => {
    Object.keys(e.lineNotes).forEach(i => { e.lineEdits[i] = lineText(e, +i).replace(/\.$/, '') + ', as the sources put it.'; });
    e.lineNotes = {}; e.scriptRevised = true; e.spent = +(e.spent + 0.15).toFixed(2);
    log(e, 'Script', `Revised ${plural(n, 'line')} after your notes; fact-check passed`); save();
    toast('Revised script is ready', id); softRender();
  }, 2200);
}
function approveScriptNow(id) {
  const e = epById(id), edits = Object.keys(e.lineEdits).length;
  if (edits) { toast(`Checking ${plural(edits, 'changed line')}…`); setTimeout(() => { approveScript(e); e.auto = true; save(); UI.tab[id] = 'progress'; toast('Checked. Recording has started.'); route(true); }, 1400); }
  else { approveScript(e); e.auto = true; save(); UI.tab[id] = 'progress'; toast('Approved. Recording has started.'); route(true); }
}

/* ---------- Sources ---------- */
const ISSUES = [
  { id: 'paywall', ic: '✕', col: '#ff8a8a', bg: 'rgba(255,90,90,.14)', title: 'Couldn’t open a source', text: 'jstor.org/stable/3855204 is behind a paywall. The claims it would support are covered by other sources.', acts: [['Upload a copy', 'Uploaded. Podgen will read it and update affected parts.'], ['Ignore', 'Ignored']] },
  { id: 'partial', ic: '◐', col: 'var(--warn)', bg: 'var(--warn-bg)', title: 'Read partially', text: 'Parkinson, Cracking Codes: pages 1–120 of 210. That covers every claim used in the script.', acts: [['Read the rest · $0.20', 'Reading the remaining pages…'], ['It’s enough', 'Marked as enough']] },
  { id: 'disagree', ic: '⇄', col: 'var(--info)', bg: 'var(--info-bg)', title: 'Sources disagree', text: 'How much Champollion owed to Young. Parkinson and Robinson differ; the script gives both views and says it’s disputed.', acts: [['Read the line', null]] },
];
function tabSources(e) {
  const early = e.stage !== 'accepted' && e.stage !== 'review' && e.progress < 1;
  const mats = e.materials;
  const resolved = e.resolved || {};
  $('#tab').innerHTML = `<div class="cols"><div class="stack">
    <div class="src-stat">
      <div><b>${early ? 14 : 38}</b><span>sources read</span></div>
      <div><b>${early ? '—' : SOURCES.length}</b><span>cited on air</span></div>
      <div><b>${mats.length}</b><span>your materials</span></div>
      <div><b>${early ? '—' : ISSUES.filter(i => !resolved[i.id]).length}</b><span>need a look</span></div>
    </div>
    ${early ? '' : `<div class="card pad"><h2>Worth knowing</h2>
      ${ISSUES.filter(i => !resolved[i.id]).map(i => `<div class="issue"><span class="ic" style="color:${i.col};background:${i.bg}">${i.ic}</span><div class="grow"><b>${i.title}</b><div class="small muted">${i.text}</div></div>
        ${i.acts.map(([label, msg], k) => `<button class="btn sm ${k ? 'ghost' : ''}" onclick="${msg ? `resolveIssue('${e.id}','${i.id}','${msg.replace(/'/g, "\\'")}')` : `UI.tab['${e.id}']='script';route(true)`}">${label}</button>`).join('')}</div>`).join('') || '<div class="small muted">Nothing needs your attention.</div>'}
    </div>`}
    <div class="card pad"><h2>${early ? 'Being read' : 'Cited on air'}</h2>
      ${SOURCES.filter(s => !early || s.mine).map(s => `<div class="src"><span class="num">${s.n}</span><div><b>${esc(s.title)}</b><div class="small muted">${esc(s.by)} · ${s.kind}</div>
        ${early ? '' : `<ul class="claims-list">${s.claims.map(c => `<li>${esc(c)}</li>`).join('')}</ul>`}</div>
        <span class="small" style="color:${s.read === 'full' ? 'var(--ok)' : 'var(--warn)'};white-space:nowrap">${s.read === 'full' ? 'Read in full' : 'Partly read'}</span></div>`).join('')}
      <div class="small muted" style="padding-top:12px">${early ? 'Research is in progress.' : '+ 33 sources read but not cited on air'}</div>
    </div>
  </div>
  <div class="stack sticky"><div class="card pad">
    <div class="row" style="justify-content:space-between"><h3>Your materials</h3><button class="btn sm" onclick="addMaterial('${e.id}')">Add</button></div>
    ${mats.length ? mats.map(m => `<div class="mat"><span>${m.link ? '🔗' : '📄'}</span><span class="grow">${esc(m.name)}</span>${m.must ? '<span class="pin on">★ Must use</span>' : ''}</div><div class="small" style="color:var(--ok);margin:4px 0 0 4px">${early ? 'Reading…' : m.added ? 'Reading…' : 'Read in full · used in 3 claims'}</div>`).join('') : '<p class="small muted" style="margin:10px 0 0">None. Podgen searched the web.</p>'}
    <p class="small muted" style="margin-top:14px">${e.onlyMine ? 'Only your materials are used.' : 'Podgen also searches the web.'}</p>
  </div></div></div>`;
}
function resolveIssue(epId, issue, msg) { const e = epById(epId); (e.resolved = e.resolved || {})[issue] = true; log(e, 'You', msg); save(); toast(msg); route(true); }
function addMaterial(id) {
  const e = epById(id);
  modal(`<h2>Add material</h2>
    <div class="linkrow"><input class="input" id="matIn" placeholder="Paste a link or a file name"><button class="btn" onclick="$('#matIn').value='New source.pdf'">Upload</button></div>
    <label class="check"><input type="checkbox" id="matMust"><span>The episode must use this</span></label>
    <label class="check"><input type="checkbox" id="matRights"><span>I have the right to use this material</span></label>
    <p class="small" style="margin-top:14px">${recorded(e) ? 'The episode is recorded. Podgen reads it and, if it changes anything, prepares a new version for you to listen to.' : 'Podgen reads it and updates the parts it affects.'}</p>
    <div class="foot"><button class="btn" onclick="closeModal()">Cancel</button><button class="btn white" onclick="saveMaterial('${id}')">Add</button></div>`);
}
function saveMaterial(id) {
  const v = $('#matIn').value.trim(); if (!v) return;
  if (!$('#matRights').checked) { toast('Confirm you have the right to use it'); return; }
  const e = epById(id); e.materials.push({ name: v, link: !/\.\w{2,4}$/.test(v), must: $('#matMust').checked, added: true });
  log(e, 'You', `Added material: ${v}`, 'you'); closeModal(); save(); route(true);
}

/* ---------- History ---------- */
function tabHistory(e) {
  $('#tab').innerHTML = `<div class="cols"><div class="card pad">
    <ul class="hist">${e.history.map(([t, k, who, x]) => `<li class="${k}"><time>${esc(t)}</time><span class="d"><i></i></span><div><span class="who">${esc(who)}</span>${esc(x)}</div></li>`).join('')}</ul>
  </div>
  <div class="stack sticky"><div class="card pad"><h3>What’s recorded here</h3>
    <p class="small muted" style="margin:8px 0 0">Every decision, yours and Podgen’s, and every version of the recording. <span style="color:var(--a2)">●</span> you · <span style="color:var(--ok)">●</span> new version.</p>
  </div></div></div>`;
}

function showSource(n) {
  const s = SOURCES.find(x => x.n === n);
  modal(`${chip(['info', 'Source ' + n])}<h2 style="margin-top:12px;font-size:20px;line-height:1.3">${esc(s.title)}</h2><div class="muted" style="margin-top:4px">${esc(s.by)}</div>
    <div class="divider"></div>
    <span class="label">Supporting passage</span>
    <blockquote class="q" style="margin-top:10px">“…the decipherment proceeded not from the Greek alone but from the recognition that the hieroglyphic script combined phonetic and semantic signs…”</blockquote>
    <div class="small muted" style="margin-top:10px">p. 34 · saved copy from Nov 14, 2026 · supports ${plural(s.claims.length, 'claim')} in this episode</div>
    <div class="foot"><button class="btn" onclick="closeModal()">Close</button><button class="btn white">Open saved copy</button></div>`);
}
