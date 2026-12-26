{
const $ = i => document.getElementById(i);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt()};`);
const pct = (x, d = 1) => x == null ? '–' : `${x > 0 ? '+' : x < 0 ? '−' : ''}${Math.abs(x * 100).toFixed(d)}%`;
const usd = (x, d = 0) => `${x < 0 ? '−' : ''}$${Math.abs(x).toLocaleString('en-US', {minimumFractionDigits: d, maximumFractionDigits: d})}`;
const day = (s, o = {month: 'short', day: 'numeric', year: 'numeric'}) => new Date(s + 'T12:00').toLocaleDateString('en-US', o);
const median = a => { const b = [...a].sort((x, y) => x - y), n = b.length; return n ? (b[(n - 1) >> 1] + b[n >> 1]) / 2 : null; };
const NAMES = {'one-line': 'One line', brief: 'Brief', 'full-spec': 'Full spec'};
const pname = p => NAMES[p] || p;
const RANGES = [['1M', 21], ['2M', 42], ['1Y', 252], ['5Y', 1260], ['All', Infinity]];
let S, prompt = 'all', range = 'All', focus = null;

const colour = m => `var(--s${m.slot})`;
const model = k => S.models.find(m => m.key === k);
const startOf = () => { const n = RANGES.find(r => r[0] === range)[1]; return Math.max(0, S.sessions.length - 1 - n); };
const at = (r, i) => r.equity[i - r.from];
const ret = (r, i0, i) => { const a = at(r, Math.max(i0, r.from)), b = at(r, i); return a && b != null ? b / a - 1 : null; };
const last = () => S.sessions.length - 1;
const runsOf = (k, p = prompt) => S.runs.filter(r => r.model === k && (r.kind === 'baseline' || p === 'all' || r.prompt === p));
const mid = (k, p, i0 = startOf()) => median(runsOf(k, p).map(r => ret(r, i0, last())).filter(x => x != null));
function drawdown(r, i0) { let hi = 0, dd = 0; for (let i = Math.max(i0, r.from); i <= last(); i++) { const v = at(r, i); hi = Math.max(hi, v); dd = Math.min(dd, v / hi - 1); } return dd; }

function seg(el, items, cur, set) {
  el.innerHTML = items.map(([k, l, off]) => `<button data-k="${esc(k)}" aria-pressed="${k === cur}" ${off ? 'disabled' : ''}>${esc(l)}</button>`).join('');
  el.onclick = e => { const k = e.target.dataset?.k; if (k) { set(k); render(); el.querySelector(`[data-k="${k}"]`)?.focus(); } };
}
function ticks(lo, hi, n = 5) {
  const raw = (hi - lo) / n, p = 10 ** Math.floor(Math.log10(raw)), s = [1, 2, 2.5, 5, 10].map(x => x * p).find(x => x >= raw), out = [];
  for (let v = Math.ceil(lo / s) * s; v <= hi + 1e-12; v += s) out.push(Math.abs(v) < 1e-12 ? 0 : v);
  return out;
}

// One line chart, used on the home page and in each portfolio.
function draw(svg, series, i0, {band, tip, labels} = {}) {
  const W = svg.clientWidth, H = svg.clientHeight, n = last();
  if (!W || n < 1) { svg.innerHTML = W ? `<text x="${W / 2}" y="${H / 2}" text-anchor="middle">The first result arrives after the first day of trading.</text>` : ''; return; }
  const wide = labels && W > 640, m = {l: 50, r: wide ? 150 : 14, t: 14, b: 30};
  const all = series.flatMap(s => s.pts.filter(v => v != null)).concat(band ? band.lo.concat(band.hi).filter(v => v != null) : [], 0);
  let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi - lo || .02) * .06; lo -= pad; hi += pad;
  const x = i => m.l + (i - i0) / Math.max(1, n - i0) * (W - m.l - m.r), y = v => m.t + (hi - v) / (hi - lo) * (H - m.t - m.b);
  const path = p => { let d = '', pen = false; p.forEach((v, j) => { if (v == null) pen = false; else { d += `${pen ? 'L' : 'M'}${x(i0 + j).toFixed(1)} ${y(v).toFixed(1)}`; pen = true; } }); return d; };
  const T = ticks(lo, hi), dp = T.some(v => Math.abs(v * 100 % 1) > 1e-6 && Math.abs(v * 100 % 1) < 1 - 1e-6) ? 1 : 0;
  let h = T.map(v => `<line x1="${m.l}" x2="${W - m.r}" y1="${y(v)}" y2="${y(v)}" stroke="var(--${v ? 'line' : 'soft'})"/><text x="${m.l - 8}" y="${y(v) + 4}" text-anchor="end">${pct(v, dp)}</text>`).join('');
  const k = Math.max(1, Math.min(n - i0, Math.floor((W - m.l - m.r) / 120)));
  for (let j = 0; j <= k; j++) { const i = Math.round(i0 + (n - i0) * j / k); h += `<text x="${x(i)}" y="${H - 8}" text-anchor="${j ? j === k ? 'end' : 'middle' : 'start'}">${day(S.sessions[i], n - i0 > 260 ? {month: 'short', year: 'numeric'} : {month: 'short', day: 'numeric'})}</text>`; }
  if (band) { const up = band.hi.map((v, j) => v == null ? '' : `${x(i0 + j).toFixed(1)} ${y(v).toFixed(1)}`).filter(Boolean), dn = band.lo.map((v, j) => v == null ? '' : `${x(i0 + j).toFixed(1)} ${y(v).toFixed(1)}`).filter(Boolean).reverse();
    h += `<path d="M${up.concat(dn).join('L')}Z" fill="${band.colour}" opacity=".18"/>`; }
  h += series.map(s => `<path d="${path(s.pts)}" fill="none" stroke="${s.colour}" stroke-width="${s.thin ? 1.25 : 2.25}" stroke-linejoin="round" ${s.dash ? 'stroke-dasharray="6 4"' : ''} opacity="${s.dim ? .25 : 1}"/>`).join('');
  if (wide) {
    const L = series.filter(s => s.pts.at(-1) != null).map(s => ({s, y: y(s.pts.at(-1))})).sort((a, b) => a.y - b.y);
    L.forEach((l, i) => { if (i) l.y = Math.max(l.y, L[i - 1].y + 17); });
    for (let i = L.length - 1, max = H - m.b; i >= 0; i--) { L[i].y = Math.min(L[i].y, max); max = L[i].y - 17; }
    h += L.map(l => `<line x1="${x(n) + 2}" y1="${y(l.s.pts.at(-1))}" x2="${x(n) + 11}" y2="${l.y}" stroke="${l.s.colour}" stroke-width="1.5" opacity="${l.s.dim ? .3 : 1}"/><text class="end" x="${x(n) + 14}" y="${l.y + 4}" opacity="${l.s.dim ? .4 : 1}">${esc(l.s.name)}</text>`).join('');
  }
  svg.innerHTML = h + '<g class="x"></g>';
  if (!tip) return;
  svg.onpointerleave = () => { tip.hidden = true; svg.querySelector('.x').innerHTML = ''; };
  svg.onpointermove = svg.onpointerdown = e => {
    const px = e.clientX - svg.getBoundingClientRect().left, j = Math.max(0, Math.min(n - i0, Math.round((px - m.l) / (W - m.l - m.r) * (n - i0)))), X = x(i0 + j);
    const rows = series.filter(s => s.pts[j] != null).sort((a, b) => b.pts[j] - a.pts[j]);
    svg.querySelector('.x').innerHTML = `<line x1="${X}" x2="${X}" y1="${m.t}" y2="${H - m.b}" stroke="var(--ink)"/>` + rows.map(s => `<circle cx="${X}" cy="${y(s.pts[j])}" r="4" fill="${s.colour}" stroke="var(--paper)" stroke-width="2"/>`).join('');
    tip.innerHTML = `<div>${day(S.sessions[i0 + j])}</div>` + rows.map(s => `<div><span class="sw" style="--c:${s.colour}"></span>${esc(s.name)}<b>${pct(s.pts[j])}</b></div>`).join('');
    tip.hidden = false; const w = tip.offsetWidth; tip.style.left = `${X + 14 + w > W ? Math.max(0, X - 14 - w) : X + 14}px`;
  };
}

const curve = (rs, i0, f) => { const out = []; for (let i = i0; i <= last(); i++) { const v = rs.map(r => i < r.from ? null : ret(r, i0, i)).filter(x => x != null); out.push(v.length ? f(v) : null); } return out; };

function drawHome() {
  const i0 = startOf(), list = S.models.filter(m => m.kind === 'model' || m.key === 'spy' || m.key === 'random');
  const series = list.filter(m => runsOf(m.key).length).map(m => ({name: m.key === 'spy' ? 'S&P 500' : m.label, colour: m.key === 'spy' ? 'var(--ink)' : colour(m), dash: m.key === 'random', dim: focus && focus !== m.key && m.key !== 'spy', pts: curve(runsOf(m.key), i0, median)}));
  const f = focus && model(focus), band = f && {lo: curve(runsOf(f.key), i0, v => Math.min(...v)), hi: curve(runsOf(f.key), i0, v => Math.max(...v)), colour: colour(f)};
  draw($('chart').firstElementChild, series, i0, {band, tip: $('tip'), labels: true});
  $('chart-note').textContent = f ? `The line is ${f.label}'s middle run. The shaded area spans its worst to best run.` : 'Each line is the middle run. Select a name to see the spread between its best and worst runs.';
}

function render() {
  const i0 = startOf(), n = last(), spy = mid('spy', 'all', i0), models = S.models.filter(m => m.kind === 'model');
  seg($('prompt-pick'), [['all', 'All prompts'], ...S.prompts.map(p => [p.key, pname(p.key)])], prompt, k => prompt = k);
  seg($('range-pick'), RANGES.map(([k, d], i) => [k, k, k !== 'All' && n < (i ? RANGES[i - 1][1] + 1 : 2)]), range, k => range = k);
  $('legend').innerHTML = [...models, model('spy'), model('random')].map(m => `<button data-k="${esc(m.key)}" aria-pressed="${focus === m.key}" ${m.key === 'spy' ? 'disabled style="opacity:1"' : ''}><span class="sw ${m.key === 'random' ? 'dash' : ''}" style="--c:${m.key === 'spy' ? 'var(--ink)' : colour(m)}"></span>${esc(m.key === 'spy' ? 'S&P 500' : m.label)}</button>`).join('');
  $('legend').onclick = e => { const k = e.target.closest('button')?.dataset.k; if (k) { focus = focus === k ? null : k; render(); $('legend').querySelector(`[data-k="${k}"]`).focus(); } };
  drawHome();
  if (n < 1) { $('strips').innerHTML = $('matrix').innerHTML = '<p>Nothing to rank yet.</p>'; return; }

  const rows = S.models.map(m => ({m, rs: runsOf(m.key).map(r => ({r, v: ret(r, i0, n)})).filter(x => x.v != null)})).filter(x => x.rs.length)
    .map(x => ({...x, mid: median(x.rs.map(q => q.v)), dd: median(x.rs.map(q => drawdown(q.r, i0)))})).sort((a, b) => b.mid - a.mid);
  const vs = rows.flatMap(r => r.rs.map(q => q.v)), lo = Math.min(...vs), hi = Math.max(...vs), X = v => 2 + (v - lo) / (hi - lo || 1) * 96;
  $('strips').innerHTML = `<div class="strip head"><span></span><span>Return per run. Dashed line: S&amp;P 500</span><span>Middle run</span><span>Worst to best</span><span>Drawdown</span></div>` + rows.map(({m, rs, mid, dd}) =>
    `<div class="strip ${m.kind === 'baseline' ? 'base' : ''}" style="--c:${colour(m)}"><span class="who"><span class="sw"></span>${esc(m.label)}</span><div class="track"><span class="zero" style="left:${X(spy)}%"></span>${rs.map(({r, v}) =>
      `<a href="#p-${esc(r.id)}" style="left:${X(v)}%" aria-label="${esc(m.label)} ${r.prompt ? esc(pname(r.prompt)) : ''} run ${r.run}: ${pct(v)}" title="${r.prompt ? esc(pname(r.prompt)) + ', ' : ''}run ${r.run}: ${pct(v)}"></a>`).join('')}${rs.length > 1 ? `<i style="left:${X(mid)}%"></i>` : ''}</div><span class="big">${pct(mid)}</span><span>${rs.length > 1 ? `${pct(Math.min(...rs.map(q => q.v)), 0)} to ${pct(Math.max(...rs.map(q => q.v)), 0)}` : ''}</span><span>${pct(dd, 0)}</span></div>`).join('');

  const grid = models.map(m => ({m, v: S.prompts.map(p => mid(m.key, p.key, i0))})), g = grid.flatMap(r => r.v).filter(v => v != null).concat(0), a = Math.min(...g), b = Math.max(...g), P = v => (v - a) / (b - a || 1) * 100;
  $('matrix').innerHTML = `<table><thead><tr><th>Model</th>${S.prompts.map(p => `<th>${esc(pname(p.key))}<br>${p.text.split(/\s+/).length} words</th>`).join('')}</tr></thead><tbody>${grid.map(({m, v}) =>
    `<tr><th>${esc(m.label)}</th>${v.map(x => `<td class="v"><div class="cell"><span class="big">${pct(x)}</span><span class="bar" style="--z:${P(0)}%;--c:${colour(m)}">${x == null ? '' : `<b style="left:${Math.min(P(x), P(0))}%;width:${Math.abs(P(x) - P(0))}%"></b>`}</span></div></td>`).join('')}</tr>`).join('')}</tbody></table>`;
}

function once() {
  const n = last(), models = S.models.filter(m => m.kind === 'model'), demo = S.mode === 'demo', noun = demo ? 'stand-ins' : 'models';
  if (demo) { $('banner').hidden = false; $('banner').textContent = 'Rehearsal: these are random traders on past prices, not AI models. Real results begin when the experiment goes live.'; }
  const spy = n > 0 ? mid('spy', 'all', 0) : 0, up = n > 0 ? models.filter(m => mid(m.key, 'all', 0) > spy).length : 0;
  $('headline').textContent = n < 1 ? (n < 0 ? 'The clock has not started yet' : 'The first orders are in') :
    `After ${n} trading day${n > 1 ? 's' : ''}, ${up === 0 ? `none of the ${models.length} ${noun} are` : up === models.length ? `all ${up} ${noun} are` : `${up} of ${models.length} ${noun} ${up === 1 ? 'is' : 'are'}`} beating the S&P 500`;
  $('lede').textContent = demo ? `This is the finished site with made-up traders. In the live version, AI models each get ${usd(S.cash)} of pretend money and one chance to trade every evening, with the same tools, information and rules.` : `${models.length} AI models each get ${usd(S.cash)} of pretend money and one chance to trade every evening. Same tools, same information, same rules. ${S.start && n >= 0 ? `Running since ${day(S.start)}.` : ''}`;
  $('prompt-text').innerHTML = S.prompts.map(p => `<details><summary>Read the “${esc(pname(p.key))}” prompt</summary><div class="ptext">${esc(p.text)}</div></details>`).join('');
  $('trades-note').textContent = S.feed.length ? `Decided after the ${day(S.feed[0].session)} close, to fill at the ${day(S.next)} open. The largest changes are shown first.` : 'No orders are waiting for the next open.';
  $('feed').innerHTML = S.feed.map(f => { const r = S.runs.find(r => r.id === f.pid), m = model(r.model);
    return `<article class="ticket"><a href="#p-${esc(f.pid)}">${esc(m.label)}, ${esc(pname(r.prompt))}, run ${r.run}</a><p>${esc(f.summary)}</p>${f.orders.slice(0, 5).map(order).join('')}${f.orders.length > 5 ? `<div class="look">and ${f.orders.length - 5} more</div>` : ''}</article>`; }).join('');
  $('manifests').innerHTML = S.manifests.length ? `<table><thead><tr><th>Evening</th><th>Fingerprint</th><th>Proofs</th></tr></thead><tbody>${S.manifests.slice(0, 6).map(m =>
    `<tr><td>${day(m.session, {month: 'short', day: 'numeric'})}${m.valid ? '' : '<br>late, no trades'}</td><td class="hash" title="${esc(m.sha)}">${esc(m.sha.slice(0, 16))}…</td><td>${demo ? 'none in rehearsal' : `<a href="proofs/${esc(m.session)}.json">file</a> ${m.proofs.map((p, i) => `<a href="proofs/${esc(p)}">${i + 1}</a>`).join(' ')}`}</td></tr>`).join('')}</tbody></table>` : '<p>The first fingerprint appears after the first evening.</p>';
  const R = S.rules, B = S.budget;
  $('rule-list').innerHTML = [['What they can trade', 'Any stock or fund on a US exchange, long or short, including leveraged, bond, commodity and crypto funds. No options.'],
    ['When they trade', 'They decide after the close. Orders fill at the next trading day’s opening price, so speed is worth nothing.'],
    ['What it costs', '0.05% per side for heavily traded names, 0.25% for thinner ones, 1% for illiquid ones. One order is capped at 1% of a stock’s daily volume.'],
    ['Borrowing', `Up to ${R.max_leverage} times equity at ${pct(R.margin_rate, 0).slice(1)} a year. Shorts cost ${pct(R.short_fee, 0).slice(1)} a year. Below ${pct(R.maintenance, 0).slice(1)} equity, the broker cuts positions.`],
    ['What they can look up', `Prices, news, web pages and company filings, in up to ${B.max_tool_rounds} rounds. The same lookup returns the same answer to everyone that night.`],
    ['What they remember', 'Only their own notes, rewritten each evening, and their current holdings.'],
    ['When something breaks', 'An outage, a refusal or an invalid answer counts as no trade and stays on the record. A failed call gets one more try that evening. No portfolio is ever restarted.'],
    ['What is not modelled', 'Taxes, interest on idle cash, hard-to-borrow fees and the effect of an order on the price.']].map(([a, b]) => `<div><dt>${a}</dt><dd>${b}</dd></div>`).join('');
}
const order = o => `<div class="ord"><b>${o.action === 'buy' ? 'Buy' : o.action === 'sell' ? 'Sell' : 'Close'}</b><span>${esc(o.symbol)}</span><span>${o.action === 'close' ? 'whole position' : usd(o.usd)}</span></div>`;

let open = null;
async function book(id) {
  const r = S.runs.find(r => r.id === id); if (!r) { location.hash = 'top'; return; }
  open = id; const m = model(r.model), el = $('book'); el.innerHTML = '<p>Loading…</p>';
  let d = S.details?.[id]; if (!d) try { const q = await fetch(`data/p/${encodeURIComponent(id)}.json`); if (!q.ok) throw 0; d = await q.json(); } catch { el.innerHTML = '<p>This portfolio could not be loaded. <a href="#top">Back to all models</a></p>'; return; }
  if (open !== id) return;
  const eq = r.equity.at(-1), total = eq / S.cash - 1, sibs = S.runs.filter(x => x.model === r.model && x.prompt === r.prompt);
  const looks = {price_history: a => `prices for ${(a.symbols || []).join(', ')}`, search_news: a => `news on “${a.query}”`, company_news: a => `${a.symbol} news`, read_page: a => a.url, fundamentals: a => `${a.symbol} filings`};
  const look = c => { try { return looks[c.name] ? looks[c.name](c.args || {}) : c.name; } catch { return c.name; } };
  el.innerHTML = `<a href="#top">Back to all models</a><h2 style="margin-top:14px">${esc(m.label)}${r.prompt ? `, ${esc(pname(r.prompt))}` : ''}, run ${r.run}</h2>
  ${sibs.length > 1 ? `<div class="runs">${sibs.map(x => `<a href="#p-${esc(x.id)}" ${x.id === id ? 'aria-current="true"' : ''}>Run ${x.run}</a>`).join('')}</div>` : ''}
  <div class="stats"><div><b class="big">${usd(eq)}</b><span>equity</span></div><div><b class="big">${pct(total)}</b><span>since the start</span></div><div><b class="big">${usd(d.cash)}</b><span>cash</span></div><div><b class="big">${r.trades}</b><span>trades filled</span></div>${r.kind === 'model' ? `<div><b class="big">${r.answered}/${r.nights}</b><span>evenings answered</span></div>` : ''}</div>
  <div style="position:relative"><svg id="mini" role="img" aria-label="Return of this run against the S&amp;P 500"></svg><div id="tip2" hidden></div></div>
  <p class="note">This run against the S&amp;P 500${sibs.length > 1 ? '. Thin lines are the other runs with the same model and prompt.' : '.'}</p>
  <h3>Holdings</h3><div class="scroll">${d.positions.length ? `<table><thead><tr><th>Symbol</th><th class="n">Value</th><th class="n">Share of equity</th><th class="n">Gain</th></tr></thead><tbody>${d.positions.sort((a, b) => Math.abs(b.qty * b.px) - Math.abs(a.qty * a.px)).map(p =>
    `<tr><td>${esc(p.symbol)}${p.qty < 0 ? ' (short)' : ''}</td><td class="n">${usd(p.qty * p.px)}</td><td class="n">${(p.qty * p.px / eq * 100).toFixed(1)}%</td><td class="n">${pct((p.px / p.cost - 1) * Math.sign(p.qty))}</td></tr>`).join('')}</tbody></table>` : '<p>All cash.</p>'}</div>
  ${d.notes ? `<h3>Notes to itself</h3><div class="ptext">${esc(d.notes)}</div>` : ''}
  <h3>Decisions</h3>${d.decisions.map((x, i) => `<details ${i ? '' : 'open'}><summary>${day(x.session)}: ${x.status !== 'ok' ? `no trade (${esc(x.status)})` : x.orders.length ? `${x.orders.length} order${x.orders.length > 1 ? 's' : ''}` : 'no trade'}</summary>
    <p>${esc(x.summary)}</p>${x.orders.map(o => order(o) + (o.reason ? `<div class="look">${esc(o.reason)}</div>` : '')).join('')}${x.looked.length ? `<p class="look">Looked up ${x.looked.map(c => esc(look(c))).join('; ')}</p>` : ''}<p class="hash look">${esc(x.sha)}</p></details>`).join('')}
  <h3>Recent fills</h3><div class="scroll"><table><thead><tr><th>Day</th><th>Symbol</th><th class="n">Shares</th><th class="n">Price</th><th class="n">Amount</th></tr></thead><tbody>${d.trades.slice(0, 40).map(t =>
    `<tr><td>${day(t.session, {month: 'short', day: 'numeric'})}</td><td>${esc(t.symbol)}</td><td class="n">${t.qty.toLocaleString('en-US', {maximumFractionDigits: 2})}</td><td class="n">${t.price ? t.price.toFixed(2) : '–'}</td><td class="n">${t.qty ? usd(t.usd) : esc(t.note)}</td></tr>`).join('')}</tbody></table></div>`;
  $('tip2').style.cssText = 'position:absolute;top:8px;pointer-events:none;background:var(--paper);border:1.5px solid var(--ink);padding:8px 11px;font-size:14px';
  mini(r, sibs);
}
function mini(r, sibs) {
  const svg = $('mini'); if (!svg) return; const m = model(r.model), i0 = r.from;
  draw(svg, [...sibs.filter(x => x !== r).map(x => ({name: `Run ${x.run}`, colour: colour(m), thin: true, dim: true, pts: curve([x], i0, v => v[0])})),
    ...(r.model === 'spy' ? [] : [{name: 'S&P 500', colour: 'var(--ink)', pts: curve(runsOf('spy'), i0, v => v[0])}]), {name: 'This run', colour: colour(m), pts: curve([r], i0, v => v[0])}], i0, {tip: $('tip2')});
}
function route() {
  const h = location.hash.slice(1), b = h.startsWith('p-');
  $('home').hidden = $('home-head').hidden = b; $('book').hidden = !b; document.querySelector('header').style.paddingBottom = b ? '0' : '';
  if (b) { scrollTo({top: 0, behavior: 'instant'}); book(h.slice(2)); } else { open = null; if (h && $(h)) $(h).scrollIntoView(); else if (h === 'top') scrollTo(0, 0); }
}
fetch('data/state.json').then(r => { if (!r.ok) throw 0; return r.json(); }).then(s => {
  S = s; once(); render(); addEventListener('hashchange', route); route();
  let w = 0; const ro = new ResizeObserver(() => { if (innerWidth === w) return; w = innerWidth; drawHome(); if (open) { const r = S.runs.find(r => r.id === open); mini(r, S.runs.filter(x => x.model === r.model && x.prompt === r.prompt)); } }); ro.observe(document.body);
}).catch(e => { console.error(e); $('headline').textContent = 'The results could not be loaded'; $('lede').textContent = 'Reload the page to try again.'; });
}
