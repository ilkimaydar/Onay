"""windows.py: how long people take to answer an agent (measured, public data).

TraceLab v0.0.1 (CC BY 4.0): real Claude Code and Codex sessions. A call of ExitPlanMode shows the agent's plan and
returns when the person has answered; AskUserQuestion returns with the answer to a question.
AIDev (hao-li/AIDev on Hugging Face, CC BY 4.0): pull requests opened by coding agents, time from opening to merge.

Usage: python3 -B windows.py OUT.json [--trace FILE.jsonl.gz] [--no-aidev]
"""
import argparse, collections, datetime as dt, gzip, hashlib, json, os, sys, time, urllib.request

URL = "https://github.com/uw-syfi/TraceLab/releases/download/v0.0.1/syfi_coding_trace.jsonl.gz"
SHA = "9d265eae69a31cae203848bea936f018148eed7ca8bf56050c5abe96da0b4e6b"
TOOLS = ("ExitPlanMode", "AskUserQuestion")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def pct(v, qs=range(1, 101)):
    v = sorted(v); n = len(v)
    return [round(v[min(n - 1, max(0, -(-q * n // 100) - 1))], 3) for q in qs]      # nearest rank


def summary(v):
    p = pct(v)
    return {"n": len(v), "p10": p[9], "p25": p[24], "p50": p[49], "p75": p[74], "p90": p[89], "p95": p[94], "p99": p[98], "percentiles_1_100": p}


def tracelab(path):
    if not path:
        path = "syfi_coding_trace.jsonl.gz"
        for i in range(5):
            try:
                urllib.request.urlretrieve(URL, path); break
            except Exception as e:
                print("retry", i, e, flush=True); time.sleep(5 * (i + 1))
    got = sha256(path)
    assert got == SHA, f"checksum differs: {got}"
    w = collections.defaultdict(list); users = collections.defaultdict(set); seen = set(); rows = 0; noend = collections.Counter(); neg = 0; err = collections.Counter()
    with gzip.open(path, "rt") as f:
        for line in f:
            rows += 1
            if '"ExitPlanMode"' not in line and '"AskUserQuestion"' not in line:
                continue
            r = json.loads(line)
            for t in r.get("tools") or []:
                n = t.get("tool_name")
                if n not in TOOLS or t.get("tool_call_id") in seen:
                    continue
                seen.add(t.get("tool_call_id"))
                if not t.get("emitted_at") or not t.get("result_at"):
                    noend[n] += 1; continue
                s = ts(t["result_at"]) - ts(t["emitted_at"])
                if s <= 0:
                    neg += 1; continue
                w[n].append(s); users[n].add(r.get("user")); err[n] += bool(t.get("is_error"))
    return {"source": URL, "sha256": got, "licence": "CC BY 4.0", "rows": rows, "without_result": dict(noend), "not_positive": neg,
            "tools": {n: dict(summary(v), users=len(users[n]), answered_with_error_flag=err[n]) for n, v in w.items()}}


def aidev():
    """reads five columns of the public table with range requests, not the texts"""
    import pandas as pd
    import pyarrow.parquet as pq
    from huggingface_hub import HfApi, HfFileSystem
    info = HfApi().dataset_info("hao-li/AIDev", files_metadata=True); rev = info.sha
    files = sorted((s for s in info.siblings if s.rfilename.endswith(".parquet")), key=lambda s: s.rfilename)
    print("AIDev revision", rev, [f.rfilename for f in files][:40], flush=True)
    pick = [f for f in files if "all_pull_request" in f.rfilename] or [f for f in files if "pull_request" in f.rfilename]
    out = {"source": "hf:hao-li/AIDev", "revision": rev, "licence": "CC BY 4.0", "files": []}
    parts, fs = [], HfFileSystem()
    for f in pick:
        out["files"].append({"name": f.rfilename, "bytes": f.size, "sha256": getattr(f.lfs, "sha256", None) if f.lfs else None})
        with fs.open(f"datasets/hao-li/AIDev@{rev}/{f.rfilename}", "rb", block_size=1 << 22) as h:
            parts.append(pq.ParquetFile(h).read(columns=["id", "agent", "created_at", "closed_at", "merged_at"]).to_pandas())
        print(f.rfilename, len(parts[-1]), flush=True)
    d = pd.concat(parts, ignore_index=True).drop_duplicates("id")
    for c in ("created_at", "closed_at", "merged_at"):
        d[c] = pd.to_datetime(d[c], utc=True, errors="coerce")
    m = d[d.merged_at.notna()]; s = (m.merged_at - m.created_at).dt.total_seconds(); ok = s > 0
    out["pull_requests"] = int(len(d)); out["merged"] = int(len(m)); out["not_positive"] = int((~ok).sum())
    out["merge"] = summary(list(s[ok])); out["by_agent"] = {a: {k: v for k, v in summary(list(s[ok & (m.agent == a)])).items() if k != "percentiles_1_100"} for a in sorted(m.agent.dropna().unique())}
    c = d[d.closed_at.notna() & d.merged_at.isna()]; u = (c.closed_at - c.created_at).dt.total_seconds()
    out["closed_without_merge"] = {k: v for k, v in summary(list(u[u > 0])).items() if k != "percentiles_1_100"}
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("out"); a.add_argument("--trace"); a.add_argument("--no-aidev", action="store_true"); a = a.parse_args()
    t0 = time.time(); res = {"code_sha256": sha256(os.path.abspath(__file__)), "tracelab": tracelab(a.trace)}
    for n, s in res["tracelab"]["tools"].items():
        print(n, {k: v for k, v in s.items() if k != "percentiles_1_100"}, flush=True)
    if not a.no_aidev:
        try:
            res["aidev"] = aidev(); print("AIDev", {k: v for k, v in res["aidev"]["merge"].items() if k != "percentiles_1_100"}, flush=True)
        except Exception as e:
            res["aidev_error"] = repr(e); print("AIDev failed", e, flush=True)
    res["seconds"] = round(time.time() - t0, 1)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True); json.dump(res, open(a.out, "w"), indent=1); print("written", a.out, res["seconds"], "s")
