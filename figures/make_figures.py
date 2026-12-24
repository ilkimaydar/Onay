"""Figures of the paper. Drawings show the running example; plots read results/figure_data.json, which holds the values of the runs.
Usage: python3 -B figs/make_figures.py [name ...]"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); PAPER = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import diagram as dg                                   # noqa: E402
import figstyle as fs                                  # noqa: E402
from figstyle import AXIS, INK, SOFT, SLOTS, TINT      # noqa: E402
import numpy as np                                     # noqa: E402

F = os.path.join(HERE, "..", "results_onay", "tables", "figure_data.json")      # values of the runs; the plots that need it are drawn as soon as it is there
D = json.load(open(F)) if os.path.isfile(F) else {}
out = lambda n: os.path.join(os.environ.get("FIGURE_FOLDER", HERE), n)
RED = 3                                                # slot of the colour for "no longer as shown"


def example():
    c = dg.Canvas("column", 2.5)
    left = [(12, "login fails"), (17, "menu flickers"), (31, "wrong total"), (40, "slow search")]
    right = [(12, "login fails"), (31, "wrong total"), (40, "slow search"), (58, "crash on save")]
    y0, h = 1.42, 0.185
    for x, head, rows, odd in ((0.06, "Preview at minute 0", left, 17), (2.06, "Selection at minute 30", right, 58)):
        c.text(x, y0 + 4 * h + 0.13, head, ha="left", bold=True)
        for i, (n, t) in enumerate(rows):
            c.cells(x, y0 + (3 - i) * h, (0.3, 1.08), h, (str(n), ""), kinds=(RED, RED) if n == odd else (None, None))
            c.text(x + 0.35, y0 + (3.5 - i) * h, t, ha="left", size=7.5)
    c.arrow((1.46, y0 + 2.5 * h), (1.62, y0 + 2.5 * h), kind=RED, gap=0); c.text(1.64, y0 + 2.5 * h, "closed", ha="left", size=7.5)
    c.text(1.87, y0 + 0.5 * h, "filed", ha="right", size=7.5); c.arrow((1.89, y0 + 0.5 * h), (2.05, y0 + 0.5 * h), kind=RED, gap=0)
    # lanes
    x0, x1 = 0.98, 3.0; X = lambda t: x0 + t / 30 * (x1 - x0); yo, ya, yb, hh = 1.13, 0.80, 0.43, 0.2
    c.text(0.06, yo, "Other users", ha="left"); c.text(0.06, ya, "Check at\ncommit", ha="left"); c.text(0.06, yb, "Notice", ha="left", bold=True)
    c.ax.plot([x0, x1], [yo, yo], color="#dcdcdc", lw=0.6, zorder=0)
    for t in (5, 10):
        c.ax.plot([X(t)], [yo], marker=SLOTS[RED]["marker"], ms=4.6, color=SLOTS[RED]["color"], zorder=6)
        c.ax.plot([X(t)] * 2, [yb, yo], color=SLOTS[RED]["color"], lw=0.7, ls=(0, (2, 2)), zorder=1)
    c.text(X(5) - 0.06, yo + 0.1, "17", size=7.5); c.text(X(10) + 0.06, yo + 0.1, "58", size=7.5)
    c.box(X(0), ya - hh / 2, x1 - x0, hh, "reads all four bugs", size=7.5, round_=False)
    c.box(X(0), yb - hh / 2, x1 - x0, hh, "", kind=0, round_=False)
    for t, s in ((5, "17 left"), (10, "58 entered")):
        c.ax.plot([X(t)], [yb], marker="o", ms=5, color=SLOTS[0]["color"], mec="white", mew=0.6, zorder=7)
    c.text(X(10) + 0.09, yb, "reads on with bug 58", ha="left", size=7.5)
    c.text(x1 + 0.05, ya, "refused", ha="left", size=7.5); c.text(x1 + 0.05, yb, "commits", ha="left", size=7.5)
    yy = 0.2
    c.arrow((x0, yy), (x1 + 0.16, yy), gap=0, lw=0.8)
    for t in (0, 5, 10, 30):
        c.ax.plot([X(t)] * 2, [yy, yy - 0.04], color=SOFT, lw=0.8); c.text(X(t), yy - 0.12, str(t), size=7.5, soft=True)
    c.text(0.06, yy - 0.02, "Minutes", ha="left", size=7.5, soft=True)
    c.save(out("example"), data={"minutes": {"preview": 0, "17 closed": 5, "58 filed": 10, "approval": 30}, "preview": left, "selection_at_30": right, "note": "invented running example"},
           alt="Top, the preview at minute 0 with bugs 12, 17, 31 and 40 and the selection at minute 30 with bugs 12, 31, 40 and 58. Below, a time line of 30 minutes: other users close bug 17 at minute 5 and file bug 58 at minute 10. With a check at the commit the approver reads for 30 minutes and is refused. With the notice the approver is told at minutes 5 and 10 and the write commits.")


def service():
    c = dg.Canvas("column", 2.25)
    c.box(0.05, 1.68, 0.62, 0.36, "Agent"); c.box(2.8, 1.68, 0.66, 0.36, "Approver")
    c.box(1.1, 0.98, 1.1, 1.2, "", color="#fafafa"); c.text(1.65, 2.06, "Approval service", bold=True)
    c.box(1.17, 1.66, 0.96, 0.27, "open previews", size=7.5); c.box(1.17, 1.08, 0.96, 0.3, "watcher", kind=0, bold=True)
    c.box(0.05, 0.08, 0.62, 0.4, "Other\nusers"); c.box(1.1, 0.08, 0.5, 0.4, "tables"); c.box(1.78, 0.08, 0.5, 0.4, "change\nlog")
    c.arrow((0.67, 1.86), (1.17, 1.86)); c.text(0.89, 1.95, "1 write", size=7.5)
    c.arrow((2.13, 1.86), (2.8, 1.86)); c.text(2.5, 1.95, "2 preview", size=7.5)
    c.arrow((0.67, 0.28), (1.1, 0.28)); c.text(0.885, 0.37, "3 writes", size=7.5)
    c.arrow((1.6, 0.28), (1.78, 0.28), gap=0)
    c.arrow((2.0, 0.48), (2.0, 1.08), kind=0, lw=1.4); c.text(2.06, 0.6, "4 changed rows", size=7.5, ha="left")
    c.arrow((1.65, 1.66), (1.65, 1.38), kind=0, lw=1.4)
    c.route([(2.13, 1.23), (2.98, 1.23), (2.98, 1.65)], kind=0, lw=1.4); c.text(2.58, 1.32, "5 notice", size=7.5)
    c.route([(3.28, 1.65), (3.28, 0.78), (1.35, 0.78), (1.35, 0.5)]); c.text(2.74, 0.87, "6 check and write", size=7.5)
    c.save(out("service"), data={"steps": {"write": 1, "preview": 2, "writes of others": 3, "changed rows": 4, "notice": 5, "check and write": 6}, "note": "drawing"}, alt="Agent, approval service with open previews and a watcher, approver, other users, tables and change log. Numbered arrows: 1 the agent proposes a write, 2 the preview goes to the approver, 3 other users write, 4 the watcher reads the changed rows from the log, 5 a notice goes to the approver, 6 the approval leads to the check and the write in one transaction.")


def open_panel(ax, text="open until\nthe run is back"):
    ax.text(0.5, 0.5, text, transform=ax.transAxes, ha="center", va="center", fontsize=8, color=SOFT)


TICKS = [(60, "1 min"), (3600, "1 h"), (86400, "1 d"), (2592000, "30 d")]


def named(ax, letter):
    """The series of each panel get its letter in the audit file, so that every drawn line has a name of its own."""
    ax._fs["lines"] = [(f"{n} ({letter})", l) for n, l in ax._fs["lines"]]


def overtaken():
    fs.register("statements that name their rows", ours="statements with a condition")
    fig, axs = fs.new("column", 2.05, 1, 2, sharey=True); d = D["overtaken"]
    for ax, k, name in zip(axs, ("ecl", "moz"), ("Eclipse", "Mozilla")):
        fs.panel(ax, "a" if k == "ecl" else "b", name); fs.grid(ax)
        ax.set_xscale("log"); ax.set_xlim(45, 3.4e6); ax.set_ylim(0, 70); ax.set_xticks([s for s, _ in TICKS], [n for _, n in TICKS]); ax.minorticks_off(); ax.set_xlabel("Waiting time")
        if k not in d:
            open_panel(ax); continue
        for s, key, style in (("statements with a condition", "condition", {}), ("statements that name their rows", "list", {})):
            p = d[k][key]; fs.line(ax, [q["s"] for q in p], [100 * q["y"] for q in p], [100 * q["lo"] for q in p], [100 * q["hi"] for q in p], name=s)
        ax.axvline(d["marks"]["agent plan, median"], color=INK, lw=0.8, ls=(0, (3, 2)), zorder=1); ax.axvline(d["marks"]["agent plan, 95 percent"], color=INK, lw=0.8, ls=(0, (3, 2)), zorder=1)
    axs[0].set_ylabel("Outdated previews (percent)")
    axs[0].text(2.6e5, 45, "condition", ha="right", fontsize=7.5, color=SLOTS[0]["color"]); axs[0].text(2.9e6, 2.2, "named", ha="right", fontsize=7.5, color=SLOTS[1]["color"])
    axs[0].text(2000, 64, "agent plans", ha="left", fontsize=7.5, color=INK)
    for ax, k, l in zip(axs, ("ecl", "moz"), "ab"):
        if k in d: named(ax, l)
    fs.save(fig, out("overtaken"), data=d, alt="Share of bulk writes whose preview was outdated by other persons against the waiting time from one minute to thirty days, for Eclipse and Mozilla.")


def waiting():
    fs.register(ours="overtaken edits"); fig, ax = fs.new("column", 1.6); fs.grid(ax); ax.set_xlim(0, 100); ax.set_ylim(0, 100); ax.set_xlabel("Part of the waiting time that was left (percent)"); ax.set_ylabel("Overtaken edits\n(percent)")
    if "waiting" in D:
        fs.line(ax, [100 * p["left"] for p in D["waiting"]], [100 * p["share"] for p in D["waiting"]], name="overtaken edits", marker=False)
    else:
        open_panel(ax)
    fs.save(fig, out("waiting"), data=D.get("waiting", {"open": True}), alt="Share of the overtaken edits for which at least the given part of the waiting time was left.")


def cost():
    fs.register("running again", "writing alone", ours="watching")
    fig, axs = fs.new("column", 2.1, 1, 2, sharey=True)
    for ax, e, name in zip(axs, ("sqlite", "duckdb"), ("SQLite", "DuckDB")):
        fs.panel(ax, "a" if e == "sqlite" else "b", name); fs.grid(ax); ax.set_xscale("log"); ax.set_yscale("log"); ax.set_xlim(0.8, 1300); ax.set_xticks([1, 10, 100, 1000], ["1", "10", "100", "1000"]); ax.minorticks_off(); ax.set_xlabel("Open previews"); ax.set_ylim(2, 1e6)
        if "cost" not in D:
            open_panel(ax); continue
        T = [x for x in D["cost"] if x["engine"] == e and x["batch"] == 1]; again = {}
        for x in T:                                              # running again: with or without indexes, whichever is faster
            if x["mode"] in ("run again", "run again, indexes") and x["watch_us"] < again.get(x["previews"], {"watch_us": 1e99})["watch_us"]: again[x["previews"]] = x
        for s, p in (("watching", [x for x in T if x["mode"] == "one query for all"]), ("running again", list(again.values()))):
            p = sorted(p, key=lambda x: x["previews"]); fs.line(ax, [x["previews"] for x in p], [x["watch_us"] for x in p], [x["watch_lo"] for x in p], [x["watch_hi"] for x in p], name=s)
        w = next(x for x in T if x["mode"] == "writes only")["write_us"]; ax.axhline(w, color=SOFT, lw=1.0, ls=(0, (4, 2)), zorder=2); ax.text(1200, w * 0.78, "the write itself", ha="right", va="top", fontsize=7.5, color=SOFT)
    axs[0].set_ylabel("Microseconds per change")
    if "cost" in D:
        h, n = axs[0].get_legend_handles_labels(); fig.legend(h, n, loc="outside upper center", ncol=2, fontsize=7.5); named(axs[0], "a"); named(axs[1], "b")
    fs.save(fig, out("cost"), data=D.get("cost", {"open": True}), alt="Time added to each committed change against the number of open previews for watching and for running every preview again, in SQLite and DuckDB.")


if __name__ == "__main__":
    for n in sys.argv[1:] or ["example", "service", *(n for n in ("overtaken", "waiting", "cost") if n in D)]:
        globals()[n](); print(n, "drawn")
