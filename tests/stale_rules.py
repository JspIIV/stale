"""Stale's rules, exercised through the real contract against a stub of the GenLayer runtime.

    python tests/stale_rules.py           unit checks: blocks, receipts, feed rounds and candles served from memory
    python tests/stale_rules.py --live    the same contract code against the real RPCs, OKX and Coinbase, on real
                                          transactions (nothing is written to any chain)
"""

import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stub  # noqa: E402

FEED = "0x71041dddad3595f9ced3dccfbe3d1f4b0a16bb70"      # Base ETH / USD: heartbeat 1200 s, deviation 15 bps
BTC_FEED = "0x64c911996d3c6ac71f9b455b1e8e7266bcbd848f"  # Base BTC / USD: heartbeat 1200 s, deviation 10 bps
AGG1, AGG2 = "0x" + "a1" * 20, "0x" + "a2" * 20
TX = "0x" + "1" * 64
BLOCK, INDEX = 5000, 3
MINUTE = 1795300000 - 1795300000 % 60
T = MINUTE + 20
NOW = T + 3600
D = 10 ** 8

RESULTS = []


def check_(label, cond):
    RESULTS.append((label, bool(cond)))
    print(("  ok   " if cond else "  FAIL ") + label)


def okx(low, high, close, minute=MINUTE):
    return {"code": "0", "msg": "", "data": [[str(minute * 1000), "1", str(high), str(low), str(close), "1", "1", "1", "1"]]}


def coinbase(low, high, close, minute=MINUTE):
    return [[minute + 60, 1, 2, 1, 2, 1], [minute, low, high, 1, close, 1]]


def phases(last_update=T - 100, answer=3000 * D, same=None):
    """Phase 1: rounds every 600 s long ago. Phase 2: rounds every 300 s up to last_update, then one more an hour
    later. same=(answer, block, index) adds a round published at exactly T in that place."""
    p1 = [(2900 * D, T - 90000 + 600 * k, 100 + k, 0) for k in range(20)]
    p2, t = [], T - 20000
    while t < last_update:
        p2.append((answer, t, 4000, 0)); t += 300
    p2.append((answer, last_update, BLOCK - 1, 0))
    if same:
        p2.append((same[0], T, same[1], same[2]))
    p2.append((answer, T + 3600, BLOCK + 500, 0))
    return {1: (AGG1, p1), 2: (AGG2, p2)}


def world(m, gl, chain=8453, feed=FEED, feeds=None, head=BLOCK + 100, block_time=T, candles=((2995, 3005, 3000), (2996, 3004, 3001)), asset="ETH"):
    web = gl.nondet.web
    web.chains.clear(); web.pages.clear(); web.calls.clear()
    _, a, b, _ = m.CHAINS[chain]
    for url in (a, b):
        c = stub.Chain(head)
        c.blocks[BLOCK] = ["0x" + "%064x" % i for i in range(INDEX)] + [TX]
        c.times[BLOCK] = block_time
        c.receipts[TX] = {"transactionHash": TX, "transactionIndex": hex(INDEX), "blockNumber": hex(BLOCK), "status": "0x1", "logs": []}
        c.feeds[feed] = feeds if feeds is not None else phases()
        web.chains[url] = c
    okx_id, cb_id = m.MARKETS[asset]
    if candles and candles[0]:
        web.pages[m.OKX + okx_id] = (200, okx(*candles[0]))
    if candles and candles[1]:
        web.pages[m.COINBASE + cb_id + "/"] = (200, coinbase(*candles[1]))
    return web.chains[a], web.chains[b]


def run(m, chain=8453, feed=FEED, now=NOW, tx=TX):
    return m.check(chain, tx, feed, now)


def main():
    m, gl = stub.load()
    A, B = m.CHAINS[8453][1], m.CHAINS[8453][2]

    print("finding the round in effect")
    rng = random.Random(7)
    feeds = {1: (AGG1, []), 2: (AGG2, []), 3: ("0x" + "a3" * 20, [])}
    t = 1_700_000_000
    for ph in (1, 2, 3):
        for _ in range(rng.randint(40, 400)):
            t += rng.choice([1, 2, 5, 30, 600, 1200, 3601])
            feeds[ph][1].append((rng.randint(1, 10 ** 12), t, 0, 0))
        t += 5000
    world(m, gl, feeds=feeds)
    every = [((ph << 64) + i + 1, r[1]) for ph in (1, 2, 3) for i, r in enumerate(feeds[ph][1])]
    top = m._round(m._batch(A, [m._call(0, FEED, m.LATEST)])[0])
    wrong = 0
    for _ in range(150):
        when = rng.randint(every[0][1] - 100, t)
        want = [rid for rid, u in every if u <= when]
        got = m.round_at(A, FEED, top, when, 1, 0)
        if (want and (got[0] != "ok" or got[1][0] != want[-1])) or (not want and got[0] != "none"):
            wrong += 1
    check_("across three aggregators and 150 random moments, the search finds exactly the latest round at or before each", wrong == 0)
    biggest = max(len(ms) for u, ms in gl.nondet.web.calls)
    calls = max(ms.count("eth_call") for u, ms in gl.nondet.web.calls)
    check_("no batch holds more than three requests, drpc's free-tier limit", biggest <= 3 and calls <= 3)
    rounds, u = [], 1_700_000_000
    for _ in range(220000):
        u += rng.choice([2, 10, 60, 300, 600, 1200, 1200, 1200])
        rounds.append((1, u, 0, 0))
    world(m, gl, feeds={1: (AGG1, rounds)})
    top = m._round(m._batch(A, [m._call(0, FEED, m.LATEST)])[0])
    asked, right = [], 0
    for _ in range(60):
        when = rng.randint(rounds[0][1], u)
        gl.nondet.web.calls.clear()
        got = m.round_at(A, FEED, top, when, 1, 0)
        right += got[1][0] & m.LOW64 == max(i + 1 for i, r in enumerate(rounds) if r[1] <= when)
        asked.append(len(gl.nondet.web.calls))
    check_("in a feed of 220,000 rounds the search guesses from the time: right every time, %.1f batches on average, %d at most"
           % (sum(asked) / len(asked), max(asked)), right == 60 and sum(asked) / len(asked) < 7 and max(asked) <= 12)
    world(m, gl)
    before = m.round_at(A, FEED, m._round(m._batch(A, [m._call(0, FEED, m.LATEST)])[0]), T - 50000, 1, 0)
    check_("a moment before the current aggregator began is found in the one before it, and the next round is the new one's first",
           before[0] == "ok" and before[1][0] >> 64 == 1 and before[2] == (2 << 64) + 1)

    print("\nrounds published in the transaction's own second")
    world(m, gl, feeds=phases(same=(3100 * D, BLOCK, INDEX - 2)))
    check_("a round published earlier in the same block is the one in effect", run(m)["answer"] == str(3100 * D))
    world(m, gl, feeds=phases(same=(3100 * D, BLOCK, INDEX + 2)))
    check_("a round published later in the same block is not: the one before it is", run(m)["answer"] == str(3000 * D))
    world(m, gl, feeds=phases(same=(3100 * D, BLOCK + 1, 0)))
    check_("nor is one published in a later block that carries the same time", run(m)["answer"] == str(3000 * D))

    print("\nverdicts")
    world(m, gl)
    got = run(m)
    check_("a price 100 s old and inside the minute's band is SOUND", got["verdict"] == "SOUND" and got["age"] == 100 and got["miss_bps"] == 0)
    check_("the band is the lowest low and the highest high of OKX and Coinbase", got["low"] == 2995 * D and got["high"] == 3005 * D)
    world(m, gl, feeds=phases(last_update=T - 1261))
    got = run(m)
    check_("a price 1261 s old on a 1200 s heartbeat is STALE", got["verdict"] == "STALE" and got["stale"] and not got["off_market"])
    world(m, gl, feeds=phases(last_update=T - 1260))
    check_("at exactly the heartbeat plus a minute it is still SOUND", run(m)["verdict"] == "SOUND")
    world(m, gl, feeds=phases(answer=3030 * D))
    got = run(m)
    check_("a current price 83 bps above the band, with 65 allowed, is OFF_MARKET", got["verdict"] == "OFF_MARKET" and got["miss_bps"] == 83)
    world(m, gl, feeds=phases(answer=3024 * D))
    got = run(m)
    check_("63 bps above it is SOUND", got["verdict"] == "SOUND" and got["miss_bps"] == 63)
    world(m, gl, feeds=phases(answer=2970 * D))
    check_("below the band counts the same way", run(m)["verdict"] == "OFF_MARKET")
    world(m, gl, feeds=phases(last_update=T - 5000, answer=3100 * D))
    got = run(m)
    check_("a price both stale and off the market is STALE, and says it is off too", got["verdict"] == "STALE" and got["off_market"])
    world(m, gl, feed=BTC_FEED, feeds=phases(answer=60000 * D), candles=((59900, 60100, 60000), (59950, 60050, 60010)), asset="BTC")
    got = run(m, feed=BTC_FEED)
    check_("a BTC feed is checked against BTC markets", got["verdict"] == "SOUND" and got["asset"] == "BTC"
           and any(k == "GET" and "BTC-USDT" in u for k, u in gl.nondet.web.calls) and any(k == "GET" and "BTC-USD/" in u for k, u in gl.nondet.web.calls))
    world(m, gl, chain=1, feed="0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419", feeds=phases(answer=3029 * D, last_update=T - 3000))
    got = run(m, chain=1, feed="0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419")
    check_("Ethereum's ETH feed has its own heartbeat (3600 s) and allowance (100 bps)", got["verdict"] == "SOUND" and got["allowed_bps"] == 100)

    print("\nno ruling")
    world(m, gl, head=BLOCK + 59)
    check_("a block not yet 60 deep on Base is PENDING", run(m)["verdict"] == "PENDING")
    world(m, gl)
    check_("a hash neither RPC knows is PENDING, never a verdict", run(m, tx="0x" + "2" * 64)["verdict"] == "PENDING")
    world(m, gl)
    gl.nondet.web.calls.clear()
    got = run(m, now=MINUTE + 100)
    check_("a minute not yet settled is PENDING, and no exchange is asked", got["verdict"] == "PENDING" and not any(u == "GET" for u, _ in gl.nondet.web.calls))
    a, b = world(m, gl)
    del b.receipts[TX]
    check_("one RPC that shows it and one that does not is SPLIT", run(m)["verdict"] == "SPLIT")
    a, b = world(m, gl)
    b.times[BLOCK] = T + 2
    check_("two RPCs that give the block different times are SPLIT", run(m)["verdict"] == "SPLIT")
    a, b = world(m, gl)
    ph = b.feeds[FEED][2][1]
    i = max(k for k, r in enumerate(ph) if r[1] <= T)
    ph[i] = (3001 * D,) + ph[i][1:]
    check_("a second RPC that shows another price for the round is SPLIT", run(m)["verdict"] == "SPLIT")
    a, b = world(m, gl)
    ph = b.feeds[FEED][2][1]
    ph[i + 1] = (ph[i + 1][0], T - 10) + ph[i + 1][2:]
    check_("a second RPC whose next round came before the transaction does not confirm the round: SPLIT", run(m)["verdict"] == "SPLIT")
    a, b = world(m, gl)
    gl.nondet.web.calls.clear()
    run(m)
    asked = [ms for u, ms in gl.nondet.web.calls if u == B]
    check_("the second RPC is asked for five things in two batches: it checks the answer instead of repeating the search",
           len(asked) == 2 and sum(ms.count("eth_call") for ms in asked) == 2)
    world(m, gl, candles=((2995, 3005, 3000), None))
    check_("an exchange that cannot be read is UNREADABLE", run(m)["verdict"] == "UNREADABLE")
    world(m, gl)
    gl.nondet.web.pages[m.OKX + "ETH-USDT"] = (200, okx(2995, 3005, 3000, minute=MINUTE - 60))
    check_("a candle for another minute is never used", run(m)["verdict"] == "UNREADABLE")
    world(m, gl, candles=((2995, 3005, 3000), (2900, 2950, 2930)))
    check_("two exchanges more than 200 bps apart are SPLIT: the market itself is in doubt", run(m)["verdict"] == "SPLIT")
    a, b = world(m, gl)
    a.down = True
    check_("a first RPC that cannot be reached is UNREADABLE", run(m)["verdict"] == "UNREADABLE")
    a, b = world(m, gl)
    b.broken.add("eth_call")
    check_("a second RPC that refuses is UNREADABLE", run(m)["verdict"] == "UNREADABLE")
    world(m, gl, feeds={1: (AGG1, [(2900 * D, T + 10, BLOCK + 5, 0)])})
    check_("a feed that had published nothing yet is UNCHECKABLE", run(m)["verdict"] == "UNCHECKABLE")
    world(m, gl)
    gl.nondet.web.calls.clear()
    got = run(m, feed="0x" + "9" * 40)
    check_("a feed the court does not list is UNCHECKABLE, and nothing is read", got["verdict"] == "UNCHECKABLE" and not gl.nondet.web.calls)
    check_("so is a chain it does not read", run(m, chain=56)["verdict"] == "UNCHECKABLE")

    print("\nthe court")
    c = stub.fresh(m)
    m._now = lambda: NOW
    world(m, gl, feeds=phases(last_update=T - 2090))
    out = json.loads(c.rule(8453, TX.upper().replace("0X", "0x"), FEED.upper().replace("0X", "0x")))
    check_("rule() stores a STALE ruling, keyed by chain, hash and feed, case-insensitively", out["ok"] and out["verdict"] == "STALE")
    rec = json.loads(c.verdict(8453, TX, FEED))
    check_("the ruling records the round, its price and age, the heartbeat, both candles and every source",
           rec["age"] == 2090 and rec["heartbeat"] == 1200 and rec["round"] and rec["okx"] and rec["coinbase"]
           and rec["sources"]["chain"] == [A, B] and len(rec["sources"]["market"]) == 2)
    check_("sound() is false for it", c.sound(8453, TX, FEED) is False)
    world(m, gl)
    again = json.loads(c.rule(8453, TX, FEED))
    check_("a final ruling is never changed, even if the sources change", not again["ok"] and json.loads(c.verdict(8453, TX, FEED))["verdict"] == "STALE")
    world(m, gl, feed=BTC_FEED, feeds=phases(answer=60000 * D), candles=((59900, 60100, 60000), (59950, 60050, 60010)), asset="BTC")
    json.loads(c.rule(8453, TX, BTC_FEED))
    check_("the same transaction gets its own ruling for another feed, and sound() is true for a SOUND one", c.sound(8453, TX, BTC_FEED) is True)
    world(m, gl)
    out = json.loads(c.rule(8453, "0x" + "2" * 64, FEED))
    check_("a call with no ruling stores nothing", not out["ok"] and out["verdict"] == "PENDING" and len(c.ids) == 2)
    gl.nondet.web.calls.clear()
    check_("a feed the court does not list is refused before anything is read", not json.loads(c.rule(8453, TX, "0x" + "9" * 40))["ok"] and not gl.nondet.web.calls)
    check_("a malformed hash is refused", not json.loads(c.rule(8453, "0x12", FEED))["ok"])
    check_("verdict() of a pair never ruled says it does not exist", json.loads(c.verdict(8453, "0x" + "4" * 64, FEED)) == {"exists": False})
    page = json.loads(c.page(0, 10))
    check_("page() lists newest first", page["total"] == 2 and page["items"][0]["asset"] == "BTC")
    pol = json.loads(c.policy())
    check_("the policy lists every feed with its heartbeat and threshold, and says no model is asked",
           pol["feeds"]["8453"][FEED]["heartbeat"] == 1200 and pol["feeds"]["1"]["0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419"]["deviation_bps"] == 50 and pol["model"] == "none")

    print("\nthe round")
    world(m, gl)
    lead = run(m)
    world(m, gl, feeds=phases(answer=3000 * D + 1))
    mine = run(m)
    check_("a validator that reads a different price reaches a different evidence digest, so the round fails",
           lead["verdict"] == mine["verdict"] and lead["evidence"] != mine["evidence"])
    world(m, gl)
    check_("the same sources give the same digest every time", run(m)["evidence"] == lead["evidence"])

    if "--live" in sys.argv:
        live()

    failed = [l for l, ok in RESULTS if not ok]
    print("\n%d checks, %d failed" % (len(RESULTS), len(failed)))
    sys.exit(1 if failed else 0)


BASE_HALT = "0x3b3706b69f92f9b71ecc530946ae8643dc4982f67982ba18b13bd97a5f65326f"
AAVE_CRASH = "0x99982cef6ee22086df5b399f51bffb6a4ffcf15758b7346c9dda91c0cfd6cf80"
LIVE = [
    (8453, BASE_HALT, "0x71041dddad3595f9ced3dccfbe3d1f4b0a16bb70", "STALE"),
    (8453, BASE_HALT, "0x64c911996d3c6ac71f9b455b1e8e7266bcbd848f", "STALE"),
    (1, AAVE_CRASH, "0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419", "SOUND"),
    (1, "0x903e9845e170ee0a02a6c2b2f2cc9615c3a6409c7fa4614c651b17dfa4449bf7", "0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419", "SOUND"),
    (1, "0x" + "00" * 31 + "01", "0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419", "PENDING"),
]


def live():
    print("\nlive: real transactions, real RPCs, real OKX and Coinbase")
    m, gl = stub.load(live=True)
    now = m._now()
    for chain, tx, feed, want in LIVE:
        got = m.check(chain, tx, feed, now)
        check_("%d %s %s: %s, wanted %s | %s" % (chain, tx[:10], m.FEEDS[chain][feed][0], got.get("verdict"), want, got.get("why", "")[:150]), got.get("verdict") == want)
    for chain, table in m.FEEDS.items():
        for feed, (asset, _, _) in table.items():
            res = gl.nondet.web.post(m.CHAINS[chain][1], body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_call",
                                     "params": [{"to": feed, "data": "0x7284e416"}, "latest"]}).encode(), headers={"Content-Type": "application/json"})
            text = bytes.fromhex(json.loads(res.body)["result"][2:]).decode("latin-1")
            res2 = gl.nondet.web.post(m.CHAINS[chain][1], body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_call",
                                      "params": [{"to": feed, "data": "0x313ce567"}, "latest"]}).encode(), headers={"Content-Type": "application/json"})
            decimals = int(json.loads(res2.body)["result"], 16)
            check_("chain %d feed %s is %s / USD with 8 decimals on chain" % (chain, feed[:10], asset), (asset + " / USD") in text and decimals == 8)


if __name__ == "__main__":
    main()
