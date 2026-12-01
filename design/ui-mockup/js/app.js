/* Router and prototype controls. */

let lastPath = null;
function route(keepScroll) {
  stopPlayback();
  const path = location.hash.replace(/^#\/?/, '').split('?')[0];
  const [a, b, c] = path.split('/');
  if (!(a === 'show' && c === 'settings') && a !== 'new-show') UI.sd = null;
  if (path !== lastPath) { UI.menu = null; if (a !== 'show') UI.search = ''; }
  if (a === 'show' && c === 'settings') openShowEditor(b);
  else if (a === 'show') renderShow(b);
  else if (a === 'new-show') openShowEditor(null);
  else if (a === 'new') openComposer();
  else if (a === 'e') renderEpisode(b);
  else if (a === 'account') renderAccount();
  else renderHome();
  renderSide();
  renderProto();
  if (!keepScroll && path !== lastPath) window.scrollTo(0, 0);
  lastPath = path;
}
window.addEventListener('hashchange', () => route());

function renderProto() {
  const [a, id] = location.hash.replace(/^#\/?/, '').split('/');
  const e = a === 'e' && epById(id);
  const next = e && !['accepted'].includes(e.stage) && !e.paused;
  $('#proto').innerHTML = `<div class="proto-h">Prototype</div>
    ${next ? `<button class="next" onclick="advance(epById('${id}'));route(true)">Next step →</button>` : ''}
    <button onclick="resetDemo()">Reset demo data</button>`;
}

route();
