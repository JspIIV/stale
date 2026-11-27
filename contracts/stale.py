# v0.4.0
# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }
"""Stale: Internet Court rulings on whether a Chainlink price was fit to use at a transaction.

A lending market liquidates a position, a perp settles a trade, a vault prices a deposit, all on the price a
Chainlink feed showed at that moment. When the feed had stopped updating, or had drifted from the market, the user
on the losing side has nothing to show but a chart. Stale makes it a ruling other contracts can act on: a protocol
that compensates its users, an insurance pool, a risk desk scoring the integrations that read a feed unguarded.

rule(chain_id, tx_hash, feed), open to anybody, names the transaction and the feed. Everything else comes from
sources nobody in the dispute controls:

  the moment   the transaction's block, its place in the block and the block's time, from two independent RPCs
  the price    the feed's round in effect at that place: found among the feed's own past rounds with getRoundData,
               which every node serves from current state, and ordered within the block by the round's own event
  the market   that minute's one-minute candles on OKX and Coinbase, read from their public APIs

and rules:

  STALE       the price was older than the feed's heartbeat (plus a minute's grace): the feed had stopped updating
  OFF_MARKET  the price was current, but outside the minute's market band by more than the feed's own deviation
              threshold plus 50 bps
  SOUND       neither

A transaction not yet buried, a minute not yet closed, a feed or chain the court does not list, two RPCs or two
exchanges that disagree: no ruling, and the same call can be made again.

The court does not claim the transaction read the feed; it rules on the price the feed offered at that place in the
chain. No model is asked anything. Other contracts read it with verdict(chain_id, tx_hash, feed) and sound(...).
"""

import genlayer as gl
import hashlib
import json
import re

GRACE = 60            # seconds past the heartbeat before a price counts as stale: an update lands a block or two late
TOLERANCE_BPS = 50    # on top of the feed's own deviation threshold, for the minute's spread between venues
SETTLE_SECONDS = 180  # a minute's candle is final once the minute has closed; wait a little longer
VENUE_GAP_BPS = 200   # two exchanges whose closes differ by more than this disagree about the market
SCALE = 10 ** 8       # prices are integers in 1e-8 dollars, which is also every listed feed's own unit
MAX_PHASES = 6        # how many of a feed's aggregators the court will walk back through

# chain id -> (name, first RPC, second RPC, blocks a ruling waits for). Two operators per chain, both serving old
# receipts and blocks, both reachable from GenLayer's validators (Base's own RPC is not).
CHAINS = {
    1: ("ethereum", "https://rpc.mevblocker.io", "https://gateway.tenderly.co/public/mainnet", 12),
    10: ("optimism", "https://optimism.drpc.org", "https://gateway.tenderly.co/public/optimism", 60),
    8453: ("base", "https://base.drpc.org", "https://gateway.tenderly.co/public/base", 60),
    42161: ("arbitrum", "https://arbitrum.drpc.org", "https://gateway.tenderly.co/public/arbitrum", 240),
}
# chain id -> feed proxy -> (asset, heartbeat seconds, deviation threshold in bps), from Chainlink's feed directory.
FEEDS = {
    1: {"0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419": ("ETH", 3600, 50),
        "0xf4030086522a5beea4988f8ca5b36dbc97bee88c": ("BTC", 3600, 50)},
    10: {"0x13e3ee699d1909e989722e753853ae30b17e08c5": ("ETH", 1200, 15),
         "0xd702dd976fb76fffc2d3963d037dfdae5b04e593": ("BTC", 1200, 10)},
    8453: {"0x71041dddad3595f9ced3dccfbe3d1f4b0a16bb70": ("ETH", 1200, 15),
           "0x64c911996d3c6ac71f9b455b1e8e7266bcbd848f": ("BTC", 1200, 10)},
    42161: {"0x639fe6ab55c921f74e7fac1ee960c0b6293ba612": ("ETH", 1755, 5),
            "0x6ce185860a4963106506c203335a2910413708e9": ("BTC", 1755, 5)},
}
MARKETS = {"ETH": ("ETH-USDT", "ETH-USD"), "BTC": ("BTC-USDT", "BTC-USD")}
OKX = "https://www.okx.com/api/v5/market/history-candles?bar=1m&limit=1&instId="
COINBASE = "https://api.exchange.coinbase.com/products/"
HEADERS = {"User-Agent": "stale-court/1.0", "Accept": "application/json"}

LATEST, ROUND, PHASE_AGG = "0xfeaf968c", "0x9a6fc8f5", "0xc1597304"
ANSWER_UPDATED = "0x0559884fd3a460db3073b7fc896cc77986f16e378210ded43186175bf646fc5f"
LOW64 = (1 << 64) - 1

STALE, OFF_MARKET, SOUND = "STALE", "OFF_MARKET", "SOUND"
FINAL = (STALE, OFF_MARKET, SOUND)
PENDING, UNCHECKABLE, SPLIT, UNREADABLE = "PENDING", "UNCHECKABLE", "SPLIT", "UNREADABLE"

HASH = re.compile(r"^0x[0-9a-f]{64}$")
ADDR = re.compile(r"^0x[0-9a-f]{40}$")
DECIMAL = re.compile(r"^[0-9]+(\.[0-9]+)?$")


def _now() -> int:
    from datetime import datetime, timezone
    return int(datetime.now(timezone.utc).timestamp())


def tx_of(text) -> str:
    t = str(text if text is not None else "").strip().lower()
    return t if HASH.match(t) else ""


def addr_of(text) -> str:
    t = str(text if text is not None else "").strip().lower()
    return t if ADDR.match(t) else ""


def hex_int(text) -> int:
    try:
        return int(str(text), 16)
    except Exception:
        return -1


def price_of(text) -> int:
    """A decimal price as an integer in 1e-8 units, or -1. Exact: no float ever touches a price."""
    t = str(text if text is not None else "").strip()
    if not DECIMAL.match(t):
        return -1
    whole, _, frac = t.partition(".")
    return int(whole) * SCALE + int((frac + "0" * 8)[:8])


def _b(value) -> bytes:
    return bytes(value) if isinstance(value, (bytes, bytearray, memoryview)) else str(value).encode("utf-8")


def _json(res):
    status = int(getattr(res, "status", 0) or 0)
    try:
        return status, json.loads(_b(getattr(res, "body", b"") or b"").decode("utf-8"), parse_float=str, parse_int=str)
    except Exception:
        return status, None


# ------------------------------------------------------------------ talking to a chain

BATCH = 3   # requests per batch: drpc's free tier serves three
PROBES = 3  # rounds probed per batch while searching a feed's history


def _req(i: int, method: str, params: list) -> dict:
    return {"jsonrpc": "2.0", "id": i, "method": method, "params": params}


def _batch(url: str, reqs: list):
    """The results of the requests, in order, or None if any of them failed."""
    got = {}
    for start in range(0, len(reqs), BATCH):
        doc = None
        for _ in range(3):      # public RPCs shed load now and then: two more tries before giving up
            try:
                status, doc = _json(gl.nondet.web.post(url, body=json.dumps(reqs[start:start + BATCH]).encode("utf-8"),
                                                       headers={"Content-Type": "application/json"}))
            except Exception:
                return None     # not reachable at all: trying again would only wait out the same timeout
            if status < 400 and isinstance(doc, list) and all(isinstance(i, dict) and "error" not in i for i in doc):
                break
            doc = None
        if doc is None:
            return None
        for item in doc:
            got[str(item.get("id"))] = item.get("result")
    ids = [str(q["id"]) for q in reqs]
    return [got[i] for i in ids] if all(i in got for i in ids) else None


def _call(i: int, to: str, data: str) -> dict:
    return _req(i, "eth_call", [{"to": to, "data": data}, "latest"])


def _words(result) -> list:
    r = str(result or "")[2:]
    return [int(r[i:i + 64], 16) for i in range(0, len(r) - len(r) % 64, 64)]


def _round(result):
    """(round id, answer, updatedAt) from latestRoundData or getRoundData, or None."""
    try:
        w = _words(result)
    except Exception:
        return None
    if len(w) < 5:
        return None
    answer = w[1] - (1 << 256) if w[1] >> 255 else w[1]
    return (w[0], answer, w[3])


def _rounds(url: str, proxy: str, ids: list):
    got = _batch(url, [_call(i, proxy, ROUND + "%064x" % rid) for i, rid in enumerate(ids)])
    if got is None:
        return None
    out = [_round(r) for r in got]
    return None if any(r is None for r in out) else out


def _aggregator(url: str, proxy: str, phase: int) -> str:
    agg = _batch(url, [_call(0, proxy, PHASE_AGG + "%064x" % phase)])
    address = "0x" + str(agg[0])[-40:] if agg and isinstance(agg[0], str) and len(agg[0]) == 66 else ""
    return address if ADDR.match(address) and address != "0x" + "0" * 40 else ""


def _placed(url: str, proxy: str, rid: int, block: int):
    """(block, index) of the transaction that published round rid, looked for within 20 blocks of `block`, or None.
    Some chains give many blocks one timestamp, so a round's time alone cannot order it against a transaction."""
    address = _aggregator(url, proxy, rid >> 64)
    if not address:
        return None
    logs = _batch(url, [_req(0, "eth_getLogs", [{"address": address, "fromBlock": hex(max(0, block - 20)), "toBlock": hex(block + 20),
                                                  "topics": [ANSWER_UPDATED, None, "0x" + "%064x" % (rid & LOW64)]}])])
    if logs is None or not isinstance(logs[0], list) or len(logs[0]) != 1 or not isinstance(logs[0][0], dict):
        return None
    return (hex_int(logs[0][0].get("blockNumber")), hex_int(logs[0][0].get("transactionIndex")))


def round_at(url: str, proxy: str, latest, when: int, block: int, index: int):
    """The feed's round in effect at (block, index), whose time is `when`, and the id of the round after it (None if
    it was the latest): ("ok", round, next id), or ("none", None, None) when the feed had no round yet, or None if the
    chain could not be read. Rounds only ever move forward in time within one aggregator, so each phase is searched by
    where the time says the round should be, three probes to a batch, falling back to quarters when a guess misses."""
    top_phase = phase = latest[0] >> 64
    last, top_time = latest[0] & LOW64, latest[2]
    for _ in range(MAX_PHASES):
        if phase < 1 or last < 1:
            return ("none", None, None)
        firsts = _rounds(url, proxy, [(phase << 64) + 1])
        if firsts is None:
            return None
        if 0 < firsts[0][2] <= when:
            lo, hi, best = 1, last, firsts[0]       # updated(lo) <= when; the answer is in [lo, hi]
            ceiling = top_time                      # a time known to be at or after round hi + 1's
            guess = True
            while lo < hi:
                if guess and ceiling > best[2]:
                    # rounds come at a fairly even pace, so the time says roughly where to look: probe there
                    g = lo + (when - best[2]) * (hi + 1 - lo) // (ceiling - best[2])
                    d = max(1, (hi - lo) // 64)
                    probes = sorted({min(hi, max(lo + 1, x)) for x in (g - d, g, g + d)})
                else:
                    step = (hi - lo + PROBES) // (PROBES + 1)
                    probes = sorted({min(hi, lo + step * k) for k in range(1, PROBES + 1)})
                seen = _rounds(url, proxy, [(phase << 64) + p for p in probes])
                if seen is None:
                    return None
                new_lo, new_hi = lo, hi
                for p, r in zip(probes, seen):
                    if 0 < r[2] <= when:
                        new_lo, best = p, r
                    else:
                        new_hi, ceiling = p - 1, r[2]
                        break
                # a guess that did not halve the range is followed by a plain split, so the search always ends
                guess = (new_hi - new_lo) * 2 <= (hi - lo)
                lo, hi = new_lo, new_hi
            following = (phase << 64) + lo + 1 if lo < last else ((phase + 1) << 64) + 1 if phase < top_phase else None
            if best[2] == when:
                # published in a block with the transaction's own time: in effect only if it landed before it
                placed = _placed(url, proxy, best[0], block)
                if placed is None:
                    return None
                if placed >= (block, index):
                    if lo == 1:
                        return None     # the phase's first round, ordered after the transaction: not worth guessing
                    prev = _rounds(url, proxy, [(phase << 64) + lo - 1])
                    return ("ok", prev[0], best[0]) if prev else None
            return ("ok", best, following)
        # this aggregator started after the transaction: step back to the one before it
        phase -= 1
        if phase < 1:
            return ("none", None, None)
        address = _aggregator(url, proxy, phase)
        top = _batch(url, [_call(0, address, LATEST)]) if address else None
        prior = _round(top[0]) if top else None
        if prior is None:
            return None
        last, top_time = prior[0] & LOW64, prior[2]
    return None


def _moment(receipt, block_doc):
    """(block, index, time) from a receipt and its block, or None."""
    if not isinstance(receipt, dict) or not isinstance(block_doc, dict):
        return None
    block, index, when = hex_int(receipt.get("blockNumber")), hex_int(receipt.get("transactionIndex")), hex_int(block_doc.get("timestamp"))
    if block < 0 or index < 0 or when <= 0 or hex_int(block_doc.get("number")) != block:
        return None
    return block, index, when


def fetch(url: str, tx: str, proxy: str):
    """The first RPC does the search: {found, head, block, index, time, round, next}, or None if it could not be read."""
    first = _batch(url, [_req(0, "eth_getTransactionReceipt", [tx]), _req(1, "eth_blockNumber", []), _call(2, proxy, LATEST)])
    if first is None:
        return None
    receipt, head, top = first
    latest = _round(top)
    if latest is None:
        return None
    if not isinstance(receipt, dict):
        return {"found": False}
    got = _batch(url, [_req(0, "eth_getBlockByNumber", [hex(max(0, hex_int(receipt.get("blockNumber")))), False])])
    moment = _moment(receipt, got[0]) if got else None
    if moment is None:
        return None
    block, index, when = moment
    found = round_at(url, proxy, latest, when, block, index)
    if found is None:
        return None
    _, rnd, following = found
    return {"found": True, "head": hex_int(head), "block": block, "index": index, "time": when,
            "round": None if rnd is None else [str(rnd[0]), str(rnd[1]), rnd[2]], "next": following}


def confirm(url: str, tx: str, proxy: str, a):
    """The second RPC checks the first one's answer instead of repeating the search: the transaction's block, place
    and time, the round found, and that the round after it came later. One batch, two calls; None if unreadable."""
    reqs = [_req(0, "eth_getTransactionReceipt", [tx]), _req(1, "eth_blockNumber", [])]
    if a and a.get("found"):
        reqs.append(_req(2, "eth_getBlockByNumber", [hex(a["block"]), False]))
        if a.get("round"):
            reqs.append(_call(3, proxy, ROUND + "%064x" % int(a["round"][0])))
            if a.get("next") is not None:
                reqs.append(_call(4, proxy, ROUND + "%064x" % a["next"]))
    got = _batch(url, reqs)
    if got is None:
        return None
    if not isinstance(got[0], dict):
        return {"found": False}
    if len(got) < 3:
        return {"found": True, "head": hex_int(got[1])}   # the first RPC did not see it: judge() calls that a split
    moment = _moment(got[0], got[2])
    if moment is None:
        return None
    block, index, when = moment
    out = {"found": True, "head": hex_int(got[1]), "block": block, "index": index, "time": when, "round": None}
    if len(got) < 4:
        return out
    rnd = _round(got[3])
    after = _round(got[4]) if len(got) > 4 else None
    if rnd is None or (len(got) > 4 and after is None):
        return None
    ordered = rnd[2] <= when and (after is None or after[2] >= when)
    if ordered and rnd[2] == when:
        placed = _placed(url, proxy, rnd[0], block)
        ordered = placed is not None and placed < (block, index)
    if ordered and after is not None and after[2] == when:
        placed = _placed(url, proxy, after[0], block)
        ordered = placed is not None and placed >= (block, index)
    out["round"] = [str(rnd[0]), str(rnd[1]), rnd[2]] if ordered else "out of order"
    return out


# ------------------------------------------------------------------ the market

def read_okx(doc, minute: int):
    if not isinstance(doc, dict) or str(doc.get("code", "")) != "0":
        return None
    rows = doc.get("data") or []
    if not rows or not isinstance(rows[0], list) or len(rows[0]) < 5 or str(rows[0][0]) != str(minute * 1000):
        return None
    low, high, close = price_of(rows[0][3]), price_of(rows[0][2]), price_of(rows[0][4])
    return (low, high, close) if min(low, high, close) > 0 and low <= high else None


def read_coinbase(doc, minute: int):
    if not isinstance(doc, list):
        return None
    for row in doc:
        if isinstance(row, list) and len(row) >= 5 and str(row[0]) == str(minute):
            low, high, close = price_of(row[1]), price_of(row[2]), price_of(row[4])
            return (low, high, close) if min(low, high, close) > 0 and low <= high else None
    return None


def fetch_market(asset: str, minute: int):
    okx_id, cb_id = MARKETS[asset]
    out = []
    for url, reader in ((OKX + okx_id + "&after=" + str((minute + 60) * 1000), read_okx),
                        (COINBASE + cb_id + "/candles?granularity=60&start=" + str(minute) + "&end=" + str(minute + 60), read_coinbase)):
        try:
            status, doc = _json(gl.nondet.web.get(url, headers=HEADERS))
        except Exception:
            status, doc = 0, None
        out.append(reader(doc, minute) if status < 400 else None)
    return out[0], out[1]


# ------------------------------------------------------------------ the verdict

def _usd(units: int) -> str:
    sign = "-" if units < 0 else ""
    units = abs(units)
    return sign + "$" + str(units // SCALE) + "." + str(units % SCALE).rjust(8, "0")[:2]


def judge(chain: int, feed: str, first, second, okx, coinbase, now: int) -> dict:
    """The verdict from what two RPCs and two exchanges show. Pure: unit tested."""
    if chain not in CHAINS:
        return {"verdict": UNCHECKABLE, "why": "the court reads no chain with id " + str(chain) + "."}
    if feed not in FEEDS[chain]:
        return {"verdict": UNCHECKABLE, "why": "the court lists no feed " + feed + " on " + CHAINS[chain][0] + "."}
    if first is None or second is None:
        return {"verdict": UNREADABLE}
    if not first.get("found") or not second.get("found"):
        if first.get("found") != second.get("found"):
            return {"verdict": SPLIT, "why": "one RPC shows the transaction and the other does not yet."}
        return {"verdict": PENDING, "why": "neither RPC shows this transaction; it may be unknown, or not mined yet."}
    keys = ("block", "index", "time", "round")
    if any(first.get(k) != second.get(k) for k in keys):
        return {"verdict": SPLIT, "why": "the two RPCs do not show the same block, or the second does not confirm the round in effect."}
    depth = CHAINS[chain][3]
    if min(first["head"], second["head"]) - first["block"] < depth:
        return {"verdict": PENDING, "why": "the block is not " + str(depth) + " blocks deep yet; ask again shortly."}
    if first["round"] is None:
        return {"verdict": UNCHECKABLE, "why": "the feed had published no price yet at this transaction."}
    asset, heartbeat, deviation = FEEDS[chain][feed]
    rid, answer, updated = int(first["round"][0]), int(first["round"][1]), first["round"][2]
    when = first["time"]
    minute = when - when % 60
    age = when - updated
    base = {"chain": chain, "feed": feed, "asset": asset, "block": first["block"], "index": first["index"], "time": when,
            "minute": minute, "round": str(rid), "answer": str(answer), "updated_at": updated, "age": age,
            "heartbeat": heartbeat, "deviation_bps": deviation}
    if answer <= 0:
        return dict(base, verdict=UNCHECKABLE, why="the feed's price at that moment was not a positive number.")
    if now - minute < SETTLE_SECONDS:
        return dict(base, verdict=PENDING, why="the minute of this transaction has not settled on the exchanges yet; ask again in a few minutes.")
    if okx is None or coinbase is None:
        return dict(base, verdict=UNREADABLE, why="an exchange's candle for that minute could not be read.")
    gap = abs(okx[2] - coinbase[2]) * 10000 // min(okx[2], coinbase[2])
    if gap > VENUE_GAP_BPS:
        return dict(base, verdict=SPLIT, why="OKX and Coinbase closed that minute " + str(gap) + " bps apart, so the market itself is in doubt.")
    low, high = min(okx[0], coinbase[0]), max(okx[1], coinbase[1])
    miss = (low - answer) * 10000 // low if answer < low else (answer - high) * 10000 // high if answer > high else 0
    stale, off = age > heartbeat + GRACE, miss > deviation + TOLERANCE_BPS
    base.update({"okx": [str(v) for v in okx], "coinbase": [str(v) for v in coinbase], "low": low, "high": high,
                 "miss_bps": miss, "allowed_bps": deviation + TOLERANCE_BPS, "stale": stale, "off_market": off})
    shown = "The feed showed " + _usd(answer) + " per " + asset + ", published " + str(age) + " s earlier"
    band = "; the market traded " + _usd(low) + " to " + _usd(high) + " that minute"
    where = ", inside that band." if miss == 0 else ", " + str(miss) + " bps outside it (" + str(deviation + TOLERANCE_BPS) + " allowed)."
    if stale:
        return dict(base, verdict=STALE, why=shown + ", past its " + str(heartbeat) + " s heartbeat: the feed had stopped updating" + band + where)
    if off:
        return dict(base, verdict=OFF_MARKET, why=shown + ", within its heartbeat" + band + where)
    return dict(base, verdict=SOUND, why=shown + ", within its " + str(heartbeat) + " s heartbeat" + band + where)


def evidence(chain: int, tx: str, feed: str, got: dict) -> str:
    """A digest of what the round agreed: anyone can recompute it from the chain and the two exchanges."""
    line = "|".join([str(chain), tx, feed] + [str(got.get(k, "")) for k in ("verdict", "block", "index", "time", "round", "answer", "updated_at", "miss_bps")]
                    + [",".join(got.get("okx", [])), ",".join(got.get("coinbase", []))])
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def check(chain: int, tx: str, feed: str, now: int) -> dict:
    first = second = okx = coinbase = None
    if chain in CHAINS and feed in FEEDS[chain]:
        _, a, b, _ = CHAINS[chain]
        first = fetch(a, tx, feed)
        second = confirm(b, tx, feed, first) if first is not None else None
        if first is not None and second is not None and first.get("found") and first.get("round") and all(first.get(k) == second.get(k) for k in ("block", "index", "time", "round")):
            minute = first["time"] - first["time"] % 60
            if now - minute >= SETTLE_SECONDS:
                okx, coinbase = fetch_market(FEEDS[chain][feed][0], minute)
    got = judge(chain, feed, first, second, okx, coinbase, now)
    got["evidence"] = evidence(chain, tx, feed, got)
    return got


def _key(chain: int, tx: str, feed: str) -> str:
    return str(chain) + ":" + tx + ":" + feed


class Stale(gl.contract.Contract):
    # "chain:tx:feed" -> ruling JSON
    rulings: gl.storage.TreeMap[str, str]
    ids: gl.storage.DynArray[str]

    def __init__(self) -> None:
        pass

    @gl.public.write
    def rule(self, chain_id: int, tx_hash: str, feed: str) -> str:
        """Rule on whether the price `feed` offered at transaction tx_hash on chain chain_id was fit to use. Open to
        anybody; a ruling is final."""
        tx, proxy = tx_of(tx_hash), addr_of(feed)
        try:
            chain = int(chain_id)
        except Exception:
            chain = -1
        if chain not in CHAINS:
            return json.dumps({"ok": False, "error": "the court reads chains " + ", ".join(str(c) for c in CHAINS)})
        if not tx:
            return json.dumps({"ok": False, "error": "give the transaction hash as 0x and 64 hex characters"})
        if proxy not in FEEDS[chain]:
            return json.dumps({"ok": False, "error": "the court lists these feeds on " + CHAINS[chain][0] + ": " + ", ".join(FEEDS[chain])})
        if self.rulings.get(_key(chain, tx, proxy), None) is not None:
            return json.dumps({"ok": False, "error": "the court has already ruled on this transaction and feed"})
        now = _now()

        def lead() -> dict:
            return check(chain, tx, proxy, now)

        def agree(leaders_res) -> bool:
            if not isinstance(leaders_res, gl.vm.Return) or not isinstance(leaders_res.calldata, dict):
                return False
            mine, theirs = check(chain, tx, proxy, now), leaders_res.calldata
            return all(mine.get(k) == theirs.get(k) for k in ("verdict", "evidence"))

        got = gl.vm.run_nondet(lead, agree)
        verdict = str(got.get("verdict", "")) if isinstance(got, dict) else ""
        if verdict not in FINAL:
            if verdict in (PENDING, UNCHECKABLE, SPLIT):
                return json.dumps({"ok": False, "verdict": verdict, "error": str(got.get("why", "")) + " Nothing changed."})
            return json.dumps({"ok": False, "verdict": verdict, "error": "a source could not be read; nothing changed."})
        record = dict(got)
        record.update({"tx": tx, "chain_name": CHAINS[chain][0], "ruled_at": _now(), "by": gl.message.sender_address.as_hex.lower(),
                       "sources": {"chain": list(CHAINS[chain][1:3]), "market": ["OKX " + MARKETS[got["asset"]][0], "Coinbase " + MARKETS[got["asset"]][1]]}})
        self.ids.append(_key(chain, tx, proxy))
        self.rulings[_key(chain, tx, proxy)] = json.dumps(record)
        return json.dumps({"ok": True, "verdict": verdict, "why": got.get("why", ""), "evidence": got.get("evidence", "")})

    # ------------------------------------------------------------------ reads

    @gl.public.view
    def verdict(self, chain_id: int, tx_hash: str, feed: str) -> str:
        """The ruling, or {"exists": false}. What other contracts gate on."""
        stored = self.rulings.get(_key(int(chain_id), tx_of(tx_hash), addr_of(feed)), None)
        return stored if stored is not None else json.dumps({"exists": False})

    @gl.public.view
    def sound(self, chain_id: int, tx_hash: str, feed: str) -> bool:
        """True only for a final SOUND ruling."""
        stored = self.rulings.get(_key(int(chain_id), tx_of(tx_hash), addr_of(feed)), None)
        return stored is not None and json.loads(stored).get("verdict") == SOUND

    @gl.public.view
    def policy(self) -> str:
        return json.dumps({
            "price": "the feed's round in effect at the transaction's place in its block, found among its past rounds with getRoundData",
            "stale_when": "older than the feed's heartbeat plus " + str(GRACE) + " s",
            "off_market_when": "outside the minute's OKX and Coinbase band by more than the feed's deviation threshold plus " + str(TOLERANCE_BPS) + " bps",
            "feeds": {str(c): {f: {"asset": v[0], "heartbeat": v[1], "deviation_bps": v[2]} for f, v in t.items()} for c, t in FEEDS.items()},
            "chains": {str(k): {"name": v[0], "depth": v[3]} for k, v in CHAINS.items()},
            "verdicts": list(FINAL), "no_ruling": [PENDING, UNCHECKABLE, SPLIT, UNREADABLE], "model": "none",
        })

    @gl.public.view
    def page(self, start: int, count: int) -> str:
        total = len(self.ids)
        begin = max(0, int(start))
        want = min(50, max(1, int(count)))
        out = []
        pos = total - 1 - begin
        while pos >= 0 and len(out) < want:
            out.append(json.loads(self.rulings[self.ids[pos]]))
            pos -= 1
        return json.dumps({"total": total, "items": out})
