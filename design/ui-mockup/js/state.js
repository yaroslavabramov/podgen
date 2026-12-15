/* Persistent prototype state: shows, episodes, account. Saved in localStorage. */

const STORE_KEY = 'podgen-prototype-v5';
const clone = x => JSON.parse(JSON.stringify(x));
const STAGE_COST = [0.8, 0.3, 1.2, 0.9, 1.6, 0.6];

function seedHistory(e) {
  const h = [['Nov 13 10:02', 'you', 'You', 'Created the episode']];
  if (e.progress >= 1) h.push(['Nov 13 10:40', '', 'Research', '38 sources read, 112 notes']);
  if (e.stage === 'plan') h.push(['Nov 13 11:05', '', 'Plan', 'Plan drafted and checked by the editor. Waiting for your approval.']);
  if (e.progress >= 2 && e.stage !== 'plan') h.push(['Nov 13 11:07', '', 'Editor', 'Plan approved: 7 acts']);
  if (e.stage === 'attention') h.push(['Nov 13 12:30', '', 'Script', 'Stopped: the story needs ~56 minutes, the brief says strict 45']);
  if (e.progress >= 3) h.push(['Nov 13 12:51', '', 'Script', 'Draft 1 finished · ~33 min'], ['Nov 13 13:20', '', 'Editor', 'Asked to tighten act 3'], ['Nov 13 13:44', '', 'Script', 'Draft 2 finished · ~29 min']);
  if (e.progress >= 4 || ['review', 'accepted', 'script'].includes(e.stage)) h.push(['Nov 13 14:01', '', 'Fact-check', 'One question sent back to research, answered'], ['Nov 13 14:10', '', 'Fact-check', '64 of 64 claims supported']);
  if (e.stage === 'script') h.push(['Nov 13 14:12', '', 'Fact-check', 'Script checked. Waiting for your approval before recording.']);
  if (['review', 'accepted'].includes(e.stage)) h.push(['Nov 13 14:38', 'ver', 'Recording', 'Version 1 recorded · 29:48 · 3 lines fixed automatically']);
  if (e.stage === 'stopped') h.push(['Nov 20 09:14', 'you', 'You', 'Stopped production. Research is kept.']);
  if (e.accepted) {
    if (e.accepted.version > 1) h.push(['Nov 14 09:10', 'ver', 'You', 'Version 2: fixed pronunciation of “Einstein”']);
    h.push([`${e.accepted.at} 10:00`, 'you', 'You', `Accepted version ${e.accepted.version}`]);
  }
  return h.reverse();
}

function seed() {
  const db = clone(SEED);
  db.episodes.forEach(e => Object.assign(e, {
    verdict: {}, fixed: {}, round: 1, cur: null, changes: [], lineEdits: {}, lineNotes: {}, share: null, planNote: null, scriptReview: !!e.scriptReview, scriptApproved: e.stage !== 'script' && e.progress >= 4,
    planApproved: e.stage !== 'plan' && e.progress >= 2, history: seedHistory(e),
  }));
  if (db.episodes.find(e => e.id === 'gps')) db.episodes.find(e => e.id === 'gps').share = { url: 'https://podgen.app/l/7fk2-gps', download: false, active: true };
  return db;
}
function load() { try { const raw = localStorage.getItem(STORE_KEY); return raw ? JSON.parse(raw) : null; } catch { return null; } }
let DB = load() || seed();
function save() { try { localStorage.setItem(STORE_KEY, JSON.stringify(DB)); } catch { /* storage unavailable */ } }
function resetDemo() { localStorage.removeItem(STORE_KEY); DB = seed(); UI.tab = {}; location.hash = '#/'; route(); toast('Demo reset'); }

/* Transient UI state, not persisted. */
const UI = { tab: {}, filter: {}, search: '', player: { t: 532, playing: false }, menu: null, draft: null, acct: 'profile' };

const showById = id => DB.shows.find(s => s.id === id);
const epById = id => DB.episodes.find(e => e.id === id);
const showOf = e => showById(e.show);
const hostNames = s => s.hosts.map(h => h.name).join(' & ');
/* In a two-host show one host tells the story and the other reacts; they can swap per episode. */
function rolesFor(s, teller) {
  if (s.hosts.length < 2) return { teller: s.hosts[0], reactor: null };
  const t = s.hosts.find(h => h.voice === teller) || s.hosts.find(h => h.voice === s.teller) || s.hosts[0];
  return { teller: t, reactor: s.hosts.find(h => h !== t) };
}
const epRolesOf = e => rolesFor(showOf(e), e.teller);
const rolesText = r => r.reactor ? `${r.teller.name} tells · ${r.reactor.name} reacts` : r.teller.name;
const voiceById = id => VOICES.find(v => v.id === id);
const nowStamp = () => { const d = new Date(); return `Today ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
function log(e, who, text, kind = '') { e.history.unshift([nowStamp(), kind, who, text]); e.updated = 'just now'; }

function statusOf(e) {
  if (e.archived) return ['', 'Archived'];
  if (e.paused && e.stage === 'production') return ['', 'Paused'];
  switch (e.stage) {
    case 'production': return ['live info', STAGES[e.progress].active];
    case 'plan': return ['accent', 'Approve the plan'];
    case 'script': return ['accent', 'Approve the script'];
    case 'attention': return ['warn', 'Needs your decision'];
    case 'review': return ['accent', 'Ready to listen'];
    case 'accepted': return ['ok', `Accepted · v${e.accepted.version}`];
    default: return ['', 'Stopped'];
  }
}
const needsYou = e => !e.archived && ['plan', 'script', 'attention', 'review'].includes(e.stage);
const inProgress = e => !e.archived && e.stage === 'production';
const NEED_ACTION = { plan: 'Review plan', script: 'Review script', attention: 'Decide', review: 'Listen' };
const NEED_TEXT = {
  plan: 'The plan is ready. Approve it to start writing.',
  script: 'The script is written and fact-checked. Approve it to start recording.',
  attention: 'The story doesn’t fit the strict length. Choose how to continue.',
  review: 'Recorded. Check 3 spots and accept the episode.',
};

function advance(e) {
  if (e.stage === 'production') {
    e.spent = +(e.spent + STAGE_COST[e.progress]).toFixed(2);
    if (e.progress === 1 && e.planReview && !e.planApproved) { e.stage = 'plan'; log(e, 'Plan', 'Plan drafted and checked by the editor. Waiting for your approval.'); }
    else if (e.progress === 3 && e.scriptReview && !e.scriptApproved) { e.stage = 'script'; log(e, 'Fact-check', 'Script checked. Waiting for your approval before recording.'); }
    else if (e.progress < STAGES.length - 1) { e.progress += 1; log(e, STAGES[e.progress - 1].name, STAGES[e.progress - 1].done); }
    else { e.stage = 'review'; e.version = 1; log(e, 'Recording', 'Version 1 recorded · 29:48', 'ver'); }
  } else if (e.stage === 'plan') approvePlan(e);
  else if (e.stage === 'script') approveScript(e);
  else if (e.stage === 'attention') { e.stage = 'production'; e.progress = 2; }
  else if (e.stage === 'review') acceptEpisode(e);
  else if (e.stage === 'stopped') { e.stage = 'production'; log(e, 'You', 'Resumed from saved work', 'you'); }
  save();
}
function approveScript(e) {
  const changed = Object.keys(e.lineEdits).length;
  e.scriptApproved = true; e.stage = 'production'; e.progress = 4; e.lineNotes = {};
  log(e, 'You', `Approved the script${changed ? ` with ${plural(changed, 'changed line')}` : ''}`, 'you');
  if (changed) log(e, 'Fact-check', `${plural(changed, 'changed line')} checked against sources`);
  save();
}
function approvePlan(e) { e.planApproved = true; e.stage = 'production'; e.progress = 2; log(e, 'You', 'Approved the plan', 'you'); save(); }
function acceptEpisode(e, note) {
  e.accepted = { version: e.version, at: 'Today', note }; e.stage = 'accepted';
  log(e, 'You', `Accepted version ${e.version}${note ? ` · “${note}”` : ''}`, 'you'); save();
}

/* Background progress for episodes that are "running" in the prototype. */
setInterval(() => {
  let changed = false;
  DB.episodes.filter(e => e.auto && !e.paused && e.stage === 'production').forEach(e => {
    advance(e); changed = true;
    if (needsYou(e)) notify(`${e.title}: ${NEED_ACTION[e.stage].toLowerCase()}`, e.id);
  });
  if (changed) softRender();
}, 6000);
