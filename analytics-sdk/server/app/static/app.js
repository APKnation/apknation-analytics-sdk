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
  paymentDue = false;
  $('paywall').close();
  $('billing-banner').hidden = true;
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
  checkBilling();
}

// The server refuses an unpaid account; this dialog tells the owner why.
$('pay-signout').addEventListener('click', () => $('logout').click());
// Browsers let a repeated Escape close a dialog, so it is reopened while payment is due.
let paymentDue = false;
$('paywall').addEventListener('cancel', (event) => event.preventDefault());
$('paywall').addEventListener('close', () => paymentDue && !$('paywall').open && $('paywall').showModal());

async function checkBilling() {
  try {
    const bill = await api('/v1/account/billing');
    const expired = (paymentDue = bill.status === 'expired');
    const ending = !expired && bill.status !== 'not_started' && bill.daysLeft <= 7;
    $('billing-banner').hidden = !expired && !ending;
    $('billing-banner').textContent = expired ? t('payBanner', bill.email, bill.phone) : ending ? t('endingSoon', bill.daysLeft) : '';
    $('pay-email').textContent = bill.email;
    $('pay-email').href = `mailto:${bill.email}`;
    $('pay-phone').textContent = bill.phone;
    $('pay-phone').href = `tel:${bill.phone}`;
    if (!expired) $('paywall').close();
    else if (!$('paywall').open) $('paywall').showModal();
  } catch {
    // The reports matter more than the reminder.
  }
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
    if (request !== latest) return;
    render(report);
    $('ai-text').textContent = '';
    // Each extra section loads on its own, so one failure does not blank the report.
    for (const [path, draw] of [['advanced', drawAdvanced], ['visitors', drawVisitors], ['insights', drawFindings], ['forecast', drawForecast]]) {
      api(`/v1/reports/${path}?${query}`).then(
        (data) => request === latest && draw(data),
        (err) => request === latest && ($('error').textContent = err.message),
      );
    }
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

function simple(target, headers, rows) {
  if (!rows.length) return target.replaceChildren(el('p', t('noData'), 'muted'));
  const node = el('table');
  const head = node.createTHead().insertRow();
  headers.forEach((h) => head.append(el('th', h)));
  const body = node.createTBody();
  rows.forEach((r) => body.insertRow().append(...r.map((v) => el('td', v))));
  const wrap = el('div', undefined, 'table-wrap');
  wrap.append(node);
  target.replaceChildren(wrap);
}

const percent = (value) => (value === null ? '—' : `${value > 0 ? '+' : ''}${money.format(value * 100)}%`);

function drawAdvanced({ previousPeriod, comparison, abc, movers, pairs, weekdays, hours }) {
  $('compared').textContent = t('compared', previousPeriod.from, previousPeriod.to);
  const rows = [['revenue', cash], ['profit', cash], ['orders', show], ['averageOrder', cash]];
  simple($('comparison'), [t('measure'), t('now'), t('before'), t('change')], rows.map(([key, format]) =>
    [t(`m_${key}`), format(comparison[key].current), format(comparison[key].previous), percent(comparison[key].change)]));
  for (const key of ['rising', 'falling']) {
    simple($(key), [t('product'), t('now'), t('change')], movers[key].map((p) => [p.name, cash(p.revenue), percent(p.change)]));
  }
  const classes = Object.entries(abc).filter(([, c]) => c.products);
  simple($('abc'), [t('group'), t('count'), t('share'), t('product')], classes.map(([key, c]) =>
    [key, show(c.products), `${money.format(c.share * 100)}%`, c.top.slice(0, 2).join(', ')]));
  simple($('pairs'), [t('boughtWith'), t('m_orders'), t('chance')], pairs.map((p) =>
    [`${p.first} + ${p.second}`, show(p.orders), `${Math.round(p.confidence * 100)}%`]));
  // 2024-01-01 was a Monday, the server's day 0.
  const dayName = (i) => new Intl.DateTimeFormat(lang, { weekday: 'long', timeZone: 'UTC' }).format(Date.UTC(2024, 0, 1 + i));
  const busiest = (list, label) => [...list].filter((r) => r.orders).sort((a, b) => b.revenue - a.revenue).slice(0, 5)
    .map((r) => [label(r.key), show(r.orders), cash(r.revenue)]);
  simple($('weekdays'), [t('day'), t('m_orders'), t('m_revenue')], busiest(weekdays, dayName));
  simple($('hours'), [t('hour'), t('m_orders'), t('m_revenue')], busiest(hours ?? [], (h) => `${String(h).padStart(2, '0')}:00`));
}

function drawVisitors(v) {
  $('traffic').textContent = t('traffic', show(v.visitors), show(v.pageviews), show(v.addToCart));
  simple($('topPages'), [t('page'), t('views')], v.topPages.map((p) => [p.path, show(p.count)]));
  simple($('referrers'), [t('site'), t('views')], v.referrers.map((r) => [r.site, show(r.count)]));
  simple($('viewedProducts'), [t('product'), t('views'), t('sold')], v.viewedProducts.map((p) => [p.name, show(p.views), show(p.sold)]));
}

function drawFindings({ findings, ai }) {
  const items = findings.map((f) => el('li', t(`x_${f.code}`, ...f.args)));
  $('findings').replaceChildren(...(items.length ? items : [el('li', t('noFindings'))]));
  $('ask-ai').hidden = $('ai-note').hidden = $('question-field').hidden = !ai;
  $('ai-off').hidden = ai;
}

function drawForecast(f) {
  const max = Math.max(...f.days.map((d) => d.expected), 1);
  const total = f.days.reduce((sum, d) => sum + d.expected, 0);
  const note = f.ready ? t('forecastTotal', cash(total)) : t('forecastWait', f.needDays, f.haveDays);
  $('forecast-note').textContent = note;
  $('forecast-chart').hidden = !f.ready;
  $('forecast-chart').replaceChildren(...f.days.map((d) => {
    const bar = el('div', undefined, 'bar');
    const label = t('forecastDay', d.date, cash(d.expected), cash(d.low), cash(d.high));
    bar.style.height = `${(d.expected / max) * 100}%`;
    bar.tabIndex = 0;
    bar.setAttribute('aria-label', label);
    bar.onmouseenter = bar.onfocus = () => ($('forecast-note').textContent = label);
    bar.onmouseleave = bar.onblur = () => ($('forecast-note').textContent = note);
    return bar;
  }));
}

$('ask-ai').addEventListener('click', async () => {
  const button = $('ask-ai');
  button.disabled = true;
  $('ai-text').textContent = t('thinking');
  const request = latest;
  try {
    const query = new URLSearchParams({ from: range.from.value, to: range.to.value, tz: zone, lang });
    const { text } = await api(`/v1/reports/ai?${query}`, { question: $('question').value.trim() || null });
    if (request === latest) $('ai-text').textContent = text;
  } catch (err) {
    $('ai-text').textContent = err.message;
  } finally {
    button.disabled = false;
  }
});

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
  $('login-info').textContent = '';
  $('forgot').hidden = signUp;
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
    const data = await api(signingUp ? '/v1/auth/register' : '/v1/auth/login', { ...body, lang });
    if (data.verify) {
      form.reset();
      mode(false);
      $('login-info').textContent = t('checkEmail');
      return;
    }
    const { email } = data;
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
  api('/v1/site').then(({ siteKey }) => {
    $('tracker').textContent = `<script defer src="${url}/static/track.js" data-key="${siteKey}"></scr` + `ipt>\n\n<div data-product-id="A">…</div>\nanalyticsTrack('add_to_cart', 'A');`;
  }, () => undefined);
  const code = {
    pull: 'npm install apknation-analytics-sdk-0.1.0.tgz\nnpx apknation-analytics-sdk init\nnpx apknation-analytics-sdk check\nnpx apknation-analytics-sdk start',
    node: `const { Analytics } = require('apknation-analytics-sdk');\nconst analytics = new Analytics({\n  apiKey: process.env.ANALYTICS_KEY,\n  endpoint: '${url}',\n  queueFile: '.analytics-queue.json',\n});\nanalytics.start();\n\nanalytics.recordSale({ id: '101', items: [\n  { productId: 'A', name: 'Rice', quantity: 2, price: 800, cost: 650 } ] });`,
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
  if (name === 'connect') snippets();
  if (name === 'upload') loadHistory();
  document.querySelectorAll('[data-view]').forEach((b) => (b.dataset.view === name ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current')));
}

async function loadHistory() {
  try {
    const rows = await api('/v1/imports');
    if (!rows.length) return $('history').replaceChildren(el('p', t('noData'), 'muted'));
    const table = el('table');
    const head = table.createTHead().insertRow();
    ['file', 'kind', 'rowsCount', 'when', ''].forEach((key) => head.append(el('th', key && t(key))));
    const body = table.createTBody();
    rows.forEach((u) => {
      const button = el('button', t('undo'));
      button.type = 'button';
      button.onclick = () => remove(`/v1/imports/${u.id}/undo`, {}, t('confirmUndo', u.filename));
      const row = body.insertRow();
      row.append(el('td', u.filename), el('td', t(u.kind === 'sales' ? 'sales' : 'productsCost')),
        el('td', show(u.rows)), el('td', new Date(u.created).toLocaleString()), el('td'));
      row.lastChild.append(button);
    });
    const wrap = el('div', undefined, 'table-wrap');
    wrap.append(table);
    $('history').replaceChildren(wrap);
  } catch (err) {
    $('history').replaceChildren(el('p', err.message, 'error'));
  }
}

async function remove(path, body, question) {
  if (!confirm(question)) return;
  try {
    await api(path, body);
    clearResult();
    await loadHistory();
    load();
  } catch (err) {
    $('history').replaceChildren(el('p', err.message, 'error'));
  }
}

$('delete-all').addEventListener('click', () => remove('/v1/data/delete', { confirm: true }, t('confirmDelete')));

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
    loadHistory();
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

$('forgot').addEventListener('click', async () => {
  const email = $('login-form').email;
  if (!email.value || !email.checkValidity()) return email.reportValidity() && email.focus();
  $('login-error').textContent = '';
  try {
    await api('/v1/auth/forgot', { email: email.value, lang });
    $('login-info').textContent = t('resetSent');
  } catch (err) {
    $('login-error').textContent = err.status === 503 ? t('mailOff') : err.message;
  }
});

// Links from emails carry their token after "#"; it is removed from the address bar at once.
const [linkKind, linkToken] = location.hash.slice(1).split('=');
if (linkToken) history.replaceState(null, '', location.pathname);

$('reset-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  try {
    await api('/v1/auth/reset', { token: linkToken, password: event.target.password.value });
    $('reset-form').hidden = true;
    $('login-form').hidden = false;
    $('login-info').textContent = t('resetDone');
  } catch (err) {
    $('reset-error').textContent = err.message;
  }
});

async function start() {
  if (linkKind === 'reset' && linkToken) {
    signedOut();
    $('login-form').hidden = true;
    $('reset-form').hidden = false;
    return;
  }
  let note = '';
  if (linkKind === 'verify' && linkToken) {
    note = await api('/v1/auth/verify', { token: linkToken }).then(() => t('verified'), (err) => err.message);
  }
  await api('/v1/auth/me').then((u) => signedIn(u.email), () => signedOut());
  $('login-info').textContent = note;
}
start();
