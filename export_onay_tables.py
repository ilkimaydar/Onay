#!/usr/bin/env python3
"""Writes every table from the result files as Markdown.

The files with the numbers and the description of each table (columns, heads, formats) lie in results_onay/tables; nothing is typed by hand.
Usage: python3 export_onay_tables.py [--out FOLDER] [--only main,systems]      default folder: results_onay/tables"""
import argparse
import csv
import json
import math
import os
import re

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "results_onay", "tables")
EMPTY = ("", "open", "??", None)


def number(v):
    try:
        x = float(str(v).replace("\u2212", "-"))
        return x if math.isfinite(x) else None
    except ValueError:
        return None


def shown(v, rule, scale=1.0):
    """printed form of a value: .1f, d, ,d, sig3 (three digits that count), pct0 (percent), text"""
    x = number(v)
    if v in ("", None):
        return "\u2013"                                                    # there is nothing to say in this cell
    if v in EMPTY:
        return "open"
    if x is None or rule in (None, "text"):
        return str(v)
    x *= scale
    r = str(rule).lstrip(":")
    if r in ("d", ",d", "int"):
        return format(int(round(x)), "," if r == ",d" else "")
    m = re.fullmatch(r"(,?)sig(\d+)", r)
    if m:
        if x == 0:
            return "0"
        d = int(m.group(2)) - 1 - int(math.floor(math.log10(abs(x))))
        return f"{round(x, d):{m.group(1)}.{max(d, 0)}f}"
    m = re.fullmatch(r"pct(\d+)", r)
    if m:
        return f"{100 * x:.{m.group(1)}f}"
    return format(x, r)


def keep(row, where):
    """where: {column: value, list of values, or {"not": value}, {"min": number}, {"max": number}}"""
    def same(a, b):
        x, y = number(a), number(b)
        return x == y if x is not None and y is not None else str(a) == str(b)
    for k, want in (where or {}).items():
        v, n = row.get(k), number(row.get(k))
        if isinstance(want, dict):
            good = not ("not" in want and same(v, want["not"])) and all(k_ not in want or (n is not None and (n >= want[k_] if k_ == "min" else n <= want[k_])) for k_ in ("min", "max"))
        else:
            good = any(same(v, w) for w in (want if isinstance(want, list) else [want]))
        if not good:
            return False
    return True


def build(t):
    """heads, groups of heads and rows of printed cells; a cell is (text, bold)"""
    with open(os.path.join(SRC, t["source"]), encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f)) if t["source"].endswith(".csv") else json.load(f)
    rows = [r for r in rows if keep(r, t.get("where"))]
    if not rows:
        raise SystemExit(f"{t['name']}: no row of {t['source']} fits {t.get('where')}")
    if t.get("sort"):
        k = t["sort"].lstrip("-")
        rows.sort(key=lambda r: (number(r[k]) is None, number(r[k]) if number(r[k]) is not None else str(r[k])), reverse=t["sort"].startswith("-"))
    p = t.get("pivot")
    if p:
        order = p.get("order") or list(dict.fromkeys(r[p["columns"]] for r in rows))
        lines = {}
        for r in rows:
            lines.setdefault(r[p["index"]], {})[str(r[p["columns"]])] = r[p["values"]]
        rows = [{"_index": k, **v} for k, v in lines.items()]
        columns = [{"field": "_index", "head": p.get("head", p["index"])}] + [{"field": str(c), "head": str(c), "format": p.get("format")} for c in order]
    else:
        columns = t["columns"]
    names, body, rules = dict(t.get("rename") or {}), [], set()
    for c in columns:
        values = [shown(r.get(c["field"]), c.get("format"), c.get("scale", 1)) for r in rows]
        best = c.get("best")
        nums = [number(v.replace(",", "")) for v in values]
        top = (min if best == "min" else max)([x for x in nums if x is not None], default=None) if best in ("min", "max") else None
        own, cells = {**names, **(c.get("rename") or {})}, []
        for r, v, x in zip(rows, values, nums):
            v = own.get(v, v)
            if v != "open" and c.get("suffix"):
                v += c["suffix"]
            if c.get("interval") and v != "open":
                lo, hi = (shown(r.get(q), c.get("format"), c.get("scale", 1)) for q in c["interval"])
                v += f" [{lo}, {hi}]" if "open" not in (lo, hi) and not lo == hi == shown("", None) else ""
            if c.get("pm") and v != "open":
                v += " \u00b1 " + shown(r.get(c["pm"]), c.get("format"), c.get("scale", 1))
            whole = v.startswith("**") and v.endswith("**") and v.count("**") == 2
            cells.append((v.strip("*") if whole else v, whole or top is not None and x == top))
        if c.get("merge"):
            cells = [("", False) if i and cells[i] == cells[i - 1] else cells[i] for i in range(len(cells))]
        body.append(cells)
    ra = t.get("rules_after")
    if isinstance(ra, dict):
        v = [r.get(ra["field"]) for r in rows]
        rules = {i + 1 for i in range(len(v) - 1) if v[i] != v[i + 1]}
    elif ra:
        rules = {int(i) for i in ra if int(i) < len(rows)}
    return [c["head"] for c in columns], [c["field"] for c in columns], list(zip(*body)), rules


def markdown(t):
    heads, fields, body, _ = build(t)
    group = {c: g["head"] for g in t.get("groups") or [] for c in g["columns"]}
    heads = [f"{group[f]}: {h}" if f in group else h for h, f in zip(heads, fields)]
    esc = lambda s: str(s).replace("|", "\\|")                           # noqa: E731
    out = [f"**{t.get('title', t['name'])}** (`{t['source']}`)", "", "| " + " | ".join(map(esc, heads)) + " |", "|" + "---|" * len(heads)]
    out += ["| " + " | ".join(f"**{esc(v)}**" if b and v else esc(v) for v, b in row) + " |" for row in body]
    return "\n".join(out) + "\n"


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--out", default=SRC)
    a.add_argument("--only", default="")
    a = a.parse_args()
    with open(os.path.join(SRC, "tables.json"), encoding="utf-8") as f:
        T = [t for t in json.load(f) if not a.only or t["name"] in a.only.split(",")]
    os.makedirs(a.out, exist_ok=True)
    body = "\n".join(markdown(t) for t in T)
    waits = " \"open\": this run was not finished when the version was made." if re.search(r"\| \**open\b", body) else ""
    with open(os.path.join(a.out, "tables.md"), "w", encoding="utf-8") as f:
        f.write(f"# Our tables\nWritten by `export_onay_tables.py` from the files in this folder.{waits}\n\n" + body)
    print(f"{len(T)} tables written to {os.path.relpath(a.out)}: tables.md")


if __name__ == "__main__":
    main()
