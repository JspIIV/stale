// Run rule() on the network without sending anything: the node executes it and returns its answer, or, if the
// contract fails, an error carrying the GenVM log of every web request it made. This is how the first deployment's
// unreachable Base RPC was found.
//   node scripts/simulate.mjs <chain id> <tx hash> <feed> [court address]
import { Wallet } from 'ethers';
import fs from 'fs'; import os from 'os'; import path from 'path'; import url from 'url';
import { client } from './net.mjs';

const ROOT = path.join(path.dirname(url.fileURLToPath(import.meta.url)), '..');
const w = await Wallet.fromEncryptedJson(fs.readFileSync(path.join(os.homedir(), '.genlayer', 'keystores', 'pchg.json'), 'utf8'), process.env.PCHG || 'roster-test-chg-2026');
const c = client(w.privateKey);
const [chain, tx, feed, court] = process.argv.slice(2);
const at = court || JSON.parse(fs.readFileSync(path.join(ROOT, 'deployment.json'), 'utf8')).address;
const t0 = Date.now();
try {
  const r = await c.simulateWriteContract({ address: at, functionName: 'rule', args: [Number(chain), tx, feed] });
  console.log(((Date.now() - t0) / 1000).toFixed(0) + 's', typeof r === 'string' ? r : JSON.stringify(r, (k, v) => (typeof v === 'bigint' ? v.toString() : v)));
} catch (e) {
  const text = String(e.message || e);
  for (const m of text.matchAll(/"url":"([^"]+)"\},\d+\]\},"response":\{"(\w+)"(?:[^}]*"rust_error":"([^"]+)")?/g)) console.log(m[2].padEnd(10), m[1], m[3] || '');
  console.log(text.slice(0, 400));
}
