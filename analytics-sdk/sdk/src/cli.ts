#!/usr/bin/env node
import { existsSync } from 'node:fs';
import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { createInterface } from 'node:readline/promises';
import { Analytics, requestKey, type AnalyticsConfig } from './index';

const USAGE = `Usage: apknation-analytics-sdk <command> [config file]

  init    create analytics.config.json and get your API key by email
  key     email me an API key (uses the endpoint in the config file)
  check   test the API key and field mapping (sends none of your data)
  sync    send data once
  start   keep syncing every few minutes`;

const TEMPLATE = {
  apiKey: '${ANALYTICS_KEY}',
  endpoint: 'http://localhost:8000',
  stateFile: '.analytics-state.json',
  intervalMinutes: 5,
  sources: {
    products: {
      url: 'http://localhost:3000/api/products',
      headers: {},
      map: { id: 'id', name: 'name', price: 'price', cost: 'cost' },
    },
    orders: {
      url: 'http://localhost:3000/api/orders',
      headers: {},
      map: { id: 'id', date: 'createdAt', status: 'status', items: 'items', item: { productId: 'productId', quantity: 'quantity', price: 'price' } },
    },
  },
};

/** Replaces ${NAME} with the environment variable, so secrets stay out of the config file. */
function expand(value: unknown): unknown {
  if (typeof value === 'string') {
    return value.replace(/\$\{(\w+)\}/g, (_, name: string) => {
      const found = process.env[name];
      if (!found) throw new Error(`environment variable ${name} is not set`);
      return found;
    });
  }
  if (Array.isArray(value)) return value.map(expand);
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, expand(v)]));
  return value;
}

/** Skipped when there is no terminal (CI, scripts) or the user presses Enter. */
async function askForKey(server: string): Promise<void> {
  if (!process.stdin.isTTY) return;
  const terminal = createInterface({ input: process.stdin, output: process.stdout });
  try {
    const email = (await terminal.question('Your email, to receive the API key (Enter to skip): ')).trim();
    if (!email) return;
    const business = (await terminal.question('Business name: ')).trim();
    await requestKey(server, business, email);
    console.log(`Check ${email} for your API key, then set it: export ANALYTICS_KEY=...`);
  } finally {
    terminal.close();
  }
}

async function main(): Promise<void> {
  const [command, file = 'analytics.config.json'] = process.argv.slice(2);
  if (!['init', 'key', 'check', 'sync', 'start'].includes(command ?? '')) {
    console.log(USAGE);
    process.exitCode = command ? 1 : 0;
    return;
  }
  const path = resolve(file);
  if (command === 'init') {
    if (existsSync(path)) throw Object.assign(new Error('exists'), { code: 'EEXIST' });
    let endpoint = TEMPLATE.endpoint;
    if (process.stdin.isTTY) {
      const terminal = createInterface({ input: process.stdin, output: process.stdout });
      endpoint = (await terminal.question(`Analytics server address [${endpoint}]: `)).trim() || endpoint;
      terminal.close();
    }
    // "wx" refuses to overwrite an existing config.
    await writeFile(path, JSON.stringify({ ...TEMPLATE, endpoint }, null, 2) + '\n', { flag: 'wx' });
    console.log(`Created ${file}. Edit the URLs and field names, set ANALYTICS_KEY, then run: apknation-analytics-sdk check`);
    // The config exists either way; a failed key request can be repeated with "key".
    await askForKey(endpoint).catch((e: Error) => console.log(`No key was sent: ${e.message}. Try again: apknation-analytics-sdk key`));
    return;
  }
  if (command === 'key') {
    const { endpoint } = JSON.parse(await readFile(path, 'utf8')) as { endpoint: string };
    if (!process.stdin.isTTY) throw new Error('run "key" in a terminal');
    await askForKey(endpoint);
    return;
  }
  // Node 20.12+ reads .env itself; older versions use the variables already set.
  if (existsSync('.env')) process.loadEnvFile?.('.env');
  const analytics = new Analytics(expand(JSON.parse(await readFile(path, 'utf8'))) as AnalyticsConfig);

  if (command === 'check') {
    const found = await analytics.check();
    for (const [kind, rows] of Object.entries(found)) {
      console.log(`\n${kind}: ${rows.length} on the first page. First one as it would be sent:`);
      console.log(rows.length ? JSON.stringify(rows[0], null, 2) : '(none)');
    }
    console.log('\nAPI key and mapping are OK. Run: apknation-analytics-sdk sync');
  } else if (command === 'sync') {
    const r = await analytics.sync();
    console.log(`Synced ${r.products} products, ${r.orders} orders`);
  } else {
    analytics.start();
    const keepAlive = setInterval(() => {}, 60_000);
    const stop = () => {
      analytics.stop();
      clearInterval(keepAlive);
    };
    process.once('SIGINT', stop);
    process.once('SIGTERM', stop);
  }
}

main().catch((error: Error & { code?: string }) => {
  if (error.code === 'EEXIST') console.error('Config file already exists; it was not changed.');
  else if (error.code === 'ENOENT') console.error('Config file not found. Run: apknation-analytics-sdk init');
  else if (error.message.endsWith('HTTP 401')) console.error(`${error.message}\nThe API key was rejected. Check ANALYTICS_KEY.`);
  else console.error(`Error: ${error.message}`);
  process.exitCode = 1;
});
