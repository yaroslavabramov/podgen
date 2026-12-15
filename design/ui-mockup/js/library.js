/* Sidebar, Home and show pages. */

function monthSpent() { return DB.episodes.reduce((a, e) => a + (e.updated.startsWith('Oct') ? 0 : e.spent), 0); }

function renderSide() {
  const h = location.hash;
  const needs = DB.episodes.filter(needsYou).length;
  const spent = monthSpent(), limit = DB.account.monthLimit;
  $('#side').innerHTML = `
    <a class="logo" href="#/"><span class="logo-mark"><i style="height:8px"></i><i style="height:15px"></i><i style="height:11px"></i></span>Podgen</a>
    <a class="btn grad" href="#/new">New episode</a>
    <a class="nav-item ${h === '' || h === '#/' ? 'on' : ''}" href="#/"><span class="ico">⌂</span>Home${needs ? `<span class="badge">${needs}</span>` : ''}</a>
    <div class="side-h">Shows</div>
    ${DB.shows.map(s => {
      const n = DB.episodes.filter(e => e.show === s.id && needsYou(e)).length;
      const on = h.startsWith(`#/show/${s.id}`) || (h.startsWith('#/e/') && epById(h.split('/')[2])?.show === s.id);
      return `<a class="nav-item ${on ? 'on' : ''}" href="#/show/${s.id}">${coverOf(s, 'mini')}${esc(s.name)}${n ? `<span class="badge">${n}</span>` : ''}</a>`;
    }).join('')}
    <a class="nav-item" href="#/new-show"><span class="ico">＋</span><span class="muted">New show</span></a>
    <div class="side-foot">
      <div class="meter">This month · ${money(spent)} of $${limit}<div class="track"><i style="width:${Math.min(100, spent / limit * 100)}%"></i></div></div>
      <a class="nav-item ${h.startsWith('#/account') ? 'on' : ''}" href="#/account"><span class="avatar" style="width:24px;height:24px;font-size:10px">YA</span>Account</a>
    </div>`;
}

function epRow(e) {
  const s = showOf(e), id = 'm-' + e.id;
  return `<div class="ep-row" onclick="location.hash='#/e/${e.id}'">
    ${coverOf(e)}
    <div style="min-width:0"><div class="t">${esc(e.title)}</div><div class="q">${esc(s.name)} · ${e.minutes} min · ${esc(e.question)}</div></div>
    <div>${chip(statusOf(e))}</div>
    <div class="when">${esc(e.updated)}</div>
    <div style="position:relative"><button class="kebab" onclick="toggleMenu(event,'${id}')">⋯</button>
      ${UI.menu === id ? `<div class="menu" onclick="event.stopPropagation()">
        <button onclick="duplicateBrief('${e.id}')">New episode from this brief</button>
        <button onclick="toggleArchive('${e.id}')">${e.archived ? 'Restore from archive' : 'Archive'}</button>
      </div>` : ''}
    </div>
  </div>`;
}

function needsCard(list) {
  if (!list.length) return '';
  return `<div class="card pad needs">
    <div class="row" style="justify-content:space-between;margin-bottom:6px"><h2>Needs you</h2><span class="small muted">${plural(list.length, 'episode')}</span></div>
    ${list.map(e => `<div class="need-row">${coverOf(e)}<div class="grow"><b>${esc(e.title)}</b><div class="small muted">${NEED_TEXT[e.stage]}</div></div><a class="btn sm ${e.stage === 'review' ? 'grad' : 'white'}" href="#/e/${e.id}">${NEED_ACTION[e.stage]}</a></div>`).join('')}
  </div>`;
}

function greeting() { const h = new Date().getHours(); return h >= 5 && h < 12 ? 'Good morning' : h >= 12 && h < 18 ? 'Good afternoon' : 'Good evening'; }
function renderHome() {
  const live = DB.episodes.filter(inProgress);
  const recent = DB.episodes.filter(e => !e.archived && !needsYou(e) && !inProgress(e)).slice(0, 4);
  $('#app').innerHTML = `<div class="page">
    <div class="page-head"><div><h1>${greeting()}</h1><div class="muted" style="margin-top:8px">Here’s what’s happening with your shows.</div></div></div>
    ${needsCard(DB.episodes.filter(needsYou))}
    ${live.length ? `<div class="label" style="margin:0 0 10px">In progress</div><div class="card" style="margin-bottom:26px">${live.map(epRow).join('')}</div>` : ''}
    <div class="label" style="margin:0 0 10px">Your shows</div>
    <div class="home-grid" style="margin-bottom:26px">${DB.shows.map(s => {
      const eps = DB.episodes.filter(e => e.show === s.id && !e.archived);
      return `<div class="card show-card" onclick="location.hash='#/show/${s.id}'">${coverOf(s)}<div style="min-width:0"><h3 style="font-size:16px">${esc(s.name)}</h3><div class="small muted" style="margin-top:2px">${plural(eps.length, 'episode')} · ${s.format === 'Solo' ? 'Solo' : 'Two hosts'} · ~${s.minutes} min</div><div class="small muted">${esc(s.desc)}</div></div></div>`;
    }).join('')}</div>
    <div class="label" style="margin:0 0 10px">Recent</div>
    <div class="card">${recent.map(epRow).join('')}</div>
  </div>`;
}

const FILTERS = [['all', 'All'], ['needs', 'Needs you'], ['live', 'In progress'], ['accepted', 'Accepted'], ['stopped', 'Stopped'], ['archived', 'Archived']];
const filterFn = {
  all: e => !e.archived, needs: needsYou, live: inProgress,
  accepted: e => !e.archived && e.stage === 'accepted', stopped: e => !e.archived && e.stage === 'stopped', archived: e => e.archived,
};

function renderShow(id) {
  const s = showById(id); if (!s) return renderHome();
  const f = UI.filter[id] || 'all', q = UI.search.trim().toLowerCase();
  const eps = DB.episodes.filter(e => e.show === id);
  const list = eps.filter(filterFn[f]).filter(e => !q || (e.title + ' ' + e.question).toLowerCase().includes(q));
  $('#app').innerHTML = `<div class="page">
    <div class="show-hero">
      ${coverOf(s)}
      <div style="flex:1;min-width:0">
        <h1>${esc(s.name)}</h1>
        <div class="muted" style="margin-top:6px">${esc(s.desc)}</div>
        <div class="meta"><span>${s.format === 'Solo' ? 'Solo' : 'Two hosts'} · ${esc(hostNames(s))}</span><span>·</span><span>${s.style}</span><span>·</span><span>~${s.minutes} min</span><span>·</span><span>${s.lang}</span></div>
      </div>
      <div class="row"><a class="btn" href="#/show/${id}/settings">Show settings</a><a class="btn grad" href="#/new?show=${id}">New episode</a></div>
    </div>
    ${needsCard(eps.filter(needsYou))}
    <div class="filters">
      <div class="ftabs">${FILTERS.map(([k, n]) => { const c = eps.filter(filterFn[k]).length; return `<button class="${f === k ? 'on' : ''}" onclick="UI.filter['${id}']='${k}';route(true)">${n}<span class="c">${c}</span></button>`; }).join('')}</div>
      <div class="search"><input id="search" placeholder="Search episodes" value="${attr(UI.search)}" oninput="UI.search=this.value;renderShowList('${id}')"></div>
    </div>
    <div class="card" id="epList">${list.length ? list.map(epRow).join('') : `<div class="empty-list">${q ? 'No episodes match your search.' : 'Nothing here yet.'}</div>`}</div>
  </div>`;
}
function renderShowList(id) {
  const f = UI.filter[id] || 'all', q = UI.search.trim().toLowerCase();
  const list = DB.episodes.filter(e => e.show === id).filter(filterFn[f]).filter(e => !q || (e.title + ' ' + e.question).toLowerCase().includes(q));
  $('#epList').innerHTML = list.length ? list.map(epRow).join('') : `<div class="empty-list">No episodes match your search.</div>`;
}

function toggleArchive(id) {
  const e = epById(id); e.archived = !e.archived; UI.menu = null; save();
  toast(e.archived ? 'Archived. Find it under the Archived filter.' : 'Restored'); route(true);
}
function duplicateBrief(id) {
  const e = epById(id); UI.menu = null;
  UI.draft = { show: e.show, teller: e.teller, topic: e.question, materials: clone(e.materials), minutes: e.minutes, planReview: e.planReview, scriptReview: e.scriptReview };
  if (location.hash === '#/new') route(); else location.hash = '#/new';
}
