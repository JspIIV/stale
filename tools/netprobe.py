# v0.4.0
# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }
"""A probe for which public RPCs a GenLayer node can reach. Called only through a simulated write: nothing is stored."""

import genlayer as gl
import json


class NetProbe(gl.contract.Contract):
    def __init__(self) -> None:
        pass

    @gl.public.write
    def probe(self, urls: str, body: str) -> str:
        def lead() -> str:
            out = {}
            for url in json.loads(urls):
                try:
                    res = gl.nondet.web.post(url, body=body.encode("utf-8"), headers={"Content-Type": "application/json"})
                    raw = bytes(res.body or b"")
                    out[url] = str(res.status) + " " + raw[:160].decode("utf-8", "replace")
                except Exception as e:
                    out[url] = "ERROR " + str(e)[:160]
            return json.dumps(out)

        return gl.vm.run_nondet(lead, lambda leaders_res: True)
