"""Odoo with worker processes against Odoo with threads on free-threaded Python.

Starts each server in turn, several rounds, and loads it over HTTP. Prints one JSON
line per measurement and a table of medians at the end. Standard library only.
"""
import argparse
import http.client
import json
import os
import random
import signal
import statistics
import subprocess
import threading
import time
from pathlib import Path

PORT = 8069


class Session:
    def __init__(self, targets, i):
        self.conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=300)
        self.cookie = None
        self.rpc("/web/session/authenticate", {
            "db": targets["db"], "login": targets["logins"][i % len(targets["logins"])],
            "password": targets["password"]})

    def request(self, method, path, body=None):
        headers = {"Content-Type": "application/json"} if body else {}
        if self.cookie:
            headers["Cookie"] = f"session_id={self.cookie}"
        try:
            self.conn.request(method, path, body, headers)
            response = self.conn.getresponse()
        except (http.client.HTTPException, ConnectionError):  # keep-alive connection closed
            self.conn.close()
            self.conn.request(method, path, body, headers)
            response = self.conn.getresponse()
        data = response.read()
        for key, value in response.getheaders():
            if key.lower() == "set-cookie" and value.startswith("session_id="):
                self.cookie = value.split(";", 1)[0].split("=", 1)[1]
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status} {path}: {data[:200]!r}")
        return data

    def rpc(self, path, params):
        out = json.loads(self.request("POST", path, json.dumps({
            "jsonrpc": "2.0", "method": "call", "id": 1, "params": params})))
        if "error" in out:
            raise RuntimeError(str(out["error"].get("data", out["error"]))[:300])
        return out["result"]

    def call(self, model, method, args, kwargs):
        return self.rpc(f"/web/dataset/call_kw/{model}/{method}", {
            "model": model, "method": method, "args": args, "kwargs": kwargs})


def w_list(session, targets, rnd):
    model, spec = rnd.choice(targets["lists"])
    out = session.call(model, "web_search_read", [], {
        "domain": [], "specification": spec, "limit": 80, "count_limit": 10001})
    assert out["records"]


def w_search(session, targets, rnd):
    out = session.call("account.move.line", "search_read", [[["parent_state", "=", "posted"]]], {
        "fields": ["date", "move_id", "account_id", "partner_id", "name", "debit", "credit", "balance"],
        "limit": 2000, "offset": rnd.randint(0, 50) * 10})
    assert len(out) == 2000


def w_report(session, targets, rnd):
    data = session.request("GET", "/report/html/account.report_invoice/%d" % rnd.choice(targets["invoices"]))
    assert b"<html" in data[:2000].lower()


WORKLOADS = {"list": w_list, "search": w_search, "report": w_report}


def read(path):
    """A process can end while it is being looked at."""
    try:
        return Path(path).read_text()
    except (FileNotFoundError, ProcessLookupError):
        return ""


def tree(pid):
    pids = [pid]
    for child in read(f"/proc/{pid}/task/{pid}/children").split():
        pids += tree(int(child))
    return pids


def cpu_seconds(pid):
    total = 0
    for p in tree(pid):
        if stat := read(f"/proc/{p}/stat"):
            fields = stat.rsplit(")", 1)[1].split()
            total += int(fields[11]) + int(fields[12])
    return total / os.sysconf("SC_CLK_TCK")


def memory_mb(pid):
    total = 0
    for p in tree(pid):
        for line in read(f"/proc/{p}/smaps_rollup").splitlines():
            if line.startswith("Pss:"):
                total += int(line.split()[1])
    return round(total / 1024)


def measure(pid, name, clients, seconds, targets):
    sessions = [Session(targets, i) for i in range(clients)]
    fn, stop, barrier = WORKLOADS[name], threading.Event(), threading.Barrier(clients + 1)
    times, errors = [], []

    def work(i):
        rnd = random.Random(i)
        fn(sessions[i], targets, rnd)
        barrier.wait()
        while not stop.is_set():
            start = time.perf_counter()
            try:
                fn(sessions[i], targets, rnd)
                times.append(time.perf_counter() - start)
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e)[:200])

    threads = [threading.Thread(target=work, args=(i,)) for i in range(clients)]
    for t in threads:
        t.start()
    barrier.wait()
    start, cpu = time.perf_counter(), cpu_seconds(pid)
    time.sleep(seconds)
    stop.set()
    for t in threads:
        t.join()
    elapsed, cpu = time.perf_counter() - start, cpu_seconds(pid) - cpu
    times.sort()
    return {"rps": round(len(times) / elapsed, 2), "cpu_ms": round(cpu / len(times) * 1000, 1),
            "p50": round(times[len(times) // 2] * 1000, 1), "p99": round(times[int(len(times) * .99)] * 1000, 1),
            "requests": len(times), "errors": len(errors), "error": errors[:1]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", action="append", required=True, help="name=command")
    ap.add_argument("--targets", required=True)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--seconds", type=float, default=8)
    ap.add_argument("--clients", default="1,4,8")
    ap.add_argument("--log", default="/tmp")
    a = ap.parse_args()
    targets = json.loads(Path(a.targets).read_text())
    servers = [s.split("=", 1) for s in a.server]
    rows = []
    for rnd in range(a.rounds):
        for name, command in servers if rnd % 2 == 0 else servers[::-1]:
            log = open(f"{a.log}/server-{name}-{rnd}.log", "w")
            proc = subprocess.Popen(command.split(), stdout=log, stderr=log)
            try:
                for _ in range(120):
                    try:
                        Session(targets, 0)
                        break
                    except OSError:
                        time.sleep(1)
                # every worker process has its own caches, so warm with many clients
                for w in WORKLOADS:
                    measure(proc.pid, w, 8, 4, targets)
                for w in WORKLOADS:
                    for c in map(int, a.clients.split(",")):
                        row = {"server": name, "round": rnd, "workload": w, "clients": c,
                               **measure(proc.pid, w, c, a.seconds, targets), "mem_mb": memory_mb(proc.pid)}
                        rows.append(row)
                        print(json.dumps(row), flush=True)
            finally:
                proc.send_signal(signal.SIGTERM)
                proc.wait(60)
    print("\n| workload | clients |" + "".join(f" {n} req/s (range) | CPU ms | p99 ms | MB |" for n, _ in servers))
    print("|---|---|" + "---|" * 4 * len(servers))
    for w in WORKLOADS:
        for c in map(int, a.clients.split(",")):
            line = f"| {w} | {c} |"
            for n, _ in servers:
                cell = [r for r in rows if (r["server"], r["workload"], r["clients"]) == (n, w, c)]
                rps = [r["rps"] for r in cell]
                line += f" {statistics.median(rps):.1f} ({min(rps):.1f}-{max(rps):.1f}) |" + "".join(
                    f" {statistics.median(r[k] for r in cell):.0f} |" for k in ("cpu_ms", "p99", "mem_mb"))
            print(line)
    print("\nerrors:", sum(r["errors"] for r in rows), [r["error"] for r in rows if r["errors"]][:3])


if __name__ == "__main__":
    main()
