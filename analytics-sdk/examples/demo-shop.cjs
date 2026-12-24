// A pretend client shop plus the SDK. Run: ANALYTICS_KEY=ak_... node examples/demo-shop.cjs
const http = require('node:http');
const { Analytics } = require('../sdk/dist');

const products = [
  { sku: 'A', title: 'Rice 5kg', selling: 800, buying: 650 },
  { sku: 'B', title: 'Cooking oil 1L', selling: 300, buying: 320 },
  { sku: 'C', title: 'Soap', selling: 100, buying: 60 },
];
const now = new Date().toISOString();
const orders = [
  { no: 1, created: now, state: 'paid', lines: [{ sku: 'A', qty: 3, unit: 800 }, { sku: 'B', qty: 2, unit: 300 }] },
  { no: 2, created: now, state: 'cancelled', lines: [{ sku: 'C', qty: 9, unit: 100 }] },
];

const server = http.createServer((req, res) => {
  res.setHeader('Content-Type', 'application/json');
  res.end(JSON.stringify(req.url.startsWith('/orders') ? { data: orders } : products));
});

server.listen(0, async () => {
  const base = `http://localhost:${server.address().port}`;
  const sdk = new Analytics({
    apiKey: process.env.ANALYTICS_KEY,
    endpoint: process.env.ANALYTICS_URL || 'http://localhost:8000',
    sources: {
      products: { url: `${base}/products`, map: { id: 'sku', name: 'title', price: 'selling', cost: 'buying' } },
      orders: {
        url: `${base}/orders`,
        dataPath: 'data',
        map: { id: 'no', date: 'created', status: 'state', items: 'lines', item: { productId: 'sku', quantity: 'qty', price: 'unit' } },
      },
    },
  });
  try {
    console.log(await sdk.sync());
  } finally {
    server.close();
  }
});
