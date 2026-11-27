# Stale

**Internet Court rulings on whether the price a Chainlink feed offered at a transaction was fit to use. The round in
effect comes from the feed's own past rounds, read from two independent RPCs; the market comes from that minute's
candles on OKX and Coinbase; the verdict is STALE, OFF_MARKET or SOUND, and no model is asked.**

An Intelligent Contract primitive, built around **Chainlink** price feeds. Internet Court · GenLayer · Chainlink.

A lending market liquidates a position, a perp settles a trade, a vault prices a deposit, all on the price a feed
showed at that moment. When the feed had stopped updating, the user on the losing side has a chart and a grievance,
and no contract can act on either. Stale turns the feed's own history into a ruling other contracts can gate on: a
protocol that compensates users liquidated on a stale price, an insurance pool, a risk desk scoring integrations that
read a feed without checking its age.

- **The court (GenLayer Bradbury Phase 3):** [`0x33d6Ec2894d128daaaFcDB75D07Bc0F05282AecD`](https://scan.bradbury.genlayer.com/address/0x33d6Ec2894d128daaaFcDB75D07Bc0F05282AecD)
- **Skill:** [`SKILL.md`](SKILL.md)

```text
anybody ──rule(chain, tx, feed)──▶ Stale (GenLayer)
            ├─ the moment:  the transaction's receipt and block: its block, its index, its time
            ├─ the price:   the feed's round in effect there, searched among its past rounds with getRoundData,
            │               across every aggregator the feed has had; a round published in the transaction's own
            │               second is ordered by its AnswerUpdated event
            │               first RPC: the search, guided by the time; second RPC: confirms the moment, the round,
            │               and the round after it
            └─ the market:  OKX and Coinbase one-minute candles for that minute; band = lowest low .. highest high
         every validator repeats every read and must reach the same verdict and evidence digest
other contracts ──verdict(…) / sound(…)──▶ the stored ruling
```

## How it rules

`rule(chain_id, tx_hash, feed)` is open to anybody. `feed` is the feed's proxy address, one of the eight listed.

| Verdict | When |
|---|---|
| `STALE` | the price was older than the feed's heartbeat plus 60 s: the feed had stopped updating |
| `OFF_MARKET` | the price was current, but outside the minute's market band by more than the feed's own deviation threshold plus 50 bps |
| `SOUND` | neither |

A price both stale and off the market is `STALE`, and its ruling records that it was off too.

No ruling is stored, and the call can be made again where that makes sense, when:

| State | When |
|---|---|
| `PENDING` | neither RPC shows the transaction, its block is not yet buried, or its minute has not closed |
| `UNCHECKABLE` | a feed or chain the court does not list, or a feed that had published nothing yet |
| `SPLIT` | the two RPCs show a different block, time or round, the second does not confirm the round's order, or OKX and Coinbase closed that minute more than 200 bps apart |
| `UNREADABLE` | a source could not be read |

Listed: ETH / USD and BTC / USD on Ethereum, Optimism, Base and Arbitrum, with each feed's heartbeat and deviation
threshold from Chainlink's own directory. `tests/stale_rules.py --live` checks every one on chain: its description and
its 8 decimals.

**No model is asked anything.** Prices are integers of 1e-8 dollars, compared in integer arithmetic, so every
validator reaches exactly the same digits.

## Why it holds

- **Nobody supplies a price or a time.** Only the transaction and the feed are named. The moment comes from the
  chain, the price from the feed's own rounds, the market from two exchanges.
- **The feed's history, not anyone's archive.** `getRoundData` returns any past round from current state, so the
  court needs no archive node and no old event logs, which free public RPCs no longer serve. It guesses where the
  round should be from its time, since rounds come at a fairly even pace, and falls back to splitting the range in
  quarters when a guess misses: about five small batches for a feed of 220,000 rounds, through every aggregator the
  feed has had.
- **Two operators for the chain, two for the market.** The first RPC does the search; the second confirms the
  transaction's block, place and time, the round found, and that the round after it came later. Two exchanges must
  agree on the minute's close within 200 bps.
- **The right round, to the transaction.** A round published in the transaction's own second is in effect only if its
  `AnswerUpdated` event sits before the transaction; chains that give many blocks one timestamp are handled the same
  way.
- **A ruling is final.** Asking again changes nothing. Each ruling stores the sources it read and an evidence digest.

## Proven on Bradbury, with real transactions

`scripts/prove.mjs`, with every transaction in `results/proof.json`. pchg, a stranger to every one of them, asks the
court. The Base transaction was found by reading Base's blocks through its sequencer halt of 2025-08-05: between
06:26 and 06:41 UTC about 150,000 transactions ran on Base while its ETH / USD feed was past its heartbeat. The
Ethereum one is an Aave V3 liquidation at 21:11 UTC in the crash of 2025-10-10.

| Case | Transaction | Court (Bradbury) | Verdict |
|---|---|---|---|
| Base, just after the sequencer came back, ETH / USD | [`0x3b3706b6`](https://basescan.org/tx/0x3b3706b69f92f9b71ecc530946ae8643dc4982f67982ba18b13bd97a5f65326f) | [`0x7358cbd1`](https://scan.bradbury.genlayer.com/tx/0x7358cbd11764c288984b6e62c2cab52b55370284adcefefbfb964bd17825e0f2) | **STALE**: $3,671.32, published 2,090 s before, on a 1,200 s heartbeat |
| the same transaction, BTC / USD | same | [`0x088e6f34`](https://scan.bradbury.genlayer.com/tx/0x088e6f3442f1b02e01cd3baa30f33a1832cd7a54beb5c6b89f28d03cece37a98) | **STALE**: $114,384.35, published 2,822 s before |
| an Aave V3 liquidation in the crash, ETH / USD on Ethereum | [`0x99982cef`](https://etherscan.io/tx/0x99982cef6ee22086df5b399f51bffb6a4ffcf15758b7346c9dda91c0cfd6cf80) | [`0x8a808fda`](https://scan.bradbury.genlayer.com/tx/0x8a808fda099f92e556fc4c257017c89d7e7bf1a8ddd55feb3e00d47f854f2a8a) | **SOUND**: $3,899.52, 528 s old on a 3,600 s heartbeat, 36 bps above a minute that traded $3,851.68 to $3,885.52 (100 allowed) |
| a hash Ethereum never saw | | [`0xf54c86f7`](https://scan.bradbury.genlayer.com/tx/0xf54c86f7b2a32ef1655654c2a033d9cdedda93595183f30b747e0f7932fca41c) | nothing stored |
| a feed the court does not list (Base USDC / USD) | | [`0x52fc7c4b`](https://scan.bradbury.genlayer.com/tx/0x52fc7c4b07f82f20299cb987448171639d4299421e1ebdec389e77aac76ae95a) | nothing stored |
| a chain the court does not read | | [`0xd8925e27`](https://scan.bradbury.genlayer.com/tx/0xd8925e2731a41e40fa5953e0d6e464382c4a48c20dd72d2cabc166e8aad92796) | nothing stored |
| asking again about a ruled pair | | [`0x52a69e1d`](https://scan.bradbury.genlayer.com/tx/0x52a69e1d6ba1d13396a05966345b72bc666bab74d4587bfc3c0c46ec8354cbc3) | the ruling stays as it was |

The ETH / USD case on Base took three asks: rounds [`0x5b9024e7`](https://scan.bradbury.genlayer.com/tx/0x5b9024e7d2a906314d1fae217d681fa2a608f5f06a2faea7f0dd75f925e236e5) and [`0xbe3fa24c`](https://scan.bradbury.genlayer.com/tx/0xbe3fa24ca577c1284a21e9473e936c2fc5145629bf5b6d5aaed4e044caa092a8) ended with no ruling and stored nothing, because a source
could not be read by every validator; the third ruled. That is the design: a reading that fails is never a verdict,
and the same question can be asked again.

Around them: `sound()` is false for the STALE price, true for the SOUND one and false for a pair never ruled; the
stale ruling records the round, its price, its age against the heartbeat and both venues' candles; the crash ruling
shows the price current and within the allowance; each carries an evidence digest; and the court lists exactly the
three rulings. All 14 checks pass.

`node scripts/verify.mjs` needs no keys: it compares the deployed source with `contracts/stale.py` byte for byte and
reads the status of every transaction above.

## Found while proving it

The first deployment (`0xaB1A6b0b...`, kept in `deployment.json` under `previous`, its run in `results/first_deploy/`)
read Base from Base's own RPC, `mainnet.base.org`, which answered every request from this machine. GenLayer's
validators could not reach it at all: each request waited out a 60-second timeout, three times. Two of the three Base
rulings never landed, and the third landed only when it was asked again. Simulating the call on the network showed
the failure (`error sending request for url (https://mainnet.base.org/)`). Base, Optimism and Arbitrum now search
through drpc, which the validators reach, with Tenderly confirming; a connection that cannot be made is no longer
retried; and the search was rebuilt to guess from the time, which cut its requests by about half.

## What the feeds actually do

Looking for a real `OFF_MARKET`, we compared every round of the four Ethereum, Base and Arbitrum feeds above with
OKX's and Coinbase's candles through the crash of 2025-10-10, 20:50 to 21:40 UTC, minute by minute. The worst
distance from the market was 38 bps on Ethereum (100 allowed), 9 on Base (65 allowed) and 6 on Arbitrum (55 allowed),
leaving aside the minutes when the two exchanges themselves were hundreds of bps apart, which the court calls `SPLIT`.
The feeds kept up with the market. What failed was the chain under them: when Base's sequencer stopped on 2025-08-05,
no update could land, and the first transactions after it ran on prices 35 and 47 minutes old. `OFF_MARKET` is proven
by the unit tests; on chain, the case that happened is the stale one.

## Tests

`python tests/stale_rules.py`: 46 checks through the real contract code against a stub of the runtime that serves a
Chainlink feed: the search against brute force at 150 random moments across three aggregators, the batch limits, its
cost in a feed of 220,000 rounds, a
moment before the current aggregator, rounds published in the transaction's own second (earlier in the block, later
in it, in a later block with the same time), every verdict and both edges (heartbeat plus a minute, the allowance),
stale and off together, BTC and Ethereum settings, every no-ruling state (shallow block, unknown hash, unsettled
minute, RPCs that disagree on presence, time, price or order, a second RPC asked once, missing, wrong-minute or
disagreeing candles, unreachable RPCs, a feed with no price yet, unlisted feeds and chains), finality, one ruling per
feed for the same transaction, paging, the policy, and a validator that reads a different price. `--live` runs the
same code on the real transactions and checks all eight listed feeds on chain: 59 checks.

## Use it from another contract

```python
ruling = json.loads(gl.contract.get_at(gl.Address(STALE)).view().verdict(8453, liquidation_tx, feed))
if ruling.get("verdict") == "STALE":
    ...  # compensate the liquidated user, or mark the integration that read it unguarded
```

`sound(chain, tx, feed)` is the one-line gate: true only for a final SOUND ruling.

## Reproduce

```bash
npm install
python tests/stale_rules.py --live
node scripts/verify.mjs
```

## Where it stops, plainly

- It rules on the price the feed offered at that place in the chain. It does not check that the transaction read that
  feed: the protocol's own configuration says which feed it reads.
- Heartbeats and thresholds are today's, from Chainlink's directory. A feed whose settings changed since the
  transaction is judged by today's.
- One-minute market resolution. OKX quotes in USDT and Coinbase in USD, both taken at a dollar.
- ETH / USD and BTC / USD on four chains. Anything else is `UNCHECKABLE`, never guessed.
- It rules; it moves no money. Contracts gate on `verdict()` and `sound()`.

## Licence

MIT.
