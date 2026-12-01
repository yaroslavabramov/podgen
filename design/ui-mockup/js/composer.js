/* New episode. Show-level settings are inherited; the brief is per episode. */

const EST = { 15: [2, 4], 30: [4, 7], 45: [6, 10], 60: [8, 13] };

function openComposer() {
  const q = new URLSearchParams(location.hash.split('?')[1] || '');
  if (!UI.nf || UI.draft || q.get('show')) {
    const d = UI.draft || {}, showId = d.show || q.get('show') || (UI.nf && UI.nf.show) || DB.shows[0].id;
    const s = showById(showId);
    UI.nf = { show: showId, hosts: clone(d.hosts || s.hosts), topic: d.topic || '', materials: d.materials || [], onlyMine: false, rights: false, minutes: d.minutes || s.minutes, planReview: d.planReview || false, strict: s.strict, more: false, timeframe: 'today', audienceNote: '' };
    UI.draft = null;
    if (q.get('show')) history.replaceState(null, '', '#/new');
  }
  renderComposer();
}
function nfShow(id) { const s = showById(id); Object.assign(UI.nf, { show: id, minutes: s.minutes, strict: s.strict, hosts: clone(s.hosts) }); renderComposer(); }
const sameHosts = (a, b) => JSON.stringify(a.map(h => [h.voice, h.name])) === JSON.stringify(b.map(h => [h.voice, h.name]));
function nfHostCount(n) {
  const f = UI.nf, s = showById(f.show);
  if (n === 1) f.hosts = f.hosts.slice(0, 1);
  else if (f.hosts.length === 1) {
    const reg = s.hosts.find(h => h.voice !== f.hosts[0].voice), v = reg ? null : VOICES.find(x => x.id !== f.hosts[0].voice);
    f.hosts.push(reg ? clone(reg) : { voice: v.id, name: v.name, role: '' });
  }
  renderComposer();
}
function nfChangeHost(i) {
  const f = UI.nf, s = showById(f.show);
  pickVoice(f.hosts[i].voice, f.hosts.filter((_, j) => j !== i).map(h => h.voice), v => {
    const reg = s.hosts.find(h => h.voice === v);
    f.hosts[i] = reg ? clone(reg) : { voice: v, name: voiceById(v).name, role: '' };
    renderComposer();
  }, s.hosts, s.name);
}
function nfSwap() { UI.nf.hosts.reverse(); renderComposer(); }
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

    <div class="card form-card" style="margin-top:22px">
      <div class="row" style="justify-content:space-between"><h2 style="margin:0">Who tells the story</h2>
        ${sameHosts(f.hosts, s.hosts) ? `<span class="small muted">${esc(s.name)}’s regular ${s.hosts.length > 1 ? 'hosts' : 'host'}</span>` : `<button class="link-btn" onclick="UI.nf.hosts=clone(showById(UI.nf.show).hosts);renderComposer()">Back to ${esc(s.name)}’s regulars</button>`}</div>
      <p class="lead" style="margin-top:4px">${sameHosts(f.hosts, s.hosts) ? 'From the show. Change them for this episode if you like.' : `Only for this episode. ${esc(s.name)} keeps its regular hosts.`}</p>
      <div class="seg" style="max-width:320px;margin-bottom:12px">
        <button class="${f.hosts.length === 1 ? 'on' : ''}" onclick="nfHostCount(1)">One host</button>
        <button class="${f.hosts.length === 2 ? 'on' : ''}" onclick="nfHostCount(2)">Two hosts</button>
      </div>
      ${f.hosts.map((h, i) => `<div class="host" style="margin-top:8px">
        ${vface(h.voice)}
        <div class="grow"><div class="row" style="gap:8px"><input class="input" style="height:32px;max-width:180px;font-weight:600" value="${attr(h.name)}" oninput="UI.nf.hosts[${i}].name=this.value"><span class="small muted">${f.hosts.length > 1 ? (i ? 'Co-host' : 'Leads the story') : 'Tells the story'}</span></div>
          <div class="small muted" style="margin-top:4px">${esc(h.role || voiceById(h.voice).desc)}</div></div>
        ${sampleBtn(h.voice)}
        <button class="btn sm" onclick="nfChangeHost(${i})">Change</button>
      </div>`).join('')}
      ${f.hosts.length > 1 ? '<button class="link-btn" style="margin-top:12px" onclick="nfSwap()">⇄ Swap who leads</button>' : ''}
      <div class="small muted" style="margin-top:14px">${s.style} style · ${s.lang} · <a href="#/show/${s.id}/settings" style="text-decoration:underline">Show settings</a></div>
    </div>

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
      <div class="setting"><span class="label">Before writing</span>
        <div class="seg">
          <button class="${!f.planReview ? 'on' : ''}" onclick="UI.nf.planReview=false;renderComposer()">Just make it</button>
          <button class="${f.planReview ? 'on' : ''}" onclick="UI.nf.planReview=true;renderComposer()">Approve plan first</button>
        </div>
      </div>
    </div>
    <div class="small muted" style="text-align:center;margin-top:10px">${f.planReview ? 'Podgen stops after planning and waits for you. Good for sensitive or expensive topics.' : 'You only step in at the end, to listen and accept. Podgen asks if it gets stuck.'}</div>

    <button class="more-link" onclick="UI.nf.more=!UI.nf.more;renderComposer()">${f.more ? 'Hide options' : 'Time frame, audience, strict length…'}</button>
    ${f.more ? `<div class="setting" style="margin-top:12px"><div class="more-grid">
      <div><span class="label">Point in time</span><select class="input" onchange="UI.nf.timeframe=this.value"><option value="today">What we know today</option><option value="asof">As it was known on a date…</option><option value="back">Looking back at a period…</option></select></div>
      <div><span class="label">Audience for this episode</span><input class="input" value="${attr(f.audienceNote)}" placeholder="${attr(s.audience)}" oninput="UI.nf.audienceNote=this.value"></div>
      <label class="toggle" style="grid-column:1/-1"><input type="checkbox" ${f.strict ? 'checked' : ''} onchange="UI.nf.strict=this.checked"><span class="sw"></span>Strict length: stop and ask instead of running over</label>
    </div></div>` : ''}

    <div class="launch">
      <div class="grow">
        <b>~${f.minutes} min · ${esc(f.hosts.map(h => h.name).join(' & '))} · ${s.lang}</b>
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
    stage: 'production', progress: 0, planReview: f.planReview, version: 0, spent: 0, est: `$${lo}–${hi}`, updated: 'just now',
    materials: f.materials, hosts: sameHosts(f.hosts, s.hosts) ? null : clone(f.hosts), onlyMine: f.onlyMine, strict: f.strict, auto: true,
    verdict: {}, fixed: {}, round: 1, cur: null, changes: [], lineEdits: {}, share: null, planNote: null, planApproved: false,
    history: [[nowStamp(), 'you', 'You', 'Created the episode']],
  };
  DB.episodes.unshift(e); UI.nf = null; save();
  location.hash = '#/e/' + id;
}
