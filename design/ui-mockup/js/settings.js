/* Show settings and new show. Edits go to a draft until saved. */

const RULES = {
  contested: { label: 'Contested claims', opts: { both: 'Present the main views and say it’s disputed', omit: 'Leave them out of the episode' } },
  quotes: { label: 'Quotes', opts: { exact: 'Exact wording only, always attributed', para: 'Paraphrase allowed, attributed' } },
  uncertainty: { label: 'When something isn’t known', opts: { air: 'Say so on air', notes: 'Mention it in show notes only' } },
};
const BLANK_SHOW = {
  id: '', name: '', desc: '', lang: 'English', color: 2, glyph: '', audience: '', knows: '', format: 'Solo',
  hosts: [{ voice: 'priya', name: 'Priya', role: '' }], relation: '', style: 'Explainer', dos: '', avoid: '',
  minutes: 30, strict: false, approve: { plan: false, script: false }, rules: { contested: 'both', quotes: 'exact', uncertainty: 'air' }, prons: [], exportFmt: 'MP3',
};

function openShowEditor(id) {
  if (!UI.sd || UI.sd._for !== (id || 'new')) UI.sd = Object.assign(clone(id ? showById(id) : BLANK_SHOW), { _for: id || 'new' });
  renderShowEditor(id);
}
const sdSet = (k, v) => { UI.sd[k] = v; };
function setFormat(f) {
  const d = UI.sd; d.format = f;
  if (f === 'Conversation' && d.hosts.length === 1) { const v = VOICES.find(x => x.id !== d.hosts[0].voice); d.hosts.push({ voice: v.id, name: v.name, role: '' }); }
  if (f === 'Solo') d.hosts = d.hosts.slice(0, 1);
  if (!d.hosts.some(h => h.voice === d.teller)) d.teller = d.hosts[0].voice;
  renderShowEditor(d.id);
}
function changeHostVoice(i) {
  const d = UI.sd, other = d.hosts.filter((_, j) => j !== i).map(h => h.voice);
  pickVoice(d.hosts[i].voice, other, v => {
    const old = voiceById(d.hosts[i].voice);
    if (d.hosts[i].name === old.name) d.hosts[i].name = voiceById(v).name;
    if (d.teller === d.hosts[i].voice) d.teller = v;
    d.hosts[i].voice = v; renderShowEditor(d.id);
  });
}

function renderShowEditor(id) {
  const d = UI.sd, isNew = !id;
  const running = isNew ? 0 : DB.episodes.filter(e => e.show === id && ['production', 'plan', 'attention'].includes(e.stage)).length;
  const sel = (k, opts, val) => `<select class="input" onchange="sdSet('${k}',this.value)">${opts.map(o => `<option ${o === val ? 'selected' : ''}>${o}</option>`).join('')}</select>`;
  $('#app').innerHTML = `<div class="page narrow">
    <div class="crumbs">${isNew ? '<a href="#/">Home</a>' : `<a href="#/show/${id}">${esc(showById(id).name)}</a>`}<span>/</span><span>${isNew ? 'New show' : 'Settings'}</span></div>
    <h1 style="margin-bottom:8px">${isNew ? 'New show' : 'Show settings'}</h1>
    <div class="muted" style="margin-bottom:26px">${isNew ? 'Set this up once. Every episode of the show uses it.' : 'These settings are used for every new episode of the show.'}</div>

    <div class="card form-card">
      <h2>Basics</h2><p class="lead">How the show is presented.</p>
      <div class="grid2">
        <div class="field"><label class="label">Name</label><input class="input" value="${attr(d.name)}" placeholder="e.g. Decoded" oninput="sdSet('name',this.value)"></div>
        <div class="field"><label class="label">Language</label>${sel('lang', LANGUAGES, d.lang)}</div>
      </div>
      <div class="field"><label class="label">Description</label><input class="input" value="${attr(d.desc)}" placeholder="One line about what the show is" oninput="sdSet('desc',this.value)"></div>
      <div class="field"><label class="label">Cover colour</label><div class="swatches">${PALETTES.map((_, i) => `<span class="swatch ${d.color === i ? 'on' : ''}" style="${coverStyle(i)}" onclick="UI.sd.color=${i};renderShowEditor('${id || ''}')"></span>`).join('')}</div></div>
    </div>

    <div class="card form-card">
      <h2>Audience</h2><p class="lead">The writer decides what to explain based on this.</p>
      <div class="field"><label class="label">Who listens</label><input class="input" value="${attr(d.audience)}" placeholder="Curious adults who like history" oninput="sdSet('audience',this.value)"></div>
      <div class="field"><label class="label">What they already know</label><input class="input" value="${attr(d.knows)}" placeholder="School-level history, no specialist background" oninput="sdSet('knows',this.value)"></div>
    </div>

    <div class="card form-card">
      <h2>Hosts</h2><p class="lead">Who speaks, how they sound and how they relate to each other.</p>
      <div class="seg wide" style="margin-bottom:14px;max-width:360px">
        <button class="${d.format === 'Solo' ? 'on' : ''}" onclick="setFormat('Solo')">One host</button>
        <button class="${d.format === 'Conversation' ? 'on' : ''}" onclick="setFormat('Conversation')">Two hosts</button>
      </div>
      ${d.hosts.map((h, i) => `<div class="host-edit">
        <div style="display:flex;flex-direction:column;align-items:center;gap:8px">${vface(h.voice, 48)}${sampleBtn(h.voice)}</div>
        <div>
          <div class="grid2">
            <div class="field"><label class="label">Name on air</label><input class="input" value="${attr(h.name)}" oninput="UI.sd.hosts[${i}].name=this.value"></div>
            <div class="field"><label class="label">Voice</label><button class="btn" style="width:100%;justify-content:space-between" onclick="changeHostVoice(${i})">${voiceById(h.voice).name} · <span class="muted" style="font-weight:400">${voiceById(h.voice).desc}</span><span>›</span></button></div>
          </div>
          <div class="field"><label class="label">Character</label><input class="input" value="${attr(h.role)}" placeholder="${i ? 'Friendly skeptic, quick with a joke' : 'Warm and precise'}" oninput="UI.sd.hosts[${i}].role=this.value"></div>
        </div>
      </div>`).join('')}
      ${d.format === 'Conversation' ? `<div class="field" style="margin-top:14px"><label class="label">Usually tells the story</label>
        <div class="seg" style="max-width:360px">${d.hosts.map(h => `<button class="${(d.teller || d.hosts[0].voice) === h.voice ? 'on' : ''}" onclick="UI.sd.teller='${h.voice}';renderShowEditor('${id || ''}')">${esc(h.name)}</button>`).join('')}</div>
        <div class="small muted" style="margin-top:6px">The other host reacts. You can swap them for any episode.</div></div>` : ''}
      ${d.format === 'Conversation' ? `<div class="field" style="margin-top:14px"><label class="label">How they relate</label><input class="input" value="${attr(d.relation)}" placeholder="Old friends; one explains, the other pushes back" oninput="sdSet('relation',this.value)"></div>` : ''}
    </div>

    <div class="card form-card">
      <h2>Style</h2><p class="lead">The overall manner of the show.</p>
      <div class="choice-grid" style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px">${Object.entries(STYLES).map(([k, v]) => `<button class="mode ${d.style === k ? 'on' : ''}" onclick="UI.sd.style='${k}';renderShowEditor('${id || ''}')"><b>${k}</b><span class="small muted">${v}</span></button>`).join('')}</div>
      <div class="grid2" style="margin-top:16px">
        <div class="field"><label class="label">Do more of</label><textarea class="input" oninput="sdSet('dos',this.value)" placeholder="Concrete scenes, recaps before reveals">${esc(d.dos)}</textarea></div>
        <div class="field"><label class="label">Avoid</label><textarea class="input" oninput="sdSet('avoid',this.value)" placeholder="Cliffhanger teasers, fake banter">${esc(d.avoid)}</textarea></div>
      </div>
    </div>

    <div class="card form-card">
      <h2>Length</h2><p class="lead">The usual length. You can change it for any episode.</p>
      <div class="seg" style="max-width:420px">${[15, 30, 45, 60].map(m => `<button class="${d.minutes === m ? 'on' : ''}" onclick="UI.sd.minutes=${m};renderShowEditor('${id || ''}')">${m} min</button>`).join('')}</div>
      <label class="toggle" style="margin-top:14px"><input type="checkbox" ${d.strict ? 'checked' : ''} onchange="sdSet('strict',this.checked)"><span class="sw"></span>Strict length: stop and ask instead of running over</label>
    </div>

    <div class="card form-card">
      <h2>Your involvement</h2><p class="lead">What new episodes stop for. You can change it for any episode.</p>
      <label class="toggle"><input type="checkbox" ${d.approve.plan ? 'checked' : ''} onchange="UI.sd.approve.plan=this.checked"><span class="sw"></span>Let me approve the plan before writing</label>
      <label class="toggle" style="margin-top:12px"><input type="checkbox" ${d.approve.script ? 'checked' : ''} onchange="UI.sd.approve.script=this.checked"><span class="sw"></span>Let me approve the script before recording</label>
    </div>

    <div class="card form-card">
      <h2>Editorial rules</h2><p class="lead">How the writer and fact-checker handle sensitive material.</p>
      ${Object.entries(RULES).map(([k, r]) => `<div class="field"><label class="label">${r.label}</label><select class="input" onchange="UI.sd.rules.${k}=this.value">${Object.entries(r.opts).map(([v, t]) => `<option value="${v}" ${d.rules[k] === v ? 'selected' : ''}>${t}</option>`).join('')}</select></div>`).join('')}
    </div>

    <div class="card form-card">
      <h2>Pronunciation</h2><p class="lead">Names and words the hosts should say a specific way. Fixes you make while listening can be saved here.</p>
      <div>${d.prons.map(([w, p], i) => `<div class="pron"><b>${esc(w)}</b><span class="mono" style="color:var(--text-2)">${esc(p)}</span><span class="sample" title="Hear it" id="mp-p-${i}" onclick="playMini('p-${i}',2)">${icon.play}</span><button class="btn sm ghost" onclick="UI.sd.prons.splice(${i},1);renderShowEditor('${id || ''}')">Remove</button></div>`).join('') || '<div class="small muted">Nothing yet.</div>'}</div>
      <div class="linkrow"><input class="input" id="pw" placeholder="Word"><input class="input" id="pp" placeholder="Sounds like, e.g. shahm-pol-YON"><button class="btn" onclick="if($('#pw').value.trim()){UI.sd.prons.push([$('#pw').value.trim(),$('#pp').value.trim()]);renderShowEditor('${id || ''}')}">Add</button></div>
    </div>

    <div class="save-bar">
      <div class="grow">${isNew ? 'You can change all of this later.' : `Changes apply to new episodes.${running ? ` ${plural(running, 'episode')} in progress keep${running === 1 ? 's' : ''} the settings they started with.` : ''}`}</div>
      ${isNew ? '<a class="btn ghost" href="#/">Cancel</a>' : `<button class="btn ghost" onclick="UI.sd=null;route()">Discard</button>`}
      <button class="btn grad" onclick="saveShow('${id || ''}')">${isNew ? 'Create show' : 'Save changes'}</button>
    </div>
  </div>`;
}

function saveShow(id) {
  const d = UI.sd;
  if (!d.name.trim()) { toast('Give the show a name'); return; }
  delete d._for;
  if (id) Object.assign(showById(id), d);
  else {
    d.id = d.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'show-' + Date.now();
    if (showById(d.id)) d.id += '-' + DB.shows.length;
    d.glyph = d.name.trim()[0].toUpperCase();
    DB.shows.push(d);
  }
  UI.sd = null; save();
  toast(id ? 'Saved. New episodes will use these settings.' : 'Show created');
  location.hash = `#/show/${id || d.id}`;
}
