---
name: stale-oracle-rulings
description: Get an Internet Court ruling on whether the price a Chainlink feed offered at a given transaction was fit to use. GenLayer validators find the feed's round in effect at that place in the chain from its own past rounds on two independent RPCs, compare its age with the feed's heartbeat and its price with that minute's OKX and Coinbase candles, and rule STALE, OFF_MARKET or SOUND, with no model asked. Use when a liquidation, a settlement or a vault price must be checked against the oracle it relied on, without trusting either side's chart.
---

# Stale: Internet Court rulings on Chainlink prices

## Deployed on GenLayer Bradbury Phase 3

| Contract | Address | Source |
|---|---|---|
| Stale (Intelligent Contract, the court) | `0x33d6Ec2894d128daaaFcDB75D07Bc0F05282AecD` | `contracts/stale.py` |

RPC: `https://rpc.bradbury.genlayer.com` (genlayer-js 2.1.0; reads only, sends go to `https://rpc.testnet-chain.genlayer.com`). A ruling is final about half an hour after its round. Explorer: `https://scan.bradbury.genlayer.com`.

## What it can rule on

| Chain | ETH / USD | BTC / USD | Heartbeat | Deviation |
|---|---|---|---|---|
| Ethereum (1) | `0x5f4eC3Df9cbd43714FE2740f5E3616155c5b8419` | `0xF4030086522a5bEEa4988F8cA5B36dbC97BeE88c` | 3600 s | 0.5% |
| Optimism (10) | `0x13e3Ee699D1909E989722E753853AE30b17e08c5` | `0xD702DD976Fb76Fffc2D3963D037dfDae5b04E593` | 1200 s | 0.15% / 0.1% |
| Base (8453) | `0x71041dddad3595F9CEd3DcCFBe3D1F4b0a16Bb70` | `0x64c911996D3c6aC71f9b455B1E8E7266BcbD848F` | 1200 s | 0.15% / 0.1% |
| Arbitrum (42161) | `0x639Fe6ab55C921f74e7fac1ee960C0B6293ba612` | `0x6ce185860a4963106506C203335A2910413708e9` | 1755 s | 0.05% |

Any transaction on those chains can be named, at least three minutes old (its minute must have closed) and buried
(12 blocks on Ethereum, 60 on Optimism and Base, 240 on Arbitrum). The court does not check that the transaction read
the feed; it rules on the price the feed offered at that place in the chain.

## Workflow

1. **Anybody asks the court:**
   ```js
   const fee = await fees(client);   // see scripts/net.mjs
   await client.writeContract({ address: STALE, functionName: 'rule', args: [8453, txHash, feedProxy], fees: fee });
   ```
   If the answer is `PENDING`, `UNCHECKABLE`, `SPLIT` or `UNREADABLE`, nothing was stored; `PENDING`, `SPLIT` and
   `UNREADABLE` can be asked again later.
2. **Gate on the ruling:**
   ```js
   const ok = await client.readContract({ address: STALE, functionName: 'sound', args: [8453, txHash, feedProxy] });
   const ruling = JSON.parse(await client.readContract({ address: STALE, functionName: 'verdict', args: [8453, txHash, feedProxy] }));
   ```
   From another Intelligent Contract:
   ```python
   ruling = json.loads(gl.contract.get_at(gl.Address(STALE)).view().verdict(8453, tx_hash, feed_proxy))
   ```

## Ruling payload (`verdict(chain, tx, feed)`)

| Field | Meaning |
|---|---|
| `verdict` | `STALE`, `OFF_MARKET` or `SOUND`; `{"exists": false}` if never ruled |
| `round`, `answer`, `updated_at` | the round in effect, its price in 1e-8 dollars, and when it was published |
| `age`, `heartbeat`, `stale` | how old that price was at the transaction, the feed's heartbeat, and whether age passed heartbeat + 60 s |
| `okx`, `coinbase`, `low`, `high` | each venue's low, high and close for that minute, and the band they make |
| `miss_bps`, `allowed_bps`, `off_market` | how far outside the band the price was, the allowance (deviation + 50 bps), and whether it was exceeded |
| `block`, `index`, `time` | the transaction's place and time |
| `evidence` | sha256 over the facts the round agreed; anyone can recompute it |
| `sources`, `why` | the two RPCs and two candle APIs read; a plain sentence |

## Limits

- Heartbeats and thresholds are today's, from Chainlink's directory; a feed whose settings changed is judged by today's.
- One-minute market resolution; OKX quotes in USDT and Coinbase in USD, both taken at a dollar.
- A ruling is final. The court rules; it moves no money.
