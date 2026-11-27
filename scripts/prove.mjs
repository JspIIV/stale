// Prove Stale on GenLayer Bradbury with real transactions. pchg, a stranger to every one of them, asks the court;
// nothing else is needed: the moment comes from two RPCs of the transaction's chain, the price from the feed's own
// past rounds, the market from OKX's and Coinbase's public candles. Resumable (results/state.json).
//   node scripts/prove.mjs
import { Wallet } from 'ethers';
import fs from 'fs'; import os from 'os'; import path from 'path'; import url from 'url';
import { client, reader, fees } from './net.mjs';

const ROOT = path.join(path.dirname(url.fileURLToPath(import.meta.url)), '..');
const dep = JSON.parse(fs.readFileSync(path.join(ROOT, 'deployment.json'), 'utf8'));
const AT = dep.address;
const w = await Wallet.fromEncryptedJson(fs.readFileSync(path.join(os.homedir(), '.genlayer', 'keystores', 'pchg.json'), 'utf8'), process.env.PCHG || 'roster-test-chg-2026');
const gl = client(w.privateKey);
const anybody = reader();
const STATE = path.join(ROOT, 'results', 'state.json');
fs.mkdirSync(path.join(ROOT, 'results'), { recursive: true });
const st = fs.existsSync(STATE) ? JSON.parse(fs.readFileSync(STATE, 'utf8')) : {};
const save = () => fs.writeFileSync(STATE, JSON.stringify(st, null, 2));
const out = (st.transcript = []), checks = (st.checks = []), txs = st.txs || (st.txs = []);
const say = (l) => { console.log(l); out.push(l); save(); };
const check = (label, ok, detail = '') => { checks.push({ label, ok: !!ok, detail }); say(`  ${ok ? 'PASS' : 'FAIL'}  ${label}${detail ? ' | ' + detail : ''}`); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const read = async (fn, args) => anybody.readContract({ address: AT, functionName: fn, args });

const BASE = 8453, ETH = 1;
const BASE_ETH = '0x71041dddad3595f9ced3dccfbe3d1f4b0a16bb70', BASE_BTC = '0x64c911996d3c6ac71f9b455b1e8e7266bcbd848f';
const ETH_ETH = '0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419';
// A transaction on Base just after its sequencer came back on 2025-08-05, while both feeds were still waiting for
// their first update; and an Aave V3 liquidation on Ethereum in the crash of 2025-10-10.
const HALT = '0x3b3706b69f92f9b71ecc530946ae8643dc4982f67982ba18b13bd97a5f65326f';
const CRASH = '0x99982cef6ee22086df5b399f51bffb6a4ffcf15758b7346c9dda91c0cfd6cf80';
const CASES = [
  { key: 'STALE_ETH', chain: BASE, tx: HALT, feed: BASE_ETH, want: 'STALE', label: 'Base, the outage of 2025-08-05, ETH / USD' },
  { key: 'STALE_BTC', chain: BASE, tx: HALT, feed: BASE_BTC, want: 'STALE', label: 'the same transaction, BTC / USD' },
  { key: 'SOUND_CRASH', chain: ETH, tx: CRASH, feed: ETH_ETH, want: 'SOUND', label: 'an Aave liquidation in the crash of 2025-10-10, ETH / USD on Ethereum' },
];
// No ruling may be stored for these.
const NONE = [
  { key: 'UNKNOWN', chain: ETH, tx: '0x' + '00'.repeat(31) + '01', feed: ETH_ETH, label: 'a hash Ethereum never saw' },
  { key: 'UNLISTED_FEED', chain: BASE, tx: HALT, feed: '0x7e860098f58bbfc8648a4311b374b1d669a2bc6b', label: 'a feed the court does not list (Base USDC / USD)' },
  { key: 'OTHER_CHAIN', chain: 56, tx: HALT, feed: BASE_ETH, label: 'a chain the court does not read' },
];

async function rule(c) {
  if (st[c.key]?.final) return st[c.key];
  const hash = await gl.writeContract({ address: AT, functionName: 'rule', args: [c.chain, c.tx, c.feed], value: 0n, fees: await fees(gl) });
  txs.push({ label: `rule ${c.key}`, hash }); save();
  let t;
  for (let i = 0; i < 90; i++) {
    await sleep(10000);
    t = await anybody.getTransaction({ hash });
    if (['FINALIZED', 'ACCEPTED', 'UNDETERMINED', 'CANCELED'].includes(t.statusName)) break;
  }
  const v = JSON.parse(await read('verdict', [c.chain, c.tx, c.feed]));
  st[c.key] = { hash, status: t?.statusName, result: t?.txExecutionResultName, ruling: v, final: t?.statusName === 'FINALIZED' || t?.statusName === 'ACCEPTED' };
  save();
  return st[c.key];
}

say('Stale, proven on GenLayer Bradbury with real transactions');
say(`  court ${AT} | asked by pchg ${w.address.toLowerCase()} | the moment and the round: two RPCs of each chain; the market: OKX and Coinbase`);
say('\nrulings');
for (const c of CASES) {
  let r = await rule(c);
  for (let k = 0; k < 3 && r.ruling.exists === false; k++) { say(`    ${c.key}: no ruling stored yet (${r.status}); asking again`); delete st[c.key]; r = await rule(c); }
  const v = r.ruling;
  check(`${c.label}: ${v.verdict}, wanted ${c.want}`, v.verdict === c.want, String(v.why || '').slice(0, 220));
}
say('\nno ruling where there is nothing to rule on');
for (const c of NONE) {
  const r = await rule(c);
  check(`${c.label}: nothing stored`, r.ruling.exists === false, `round ${r.status} ${r.result}`);
}

say('\nreads other contracts gate on');
const [e0, b0, s0] = CASES;
check('sound() is false for a STALE price', (await read('sound', [BASE, HALT, BASE_ETH])) === false);
check('sound() is true for a SOUND price', (await read('sound', [ETH, CRASH, ETH_ETH])) === true);
check('sound() is false for a pair never ruled', (await read('sound', [ETH, HALT, ETH_ETH])) === false);
const v0 = JSON.parse(await read('verdict', [BASE, HALT, BASE_ETH]));
check('the stale ruling records the round, its price, its age against the heartbeat, and both candles',
  v0.age === 2090 && v0.heartbeat === 1200 && v0.stale === true && v0.okx.length === 3 && v0.coinbase.length === 3 && v0.sources.chain.length === 2,
  `round ${v0.round}, $${Number(v0.answer) / 1e8} published ${v0.age} s before, heartbeat ${v0.heartbeat} s, market ${v0.low / 1e8}..${v0.high / 1e8}`);
const v2 = JSON.parse(await read('verdict', [ETH, CRASH, ETH_ETH]));
check('the crash ruling shows the price was current and within the allowance of the market', v2.stale === false && v2.off_market === false && v2.miss_bps <= v2.allowed_bps,
  `age ${v2.age} s of ${v2.heartbeat}, ${v2.miss_bps} bps from the band of ${v2.allowed_bps} allowed`);
check('every ruling carries an evidence digest anyone can recompute', [v0, v2].every((v) => /^[0-9a-f]{64}$/.test(v.evidence)));

say('\na final ruling is never changed');
const again = await gl.writeContract({ address: AT, functionName: 'rule', args: [BASE, HALT, BASE_ETH], value: 0n, fees: await fees(gl) });
txs.push({ label: 'rule again', hash: again }); save();
for (let i = 0; i < 60; i++) { await sleep(8000); const t = await anybody.getTransaction({ hash: again }); if (['FINALIZED', 'ACCEPTED'].includes(t.statusName)) break; }
const after = JSON.parse(await read('verdict', [BASE, HALT, BASE_ETH]));
check('asking again leaves the ruling as it was', after.evidence === v0.evidence && after.ruled_at === v0.ruled_at);
const pg = JSON.parse(await read('page', [0, 10]));
check('the court lists exactly the three rulings', pg.total === 3, pg.items.map((i) => `${i.asset} ${i.verdict}`).join(', '));

const passed = checks.filter((c) => c.ok).length;
say(`\n${passed}/${checks.length} checks passed`);
fs.writeFileSync(path.join(ROOT, 'results', 'proof.json'), JSON.stringify({ court: AT, checks, rulings: Object.fromEntries(CASES.map((c) => [c.key, st[c.key]?.ruling])), txs, transcript: out }, null, 2));
process.exit(passed === checks.length ? 0 : 1);
