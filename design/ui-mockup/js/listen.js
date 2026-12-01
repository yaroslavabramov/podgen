/* Listen & fix: flagged spots, fixes on any line, accepting and delivering. */

function transcriptHTML(e) {
  const cur = lineAt(UI.player.t), canFix = recorded(e);
  let last = -1;
  return TRANSCRIPT.map((l, i) => {
    const ch = chapterAt(l.t);
    const head = ch !== last ? `<div class="ch-h">${String(ch + 1).padStart(2, '0')} · ${CHAPTERS[ch].title}</div>` : '';
    last = ch;
    return `${head}<div class="tl ${i === cur ? 'on' : ''}" data-i="${i}" onclick="seek(${l.t})"><time>${fmt(l.t)}</time><div>
      <div class="who">${l.who}${e.lineEdits[i] != null ? '<span class="edited-tag">changed</span>' : ''}${canFix ? `<button class="btn sm fixbtn" onclick="event.stopPropagation();openFix('${e.id}',${i})">Fix</button>` : ''}</div>
      <p>${esc(lineText(e, i))}${(l.refs || []).map(r => `<sup class="ref" onclick="event.stopPropagation();showSource(${r})">${r}</sup>`).join('')}</p></div></div>`;
  }).join('');
}

/* ---------- Flagged spots ---------- */
const spotsOpen = e => SPOTS.filter(f => !e.verdict[f.id]);
function spotCard(e) {
  const total = SPOTS.length, decided = total - spotsOpen(e).length;
  const defects = SPOTS.filter(f => e.verdict[f.id] === 'defect');
  if (e.cur && !SPOTS.some(f => f.id === e.cur)) e.cur = null;
  const cur = SPOTS.find(f => f.id === e.cur) || spotsOpen(e)[0];
  const dots = `<div class="dots">${SPOTS.map(f => `<button title="${fmt(f.t)}" class="${e.verdict[f.id] || ''} ${cur && f.id === cur.id ? 'cur' : ''}" onclick="epById('${e.id}').cur='${f.id}';route(true)"></button>`).join('')}</div>`;
  const newTakes = Object.values(e.fixed).filter(v => v === e.version).length;
  const head = `<div class="task-head"><div><h2>${e.round > 1 ? 'Check the new takes' : 'Check what may sound wrong'}</h2>
    <div class="muted small" style="margin-top:4px">${e.round > 1 ? `${plural(newTakes, 'line')} recorded again. Listen to each new take.` : `Podgen listened to the recording and found ${total} places that may not match the script. Listen to each one and tell us if the voice got it wrong.`}</div></div>${dots}</div>`;
  const skipped = `<div class="spot-skip">✓ ${SKIPPED_NAMES.length} names Podgen heard slightly differently but is sure about were skipped. <button class="link-btn" onclick="showSkipped()">Show</button></div>`;
  if (!cur) {
    return `<div class="card task">${head}
      <div class="done-card">
        <div class="ready-badge" style="margin:0 auto">${defects.length ? '↻' : '✓'}</div>
        <div class="big">${defects.length ? `${plural(defects.length, 'line')} to re-record` : 'Everything sounds right'}</div>
        <div class="muted">${defects.length ? 'Only these lines are recorded again. The rest of the episode stays as it is.' : 'Fix anything else you noticed, or accept the episode.'}</div>
        ${defects.length ? `<div style="margin-top:20px"><button class="btn grad lg" onclick="reRecord('${e.id}')">Re-record ${plural(defects.length, 'line')}</button></div>` : ''}
        <div class="recap">${SPOTS.map(f => `<div onclick="epById('${e.id}').cur='${f.id}';route(true)"><span style="color:${e.verdict[f.id] === 'defect' ? '#ff8a8a' : 'var(--ok)'};width:16px">${e.verdict[f.id] === 'defect' ? '✕' : '✓'}</span><span class="mono muted">${fmt(f.t)}</span><span style="flex:1;color:var(--text-2)">${f.why.replace(/\.$/, '')}</span><span class="muted">change</span></div>`).join('')}</div>
      </div>${skipped}</div>`;
  }
  const n = SPOTS.indexOf(cur) + 1, v = e.verdict[cur.id], fixed = e.fixed[cur.id];
  return `<div class="card task">${head}
    <div class="spot-card">
      <div class="spot-meta"><b style="color:var(--text)">${n} of ${total}</b><span>·</span><span class="mono">${fmt(cur.t)}</span><span>·</span><span>${cur.who}</span>${fixed ? chip(['ok', 'New take']) : ''}</div>
      <div class="spot-play">
        ${miniHTML('spot', 8)}
        <div style="flex:1;min-width:0">
          <div class="said">${cur.script}</div>
          <div class="clipbar"><div class="track"><i id="mpf-spot"></i></div><span id="mpt-spot">0:00 / 0:08</span><kbd>Space</kbd></div>
        </div>
      </div>
      <div class="why"><span class="i">i</span><span>${fixed ? 'This line was recorded again. Listen to the new take.' : cur.why}</span></div>
      ${fixed ? '' : `<div class="heard">Podgen heard: “${cur.heard}”</div>`}
      <div class="ask-q">Did ${cur.who} say it right?</div>
      <div class="answers">
        <button class="answer bad ${v === 'defect' ? 'on' : ''}" onclick="answer('${e.id}','${cur.id}','defect')">✕ No, re-record it <kbd>N</kbd></button>
        <button class="answer good ${v === 'ok' ? 'on' : ''}" onclick="answer('${e.id}','${cur.id}','ok')">✓ Yes, sounds fine <kbd>Y</kbd></button>
      </div>
    </div>
    <div class="task-nav">
      <button class="link-btn" ${n === 1 ? 'style="visibility:hidden"' : ''} onclick="epById('${e.id}').cur='${SPOTS[n - 2]?.id}';route(true)">← Previous</button>
      <span class="small muted">${decided} of ${total} checked</span>
      <button class="link-btn" ${n === total ? 'style="visibility:hidden"' : ''} onclick="epById('${e.id}').cur='${SPOTS[n]?.id}';route(true)">Skip →</button>
    </div>
    ${skipped}
  </div>`;
}
function showSkipped() {
  modal(`<h2>Skipped spots</h2><p>Podgen heard these words a little differently from how they are written. It compared them with the pronunciation list and is confident they sound right.</p>
    ${SKIPPED_NAMES.map(n => `<div class="kv"><span>${n}</span><span>Sounds as expected</span></div>`).join('')}
    <div class="foot"><button class="btn" onclick="closeModal()">Close</button></div>`);
}
function answer(epId, id, v) {
  const e = epById(epId); stopMini();
  e.verdict[id] = v;
  const idx = SPOTS.findIndex(f => f.id === id);
  const next = SPOTS.slice(idx + 1).find(f => !e.verdict[f.id]) || SPOTS.find(f => !e.verdict[f.id]);
  e.cur = next ? next.id : null; save(); route(true);
}
document.addEventListener('keydown', ev => {
  if (!document.querySelector('.spot-card') || ev.target.closest('input,textarea') || $('#overlay').innerHTML) return;
  const e = epById(location.hash.split('/')[2]); if (!e) return;
  const cur = SPOTS.find(f => f.id === e.cur) || spotsOpen(e)[0];
  if (ev.key === ' ') { ev.preventDefault(); playMini('spot', 8); }
  else if (cur && (ev.key === 'y' || ev.key === 'n')) answer(e.id, cur.id, ev.key === 'y' ? 'ok' : 'defect');
});
function reRecord(id) {
  const e = epById(id), n = SPOTS.filter(f => e.verdict[f.id] === 'defect').length;
  modal(`<h2>Re-record ${plural(n, 'line')}?</h2>
    <p>Only the lines you marked are recorded again, with a little context on each side so they blend in. The rest stays untouched. Then you listen to the new takes.</p>
    <div class="kv"><span>Cost</span><span>about $0.0${Math.min(9, n * 2)}</span></div>
    <div class="foot"><button class="btn" onclick="closeModal()">Cancel</button><button class="btn white" onclick="doReRecord('${id}')">Re-record</button></div>`);
}
function doReRecord(id) {
  const e = epById(id); closeModal(); toast('Recording the lines again…');
  setTimeout(() => {
    e.version += 1; e.round += 1; e.cur = null;
    const lines = SPOTS.filter(f => e.verdict[f.id] === 'defect');
    lines.forEach(f => { e.fixed[f.id] = e.version; delete e.verdict[f.id]; });
    e.spent = +(e.spent + 0.02 * lines.length).toFixed(2);
    log(e, 'You', `Version ${e.version}: re-recorded ${plural(lines.length, 'line')}`, 'ver'); save();
    route(true); toast('New takes are ready. Have a listen.');
  }, 1100);
}

/* ---------- Fix any line ---------- */
function openFix(epId, i) { stopPlayback(); UI.fix = { ep: epId, line: i, type: null, step: 'type', word: null, tags: [] }; renderFix(); }
function fixQuote() { const f = UI.fix, e = epById(f.ep), l = TRANSCRIPT[f.line]; return `<div class="quote"><span class="who">${l.who} · ${fmt(l.t)}</span>${esc(lineText(e, f.line))}</div>`; }
function proposedText(e, i, note) {
  const t = lineText(e, i);
  if (i === 7) return 'Young published his findings anonymously in a supplement to the Encyclopaedia Britannica, written in 1818 and printed in 1819.';
  if (i === 10) return 'On 27 September 1822 his letter to Monsieur Dacier was read at the Académie in Paris.';
  return 'As far as the sources show, ' + t[0].toLowerCase() + t.slice(1);
}
function renderFix() {
  const f = UI.fix, e = epById(f.ep), text = lineText(e, f.line), T = FIX_TYPES[f.type] || {};
  if (f.step === 'type') return modal(`<h2>What’s wrong with this line?</h2>${fixQuote()}
    <div class="fix-types">${Object.entries(FIX_TYPES).map(([k, t]) => `<button class="fix-type" onclick="UI.fix.type='${k}';UI.fix.step='form';renderFix()"><span class="e">${t.icon}</span><b>${t.title}</b><span>${t.sub}</span></button>`).join('')}</div>
    <div class="foot"><button class="btn" onclick="closeModal()">Cancel</button></div>`, true);
  if (f.step === 'form') {
    let body = '';
    if (f.type === 'pron') {
      const words = [...new Set(text.replace(/[^\p{L}\s'-]/gu, ' ').split(/\s+/).filter(w => w.length > 3))];
      body = `<span class="label" style="display:block;margin-top:18px">Which word?</span>
        <div class="words">${words.map(w => `<button class="${f.word === w ? 'on' : ''}" onclick="UI.fix.word='${w.replace(/'/g, "\\'")}';renderFix()">${esc(w)}</button>`).join('')}</div>
        <span class="label" style="display:block;margin-top:18px">How should it sound?</span>
        <div class="linkrow"><input class="input" id="fixSay" placeholder="e.g. da-SYAY" value="${attr(f.say || '')}" oninput="UI.fix.say=this.value"></div>
        <label class="check"><input type="checkbox" id="fixRemember" checked><span>Save to the show’s pronunciation list, so future episodes get it right</span></label>`;
    } else if (f.type === 'delivery') {
      body = `<span class="label" style="display:block;margin-top:18px">What sounds off?</span>
        <div class="tags">${['Too fast', 'Too slow', 'Flat', 'Over the top', 'Wrong word stressed', 'Odd pause', 'Sounds like a question'].map(t => `<button class="${f.tags.includes(t) ? 'on' : ''}" onclick="const a=UI.fix.tags;a.includes('${t}')?a.splice(a.indexOf('${t}'),1):a.push('${t}');renderFix()">${t}</button>`).join('')}</div>
        <span class="label" style="display:block;margin-top:18px">Anything else? <span style="text-transform:none;letter-spacing:0;font-weight:400">· optional</span></span>
        <input class="input" id="fixNote" placeholder="e.g. Stress “system”, not “dictionary”" value="${attr(f.note || '')}" oninput="UI.fix.note=this.value">`;
    } else if (f.type === 'wording') {
      body = `<span class="label" style="display:block;margin-top:18px">New wording</span>
        <textarea id="fixText" oninput="UI.fix.text=this.value">${esc(f.text ?? text)}</textarea>
        <p class="small" style="margin:10px 0 0">Podgen checks the new wording against the sources before recording it.</p>`;
    } else {
      body = `<span class="label" style="display:block;margin-top:18px">What’s wrong?</span>
        <textarea id="fixNote" placeholder="e.g. The supplement was written in 1818, not 1819" oninput="UI.fix.note=this.value">${esc(f.note || '')}</textarea>
        <span class="label" style="display:block;margin-top:14px">Source <span style="text-transform:none;letter-spacing:0;font-weight:400">· optional</span></span>
        <input class="input" placeholder="Link or reference that shows it" oninput="UI.fix.src=this.value" value="${attr(f.src || '')}">
        <p class="small" style="margin:10px 0 0">Podgen checks the sources, rewrites the line and records it. You compare before anything changes.</p>`;
    }
    const ready = f.type === 'pron' ? f.word : f.type === 'delivery' ? f.tags.length || f.note : f.type === 'wording' ? true : (f.note || '').trim();
    return modal(`<div class="row" style="gap:10px"><button class="btn sm ghost" onclick="UI.fix.step='type';renderFix()">←</button><h2>${T.title}</h2></div>${fixQuote()}${body}
      <div class="foot" style="justify-content:space-between;align-items:center"><span class="small muted">${T.text ? 'About $0.05 · ready in ~1 min' : 'About $0.02 · ready in seconds'}</span>
      <span class="row" style="gap:10px"><button class="btn" onclick="closeModal()">Cancel</button><button class="btn white" ${ready ? '' : 'disabled'} onclick="prepareFix()">Prepare preview</button></span></div>`, true);
  }
  if (f.step === 'working') return modal(`<div style="text-align:center;padding:20px 0"><div class="spinner"></div><h2>${f.type === 'fact' ? 'Checking sources and rewriting the line…' : f.type === 'wording' ? 'Checking the new wording…' : 'Recording a new take…'}</h2><p class="small">You can close this. The preview will be waiting in Changes.</p></div>`);
  if (f.step === 'preview') {
    const newText = f.newText, textChanged = newText !== text;
    return modal(`<h2>Compare and decide</h2>
      ${textChanged ? `<div class="diff"><span class="k">Before</span><span class="old">${esc(text)}</span><span class="k">After</span><span class="new">${esc(newText)}</span></div>` : fixQuote()}
      ${f.type === 'pron' ? `<div class="checkline"><span class="okc">✓</span><span>“${esc(f.word)}” now sounds like <b>${esc(f.say || 'the standard pronunciation')}</b></span></div>` : ''}
      ${f.type === 'delivery' ? `<div class="checkline"><span class="okc">✓</span><span>Re-recorded: ${esc([...f.tags, f.note].filter(Boolean).join(', ').toLowerCase())}</span></div>` : ''}
      ${textChanged ? `<div class="checkline"><span class="okc">✓</span><span>Fact-checked: supported by Young, “Egypt”, 1819, and Parkinson, p. 34</span></div>` : ''}
      <div class="ab">
        <div class="ab-p">${miniHTML('before', 9)}<div class="grow"><b>Before</b><div class="track"><i id="mpf-before"></i></div></div></div>
        <div class="ab-p">${miniHTML('after', 9)}<div class="grow"><b>After</b><div class="track"><i id="mpf-after"></i></div></div></div>
      </div>
      <p class="small muted" style="margin-top:10px">Each clip includes the line before and after, so you can hear the joins.</p>
      <div class="foot"><button class="btn ghost" onclick="UI.fix.step='form';renderFix()">Try again</button><button class="btn" onclick="closeModal();toast('Discarded. Nothing changed.')">Discard</button><button class="btn grad" onclick="keepFix()">Keep change</button></div>`, true);
  }
}
function prepareFix() {
  const f = UI.fix, e = epById(f.ep), text = lineText(e, f.line);
  if (f.type === 'pron') f.remember = $('#fixRemember')?.checked;
  f.newText = f.type === 'wording' ? (f.text ?? text).trim() : f.type === 'fact' ? proposedText(e, f.line, f.note) : text;
  f.step = 'working'; renderFix();
  setTimeout(() => { if (UI.fix === f) { f.step = 'preview'; if ($('#overlay').innerHTML) renderFix(); else toast('Preview ready'); } }, f.type === 'fact' ? 2200 : 1400);
}
function keepFix() {
  const f = UI.fix, e = epById(f.ep), s = showOf(e), T = FIX_TYPES[f.type];
  const old = lineText(e, f.line);
  if (f.newText !== old) e.lineEdits[f.line] = f.newText;
  if (f.type === 'pron' && f.remember && !s.prons.some(p => p[0] === f.word)) s.prons.push([f.word, f.say || '']);
  e.version += 1; e.spent = +(e.spent + (T.text ? 0.05 : 0.02)).toFixed(2);
  const label = f.type === 'pron' ? `Pronunciation of “${f.word}”` : f.type === 'delivery' ? `Delivery: ${[...f.tags, f.note].filter(Boolean).join(', ').toLowerCase()}` : f.type === 'wording' ? 'New wording' : 'Corrected a fact';
  e.changes.unshift({ type: f.type, line: f.line, label, old, text: f.newText, version: e.version, t: TRANSCRIPT[f.line].t });
  if (e.stage === 'accepted') e.stage = 'review';
  log(e, 'You', `Version ${e.version}: ${label.toLowerCase()} at ${fmt(TRANSCRIPT[f.line].t)}`, 'ver');
  UI.fix = null; closeModal(); save();
  toast(`Version ${e.version} is ready${f.type === 'pron' && f.remember ? '. Saved to the pronunciation list.' : ''}`); route(true);
}
function undoChange(epId, k) {
  const e = epById(epId), c = e.changes[k];
  if (c.text !== c.old) { if (c.old === TRANSCRIPT[c.line].text) delete e.lineEdits[c.line]; else e.lineEdits[c.line] = c.old; }
  e.version += 1; c.undone = e.version;
  if (e.stage === 'accepted') e.stage = 'review';
  log(e, 'You', `Version ${e.version}: undid “${c.label}”`, 'ver'); save(); toast(`Undone. Version ${e.version}.`); route(true);
}
function compareChange(epId, k) {
  const c = epById(epId).changes[k];
  modal(`<h2>${esc(c.label)}</h2><div class="small muted" style="margin-top:4px">${fmt(c.t)} · version ${c.version}</div>
    ${c.text !== c.old ? `<div class="diff"><span class="k">Before</span><span class="old">${esc(c.old)}</span><span class="k">After</span><span class="new">${esc(c.text)}</span></div>` : `<div class="quote">${esc(c.text)}</div>`}
    <div class="ab">
      <div class="ab-p">${miniHTML('before', 9)}<div class="grow"><b>Before</b><div class="track"><i id="mpf-before"></i></div></div></div>
      <div class="ab-p">${miniHTML('after', 9)}<div class="grow"><b>After</b><div class="track"><i id="mpf-after"></i></div></div></div>
    </div>
    <div class="foot"><button class="btn" onclick="closeModal()">Close</button></div>`, true);
}
function changesCard(e) {
  if (!e.changes.length) return '';
  return `<div class="card pad"><h3>Your changes</h3><div style="margin-top:8px">${e.changes.map((c, k) => `<div class="change">
    <div class="top"><b>${FIX_TYPES[c.type].icon} ${esc(c.label)}</b><span class="small muted">${c.undone ? `undone in v${c.undone}` : `v${c.version}`}</span></div>
    <div class="txt">${fmt(c.t)} · ${esc(c.text)}</div>
    ${c.undone ? '' : `<div class="acts"><button class="btn sm" onclick="compareChange('${e.id}',${k})">Compare</button><button class="btn sm ghost" onclick="undoChange('${e.id}',${k})">Undo</button></div>`}
  </div>`).join('')}</div></div>`;
}

/* ---------- Accept & deliver ---------- */
function openAccept(id) {
  const e = epById(id), re = Object.keys(e.fixed).length, ch = e.changes.filter(c => !c.undone).length, open = spotsOpen(e).length, defects = SPOTS.filter(f => e.verdict[f.id] === 'defect').length;
  modal(`<h2>Accept version ${e.version}?</h2>
    <p>This is the recording downloads and share links will use. You can still make changes later; that creates a new version and this one stays available until you accept it.</p>
    <div class="kv"><span>Re-recorded lines</span><span>${re}</span></div>
    <div class="kv"><span>Your changes</span><span>${ch}</span></div>
    ${open || defects ? `<div class="note" style="margin-top:12px">${open ? `${plural(open, 'spot')} not checked. ` : ''}${defects ? `${plural(defects, 'line')} marked to re-record but not re-recorded.` : ''}</div>` : ''}
    <span class="label" style="display:block;margin:16px 0 8px">Note · optional</span>
    <textarea id="accNote" placeholder="Listened in full, sounds good"></textarea>
    <div class="foot"><button class="btn" onclick="closeModal()">Not yet</button><button class="btn grad" onclick="const e=epById('${id}');acceptEpisode(e,$('#accNote').value.trim());closeModal();toast('Accepted. Files and show notes are ready.');route(true)">Accept version ${e.version}</button></div>`);
}

function deliverCard(e) {
  const a = e.accepted, s = showOf(e);
  const files = [['MP3', 'Episode audio', '29:48 · 128 kbps · 28.6 MB'], ['WAV', 'Studio-quality audio', '29:48 · 48 kHz · 343 MB'], ['SRT', 'Transcript and captions', 'Timed captions + plain text'], ['MD', 'Show notes', 'Description, chapters, sources'], ['ZIP', 'Everything', 'All files above']];
  if (s.exportFmt === 'WAV') files.unshift(files.splice(1, 1)[0]);
  return `<div class="card pad" id="deliver">
    <div class="ver-pin">✓ Version ${a.version} accepted ${esc(a.at)}${e.version !== a.version ? ` · you’re now listening to version ${e.version}` : ''}</div>
    <h3>Download</h3>
    <div style="margin-top:6px">${files.map(([ft, n, d]) => `<div class="ex"><span class="ft">${ft}</span><div class="grow"><b>${n}</b><div class="small muted">${d}</div></div><button class="btn sm" onclick="toast('Downloading ${n.toLowerCase()} · version ${a.version}')">Get</button></div>`).join('')}</div>
    <button class="btn" style="width:100%;margin-top:12px" onclick="showNotes('${e.id}')">Preview show notes</button>
    <div class="divider"></div>
    <div class="row" style="justify-content:space-between"><h3>Private link</h3>${e.share?.active ? chip(['ok', 'Active']) : ''}</div>
    <p class="small muted" style="margin:6px 0 10px">${e.share?.active ? 'Anyone with the link can listen to the accepted version. It isn’t listed anywhere.' : 'Send it to someone for a listen before you publish.'}</p>
    ${e.share?.active ? `<div class="share-url"><input class="input" readonly value="${e.share.url}"><button class="btn" onclick="toast('Link copied')">Copy</button></div>
      <label class="toggle" style="margin-top:12px"><input type="checkbox" ${e.share.download ? 'checked' : ''} onchange="epById('${e.id}').share.download=this.checked;save()"><span class="sw"></span>Allow downloading</label>
      <button class="btn sm danger-btn" style="margin-top:12px" onclick="revokeShare('${e.id}')">Revoke link</button>`
      : `<button class="btn white" style="width:100%" onclick="createShare('${e.id}')">Create private link</button>`}
  </div>`;
}
function createShare(id) { const e = epById(id); e.share = { url: `https://podgen.app/l/${Math.random().toString(36).slice(2, 6)}-${id.slice(0, 8)}`, download: false, active: true }; log(e, 'You', 'Created a private link'); save(); toast('Link created'); route(true); }
function revokeShare(id) { const e = epById(id); e.share.active = false; log(e, 'You', 'Revoked the private link'); save(); toast('Link revoked. It no longer works.'); route(true); }
function openShare(id) { const e = epById(id); route(true); if (!e.share?.active) createShare(id); setTimeout(() => document.getElementById('deliver')?.scrollIntoView({ behavior: 'smooth' }), 50); }
function showNotes(id) {
  const e = epById(id), s = showOf(e);
  modal(`<span class="label">Show notes · version ${e.accepted.version}</span><h2 style="margin-top:8px;font-size:21px">${esc(e.title)}</h2>
    <p style="margin-top:12px">The Rosetta Stone came with a translation, yet it took twenty-three years to read its hieroglyphs. ${esc(epHostNames(e))} follow Thomas Young's half-solution and Jean-François Champollion's bet on Coptic, up to the letter of 27 September 1822.</p>
    <span class="label" style="display:block;margin-top:14px">Chapters</span>
    ${CHAPTERS.map(c => `<div class="kv"><span class="mono">${fmt(c.t)}</span><span>${c.title}</span></div>`).join('')}
    <span class="label" style="display:block;margin-top:14px">Sources</span>
    ${SOURCES.map(x => `<div class="small" style="padding:4px 0;color:var(--text-2)">${x.n}. ${esc(x.title)} — ${esc(x.by)}</div>`).join('')}
    <div class="small muted" style="margin-top:10px">Every claim in the description was checked against the script and sources.</div>
    <div class="foot"><button class="btn" onclick="closeModal()">Close</button><button class="btn white" onclick="toast('Copied')">Copy</button></div>`, true);
}

/* ---------- Tab ---------- */
function tabListen(e) {
  const reviewing = e.stage === 'review';
  const open = spotsOpen(e).length, defects = SPOTS.filter(f => e.verdict[f.id] === 'defect').length;
  const step = open ? 1 : defects ? 1 : 2;
  const marks = [...(reviewing ? SPOTS.map(f => ({ t: f.t, cls: e.verdict[f.id] === 'defect' ? 'defect' : e.verdict[f.id] === 'ok' ? 'fixed' : '' })) : []), ...e.changes.filter(c => !c.undone).map(c => ({ t: c.t, cls: 'fixed' }))];
  const li = (i, title, sub, done) => `<li class="${done ? 'done' : step === i ? 'cur' : ''}"><span class="n">${done ? '✓' : i}</span><div><b>${title}</b><span class="small muted">${sub}</span></div></li>`;
  const ready = !open && !defects;
  const side = reviewing ? `
    <div class="card pad">
      <h2>Your part</h2>
      <ol class="steps">
        ${li(1, 'Check the flagged spots', defects ? `${plural(defects, 'line')} to re-record` : `${SPOTS.length - open} of ${SPOTS.length} checked`, !open && !defects)}
        ${li(2, 'Fix anything else', 'Optional. Hover a line in the transcript and click Fix.', false)}
        ${li(3, 'Accept the episode', `Locks version ${e.version} for download and sharing`, false)}
      </ol>
      ${ready ? `<button class="btn grad lg" style="width:100%;margin-top:10px" onclick="openAccept('${e.id}')">Accept version ${e.version}</button>`
        : `<div style="text-align:center;margin-top:12px"><button class="link-btn" onclick="openAccept('${e.id}')">Accept without finishing</button></div>`}
    </div>
    ${e.accepted ? `<div class="card pad"><div class="ver-pin" style="margin:0">Version ${e.accepted.version} is still the accepted one. Downloads and links use it until you accept version ${e.version}.</div></div>` : ''}`
    : deliverCard(e) + `<div class="card pad"><h3>Want to change something?</h3><p class="small muted" style="margin:6px 0 0">Click Fix on any line. That makes a new version; version ${e.accepted.version} stays available until you accept the new one.</p></div>`;
  $('#tab').innerHTML = `
    ${playerHTML(e, marks)}
    <div class="cols">
      <div class="stack">
        ${reviewing && (open || defects || e.round > 1 && Object.values(e.fixed).some(v => v === e.version)) ? spotCard(e) : ''}
        <div class="card"><div class="tabs"><button class="on">Transcript</button><span class="small muted" style="margin-left:auto;padding:12px 8px 0">Hover a line to fix it</span></div><div class="transcript">${transcriptHTML(e)}</div></div>
      </div>
      <div class="stack sticky">${side}${changesCard(e)}</div>
    </div>`;
}
