/* New episode. Show-level settings are inherited; the brief is per episode. */

const EST = { 15: [2, 4], 30: [4, 7], 45: [6, 10], 60: [8, 13] };

function openComposer() {
  const q = new URLSearchParams(location.hash.split('?')[1] || '');
  if (!UI.nf || UI.draft || q.get('show')) {
    const d = UI.draft || {}, showId = d.show || q.get('show') || (UI.nf && UI.nf.show) || DB.shows[0].id;
    const s = showById(showId);
    UI.nf = { show: showId, teller: d.teller || s.teller, scriptReview: d.scriptReview ?? s.approve.script, topic: d.topic || '', materials: d.materials || [], onlyMine: false, rights: false, minutes: d.minutes || s.minutes, planReview: d.planReview ?? s.approve.plan, strict: s.strict, more: false, timeframe: 'today', audienceNote: '' };
    UI.draft = null;
    if (q.get('show')) history.replaceState(null, '', '#/new');
  }
  renderComposer();
}
function nfShow(id) { const s = showById(id); Object.assign(UI.nf, { show: id, minutes: s.minutes, strict: s.strict, teller: s.teller, planReview: s.approve.plan, scriptReview: s.approve.script }); renderComposer(); }
function addFile() { UI.nf.materials.push({ name: ['Archive notes — interviews.pdf', 'Lecture slides.pdf', 'Field recording transcript.docx'][UI.nf.materials.length % 3], must: false }); renderComposer(); }
function addLink() { const v = $('#linkIn').value.trim(); if (!v) return; UI.nf.materials.push({ name: v, link: true, must: false }); renderComposer(); }

function renderComposer() {
  const f = UI.nf, s = showById(f.show);
  const [lo, hi] = EST[f.minutes], limit = hi + 3;
  const hasFiles = f.materials.some(m => !m.link);
  const canStart = f.topic.trim() && (!hasFiles || f.rights) && (!f.onlyMine || f.materials.length);
  const examples = ['Why did the Library of Alexandria really decline?', 'How was the longitude problem solved?', 'Who actually cracked the Maya script?'];
  $('#app').innerHTML = `<div class="page"><div class="composer">
    <div class="show-pick">${DB.shows.map(x => `<button class="${x.id === f.show ? 'on' : ''}" onclick="nfShow('${x.id}')">${coverOf(x)}${esc(x.name)}</button>`).join('')}</div>
    <h1>What should the episode answer?</h1>
    <div class="sub">One clear question works best. Podgen researches, writes, fact-checks and records it.</div>
    <div class="ask">
      <textarea id="topic" placeholder="How did scholars crack Egyptian hieroglyphs, and why did it take so long?" oninput="UI.nf.topic=this.value;syncStart()">${esc(f.topic)}</textarea>
    </div>
    <div class="examples">${examples.map(x => `<button class="example" onclick="UI.nf.topic='${x.replace(/'/g, "\\'")}';renderComposer()">${x}</button>`).join('')}</div>

    ${s.hosts.length > 1 ? (() => { const r = rolesFor(s, f.teller); return `<div class="card form-card" style="margin-top:22px">
      <div class="row" style="justify-content:space-between"><h2 style="margin:0">Who tells the story?</h2><span class="small muted">${esc(s.name)} usually: ${esc(rolesFor(s).teller.name)}</span></div>
      <p class="lead" style="margin-top:4px">The storyteller has done the reading. The other host hears it for the first time and reacts like a listener.</p>
      <div class="roles">${s.hosts.map(h => { const on = h === r.teller; return `<button class="role ${on ? 'on' : ''}" onclick="UI.nf.teller='${h.voice}';renderComposer()">
        ${vface(h.voice, 44)}<div class="grow"><b>${esc(h.name)}</b><div class="small muted">${esc(h.role)}</div></div>
        <span class="chip ${on ? 'accent' : ''}">${on ? 'Tells the story' : 'Reacts'}</span></button>`; }).join('')}</div>
      <div class="small muted" style="margin-top:12px">${s.style} style · ${s.lang} · <a href="#/show/${s.id}/settings" style="text-decoration:underline">Show settings</a></div>
    </div>`; })() : `<div class="from-show"><div class="cover" style="width:34px;height:34px;font-size:15px;border-radius:9px;${coverStyle(s.color)}"><span>${esc(s.glyph)}</span></div>
      <div class="grow"><b>${esc(s.name)}</b> · ${esc(s.hosts[0].name)} tells the story · ${s.style} · ${s.lang}</div>
      <a class="small muted" href="#/show/${s.id}/settings" style="text-decoration:underline">Show settings</a></div>`}

    <div class="card form-card" style="margin-top:14px">
      <div class="row" style="justify-content:space-between"><h2 style="margin:0">Materials</h2><span class="small muted">Optional</span></div>
      <p class="lead" style="margin-top:4px">Books, papers, notes or links Podgen should read first. Mark the ones the episode must use.</p>
      <div class="row" style="gap:8px"><button class="attach" onclick="addFile()">＋ Upload files</button></div>
      <div class="linkrow"><input class="input" id="linkIn" placeholder="Paste a link" onkeydown="if(event.key==='Enter')addLink()"><button class="btn" onclick="addLink()">Add link</button></div>
      ${f.materials.map((m, i) => `<div class="mat"><span>${m.link ? '🔗' : '📄'}</span><span class="grow">${esc(m.name)}</span>
        <button class="pin ${m.must ? 'on' : ''}" onclick="UI.nf.materials[${i}].must=!UI.nf.materials[${i}].must;renderComposer()">${m.must ? '★ Must use' : '☆ Must use'}</button>
        <span class="x" onclick="UI.nf.materials.splice(${i},1);renderComposer()">✕</span></div>`).join('')}
      <label class="toggle" style="margin-top:16px"><input type="checkbox" ${f.onlyMine ? 'checked' : ''} onchange="UI.nf.onlyMine=this.checked;renderComposer()"><span class="sw"></span>Use only my materials, don’t search the web</label>
      ${f.onlyMine && !f.materials.length ? '<div class="small" style="color:var(--warn);margin-top:8px">Add at least one material, or allow web search.</div>' : ''}
      ${hasFiles ? `<label class="check"><input type="checkbox" ${f.rights ? 'checked' : ''} onchange="UI.nf.rights=this.checked;syncStart()"><span>I have the right to use these files. They are only used for this show and never shared.</span></label>` : ''}
    </div>

    <div class="settings">
      <div class="setting"><span class="label">Length</span>
        <div class="seg">${[15, 30, 45, 60].map(m => `<button class="${f.minutes === m ? 'on' : ''}" onclick="UI.nf.minutes=${m};renderComposer()">${m}<span class="muted" style="font-weight:400">min</span></button>`).join('')}</div>
      </div>
      <div class="setting"><span class="label">Let me approve</span>
        <div class="seg">
          <button class="${f.planReview ? 'on' : ''}" onclick="UI.nf.planReview=!UI.nf.planReview;renderComposer()">${f.planReview ? '✓ ' : ''}Plan</button>
          <button class="${f.scriptReview ? 'on' : ''}" onclick="UI.nf.scriptReview=!UI.nf.scriptReview;renderComposer()">${f.scriptReview ? '✓ ' : ''}Script</button>
        </div>
      </div>
    </div>
    <div class="small muted" style="text-align:center;margin-top:10px">${f.planReview && f.scriptReview ? 'Podgen stops twice: after planning, and after the script is fact-checked, before recording.' : f.planReview ? 'Podgen stops after planning and waits for you.' : f.scriptReview ? 'Podgen stops after the script is fact-checked, before recording. You can edit it there.' : 'You only step in at the end, to listen and accept. Podgen asks if it gets stuck.'}</div>

    <button class="more-link" onclick="UI.nf.more=!UI.nf.more;renderComposer()">${f.more ? 'Hide options' : 'Time frame, audience, strict length…'}</button>
    ${f.more ? `<div class="setting" style="margin-top:12px"><div class="more-grid">
      <div><span class="label">Point in time</span><select class="input" onchange="UI.nf.timeframe=this.value"><option value="today">What we know today</option><option value="asof">As it was known on a date…</option><option value="back">Looking back at a period…</option></select></div>
      <div><span class="label">Audience for this episode</span><input class="input" value="${attr(f.audienceNote)}" placeholder="${attr(s.audience)}" oninput="UI.nf.audienceNote=this.value"></div>
      <label class="toggle" style="grid-column:1/-1"><input type="checkbox" ${f.strict ? 'checked' : ''} onchange="UI.nf.strict=this.checked"><span class="sw"></span>Strict length: stop and ask instead of running over</label>
    </div></div>` : ''}

    <div class="launch">
      <div class="grow">
        <b>~${f.minutes} min · ${esc(rolesText(rolesFor(s, f.teller)))} · ${s.lang}</b>
        <div class="small muted">Estimated $${lo}–${hi}, capped at $${limit}. Balance ${money(DB.account.balance)}.</div>
      </div>
      <button id="startBtn" class="btn grad lg" onclick="startEpisode()" ${canStart ? '' : 'disabled'}>Start</button>
    </div>
  </div></div>`;
}
function syncStart() {
  const f = UI.nf, hasFiles = f.materials.some(m => !m.link);
  $('#startBtn').disabled = !(f.topic.trim() && (!hasFiles || f.rights) && (!f.onlyMine || f.materials.length));
}

function startEpisode() {
  const f = UI.nf, s = showById(f.show), t = f.topic.trim();
  const [lo, hi] = EST[f.minutes];
  const id = 'ep-' + Date.now().toString(36);
  const e = {
    id, show: s.id, title: t.length > 80 ? t.slice(0, 77) + '…' : t, question: t, glyph: t[0].toUpperCase(), minutes: f.minutes,
    stage: 'production', progress: 0, planReview: f.planReview, scriptReview: f.scriptReview, scriptApproved: false, lineNotes: {}, version: 0, spent: 0, est: `$${lo}–${hi}`, updated: 'just now',
    materials: f.materials, teller: s.hosts.length > 1 ? rolesFor(s, f.teller).teller.voice : null, onlyMine: f.onlyMine, strict: f.strict, auto: true,
    verdict: {}, fixed: {}, round: 1, cur: null, changes: [], lineEdits: {}, share: null, planNote: null, planApproved: false,
    history: [[nowStamp(), 'you', 'You', 'Created the episode']],
  };
  DB.episodes.unshift(e); UI.nf = null; save();
  location.hash = '#/e/' + id;
}
