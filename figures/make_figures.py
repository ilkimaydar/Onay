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
    c = dg.Canvas("column", 2.66)
    left = [(12, "login fails"), (17, "menu flickers"), (31, "wrong total"), (40, "slow search")]
    right = [(12, "login fails"), (31, "wrong total"), (40, "slow search"), (58, "crash on save")]
    y0, h = 1.42, 0.185
    c.text(0.06, 2.53, "Write to approve:", ha="left", bold=True); c.text(1.08, 2.53, "give all open bugs of Ann to Ben", ha="left")
    for x, head, rows, odd in ((0.06, "Shown at minute 0", left, 17), (2.06, "Selected at minute 30", right, 58)):
        c.text(x, y0 + 4 * h + 0.13, head, ha="left", bold=True)
        for i, (n, t) in enumerate(rows):
            c.cells(x, y0 + (3 - i) * h, (0.3, 1.08), h, (str(n), ""), kinds=(RED, RED) if n == odd else (None, None))
            c.text(x + 0.35, y0 + (3.5 - i) * h, t, ha="left", size=7.5)
    c.arrow((1.46, y0 + 2.5 * h), (1.62, y0 + 2.5 * h), kind=RED, gap=0); c.text(1.64, y0 + 2.5 * h, "closed", ha="left", size=7.5)
    c.text(1.87, y0 + 0.5 * h, "filed", ha="right", size=7.5); c.arrow((1.89, y0 + 0.5 * h), (2.05, y0 + 0.5 * h), kind=RED, gap=0)
    # lanes
    x0, x1 = 0.98, 3.0; X = lambda t: x0 + t / 30 * (x1 - x0); yo, ya, yb, hh = 1.13, 0.80, 0.43, 0.2
    c.text(0.06, yo, "Other users", ha="left"); c.text(0.06, ya, "Check at\ncommit only", ha="left"); c.text(0.06, yb, "With notice", ha="left", bold=True)
    c.ax.plot([x0, x1], [yo, yo], color="#dcdcdc", lw=0.6, zorder=0)
    for t in (5, 10):
        c.ax.plot([X(t)], [yo], marker=SLOTS[RED]["marker"], ms=4.6, color=SLOTS[RED]["color"], zorder=6)
        c.ax.plot([X(t)] * 2, [yb, yo], color=SLOTS[RED]["color"], lw=0.7, ls=(0, (2, 2)), zorder=1)
    c.text(X(5) + 0.05, yo + 0.11, "17 closed", size=7.5, ha="right"); c.text(X(10) - 0.05, yo + 0.11, "58 filed", size=7.5, ha="left")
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
           alt="The write to approve gives all open bugs of Ann to Ben. Top, the list shown at minute 0 with bugs 12, 17, 31 and 40 and the bugs selected at minute 30 with bugs 12, 31, 40 and 58. Below, a time line of 30 minutes: other users close bug 17 at minute 5 and file bug 58 at minute 10. With a check at the commit the approver reads for 30 minutes and is refused. With the notice the approver is told at minutes 5 and 10 and the write commits.")


def service():
    c = dg.Canvas("column", 2.25)
    c.box(0.05, 1.68, 0.62, 0.36, "Agent"); c.box(2.8, 1.68, 0.66, 0.36, "Approver")
    c.box(1.1, 0.98, 1.1, 1.2, "", color="#fafafa"); c.text(1.65, 2.06, "Approval service", bold=True)
    c.box(1.17, 1.66, 0.96, 0.27, "open previews", size=7.5); c.box(1.17, 1.08, 0.96, 0.3, "watcher", kind=0, bold=True)
    c.box(0.05, 0.08, 0.62, 0.4, "Other\nusers"); c.box(1.1, 0.08, 0.5, 0.4, "tables"); c.box(1.78, 0.08, 0.5, 0.4, "change\nlog")
    c.arrow((0.67, 1.86), (1.17, 1.86), gap=0); c.text(0.89, 1.95, "1 write", size=7.5)
    c.arrow((2.13, 1.86), (2.8, 1.86)); c.text(2.5, 1.95, "2 preview", size=7.5)
    c.arrow((0.67, 0.28), (1.1, 0.28)); c.text(0.885, 0.42, "3 writes", size=7.5)
    c.arrow((1.6, 0.28), (1.78, 0.28), gap=0)
    c.arrow((2.0, 0.48), (2.0, 1.08), kind=0, lw=1.4, gap=0); c.text(2.06, 0.6, "4 changed rows", size=7.5, ha="left")
    c.arrow((1.65, 1.66), (1.65, 1.38), kind=0, lw=1.4)
    c.route([(2.13, 1.23), (2.98, 1.23), (2.98, 1.65)], kind=0, lw=1.4); c.text(2.58, 1.32, "5 notice", size=7.5)
    c.route([(3.28, 1.65), (3.28, 1.04), (2.22, 1.04)]); c.text(2.74, 0.94, "6 approval", size=7.5)
    c.arrow((1.35, 0.98), (1.35, 0.48)); c.text(1.29, 0.72, "7 check and write", size=7.5, ha="right")
    c.save(out("service"), data={"steps": {"write": 1, "preview": 2, "writes of others": 3, "changed rows": 4, "notice": 5, "approval": 6, "check and write": 7}, "note": "drawing"}, alt="Agent, approval service with open previews and a watcher, approver, other users, tables and change log. Numbered arrows: 1 the agent proposes a write, 2 the preview goes to the approver, 3 other users write, 4 the watcher reads the changed rows from the log, 5 a notice goes to the approver, 6 the approval goes to the service, 7 the service checks the preview and writes in one transaction.")


def open_panel(ax, text="open until\nthe run is back"):
    ax.text(0.5, 0.5, text, transform=ax.transAxes, ha="center", va="center", fontsize=8, color=SOFT)


TICKS = [(60, "1 min"), (3600, "1 h"), (86400, "1 d"), (2592000, "30 d")]


def outdated(*names):
    """Blue belongs to the watcher. A curve of outdated previews or overtaken edits has the colour of "no longer as shown", the curve beside it is gray."""
    fs._names.clear(); fs._names.update({names[0]: RED}); return SLOTS[RED]["color"], fs.CONTEXT["color"]


def named(ax, letter):
    """The series of each panel get its letter in the audit file, so that every drawn line has a name of its own."""
    ax._fs["lines"] = [(f"{n} ({letter})", l) for n, l in ax._fs["lines"]]


def overtaken():
    A, B = "statements with a condition", "statements that name their rows"; red, gray = outdated(A)
    fig, axs = fs.new("column", 2.12, 1, 2, sharey=True); fig.get_layout_engine().set(wspace=0.09); d = D["overtaken"]; m = d["marks"]
    for ax, k, name in zip(axs, ("ecl", "moz"), ("Eclipse", "Mozilla")):
        fs.panel(ax, "a" if k == "ecl" else "b", name); fs.grid(ax)
        ax.set_xscale("log"); ax.set_xlim(36, 3.6e6); ax.set_ylim(0, 85); ax.set_yticks([0, 20, 40, 60, 80]); ax.set_xticks([s for s, _ in TICKS], [n for _, n in TICKS]); ax.minorticks_off()
        ax.axvspan(m["agent plan, median"], m["agent plan, 95 percent"], color="#ebebeb", lw=0, zorder=0.5); ax.axvline(m["pull request, 90 percent"], color=fs.SOFT, lw=0.8, zorder=1)
        for s, key, ctx in ((A, "condition", False), (B, "list", True)):
            p = d[k][key]; ln = fs.line(ax, [q["s"] for q in p], [100 * q["y"] for q in p], [100 * q["lo"] for q in p], [100 * q["hi"] for q in p], name=s, context=ctx, lw=1.8 if not ctx else 1.3); ln.set_linestyle("-" if not ctx else (0, (2.5, 2)))
    axs[0].set_ylabel("Outdated previews (percent)"); fig.supxlabel("Waiting time (logarithmic scale)", fontsize=8.5)
    h, _ = axs[0].get_legend_handles_labels(); fig.legend(h, ["writes with a condition", "bugs named one by one"], loc="outside upper center", ncol=2, fontsize=8, columnspacing=1.6, handlelength=2.2)
    for ax in axs: ax.text((m["agent plan, median"] * m["agent plan, 95 percent"]) ** 0.5, 83.5, "plans\nanswered", ha="center", va="top", fontsize=8, color=INK); ax.text(m["pull request, 90 percent"] * 1.35, 83.5, "pull\nrequests", ha="left", va="top", fontsize=8, color=INK)
    for ax, l in zip(axs, "ab"): named(ax, l)
    fs.save(fig, out("overtaken"), data=d, alt="Share of bulk writes whose preview was outdated by other persons against the waiting time from one minute to thirty days, for Eclipse and Mozilla. One curve for writes with a condition, a lower one for writes that name their bugs one by one.")


def waiting():
    A, B = "changed by another editor", "changed by the proposer"; red, gray = outdated(A); w = D["waiting"]
    fig, ax = fs.new("column", 1.75); fs.grid(ax); ax.set_xlim(0, 100); ax.set_ylim(0, 100); ax.set_xlabel("At least this part of the wait was left (percent)"); ax.set_ylabel("Overtaken edits\n(percent)")
    for s, key, ctx in ((A, "another editor", False), (B, "the proposer", True)):
        p = w["curves"][key]; ln = fs.line(ax, [100 * q["left"] for q in p], [100 * q["share"] for q in p], name=s, marker=False, context=ctx, lw=1.8 if not ctx else 1.5); ln.set_linestyle("-" if not ctx else (0, (4, 2)))
    ax.axvline(25, color=INK, lw=0.8, ls=(0, (3, 2)), zorder=1)
    for key, colour in (("another editor", red), ("the proposer", "#4a4a4a")): y = w["at25"][key]; ax.plot([25], [y], marker="o", ms=4.5, color=colour, mec="white", mew=0.6, zorder=6); ax.text(26.2, y + 3.2, f"{y:.0f}", ha="left", va="bottom", fontsize=8, color=colour)
    ax.text(64, 80, f"changed by another editor ({w['edits']['another editor']:,})", ha="center", fontsize=8, color=red); ax.text(64, 32, f"by the proposer ({w['edits']['the proposer']:,})", ha="center", fontsize=8, color="#4a4a4a")
    fs.save(fig, out("waiting"), data=w, alt="Share of the overtaken edits for which at least the given part of the waiting time was left, for changes by another editor and for changes by the proposer. At a quarter of the wait 79 and 31 percent.")


def cost():
    names = ("watching", "touched previews again", "all previews again"); fs.register(*names[1:], ours=names[0]); more = names[1] + ", with the upkeep of its indexes"; brown, green, blue = SLOTS[1]["color"], SLOTS[2]["color"], SLOTS[0]["color"]
    from matplotlib.transforms import ScaledTranslation
    fig, axs = fs.new("column", 2.2, 1, 2, sharey=True); fig.get_layout_engine().set(wspace=0.05); L = D["cost"]["lines"]
    for ax, e, name in zip(axs, ("sqlite", "duckdb"), ("SQLite", "DuckDB")):
        fs.panel(ax, "a" if e == "sqlite" else "b", name); fs.grid(ax); ax.set_xscale("log"); ax.set_yscale("log"); ax.set_xlim(0.6, 4200); ax.set_xticks([1, 10, 100, 1000], ["1", "10", "100", "1000"]); ax.set_ylim(8, 2.4e7); ax.set_yticks([1e1, 1e3, 1e5, 1e7], ["10 \u00b5s", "1 ms", "100 ms", "10 s"]); ax.minorticks_off(); ax.set_xlabel("Open previews")
        side = lambda points: ax.transData + ScaledTranslation(points / 72, 0, fig.dpi_scale_trans)     # the rival stands beside the watcher: moved on the page, not in the data
        for s in (names[2], names[0], names[1], more):
            p = sorted((x for x in L if x["engine"] == e and x["line"] == s), key=lambda x: x["previews"])
            if not p: continue
            x, y, lo, hi = ([q[k] for q in p] for k in ("previews", "us", "lo", "hi"))
            if s in (names[0], names[2]): fs.line(ax, x, y, lo, hi, name=s)
            else: ln, = ax.plot(x, y, ls="none", marker="s", ms=5.0, mfc="white" if s == names[1] else brown, mec=brown, mew=1.2, zorder=7 if s == names[1] else 6, transform=side(5.2 if s == names[1] else 10.9), label=s); ax._fs["lines"].append((s, ln))
        w = D["cost"]["write"][e]; ax.axhline(w, color=SOFT, lw=1.0, ls=(0, (4, 2)), zorder=2); ax.text(3700, w * 0.78, "the write itself", ha="right", va="top", fontsize=8, color=SOFT)
    axs[0].set_ylabel("Mean time per change")
    for ax, x, y in zip(axs, (6.6, 0.72), (300, 1.1e3)): ax.text(0.72, 1.2e6, "all previews\nagain", ha="left", va="center", fontsize=8, color=green); ax.text(x, y, "watching", ha="left", va="center", fontsize=8, color=blue)
    H = dict(zip(*axs[0].get_legend_handles_labels()[::-1])); fig.legend([H[names[1]], H[more]], ["affected previews again", "with the upkeep of its indexes"], loc="outside upper center", ncol=2, fontsize=8, columnspacing=1.2, handlelength=1.0, handletextpad=0.4)
    for ax, l in zip(axs, "ab"): named(ax, l)
    fs.save(fig, out("cost"), data=L, alt="Mean time after each commit against the number of open previews, in SQLite and DuckDB, for watching, for running only the affected previews again, alone and with the upkeep of its indexes, and for running every preview again. Watching and the affected previews take the same time; with the upkeep of its indexes the second way costs more.")


if __name__ == "__main__":
    for n in sys.argv[1:] or ["example", "service", *(n for n in ("overtaken", "waiting", "cost") if n in D)]:
        globals()[n](); print(n, "drawn")
