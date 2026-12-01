/* Account: profile, usage & billing, data & privacy. */

function renderAccount() {
  const a = DB.account, tab = UI.acct;
  const tabs = [['profile', 'Profile'], ['billing', 'Usage & billing'], ['data', 'Data & privacy']];
  let body;
  if (tab === 'profile') body = `
    <div class="card form-card"><h2>Profile</h2><p class="lead">How Podgen knows you.</p>
      <div class="grid2">
        <div class="field"><label class="label">Name</label><input class="input" value="${attr(a.name)}" oninput="DB.account.name=this.value;save()"></div>
        <div class="field"><label class="label">Email</label><input class="input" value="${attr(a.email)}" oninput="DB.account.email=this.value;save()"></div>
      </div>
      <div class="field"><label class="label">Interface language</label><select class="input" style="max-width:280px" onchange="DB.account.uiLang=this.value;save()">${LANGUAGES.map(l => `<option ${l === a.uiLang ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <div class="small muted" style="margin-top:6px">Episode language is set per show.</div></div>
    </div>
    <div class="card form-card"><h2>Notifications</h2><p class="lead">Email me when…</p>
      ${[['needs', 'An episode needs my decision or approval'], ['ready', 'An episode is ready to listen'], ['weekly', 'Weekly summary of spending']].map(([k, t]) => `<label class="toggle" style="margin-top:12px"><input type="checkbox" ${a.notify[k] ? 'checked' : ''} onchange="DB.account.notify.${k}=this.checked;save()"><span class="sw"></span>${t}</label>`).join('')}
    </div>`;
  else if (tab === 'billing') {
    const spent = monthSpent(), eps = DB.episodes.filter(e => e.spent > 0);
    body = `
    <div class="grid2" style="margin-bottom:16px">
      <div class="card pad"><span class="label">Balance</span><div class="big-num" style="margin:6px 0 12px">${money(a.balance)}</div><button class="btn white" onclick="DB.account.balance+=25;DB.account.payments.unshift(['Today','Top-up',25]);save();toast('Added $25.00');route(true)">Add $25</button></div>
      <div class="card pad spend"><span class="label">This month</span><div class="big-num" style="margin:6px 0 4px">${money(spent)}</div>
        <div class="track"><i style="width:${Math.min(100, spent / a.monthLimit * 100)}%"></i></div><div class="small muted">of your $${a.monthLimit} monthly limit</div></div>
    </div>
    <div class="card form-card"><h2>Limits</h2><p class="lead">Podgen never spends past these without asking.</p>
      <div class="field"><label class="label">Monthly limit</label><div class="seg" style="max-width:420px">${[25, 50, 100, 200].map(v => `<button class="${a.monthLimit === v ? 'on' : ''}" onclick="DB.account.monthLimit=${v};save();route(true)">$${v}</button>`).join('')}</div></div>
      <label class="toggle" style="margin-top:16px"><input type="checkbox" ${a.askOver ? 'checked' : ''} onchange="DB.account.askOver=this.checked;save()"><span class="sw"></span>Ask me before an episode goes over its estimate</label>
    </div>
    <div class="card form-card"><h2>Cost by episode</h2><p class="lead">What each episode cost, by step. Paused and stopped episodes are not charged after stopping.</p>
      <table class="table"><thead><tr><th>Episode</th><th class="r">Research & writing</th><th class="r">Checks</th><th class="r">Recording</th><th class="r">Total</th></tr></thead><tbody>
      ${eps.map(e => `<tr><td><a href="#/e/${e.id}"><b>${esc(e.title)}</b></a><div class="small muted">${esc(showOf(e).name)} · ${esc(e.updated)}</div></td><td class="r">${money(e.spent * .45)}</td><td class="r">${money(e.spent * .2)}</td><td class="r">${money(e.spent * .35)}</td><td class="r"><b>${money(e.spent)}</b></td></tr>`).join('')}
      </tbody></table>
    </div>
    <div class="card form-card"><h2>Payments</h2>
      <table class="table" style="margin-top:8px"><tbody>${a.payments.map(([d, t, v]) => `<tr><td>${d}</td><td>${t}</td><td class="r"><b>${money(v)}</b></td><td class="r"><a class="small muted" href="javascript:void 0" onclick="toast('Receipt downloaded')">Receipt</a></td></tr>`).join('')}</tbody></table>
    </div>`;
  } else body = `
    <div class="card form-card"><h2>Your data</h2><p class="lead">Episodes, scripts, recordings and the materials you uploaded.</p>
      <button class="btn" onclick="toast('Preparing your export. We’ll email a link.')">Export everything</button>
      <div class="field" style="margin-top:20px"><label class="label">Keep research, drafts and uploads for</label>
        <div class="seg" style="max-width:420px">${['90 days', '1 year', 'Forever'].map(v => `<button class="${a.retention === v ? 'on' : ''}" onclick="DB.account.retention='${v}';save();route(true)">${v}</button>`).join('')}</div>
        <div class="small muted" style="margin-top:8px">Accepted episodes and their files are always kept until you delete them.</div></div>
    </div>
    <div class="card form-card"><h2>Uploaded materials</h2><p class="lead">Files you uploaded are used only for your shows. They’re never used to train models or shared with other users.</p>
      ${DB.episodes.flatMap(e => e.materials.filter(m => !m.link).map(m => `<div class="mat"><span>📄</span><span class="grow">${esc(m.name)}</span><span class="small muted">${esc(e.title.slice(0, 36))}…</span><button class="btn sm ghost" onclick="toast('Deleted. Episodes that used it keep their recordings.')">Delete</button></div>`)).join('') || '<div class="small muted">No uploads.</div>'}
    </div>
    <div class="card form-card"><h2 class="danger">Delete account</h2><p class="lead">Deletes all shows, episodes, recordings and uploads. Unused balance is refunded.</p>
      <button class="btn danger-btn" onclick="confirmDeleteAccount()">Delete account</button>
    </div>`;
  $('#app').innerHTML = `<div class="page narrow">
    <h1 style="margin-bottom:20px">Account</h1>
    <div class="ftabs acct-tabs" style="display:inline-flex">${tabs.map(([k, n]) => `<button class="${tab === k ? 'on' : ''}" onclick="UI.acct='${k}';route(true)">${n}</button>`).join('')}</div>
    ${body}
  </div>`;
}
function confirmDeleteAccount() {
  modal(`<h2>Delete your account?</h2><p>This can’t be undone. Export your data first if you want to keep it.</p>
    <div class="foot"><button class="btn" onclick="closeModal()">Cancel</button><button class="btn danger-btn" onclick="closeModal();toast('Not available in the prototype')">Delete account</button></div>`);
}
