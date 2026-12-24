'use strict';
const $ = (id) => document.getElementById(id);
const range = $('range');
const money = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const show = (value) => (value === null ? '—' : money.format(value));
const CURRENCIES = ['KES', 'TZS', 'UGX', 'RWF', 'NGN', 'GHS', 'ZAR', 'USD', 'EUR', 'GBP', 'INR', 'CNY', 'AED', 'BRL'];
const cash = (value) => (value === null ? '—' : `${$('currency').value} ${money.format(value)}`.trim());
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
  if (!res.ok) throw Object.assign(new Error(typeof data?.detail === 'string' ? data.detail : t('failed')), { status: res.status, errors: data?.detail?.errors });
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
    if (err.status === 401) return signedOut(t('expired'));
    if (request === latest) $('error').textContent = err.message;
  } finally {
    if (request === latest) $('app').classList.remove('loading');
  }
}

function render({ period, totals, daily, unsold, ...lists }) {
  $('period').textContent = `${period.from} – ${period.to} · ${period.timezone}`;
  $('revenue').textContent = cash(totals.revenue);
  $('profit').textContent = cash(totals.profit);
  $('profit').classList.toggle('negative', totals.profit < 0);
  $('coverage').textContent = totals.costCoverage !== null && totals.costCoverage < 1
    ? t('coverage', Math.round(totals.costCoverage * 100)) : '';
  $('orders').textContent = show(totals.orders);
  $('average').textContent = cash(totals.orders ? totals.revenue / totals.orders : null);
  chart(period, daily);
  for (const [key, rows] of Object.entries(lists)) table($(key), rows);
  $('unsold').replaceChildren(...(unsold.length ? unsold.map((p) => el('li', p.name)) : [el('li', t('none'))]));
}

function chart(period, daily) {
  const values = new Map(daily.map((d) => [d.date, d.revenue]));
  const days = [];
  for (let t = Date.parse(period.from); t <= Date.parse(period.to) && days.length < 1100; t += 86400000) {
    const date = new Date(t).toISOString().slice(0, 10);
    days.push({ date, revenue: values.get(date) ?? 0 });
  }
  const max = Math.max(...days.map((d) => d.revenue), 1);
  const note = daily.length ? t('peak', cash(max)) : t('noSales');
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
  if (!rows.length) return target.replaceChildren(el('p', t('noData'), 'muted'));
  const node = el('table');
  const head = node.createTHead().insertRow();
  [t('product'), t('quantity'), t('sales'), t('profit')].forEach((h) => head.append(el('th', h)));
  const body = node.createTBody();
  for (const r of rows) {
    body.insertRow().append(el('td', r.name), el('td', show(r.quantity)), el('td', show(r.revenue)), el('td', show(r.profit), r.profit < 0 ? 'negative' : ''));
  }
  const wrap = el('div', undefined, 'table-wrap');
  wrap.append(node);
  target.replaceChildren(wrap);
}

let signingUp = false;
function mode(signUp) {
  signingUp = signUp;
  const form = $('login-form');
  document.querySelector('[data-signup]').hidden = !signUp;
  form.business.required = signUp;
  form.password.autocomplete = signUp ? 'new-password' : 'current-password';
  form.password.minLength = signUp ? 10 : 0;
  form.querySelector('[type=submit]').textContent = t(signUp ? 'signUp' : 'signIn');
  $('switch').textContent = t(signUp ? 'toSignIn' : 'toSignUp');
  $('login-error').textContent = '';
}
$('switch').addEventListener('click', () => mode(!signingUp));

$('login-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.target;
  const button = form.querySelector('[type=submit]');
  button.disabled = true;
  $('login-error').textContent = '';
  try {
    const body = { email: form.email.value, password: form.password.value };
    if (signingUp) body.business = form.business.value;
    const { email } = await api(signingUp ? '/v1/auth/register' : '/v1/auth/login', body);
    form.reset();
    mode(false);
    signedIn(email);
  } catch (err) {
    const known = { 401: 'badLogin', 403: 'closed', 409: 'taken', 422: 'invalid', 429: 'tooMany' }[err.status];
    $('login-error').textContent = known ? t(known) : err.message;
  } finally {
    button.disabled = false;
  }
});

function snippets() {
  const url = location.origin;
  const code = {
    pull: 'npm install analytics-sdk-0.1.0.tgz\nnpx analytics-sdk init\nnpx analytics-sdk check\nnpx analytics-sdk start',
    node: `const { Analytics } = require('analytics-sdk');\nconst analytics = new Analytics({\n  apiKey: process.env.ANALYTICS_KEY,\n  endpoint: '${url}',\n  queueFile: '.analytics-queue.json',\n});\nanalytics.start();\n\nanalytics.recordSale({ id: '101', items: [\n  { productId: 'A', name: 'Rice', quantity: 2, price: 800, cost: 650 } ] });`,
    python: `from analytics_client import Analytics\n\nanalytics = Analytics("${url}", os.environ["ANALYTICS_KEY"])\nanalytics.record_sale({"id": "101", "items": [\n    {"productId": "A", "name": "Rice", "quantity": 2, "price": 800}]})`,
    http: `curl -X POST ${url}/v1/ingest \\\n  -H "Authorization: Bearer $ANALYTICS_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '{"orders":[{"id":"101","date":"2026-01-31T10:00:00Z",\n       "items":[{"productId":"A","quantity":2,"price":800}]}]}'`,
  };
  document.querySelectorAll('[data-code]').forEach((n) => (n.textContent = code[n.dataset.code]));
}

$('new-key').addEventListener('click', async () => {
  if (!confirm(t('confirmKey'))) return;
  try {
    const { apiKey } = await api('/v1/keys', {});
    $('key').textContent = apiKey;
    $('key').hidden = false;
  } catch (err) {
    if (err.status === 401) return signedOut(t('expired'));
    $('key').textContent = err.message;
    $('key').hidden = false;
  }
});

$('currency').append(new Option('—', ''), ...CURRENCIES.map((c) => new Option(c, c)));
$('currency').value = remember('currency') ?? '';
$('currency').addEventListener('change', () => {
  remember('currency', $('currency').value);
  load();
});
document.querySelectorAll('.lang').forEach((s) => s.addEventListener('change', () => {
  setLanguage(s.value);
  mode(signingUp);
  mapper();
  clearResult();
  if (!$('app').hidden) load();
}));
document.querySelectorAll('[data-go]').forEach((b) => b.addEventListener('click', () => view(b.dataset.go)));
setLanguage(lang);
mode(false);
snippets();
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
const FIELDS = {
  sales: ['date', 'product', 'quantity', 'price', 'total', 'cost', 'discount', 'order', 'status'],
  products: ['name', 'id', 'price', 'cost'],
};
let file = null;
let imported = null;

function view(name) {
  $('reports').hidden = name !== 'reports';
  $('upload').hidden = name !== 'upload';
  $('connect').hidden = name !== 'connect';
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
  $('key').hidden = true;
  $('key').textContent = '';
}

function fail(err) {
  if (err.status === 401) return signedOut(t('expired'));
  $('import-errors').replaceChildren(...(err.errors ?? [err.message]).map((m) => el('li', m)));
}

function mapper() {
  if (!file) return;
  const kind = importForm.kind.value;
  $('mapping').replaceChildren(...FIELDS[kind].map((field) => {
    const select = el('select');
    select.name = `map-${field}`;
    select.append(new Option(t('absent'), ''), ...file.columns.map((c) => new Option(c, c)));
    select.value = file.suggested[kind][field] ?? '';
    const wrap = el('label', t(`f_${field}`));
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
  data.append('lang', lang);
  $('import-result').textContent = t('reading');
  try {
    const result = await api('/v1/import/preview', data);
    if (importForm.file.files[0] !== chosen) return;
    file = result;
    $('import-result').textContent = t('rowsRead', money.format(file.rows));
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
  const mapping = Object.fromEntries(FIELDS[kind].map((f) => [f, importForm[`map-${f}`].value]));
  const data = new FormData();
  data.append('file', importForm.file.files[0]);
  data.append('kind', kind);
  data.append('mapping', JSON.stringify(mapping));
  data.append('date_order', importForm.date_order.value);
  data.append('tz', zone);
  data.append('decimal', importForm.decimal.value);
  data.append('lang', lang);
  clearResult();
  $('import-button').disabled = true;
  try {
    imported = await api('/v1/import', data);
    $('import-result').textContent = kind === 'sales'
      ? t('doneSales', money.format(imported.orders), imported.from, imported.to)
      : t('doneProducts', money.format(imported.products));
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
