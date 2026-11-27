"""A stub of the GenLayer runtime, enough to run contracts/stale.py in plain Python.

The chain is served from memory, or the real RPCs when live=True (reads only: no chain is ever written).
"""

import io
import json
import os
import subprocess
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
CONTRACT = os.path.join(HERE, "..", "contracts", "stale.py")


class _Store:
    def __init__(self, kind): self.kind = kind
    def __class_getitem__(cls, item): return cls("map" if isinstance(item, tuple) else "list")
    def make(self): return {} if self.kind == "map" else []


class _Address:
    def __init__(self, h): self.as_hex = str(h)


class _Return:
    def __init__(self, calldata): self.calldata = calldata


class RoundFailed(Exception):
    pass


class _Res:
    def __init__(self, status, body): self.status, self.body = status, body


def _curl(url, body=None, headers=None):
    # curl, not urllib: some public RPCs refuse Python's default client
    cmd = ["curl", "-s", "-m", "60", "-w", "\n%{http_code}"]
    for k, v in (headers or {}).items():
        cmd += ["-H", k + ": " + (v.decode() if isinstance(v, bytes) else v)]
    if body is not None:
        cmd += ["-X", "POST", "--data-binary", "@-"]
    out = subprocess.run(cmd + [url], input=body, capture_output=True).stdout
    raw, _, code = out.rpartition(b"\n")
    return _Res(int(code or 0), raw)


class Chain:
    """One RPC's view of a chain: a head, blocks (number -> tx hashes), receipts, and eth_call answers."""

    def __init__(self, head=0):
        self.head, self.blocks, self.receipts, self.calls = head, {}, {}, {}
        self.times = {}       # block -> timestamp
        self.down, self.broken = False, set()     # broken: methods that answer with a JSON-RPC error
        # proxy -> {phase: (aggregator, [(answer, updated, block, index), ...])}: a Chainlink feed, rounds from 1
        self.feeds = {}

    @staticmethod
    def _words(*values):
        return "0x" + "".join("%064x" % (v % (1 << 256)) for v in values)

    def feed_call(self, to, data):
        """The answer to an eth_call on a feed's proxy or aggregator; False if `to` is neither."""
        for proxy, phases in self.feeds.items():
            if to == proxy:
                if data == "0xfeaf968c":
                    ph = max(phases)
                    r = len(phases[ph][1])
                    a, u, _, _ = phases[ph][1][-1]
                    return self._words((ph << 64) + r, a, u, u, (ph << 64) + r)
                if data.startswith("0x9a6fc8f5"):
                    rid = int(data[10:], 16)
                    ph, r = rid >> 64, rid & ((1 << 64) - 1)
                    if ph not in phases or not 1 <= r <= len(phases[ph][1]):
                        return None
                    a, u, _, _ = phases[ph][1][r - 1]
                    return self._words(rid, a, u, u, rid)
                if data.startswith("0xc1597304"):
                    ph = int(data[10:], 16)
                    return self._words(int(phases[ph][0], 16) if ph in phases else 0)
                return None
            for ph, (agg, rounds) in phases.items():
                if to == agg and data == "0xfeaf968c":
                    a, u, _, _ = rounds[-1]
                    return self._words(len(rounds), a, u, u, len(rounds))
        return False

    def feed_logs(self, flt):
        lo, hi = int(flt["fromBlock"], 16), int(flt["toBlock"], 16)
        rid = int(flt["topics"][2], 16)
        out = []
        for phases in self.feeds.values():
            for agg, rounds in phases.values():
                if agg == flt["address"].lower() and 1 <= rid <= len(rounds):
                    _, _, block, index = rounds[rid - 1]
                    if lo <= block <= hi:
                        out.append({"address": agg, "blockNumber": hex(block), "transactionIndex": hex(index)})
        return out

    def answer(self, req):
        method, params = req["method"], req["params"]
        if method in self.broken:
            return {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32000, "message": "refused"}}
        if method == "eth_call" and self.feeds:
            got = self.feed_call(params[0]["to"].lower(), params[0]["data"])
            if got is not False:
                if got is None:
                    return {"jsonrpc": "2.0", "id": req["id"], "error": {"code": 3, "message": "execution reverted"}}
                return {"jsonrpc": "2.0", "id": req["id"], "result": got}
        if method == "eth_getLogs" and self.feeds:
            return {"jsonrpc": "2.0", "id": req["id"], "result": self.feed_logs(params[0])}
        if method == "eth_blockNumber":
            result = hex(self.head)
        elif method == "eth_getTransactionReceipt":
            result = self.receipts.get(params[0])
        elif method == "eth_getBlockByNumber":
            n = int(params[0], 16)
            hashes = self.blocks.get(n)
            result = None if hashes is None else {"number": params[0], "transactions": list(hashes)}
            if result is not None and n in self.times:
                result["timestamp"] = hex(self.times[n])
        elif method == "eth_call":
            result = self.calls.get((params[0]["to"], params[0]["data"]))
        else:
            result = None
        return {"jsonrpc": "2.0", "id": req["id"], "result": result}


class Web:
    def __init__(self, live=False):
        self.live = live
        self.chains = {}     # url -> Chain
        self.pages = {}      # url prefix -> (status, doc)
        self.calls = []      # (url, [methods]) per HTTP request; ("GET", url) for pages

    def get(self, url, headers=None):
        self.calls.append(("GET", url))
        if self.live:
            return _curl(url, headers=headers)
        for prefix, (status, doc) in self.pages.items():
            if url.startswith(prefix):
                return _Res(status, json.dumps(doc).encode())
        return _Res(404, b'{"message":"not found"}')

    def post(self, url, body=b"", headers=None):
        doc = json.loads(body)
        reqs = doc if isinstance(doc, list) else [doc]
        self.calls.append((url, [r["method"] for r in reqs]))
        if self.live:
            return _curl(url, body=body, headers=headers)
        chain = self.chains.get(url)
        if chain is None or chain.down:
            raise IOError("unreachable")
        out = [chain.answer(r) for r in reqs]
        return _Res(200, json.dumps(out if isinstance(doc, list) else out[0]).encode())


class _VM:
    Return = _Return

    def run_nondet(self, lead, agree):
        leader = lead()
        if not agree(_Return(leader)):
            raise RoundFailed("validators did not agree")
        return leader


def load(live=False):
    gl = types.ModuleType("genlayer")
    gl.public = types.SimpleNamespace(write=lambda fn: fn, view=lambda fn: fn)
    gl.message = types.SimpleNamespace(sender_address=_Address("0x" + "1" * 40))
    gl.nondet = types.SimpleNamespace(web=Web(live))
    gl.vm = _VM()
    gl.storage = types.SimpleNamespace(TreeMap=_Store, DynArray=_Store)
    gl.contract = types.SimpleNamespace(Contract=object)
    gl.Address = _Address
    sys.modules["genlayer"] = gl
    module = types.ModuleType("stale_under_test")
    exec(compile(io.open(CONTRACT, encoding="utf-8").read(), CONTRACT, "exec"), module.__dict__)
    return module, gl


def fresh(module):
    c = module.Stale.__new__(module.Stale)
    for field, declared in module.Stale.__annotations__.items():
        if isinstance(declared, _Store):
            setattr(c, field, declared.make())
    c.__init__()
    return c
