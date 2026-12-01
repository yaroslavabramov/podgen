/* Shared UI helpers and the audio player. */

const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const attr = s => esc(s).replace(/`/g, '&#96;');
const fmt = s => { s = Math.max(0, Math.floor(s)); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); };
const money = n => '$' + n.toFixed(2);
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const chapterAt = t => CHAPTERS.reduce((a, c, i) => (t >= c.t ? i : a), 0);
const lineAt = t => TRANSCRIPT.reduce((a, l, i) => (t >= l.t ? i : a), 0);
const chip = ([cls, label]) => `<span class="chip ${cls}"><span class="dot"></span>${label}</span>`;
const coverStyle = i => { const [a, b, c] = PALETTES[i % PALETTES.length]; return `background:radial-gradient(circle at 22% 18%, ${a}, transparent 58%),radial-gradient(circle at 85% 88%, ${b}, transparent 60%),${c}`; };
const coverOf = (x, cls = '') => { const color = x.color ?? showById(x.show).color; return `<div class="cover ${cls}" style="${coverStyle(color)}"><span>${esc(x.glyph)}</span></div>`; };
const vface = (voiceId, size = 38) => { const v = voiceById(voiceId); return `<span class="vface" style="background:${v.color};width:${size}px;height:${size}px;font-size:${Math.round(size * .4)}px">${v.name[0]}</span>`; };
const icon = {
  play: '<svg viewBox="0 0 20 20"><path d="M6.5 3.8v12.4L16.5 10z" fill="currentColor"/></svg>',
  pause: '<svg viewBox="0 0 20 20"><rect x="5" y="4" width="3.5" height="12" rx="1" fill="currentColor"/><rect x="11.5" y="4" width="3.5" height="12" rx="1" fill="currentColor"/></svg>',
};

function toast(msg, epId) {
  const el = document.createElement('div'); el.className = 'toast';
  el.innerHTML = esc(msg) + (epId ? ` <a href="#/e/${epId}" style="text-decoration:underline;margin-left:8px">Open</a>` : '');
  document.body.appendChild(el); setTimeout(() => el.remove(), epId ? 5000 : 2600);
}
const notify = (msg, epId) => toast(msg, epId);
function modal(html, wide) { $('#overlay').innerHTML = `<div class="scrim" onclick="if(event.target===this)closeModal()"><div class="modal" ${wide ? 'style="width:min(640px,calc(100vw - 32px))"' : ''}>${html}</div></div>`; }
function closeModal() { stopMini(); $('#overlay').innerHTML = ''; }
function toggleMenu(ev, id) { ev.stopPropagation(); UI.menu = UI.menu === id ? null : id; route(true); }
document.addEventListener('click', () => { if (UI.menu) { UI.menu = null; route(true); } });

/* Re-render after background changes, unless the user is typing or in a dialog. */
function softRender() {
  const a = document.activeElement;
  if ($('#overlay').innerHTML || (a && a.matches('input,textarea,select')) || UI.player.playing || miniTimer) { renderSide(); return; }
  route(true);
}

/* ---------- Main player ---------- */
let playTimer = null;
const BARS = Array.from({ length: 200 }, (_, i) => 10 + Math.abs(Math.sin(i * 0.37) * 26 + Math.sin(i * 1.7) * 12 + Math.sin(i * 0.05) * 8));
function playerHTML(e, marks = []) {
  const t = UI.player.t, ci = chapterAt(t);
  return `<div class="card player">
    ${coverOf(e)}
    <div style="min-width:0">
      <div class="player-top">
        <button class="play" id="playBtn" onclick="togglePlay()">${UI.player.playing ? icon.pause : icon.play}</button>
        <div style="min-width:0"><div class="small muted">Version ${e.version} · chapter ${ci + 1} of ${CHAPTERS.length}</div><div class="now-act" id="nowAct">${CHAPTERS[ci].title}</div></div>
        <div class="ctrls"><span class="time" id="tm">${fmt(t)} / ${fmt(DURATION)}</span><button class="btn sm ghost" onclick="seek(UI.player.t-15)">−15</button><button class="btn sm ghost" onclick="seek(UI.player.t+15)">+15</button><button class="btn sm ghost">1×</button></div>
      </div>
      <div class="wave" id="wave" onclick="seekWave(event)">
        ${BARS.map((h, i) => `<i style="height:${Math.min(h, 54)}px" class="${i / BARS.length < t / DURATION ? 'p' : ''}"></i>`).join('')}
        ${marks.map(m => `<span class="mark ${m.cls || ''}" style="left:${m.t / DURATION * 100}%"></span>`).join('')}
        <span class="head" id="head" style="left:${t / DURATION * 100}%"></span>
      </div>
      <div class="chapters">${CHAPTERS.map((c, i) => { const end = (CHAPTERS[i + 1] || { t: DURATION }).t; return `<button style="flex:${end - c.t}" class="${i === ci ? 'on' : ''}" onclick="seek(${c.t})" title="${c.title}">${c.title}</button>`; }).join('')}</div>
    </div>
  </div>`;
}
function updatePlayer() {
  const t = UI.player.t, tm = $('#tm'); if (!tm) return;
  tm.textContent = `${fmt(t)} / ${fmt(DURATION)}`;
  $('#head').style.left = (t / DURATION * 100) + '%';
  document.querySelectorAll('#wave i').forEach((b, i) => b.classList.toggle('p', i / BARS.length < t / DURATION));
  const ci = chapterAt(t);
  $('#nowAct').textContent = CHAPTERS[ci].title;
  document.querySelectorAll('.chapters button').forEach((b, i) => b.classList.toggle('on', i === ci));
  const li = lineAt(t);
  document.querySelectorAll('.tl').forEach(el => {
    const on = +el.dataset.i === li;
    if (on && !el.classList.contains('on')) { const box = el.closest('.transcript'); box.scrollTo({ top: el.offsetTop - box.clientHeight / 3, behavior: 'smooth' }); }
    el.classList.toggle('on', on);
  });
}
function seek(t) { UI.player.t = Math.min(DURATION, Math.max(0, t)); updatePlayer(); }
function seekWave(ev) { const r = $('#wave').getBoundingClientRect(); seek((ev.clientX - r.left) / r.width * DURATION); }
function togglePlay() {
  stopMini();
  UI.player.playing = !UI.player.playing;
  $('#playBtn').innerHTML = UI.player.playing ? icon.pause : icon.play;
  clearInterval(playTimer);
  if (UI.player.playing) playTimer = setInterval(() => { UI.player.t += 1; if (UI.player.t >= DURATION) stopPlayback(); updatePlayer(); }, 250);
}
function stopPlayback() { clearInterval(playTimer); UI.player.playing = false; stopMini(); }
function pauseMain() { if (UI.player.playing) { UI.player.playing = false; clearInterval(playTimer); const b = $('#playBtn'); if (b) b.innerHTML = icon.play; } }

/* ---------- Short clips (spot checks, before/after, voice samples) ---------- */
let miniTimer = null, miniKey = null, miniPos = 0, miniLen = 8;
function miniHTML(key, len = 8, label = '') {
  return `<button class="play" id="mp-${key}" onclick="event.stopPropagation();playMini('${key}',${len})">${icon.play}</button>${label}`;
}
function playMini(key, len = 8) {
  const same = miniKey === key; stopMini(); if (same) return;
  pauseMain(); miniKey = key; miniLen = len; miniPos = 0;
  const b = $('#mp-' + key); if (b) { b.innerHTML = icon.pause; b.classList.add('on'); }
  miniTimer = setInterval(() => {
    miniPos += 0.1; if (miniPos >= miniLen) return stopMini();
    const f = $('#mpf-' + key); if (f) f.style.width = (miniPos / miniLen * 100) + '%';
    const tm = $('#mpt-' + key); if (tm) tm.textContent = `0:${String(Math.floor(miniPos)).padStart(2, '0')} / 0:${String(miniLen).padStart(2, '0')}`;
  }, 100);
}
function stopMini() {
  if (!miniKey) return;
  clearInterval(miniTimer); miniTimer = null;
  const b = $('#mp-' + miniKey); if (b) { b.innerHTML = icon.play; b.classList.remove('on'); }
  const f = $('#mpf-' + miniKey); if (f) f.style.width = '0';
  const tm = $('#mpt-' + miniKey); if (tm) tm.textContent = `0:00 / 0:${String(miniLen).padStart(2, '0')}`;
  miniKey = null;
}
const sampleBtn = (voiceId) => `<span class="sample" title="Play sample" id="mp-v-${voiceId}" onclick="event.stopPropagation();playMini('v-${voiceId}',5)">${icon.play}</span>`;

/* ---------- Voice picker ---------- */
function pickVoice(current, exclude, onPick, regulars = [], showName = '') {
  window._onPick = onPick;
  const reg = id => regulars.find(h => h.voice === id);
  const list = [...VOICES].sort((a, b) => !!reg(b.id) - !!reg(a.id));
  modal(`<h2>Choose a voice</h2>
    <p class="small" style="margin:6px 0 0">Voices tested for this show’s language.</p>
    <div class="voice-list">${list.map(v => `
      <button class="voice-opt ${current === v.id ? 'on' : ''}" ${exclude.includes(v.id) ? 'disabled' : ''} onclick="closeModal();_onPick('${v.id}')">
        ${vface(v.id)}
        <div class="grow"><b>${reg(v.id) ? esc(reg(v.id).name) : v.name}</b>${reg(v.id) ? ` <span class="chip" style="height:20px;font-size:11px">Regular on ${esc(showName)}</span>` : ''}<div class="small muted">${exclude.includes(v.id) ? 'Already used by the other host' : reg(v.id)?.role || v.desc}</div></div>
        ${sampleBtn(v.id)}
      </button>`).join('')}
    </div>
    <div class="foot"><button class="btn" onclick="closeModal()">Close</button></div>`);
}
