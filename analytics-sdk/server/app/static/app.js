'use strict';
const $ = (id) => document.getElementById(id);
const range = $('range');
const money = new Intl.NumberFormat('en-KE', { maximumFractionDigits: 2 });
const show = (value) => (value === null ? '—' : money.format(value));
const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Africa/Nairobi';
const iso = (d) => new Intl.DateTimeFormat('en-CA', { timeZone: zone }).format(d);
let latest = 0;

// Data from client systems is only ever inserted as text, never as HTML.
function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function api(path, body) {
  const form = body instanceof FormData;
  const res = await fetch(path, body === undefined ? {} : {
    method: 'POST',
    headers: form ? {} : { 'Content-Type': 'application/json' },
    body: form ? body : JSON.stringify(body),
  });
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) throw Object.assign(new Error(typeof data?.detail === 'string' ? data.detail : 'Imeshindikana. Jaribu tena.'), { status: res.status, errors: data?.detail?.errors });
  return data;
}

function signedOut(message = '') {
  $('app').hidden = true;
  $('login').hidden = false;
  $('login-error').textContent = message;
}

function signedIn(email) {
  $('login').hidden = true;
  $('app').hidden = false;
  $('who').textContent = email;
  resetImport();
  view('reports');
  preset(30);
}

function preset(days) {
  const today = new Date();
  range.to.value = iso(today);
  range.from.value = iso(new Date(today.getTime() - (days - 1) * 86400000));
  document.querySelectorAll('[data-days]').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.days) === days)));
  load();
}

async function load() {
  const request = ++latest;
  $('app').classList.add('loading');
  $('error').textContent = '';
  try {
    const query = new URLSearchParams({ from: range.from.value, to: range.to.value, tz: zone });
    const report = await api(`/v1/reports/summary?${query}`);
    if (request === latest) render(report);
  } catch (err) {
    if (err.status === 401) return signedOut('Muda wa session umeisha. Ingia tena.');
    if (request === latest) $('error').textContent = err.message;
  } finally {
    if (request === latest) $('app').classList.remove('loading');
  }
}

function render({ period, totals, daily, unsold, ...lists }) {
  $('period').textContent = `${period.from} hadi ${period.to} · ${period.timezone}`;
  $('revenue').textContent = show(totals.revenue);
  $('profit').textContent = show(totals.profit);
  $('profit').classList.toggle('negative', totals.profit < 0);
  $('coverage').textContent = totals.costCoverage !== null && totals.costCoverage < 1
    ? `Gharama zinajulikana kwa ${Math.round(totals.costCoverage * 100)}% ya mauzo tu` : '';
  $('orders').textContent = show(totals.orders);
  $('average').textContent = show(totals.orders ? totals.revenue / totals.orders : null);
  chart(period, daily);
  for (const [key, rows] of Object.entries(lists)) table($(key), rows);
  $('unsold').replaceChildren(...(unsold.length ? unsold.map((p) => el('li', p.name)) : [el('li', 'Hakuna')]));
}

function chart(period, daily) {
  const values = new Map(daily.map((d) => [d.date, d.revenue]));
  const days = [];
  for (let t = Date.parse(period.from); t <= Date.parse(period.to) && days.length < 1100; t += 86400000) {
    const date = new Date(t).toISOString().slice(0, 10);
    days.push({ date, revenue: values.get(date) ?? 0 });
  }
  const max = Math.max(...days.map((d) => d.revenue), 1);
  const note = daily.length ? `Siku ya juu zaidi: ${money.format(max)}` : 'Hakuna mauzo katika kipindi hiki.';
  $('chart-note').textContent = note;
  $('chart').replaceChildren(...days.map((d) => {
    const bar = el('div', undefined, 'bar');
    const label = `${d.date}: ${money.format(d.revenue)}`;
    bar.style.height = `${Math.max(0, (d.revenue / max) * 100)}%`;
    bar.tabIndex = d.revenue ? 0 : -1;
    bar.title = label;
    bar.setAttribute('aria-label', label);
    bar.onmouseenter = bar.onfocus = () => ($('chart-note').textContent = label);
    bar.onmouseleave = bar.onblur = () => ($('chart-note').textContent = note);
    return bar;
  }));
}

function table(target, rows) {
  if (!rows.length) return target.replaceChildren(el('p', 'Hakuna data.', 'muted'));
  const node = el('table');
  const head = node.createTHead().insertRow();
  ['Bidhaa', 'Idadi', 'Mauzo', 'Faida'].forEach((h) => head.append(el('th', h)));
  const body = node.createTBody();
  for (const r of rows) {
    body.insertRow().append(el('td', r.name), el('td', show(r.quantity)), el('td', show(r.revenue)), el('td', show(r.profit), r.profit < 0 ? 'negative' : ''));
  }
  const wrap = el('div', undefined, 'table-wrap');
  wrap.append(node);
  target.replaceChildren(wrap);
}

$('login-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.target;
  const button = form.querySelector('button');
  button.disabled = true;
  $('login-error').textContent = '';
  try {
    const { email } = await api('/v1/auth/login', { email: form.email.value, password: form.password.value });
    form.reset();
    signedIn(email);
  } catch (err) {
    $('login-error').textContent = err.message;
  } finally {
    button.disabled = false;
  }
});

$('logout').addEventListener('click', async () => {
  await api('/v1/auth/logout', {}).catch(() => undefined);
  signedOut();
});
range.addEventListener('submit', (event) => {
  event.preventDefault();
  document.querySelectorAll('[data-days]').forEach((b) => b.setAttribute('aria-pressed', 'false'));
  load();
});
document.querySelectorAll('[data-days]').forEach((b) => b.addEventListener('click', () => preset(Number(b.dataset.days))));

const importForm = $('import');
const LABELS = {
  sales: { date: 'Tarehe *', product: 'Bidhaa *', quantity: 'Idadi *', price: 'Bei ya moja *', total: 'au Jumla ya mstari', cost: 'Gharama ya moja', discount: 'Punguzo la mstari', order: 'Namba ya risiti', status: 'Hali' },
  products: { name: 'Jina *', id: 'Code / SKU', price: 'Bei ya kuuza', cost: 'Gharama ya kununua' },
};
let file = null;
let imported = null;

function view(name) {
  $('reports').hidden = name !== 'reports';
  $('upload').hidden = name !== 'upload';
  document.querySelectorAll('[data-view]').forEach((b) => (b.dataset.view === name ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current')));
}

function clearResult() {
  $('import-errors').replaceChildren();
  $('import-result').textContent = '';
  $('view-report').hidden = true;
}

function resetImport() {
  importForm.reset();
  file = null;
  $('mapper').hidden = true;
  document.querySelector('[data-sales]').hidden = false;
  clearResult();
}

function fail(err) {
  if (err.status === 401) return signedOut('Muda wa session umeisha. Ingia tena.');
  $('import-errors').replaceChildren(...(err.errors ?? [err.message]).map((m) => el('li', m)));
}

function mapper() {
  if (!file) return;
  const kind = importForm.kind.value;
  $('mapping').replaceChildren(...Object.entries(LABELS[kind]).map(([field, label]) => {
    const select = el('select');
    select.name = `map-${field}`;
    select.append(new Option('— haipo —', ''), ...file.columns.map((c) => new Option(c, c)));
    select.value = file.suggested[kind][field] ?? '';
    const wrap = el('label', label);
    wrap.append(select);
    return wrap;
  }));
  const node = el('table');
  const head = node.createTHead().insertRow();
  file.columns.forEach((c) => head.append(el('th', c)));
  const body = node.createTBody();
  file.sample.forEach((row) => body.insertRow().append(...row.map((v) => el('td', v))));
  const wrap = el('div', undefined, 'table-wrap');
  wrap.append(node);
  $('sample').replaceChildren(wrap);
  $('mapper').hidden = false;
}

importForm.file.addEventListener('change', async () => {
  const chosen = importForm.file.files[0];
  file = null;
  $('mapper').hidden = true;
  clearResult();
  if (!chosen) return;
  const data = new FormData();
  data.append('file', chosen);
  $('import-result').textContent = 'Inasoma file…';
  try {
    const result = await api('/v1/import/preview', data);
    if (importForm.file.files[0] !== chosen) return;
    file = result;
    $('import-result').textContent = `Mistari ${money.format(file.rows)} imesomwa.`;
    mapper();
  } catch (err) {
    $('import-result').textContent = '';
    fail(err);
  }
});

importForm.kind.addEventListener('change', () => {
  document.querySelector('[data-sales]').hidden = importForm.kind.value !== 'sales';
  clearResult();
  mapper();
});

importForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!file) return;
  const kind = importForm.kind.value;
  const mapping = Object.fromEntries(Object.keys(LABELS[kind]).map((f) => [f, importForm[`map-${f}`].value]));
  const data = new FormData();
  data.append('file', importForm.file.files[0]);
  data.append('kind', kind);
  data.append('mapping', JSON.stringify(mapping));
  data.append('date_order', importForm.date_order.value);
  data.append('tz', zone);
  clearResult();
  $('import-button').disabled = true;
  try {
    imported = await api('/v1/import', data);
    $('import-result').textContent = kind === 'sales'
      ? `Imefanikiwa: orders ${money.format(imported.orders)} (${imported.from} hadi ${imported.to}).`
      : `Imefanikiwa: bidhaa ${money.format(imported.products)}.`;
    $('view-report').hidden = false;
  } catch (err) {
    fail(err);
  } finally {
    $('import-button').disabled = false;
  }
});

$('view-report').addEventListener('click', () => {
  if (imported.from) {
    range.from.value = imported.from;
    range.to.value = imported.to;
    document.querySelectorAll('[data-days]').forEach((b) => b.setAttribute('aria-pressed', 'false'));
  }
  view('reports');
  load();
});
document.querySelectorAll('[data-view]').forEach((b) => b.addEventListener('click', () => {
  view(b.dataset.view);
  if (b.dataset.view === 'reports') load();
}));

api('/v1/auth/me').then((u) => signedIn(u.email), () => signedOut());
