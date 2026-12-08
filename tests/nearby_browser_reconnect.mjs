// Run with Node: exercise the actual browser script without a live LAN.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const html = readFileSync(new URL('../browser_share/templates/nearby.html', import.meta.url), 'utf8');
const source = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const elements = new Map();
const events = new Map();
const timers = new Map();
const calls = [];
let timerId = 0;
let mode = 'offline';
const context = vm.createContext({
  document: {
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, {
        hidden: false, disabled: false, textContent: '',
        addEventListener: () => {},
      });
      return elements.get(selector);
    },
    addEventListener: (name, handler) => events.set(name, handler),
  },
  window: { addEventListener: (name, handler) => events.set(name, handler) },
  location: { pathname: '/nearby/invitation' },
  navigator: { userAgent: 'Android Mobile', maxTouchPoints: 1 },
  AbortController,
  setTimeout(handler, delay) { const id = ++timerId; timers.set(id, { handler, delay }); return id; },
  clearTimeout(id) { timers.delete(id); },
  async fetch(url, options) {
    calls.push({ url, options });
    if (url.endsWith('/join')) return { ok: true, json: async () => ({ id: 'phone', key: 'secret' }) };
    if (url.endsWith('/leave')) return { ok: true };
    if (mode === 'offline') throw new Error('Network disconnected');
    if (mode === 'expired') return { ok: false, status: 401, json: async () => ({ detail: 'Expired' }) };
    return { ok: true, json: async () => ({ offer: null, busy: false }) };
  },
});
vm.runInContext(source, context);
for (let i = 0; i < 5; i++) await new Promise(setImmediate);
assert.match(elements.get('#status').textContent, /Retrying automatically/);
const retry = [...timers.values()].find(timer => timer.delay === 3000);
assert.ok(retry, 'A network loss must schedule another heartbeat');
mode = 'online';
await retry.handler();
assert.match(elements.get('#status').textContent, /Waiting for files/);
assert.equal(calls.filter(call => call.url.endsWith('/join')).length, 1, 'A transient outage retains the authenticated session');
events.get('pagehide')({ persisted: false });
assert.equal(calls.at(-1).url, '/nearby-client/phone/leave');
assert.equal(calls.at(-1).options.headers.Authorization, 'Bearer secret');
assert.equal(calls.at(-1).options.keepalive, true);
timers.clear();
mode = 'expired';
await vm.runInContext('poll()', context);
assert.match(elements.get('#status').textContent, /Scan a new QR code/);
assert.equal([...timers.values()].filter(timer => timer.delay === 3000).length, 0, 'Expired authorization must not retry indefinitely');
console.log('Browser heartbeat retry, recovery, authenticated leave and expired-session handling passed.');
