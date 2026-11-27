// Which public RPCs can a GenLayer node reach? Deploys tools/netprobe.py once (tools/netprobe.json), then asks it
// through a simulated write, which runs on the node and sends nothing.
//   node tools/netprobe.mjs '["https://a", "https://b"]' ['{"jsonrpc":"2.0","id":1,"method":"eth_blockNumber","params":[]}']
import { Wallet } from 'ethers';
import fs from 'fs'; import os from 'os'; import path from 'path'; import url from 'url';
import { client, reader, fees } from '../scripts/net.mjs';

const HERE = path.dirname(url.fileURLToPath(import.meta.url));
const SAVED = path.join(HERE, 'netprobe.json');
const w = await Wallet.fromEncryptedJson(fs.readFileSync(path.join(os.homedir(), '.genlayer', 'keystores', 'pchg.json'), 'utf8'), process.env.PCHG || 'roster-test-chg-2026');
const c = client(w.privateKey);
let at = fs.existsSync(SAVED) ? JSON.parse(fs.readFileSync(SAVED, 'utf8')).address : null;
if (!at) {
  const hash = await c.deployContract({ code: fs.readFileSync(path.join(HERE, 'netprobe.py'), 'utf8'), args: [], fees: await fees(c) });
  for (let i = 0; i < 90 && !at; i++) {
    await new Promise((r) => setTimeout(r, 10000));
    const tx = await reader().getTransaction({ hash });
    if (['ACCEPTED', 'FINALIZED'].includes(tx.statusName)) at = tx.txDataDecoded?.contractAddress || tx.recipient;
  }
  fs.writeFileSync(SAVED, JSON.stringify({ address: at, tx: hash }, null, 2));
  console.log('probe deployed', at);
}
const urls = process.argv[2];
const body = process.argv[3] || '{"jsonrpc":"2.0","id":1,"method":"eth_blockNumber","params":[]}';
const r = await c.simulateWriteContract({ address: at, functionName: 'probe', args: [urls, body] });
for (const [u, v] of Object.entries(JSON.parse(r))) console.log(u.padEnd(48), v.slice(0, 140));
