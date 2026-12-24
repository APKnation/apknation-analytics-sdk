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
  const res = await fetch(path, body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) throw Object.assign(new Error(typeof data?.detail === 'string' ? data.detail : 'Imeshindikana. Jaribu tena.'), { status: res.status });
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

api('/v1/auth/me').then((u) => signedIn(u.email), () => signedOut());
