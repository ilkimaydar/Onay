"""run_service.py: from the commit of a change to the message at the client, through the protocol (PLAN.md, Section 4).

One server process, one client, two writer processes on the same SQLite file. The writers commit at a given rate in total;
one change in ten hits a row that an open preview lists. The client listens, reads the resource, and asks for a fresh preview.
Usage: python3 -B run_service.py OUT.json [--seconds 60] [--reps 3] [--rate 50] [--rows 100000] [--open 1,10,100]
"""
import argparse, asyncio, json, multiprocessing as mp, os, random, sqlite3, statistics as st, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCHEMA = {"bug": ["id", ["id", "product", "component", "status", "prio", "owner", "title"]]}


def table(path, rows, seed):
    r = random.Random(seed); db = sqlite3.connect(path, isolation_level=None); db.execute("PRAGMA journal_mode=WAL"); db.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, product TEXT, component TEXT, status TEXT, prio INT, owner TEXT, title TEXT)"); db.execute("BEGIN")
    db.executemany("INSERT INTO bug VALUES (?,?,?,?,?,?,?)", ((i, f"p{r.randrange(8)}", f"c{r.randrange(60)}", r.choice(("open", "open", "done")), r.randrange(1, 6), f"u{r.randrange(4000)}", f"title of bug {i}") for i in range(1, rows + 1))); db.execute("COMMIT")
    db.execute("CREATE INDEX o ON bug(owner)"); db.close()


def writer(path, rate, seconds, seed, owners, q):
    r = random.Random(seed); db = sqlite3.connect(path, isolation_level=None, timeout=10); db.execute("PRAGMA synchronous=NORMAL"); n = db.execute("SELECT MAX(id) FROM bug").fetchone()[0]
    t = time.time(); end = t + seconds; k = 0; late = []
    while True:
        t += r.expovariate(rate); time.sleep(max(0, t - time.time()))
        if time.time() > end: break
        x = time.perf_counter(); db.execute("BEGIN IMMEDIATE")
        if r.random() < 0.1: db.execute("UPDATE bug SET status = CASE status WHEN 'open' THEN 'done' ELSE 'open' END WHERE id = (SELECT id FROM bug WHERE owner = ? ORDER BY id LIMIT 1 OFFSET ?)", (r.choice(owners), r.randrange(8)))
        else: db.execute("UPDATE bug SET prio = ? WHERE id = ?", (r.randrange(1, 6), r.randrange(1, n + 1)))
        db.execute("COMMIT"); late.append((time.perf_counter() - x) * 1e3); k += 1
    q.put((k, st.median(late), sorted(late)[int(0.95 * len(late))]))


async def client(path, n, seconds, rate, seed, ms):
    from mcp import Client, StdioServerParameters
    import importlib.metadata as im
    r = random.Random(seed); owners = [f"u{x}" for x in r.sample(range(4000), n)]; delays, tool = [], []; env = {**os.environ, "PYTHONPATH": ROOT + os.pathsep + os.environ.get("PYTHONPATH", "")}
    async with Client(StdioServerParameters(command=sys.executable, args=["-B", "-m", "watch.service", path, json.dumps(SCHEMA), str(ms)], env=env, cwd=ROOT), cache=None) as c:
        async def call(name, **a):
            x = time.perf_counter(); y = await c.call_tool(name, a); tool.append((name, (time.perf_counter() - x) * 1e3)); return json.loads(y.content[0].text)
        for o in owners: p = await call("propose_write", sql=f"UPDATE bug SET owner = 'nobody' WHERE owner = '{o}' AND status = 'open'"); assert "preview" in p, p
        uris = [f"preview://{i + 1}" for i in range(n)]; q = mp.get_context("spawn").Queue(); ws = [mp.get_context("spawn").Process(target=writer, args=(path, rate / 2, seconds, seed * 10 + i, owners, q)) for i in range(2)]
        async with c.listen(resource_subscriptions=uris) as sub:
            [w.start() for w in ws]
            async def hear():
                async for ev in sub:
                    now = time.time(); uri = str(ev.uri); x = json.loads((await c.read_resource(uri)).contents[0].text)
                    if x["changed_at"] is not None: delays.append((now - x["changed_at"]) * 1e3)
                    if not x["holds"]: await call("refresh", preview=uri.split("//")[1])
            try: await asyncio.wait_for(hear(), seconds + 3)
            except asyncio.TimeoutError: pass
        done = [q.get() for _ in ws]; [w.join() for w in ws]
        # at the end every answer is compared with the database, then one approval of each kind
        db = sqlite3.connect(path); await asyncio.sleep(0.2); wrong = 0
        for i, o in enumerate(owners):
            x = json.loads((await c.read_resource(uris[i])).contents[0].text); y = sorted(q[0] for q in db.execute("SELECT id FROM bug WHERE owner = ? AND status = 'open'", (o,)))
            if x["rows"] <= 20: wrong += x["holds"] != (sorted(q[0] for q in x["listing"]) == y)
        ok = (await call("approve", preview="1")) if (json.loads((await c.read_resource(uris[0])).contents[0].text))["holds"] else {"committed": None}
        ver = {"protocol": c.protocol_version, "sdk": im.version("mcp"), "sqlite": sqlite3.sqlite_version}
    s = sorted(delays); pick = lambda f: s[min(len(s) - 1, int(f * len(s)))] if s else None; byt = {}
    for a, b in tool: byt.setdefault(a, []).append(b)
    return {"open": n, "seed": seed, "poll_ms": ms, "commits": sum(d[0] for d in done), "commit_median_ms": st.median(d[1] for d in done), "commit_p95_ms": max(d[2] for d in done), "messages": len(s), "delay_median_ms": pick(0.5), "delay_p95_ms": pick(0.95), "delay_max_ms": s[-1] if s else None, "wrong_at_the_end": wrong, "approved": ok["committed"], "tools_median_ms": {k: round(st.median(v), 2) for k, v in byt.items()}, **ver, "delays_ms": [round(x, 2) for x in s][:: max(1, len(s) // 400)]}


def main():
    a = argparse.ArgumentParser(); a.add_argument("out"); a.add_argument("--seconds", type=float, default=60); a.add_argument("--reps", type=int, default=3); a.add_argument("--rate", type=float, default=50); a.add_argument("--rows", type=int, default=100000); a.add_argument("--open", default="1,10,100"); a.add_argument("--ms", type=float, default=10); a = a.parse_args(); runs = []
    with tempfile.TemporaryDirectory() as d:
        for rep in range(a.reps):
            for n in map(int, a.open.split(",")):
                p = os.path.join(d, f"{rep}_{n}.db"); table(p, a.rows, rep); x = asyncio.run(client(p, n, a.seconds, a.rate, 100 * rep + n, a.ms)); runs.append(x); print({k: v for k, v in x.items() if k != "delays_ms"}, flush=True)
    json.dump({"rate": a.rate, "rows": a.rows, "seconds": a.seconds, "runs": runs}, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
