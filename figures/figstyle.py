"""figstyle: one look for all figures. One file, needs only matplotlib and numpy, may be pasted into a Colab cell.

    import figstyle as fs
    fig, ax = fs.new("column", 2.1)                      # 3.5 in wide, 2.1 in high; "page" is 7.16 in
    fs.line(ax, x, y, lo, hi, name="ours")               # line with an interval band; "ours" is always blue and solid
    fs.label_ends(ax)                                    # names at the ends of the lines instead of a legend
    fs.save(fig, "figs/latency", data={...}, alt="...")  # PDF, SVG, PNG at 600 dpi, the plotted data and a check of the texts

Rules built in: white ground, no letter below 8 points at printed size (IEEE asks for 8 to 10), five colours that stay apart for colour-blind readers in every pair (checked with
six checks: worst pair 12.6, contrast to white at least 3.0) and in grey print (lightness steps of 6 or more), plus a
line style, a marker and a hatch for every colour, one y-axis, thin grey grid, no box around the plot."""
import csv
import hashlib
import json
import math
import os
import re
import warnings
from datetime import datetime, timezone

import matplotlib as mpl

if not os.environ.get("DISPLAY") and "matplotlib.pyplot" not in __import__("sys").modules:
    try:
        get_ipython()                                       # noqa: F821  (inside a notebook the inline backend stays)
    except NameError:
        mpl.use("Agg")
import matplotlib.pyplot as plt                             # noqa: E402
import numpy as np                                          # noqa: E402

COLUMN, PAGE = 3.5, 7.16                                    # inches: one column, both columns
INK, SOFT, GRID, AXIS, WHITE = "#1a1a1a", "#5a5a5a", "#e6e6e6", "#8c8c8c", "#ffffff"
# slot 0 belongs to our method in every figure; a rival keeps its slot through the whole paper (register)
SLOTS = [dict(color="#4c62e3", ls="-", marker="o", hatch="", fill="#4c62e3"),
         dict(color="#ae7504", ls=(0, (5, 1.6)), marker="s", hatch="////", fill="#ae7504"),
         dict(color="#04a69a", ls=(0, (1.2, 1.2)), marker="^", hatch="....", fill="#04a69a"),
         dict(color="#952300", ls=(0, (6, 1.5, 1.2, 1.5)), marker="D", hatch="\\\\\\\\", fill="#952300"),
         dict(color="#a02496", ls=(0, (3, 1.2, 1.2, 1.2, 1.2, 1.2)), marker="v", hatch="xxxx", fill="#a02496")]
CONTEXT = dict(color="#7a7a7a", ls=(0, (2.5, 2)), marker="x", hatch="", fill="#bdbdbd")   # background series, for example "scan" or "all others"
RAMP = ["#eef1fd", "#d5dcfb", "#b3c0f6", "#8b9df0", "#6a7eea", "#4c62e3", "#3a4cc0", "#2a3894", "#1c2768"]                    # one hue, light to dark
TINT = {0: "#dfe4fb", 1: "#f3e6c9", 2: "#cdeeeb", 3: "#efd3ca", 4: "#efd2ec", None: "#eeeeee"}                               # pale areas behind black text
FAMILY = ["Arial", "Liberation Sans", "Helvetica", "TeX Gyre Heros", "DejaVu Sans"]
RC = {"font.family": "sans-serif", "font.sans-serif": FAMILY, "font.size": 8, "axes.titlesize": 8, "axes.labelsize": 8.5, "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 8, "figure.titlesize": 8,
      "mathtext.fontset": "custom", "mathtext.rm": "Liberation Sans", "mathtext.it": "Liberation Sans:italic", "mathtext.bf": "Liberation Sans:bold", "mathtext.cal": "Liberation Sans:italic", "mathtext.sf": "Liberation Sans", "mathtext.tt": "Liberation Mono", "text.color": INK, "axes.labelcolor": INK, "xtick.color": SOFT, "ytick.color": SOFT,
      "axes.edgecolor": AXIS, "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.major.size": 2.5, "ytick.major.size": 2.5, "xtick.minor.size": 1.5, "ytick.minor.size": 1.5, "xtick.minor.width": 0.4,
      "ytick.minor.width": 0.4, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": False, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True, "lines.linewidth": 1.4, "lines.markersize": 4.2,
      "lines.solid_capstyle": "round", "patch.linewidth": 0.6, "hatch.linewidth": 0.6, "legend.frameon": False, "legend.handlelength": 2.4, "legend.borderaxespad": 0.2, "legend.labelspacing": 0.3, "figure.facecolor": WHITE,
      "axes.facecolor": WHITE, "savefig.facecolor": WHITE, "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none", "axes.unicode_minus": True, "figure.dpi": 150, "figure.constrained_layout.use": True,
      "figure.constrained_layout.h_pad": 0.02, "figure.constrained_layout.w_pad": 0.02, "axes.titlelocation": "left", "axes.titlepad": 5, "axes.labelpad": 2.5, "xtick.major.pad": 2, "ytick.major.pad": 2}
SMALLEST = 8.0                                              # points at printed size; save() stops below it
_names = {"ours": 0}


def use():
    """Sets the style. Called by new(); call it yourself before plain matplotlib code."""
    have = {f.name for f in mpl.font_manager.fontManager.ttflist}
    fam = [f for f in FAMILY if f in have] or ["DejaVu Sans"]
    rc = dict(RC, **{"font.sans-serif": fam})
    if "Liberation Sans" not in have:
        rc.update({"mathtext.rm": fam[0], "mathtext.it": fam[0] + ":italic", "mathtext.bf": fam[0] + ":bold", "mathtext.cal": fam[0] + ":italic", "mathtext.sf": fam[0], "mathtext.tt": "DejaVu Sans Mono"})
    mpl.rcParams.update(rc)


def new(width="column", height=2.1, nrows=1, ncols=1, **kw):
    """Figure at printed size. width: "column", "page" or inches; height in inches. Returns (fig, ax) or (fig, array of axes)."""
    use()
    w = {"column": COLUMN, "page": PAGE}.get(width, width)
    if float(w) > PAGE + 0.001:
        raise ValueError(f"{w} in is wider than the page (7.16 in)")
    if height > 8.8:
        raise ValueError(f"{height} in is higher than the page allows (8.8 in)")
    return plt.subplots(nrows, ncols, figsize=(float(w), height), **kw)


def register(*rivals, ours="ours"):
    """Fixes colours for the whole paper: register("R*-tree", "two-layer grid", "scan"). Names keep their colour in every figure."""
    _names.clear()
    _names[ours] = 0
    if len(rivals) > len(SLOTS) - 1:
        raise ValueError(f"at most {len(SLOTS) - 1} rivals get a colour of their own; draw the others with context=True or use small panels")
    for i, r in enumerate(rivals, 1):
        _names[r] = i
    return dict(_names)


def look(name=None, context=False):
    """Colour, line style, marker and hatch of a series."""
    if context:
        return dict(CONTEXT)
    if name not in _names:
        i = max(_names.values(), default=-1) + 1
        if i >= len(SLOTS):
            raise ValueError(f"no colour left for {name!r}: five series are the most one figure can carry; use context=True or small panels")
        _names[name] = i
    return dict(SLOTS[_names[name]])


def _reg(ax):
    if not hasattr(ax, "_fs"):
        ax._fs = {"lines": [], "bars": []}
    return ax._fs


# ------------------------------------------------------------------------------------------------ plots
def grid(ax, axis="y"):
    ax.grid(True, axis=axis, zorder=0)
    ax.set_axisbelow(True)


def line(ax, x, y, lo=None, hi=None, name="ours", context=False, bars=False, marker=True, lw=None, every=None):
    """One series with its interval: a pale band, or error bars with bars=True. Markers are ringed in white."""
    s = look(name, context)
    x, y = np.asarray(x, float), np.asarray(y, float)
    own = _names.get(name) == 0 and not context
    z = 5 if own else 3
    if lo is not None and hi is not None:
        lo, hi = np.asarray(lo, float), np.asarray(hi, float)
        if np.any(lo > y + 1e-12) or np.any(hi < y - 1e-12):
            raise ValueError(f"{name}: the interval does not contain the value; lo and hi are the ends, not the distances")
        if bars:
            ax.errorbar(x, y, yerr=[y - lo, hi - y], fmt="none", ecolor=s["color"], elinewidth=0.8, capsize=1.8, capthick=0.8, zorder=z - 0.5)
        else:
            ax.fill_between(x, lo, hi, color=s["color"], alpha=0.16, lw=0, zorder=z - 1)
    ln, = ax.plot(x, y, color=s["color"], ls=s["ls"], lw=lw or (1.8 if own else 1.3), marker=s["marker"] if marker else None, markevery=every, markeredgecolor=WHITE if s["marker"] != "x" else s["color"], markeredgewidth=0.6 if s["marker"] != "x" else 1.0,
                  zorder=z, label=name)
    _reg(ax)["lines"].append((name, ln))
    return ln


def bars(ax, groups, series, err=None, width=0.8, horizontal=False, values=False, fmt="{:.0f}", hatch=True, context=()):
    """Grouped bars. series: {name: values}; err: {name: (lo ends, hi ends)}. Hatches keep the bars apart in grey print."""
    n = len(series)
    w = width / n
    pos = np.arange(len(groups), dtype=float)
    for k, (name, v) in enumerate(series.items()):
        s = look(name, name in context)
        v = np.asarray(v, float)
        p = pos + (k - (n - 1) / 2) * w
        kw = dict(color=s["fill"], edgecolor=WHITE, linewidth=0.7, hatch=s["hatch"] if hatch else "", label=name, zorder=3)
        b = ax.barh(p, v, w * 0.94, **kw) if horizontal else ax.bar(p, v, w * 0.94, **kw)
        if err and name in err and err[name] is not None:
            lo, hi = (np.asarray(e, float) for e in err[name])
            if np.any(lo > v + 1e-12) or np.any(hi < v - 1e-12):
                raise ValueError(f"{name}: the interval does not contain the value; give the ends, not the distances")
            e = dict(fmt="none", ecolor=INK, elinewidth=0.8, capsize=1.6, capthick=0.8, zorder=4)
            ax.errorbar(v, p, xerr=[v - lo, hi - v], **e) if horizontal else ax.errorbar(p, v, yerr=[v - lo, hi - v], **e)
        if values:
            top = np.asarray(err[name][1], float) if err and name in err and err[name] is not None else v
            for q, val, t in zip(p, v, top):
                ax.annotate(fmt.format(val), (t, q) if horizontal else (q, t), xytext=(2, 0) if horizontal else (0, 1.5), textcoords="offset points", ha="left" if horizontal else "center", va="center" if horizontal else "bottom", fontsize=SMALLEST, zorder=6)
        _reg(ax)["bars"].append((name, b))
    if horizontal:
        ax.set_yticks(pos, groups)
        ax.invert_yaxis()
        ax.tick_params(axis="y", length=0)
        grid(ax, "x")
    else:
        ax.set_xticks(pos, groups)
        ax.tick_params(axis="x", length=0)
        grid(ax, "y")


def scatter(ax, x, y, name="ours", size=13, context=False, alpha=0.85):
    s = look(name, context)
    kw = dict(edgecolors=WHITE, linewidths=0.4) if s["marker"] != "x" else dict(linewidths=0.9)
    return ax.scatter(x, y, s=size, c=s["color"], marker=s["marker"], alpha=alpha, label=name, zorder=4, **kw)


def diagonal(ax, factor=None, text="equal"):
    """Line y = x for predicted against measured; factor=1.25 adds the band within 25 percent. Both axes get the same limits."""
    lo = min(ax.get_xlim()[0], ax.get_ylim()[0])
    hi = max(ax.get_xlim()[1], ax.get_ylim()[1])
    if ax.get_xscale() == "log":
        lo = max(lo, 1e-12)
    t = np.geomspace(lo, hi, 50) if ax.get_xscale() == "log" else np.linspace(lo, hi, 50)
    if factor:
        ax.fill_between(t, t / factor, t * factor, color="#efefef", lw=0, zorder=0)
    ax.plot(t, t, color=SOFT, lw=0.9, zorder=1)
    ax.set_xlim(lo, hi)
    ax.set_ylim(lo, hi)
    ax.set_aspect("equal", adjustable="box")
    if text:
        q = math.exp(math.log(lo) + 0.93 * (math.log(hi) - math.log(lo))) if ax.get_xscale() == "log" else lo + 0.93 * (hi - lo)
        ax.annotate(text, (q, q), xytext=(-3, 3), textcoords="offset points", ha="right", va="bottom", rotation=45, rotation_mode="anchor", fontsize=SMALLEST, color=SOFT)


def reference(ax, value, text, axis="y"):
    """Limit or target: dashed grey line with its name and number."""
    (ax.axhline if axis == "y" else ax.axvline)(value, color=SOFT, lw=1.0, ls=(0, (4, 2.6)), zorder=2)
    if axis == "y":
        ax.annotate(text, (0, value), xycoords=("axes fraction", "data"), xytext=(2, 2), textcoords="offset points", ha="left", va="bottom", fontsize=SMALLEST, color=SOFT)
    else:
        ax.annotate(text, (value, 1), xycoords=("data", "axes fraction"), xytext=(2, -1), textcoords="offset points", ha="left", va="top", fontsize=SMALLEST, color=SOFT)


def region_map(ax, xs, ys, winner, names, margin=None, labels=True):
    """Which method is best where. winner[i][j] is the name for ys[i], xs[j]. Areas carry their name, colour and hatch; None is 'no clear difference' and stays white."""
    W = np.asarray(winner, object)
    ny, nx = W.shape
    if (ny, nx) != (len(ys), len(xs)):
        raise ValueError(f"winner has the shape {W.shape}, expected {(len(ys), len(xs))}")
    from matplotlib.patches import Rectangle
    for i in range(ny):
        for j in range(nx):
            n = W[i, j]
            s = look(n) if n is not None else None
            ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, facecolor=TINT[_names[n]] if n is not None else WHITE, edgecolor=(s["color"] if s else "#c4c4c4"), hatch={0: "", 1: "///", 2: "...", 3: "\\\\\\", 4: "xx"}[_names[n]] if n is not None else "", linewidth=0, zorder=1))
    # borders between areas
    for i in range(ny):
        for j in range(nx):
            if j + 1 < nx and W[i, j] != W[i, j + 1]:
                ax.plot([j + 0.5] * 2, [i - 0.5, i + 0.5], color=INK, lw=0.9, zorder=3, solid_capstyle="butt")
            if i + 1 < ny and W[i, j] != W[i + 1, j]:
                ax.plot([j - 0.5, j + 0.5], [i + 0.5] * 2, color=INK, lw=0.9, zorder=3, solid_capstyle="butt")
    ax.set_xlim(-0.5, nx - 0.5)
    ax.set_ylim(-0.5, ny - 0.5)
    if labels:
        ax.figure.canvas.draw()
        key = []
        for part, cells in _areas(W):
            i, j, n = _middle(cells)
            t = names.get(part, part) if part is not None else names.get(None, "no clear difference")
            cw = ax.get_window_extent().width / nx * 72 / ax.figure.dpi
            if max(map(len, t.split("\n"))) * 4.2 + 8 > n * cw:  # does not fit into its own area: goes above the map
                key.append(Rectangle((0, 0), 1, 1, facecolor=TINT[_names[part]] if part is not None else WHITE, edgecolor=look(part)["color"] if part is not None else AXIS, linewidth=0.8, label=t.replace("\n", " ")))
                continue
            ax.text(j, i, t, ha="center", va="center", fontsize=8, zorder=5, linespacing=1.1, bbox=dict(boxstyle="round,pad=0.25", facecolor=WHITE, edgecolor=look(part)["color"] if part is not None else AXIS, linewidth=0.8))
        if key:
            ax.legend(handles=key, loc="lower left", bbox_to_anchor=(0, 1.01), borderaxespad=0, ncols=len(key), handlelength=1.4, handletextpad=0.5)
    ax.set_xticks(range(nx), [str(x) for x in xs])
    ax.set_yticks(range(ny), [str(y) for y in ys])
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(True)


def _areas(W):
    seen, out = np.zeros(W.shape, bool), []
    for i in range(W.shape[0]):
        for j in range(W.shape[1]):
            if seen[i, j]:
                continue
            st, cells = [(i, j)], []
            seen[i, j] = True
            while st:
                a, b = st.pop()
                cells.append((a, b))
                for c, d in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)):
                    if 0 <= c < W.shape[0] and 0 <= d < W.shape[1] and not seen[c, d] and W[c, d] == W[a, b]:
                        seen[c, d] = True
                        st.append((c, d))
            out.append((W[i, j], cells))
    big = {}
    for n, c in out:                                        # only the largest area of each method carries the name
        if n not in big or len(c) > len(big[n]):
            big[n] = c
    return [(n, c) for n, c in big.items()]


def _middle(cells):
    S, best = set(cells), None
    for a, b in cells:
        r = 0
        while all((a + di, b + dj) in S for di in range(-r, r + 1) for dj in range(-r, r + 1)):
            r += 1
        run = sum((a, b + k) in S for k in range(-3, 4))
        ma, mb = np.mean([c[0] for c in cells]), np.mean([c[1] for c in cells])
        q = (r, run, -abs(a - ma) - abs(b - mb))
        if best is None or q > best[0]:
            best = (q, (a, b))
    a, b = best[1]
    lo = b
    while (a, lo - 1) in S:
        lo -= 1
    hi = b
    while (a, hi + 1) in S:
        hi += 1
    return a, (lo + hi) / 2, hi - lo + 1


# ------------------------------------------------------------------------------------------------ names and notes
def label_ends(ax, names=None, side="right", gap=1.12, pad=4):
    """Writes the name of every line at its end. Names that would touch move apart and get a thin leader line. Replaces the legend."""
    fig = ax.figure
    items = [(n, ln) for n, ln in _reg(ax)["lines"]]
    names = names or {}
    fig.canvas.draw()
    inv = ax.transData
    pts = []
    for n, ln in items:
        x, y = ln.get_xdata(), ln.get_ydata()
        ok = np.isfinite(x) & np.isfinite(y)
        k = np.where(ok)[0][-1 if side == "right" else 0]
        pts.append([n, ln, float(x[k]), float(y[k]), inv.transform((x[k], y[k]))[1]])
    pts.sort(key=lambda p: p[4])
    h = 8 * gap * fig.dpi / 72.0
    tx = [t for t in (names.get(p[0], p[0]) for p in pts)]
    hs = [h * (1 + t.count("\n")) for t in tx]
    pos = [p[4] for p in pts]
    for _ in range(200):                                    # push neighbours apart until nothing touches
        moved = False
        for i in range(len(pos) - 1):
            need = (hs[i] + hs[i + 1]) / 2
            d = pos[i + 1] - pos[i]
            if d < need - 0.01:
                pos[i] -= (need - d) / 2
                pos[i + 1] += (need - d) / 2
                moved = True
        if not moved:
            break
    out = []
    for p, q, t in zip(pts, pos, tx):
        dy = (q - p[4]) * 72.0 / fig.dpi
        s = pad if abs(dy) < 1.2 else pad + 7
        a = ax.annotate(t, (p[2], p[3]), xytext=(s if side == "right" else -s, dy), textcoords="offset points", ha="left" if side == "right" else "right", va="center", fontsize=8, annotation_clip=False, linespacing=1.0,
                        arrowprops=None if abs(dy) < 1.2 else dict(arrowstyle="-", color=AXIS, lw=0.6, shrinkA=0, shrinkB=2.5, relpos=(0 if side == "right" else 1, 0.5)))
        a.set_fontweight("bold" if _names.get(p[0]) == 0 else "normal")
        out.append(a)
    return out


def legend(ax, where="above", ncol=None, names=None):
    """Legend outside of the plot, only for bars or when the ends of the lines lie too close."""
    h, t = ax.get_legend_handles_labels()
    names = names or {}
    t = [names.get(x, x) for x in t]
    kw = dict(ncols=ncol or len(h), loc="lower left", bbox_to_anchor=(0, 1.01), borderaxespad=0, columnspacing=1.2, handletextpad=0.5) if where == "above" else dict(loc=where, ncols=ncol or 1)
    return ax.legend(h, t, **kw)


def panel(ax, letter, title=""):
    """(a) Title, set flush left above a panel."""
    ax.set_title(f"({letter}) {title}".strip(), loc="left", fontsize=8)


def note(ax, text, xy, xytext, ha="left"):
    """A word of explanation with a thin line to the point it means."""
    return ax.annotate(text, xy, xytext=xytext, fontsize=SMALLEST, color=INK, ha=ha, va="center", arrowprops=dict(arrowstyle="-", color=SOFT, lw=0.7, shrinkB=2), zorder=8, linespacing=1.1)


def demo_mark(fig):
    """Marks a figure with invented numbers, so that it can never pass for a result."""
    fig.suptitle("DEMO, invented numbers", x=0.995, ha="right", fontsize=SMALLEST, color="#952300")


# ------------------------------------------------------------------------------------------------ checks and files
def _texts(fig):
    import matplotlib.text as mt
    ren = fig.canvas.get_renderer()
    hidden = set()
    for ax in fig.axes:
        for axis, lim in ((ax.xaxis, ax.get_xlim()), (ax.yaxis, ax.get_ylim())):
            lo, hi = min(lim), max(lim)
            e = 1e-9 * max(abs(lo), abs(hi), 1e-300)
            for minor in (False, True):
                for t, p in zip(axis.get_ticklabels(minor=minor), axis.get_ticklocs(minor=minor)):
                    if not (lo - e <= p <= hi + e) or not ax.axison or not axis.get_visible():
                        hidden.add(id(t))
            if not ax.axison:
                hidden.add(id(axis.label))
    out = []
    for t in fig.findobj(mt.Text):
        if t.get_visible() and t.get_text().strip() and id(t) not in hidden:
            out.append((t, t.get_window_extent(ren)))
    return out


def lightness(color, alpha=1.0):
    """L* of a colour on white paper, as a grey print shows it: 0 black, 100 white."""
    c = [alpha * v + 1 - alpha for v in mpl.colors.to_rgb(color)]
    c = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    y = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    return 116 * y ** (1 / 3) - 16 if y > 0.008856 else 903.3 * y


def grey(fig, least=10.0):
    """Pairs of fills that a grey print does not tell apart: [(fill, fill, difference of L*)]. White ground, hatched areas, pale bands around lines and
    boxes that carry their own words are left out."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fig.canvas.draw()
    ren = fig.canvas.get_renderer()
    words = [b for t, b in _texts(fig) if len(t.get_text().strip()) > 1]
    seen = {}
    size = fig.bbox.width * fig.bbox.height

    def add(color, alpha, hatch, box):
        a = (color[3] if len(color) > 3 else 1.0) * (1.0 if alpha is None else alpha)
        if a < 0.5 or box.width * box.height < 0.0015 * size:
            return
        named = any(box.x0 <= (b.x0 + b.x1) / 2 <= box.x1 and box.y0 <= (b.y0 + b.y1) / 2 <= box.y1 for b in words)
        k = (mpl.colors.to_hex([a * v + 1 - a for v in color[:3]]), hatch or "")
        seen[k] = seen.get(k, True) and named
    for ax in fig.axes:
        lg = ax.get_legend()
        out = {id(ax.patch)} | ({id(p) for p in lg.findobj(mpl.patches.Patch)} if lg else set())
        for p in ax.findobj(mpl.patches.Patch):
            if id(p) in out or not p.get_visible() or not p.get_fill() or type(p).__name__ in ("FancyArrowPatch", "Spine"):
                continue
            add(p.get_facecolor(), None, p.get_hatch(), p.get_window_extent(ren))
        for c in ax.collections:
            if type(c).__name__ in ("PolyCollection", "FillBetweenPolyCollection") and len(c.get_facecolor()):
                add(c.get_facecolor()[0], None, c.get_hatch(), c.get_window_extent(ren))
    f = [(h, k, named) for (h, k), named in seen.items() if lightness(h) < 99]
    return [(a[0], b[0], round(abs(lightness(a[0]) - lightness(b[0])), 1)) for i, a in enumerate(f) for b in f[:i] if a[0] != b[0] and a[1] == b[1] and not (a[2] and b[2]) and abs(lightness(a[0]) - lightness(b[0])) < least]


def check(fig, smallest=SMALLEST):
    """Problems of the finished figure: small type, texts that touch or leave the figure. Empty list: nothing found."""
    fig.canvas.draw()
    fig.canvas.draw()
    T, out = _texts(fig), []
    w, h = fig.canvas.get_width_height()
    k = fig.dpi / 72.0
    for t, b in T:
        s = t.get_text().replace("\n", " ")[:40]
        if t.get_fontsize() < smallest - 0.01:
            out.append(f"text of {t.get_fontsize():.1f} pt: {s!r}")
        if b.x0 < -0.7 * k or b.y0 < -0.7 * k or b.x1 > w + 0.7 * k or b.y1 > h + 0.7 * k:
            out.append(f"text leaves the figure: {s!r}")
    for i in range(len(T)):
        for j in range(i):
            a, b = T[i][1], T[j][1]
            ox, oy = min(a.x1, b.x1) - max(a.x0, b.x0), min(a.y1, b.y1) - max(a.y0, b.y0)
            if ox > 1.0 * k and oy > 1.6 * k and not (T[i][0].get_rotation() % 90 or T[j][0].get_rotation() % 90):
                out.append(f"texts overlap: {T[j][0].get_text()[:28]!r} and {T[i][0].get_text()[:28]!r}")
    return out


def enlarge(fig, smallest=SMALLEST):
    """Sets letters below the smallest size to that size. Returns the number of texts that were changed."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fig.canvas.draw()
    small = [t for t, _ in _texts(fig) if t.get_fontsize() < smallest - 0.01]
    for t in small:
        t.set_fontsize(smallest)
    return len(small)


def put_aside(stem, ends):
    """An earlier version of a figure is never overwritten: its files move to old/SUPERSEDED_<UTC>_<name> beside it."""
    d, n = os.path.split(os.path.abspath(stem))
    t = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for e in ends:
        p = os.path.join(d, n + e)
        if os.path.isfile(p):
            os.makedirs(os.path.join(d, "old"), exist_ok=True)
            q, k = os.path.join(d, "old", f"SUPERSEDED_{t}_{n}{e}"), 1
            while os.path.exists(q):
                q, k = os.path.join(d, "old", f"SUPERSEDED_{t}_{k}_{n}{e}"), k + 1
            os.rename(p, q)


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _jsonable(v):
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set, np.ndarray)):
        return [_jsonable(x) for x in v]
    if isinstance(v, np.generic):
        return v.item()
    return v


def save(fig, stem, data=None, alt="", label=None, dpi=600, strict=False, source=None, status=None):
    """Writes <stem>.pdf, .svg, .png (600 dpi), the plotted data (<stem>.data.csv for rows, else .data.json) and <stem>.audit.json for the
    a later check. data: list of dicts, dict of equal lists, or any JSON value. Letters below 8 points are set to 8 points. strict: stop if texts then
    touch each other or leave the figure. status: "trial" as long as the numbers do not come from the final runs, "final" then; a final build of the
    paper refuses a trial figure."""
    if status not in (None, "final", "trial", "pilot", "plan"):
        raise ValueError(f"{stem}: status is final, trial, pilot or plan (found {status!r})")
    n = enlarge(fig)
    if n:
        warnings.warn(f"{stem}: {n} texts were smaller than {SMALLEST:g} points and are now set to {SMALLEST:g} points; look at the figure")
    bad = check(fig)
    if bad:
        msg = f"{stem}: " + "; ".join(bad)
        if strict and os.environ.get("FIGURE_STRICT"):               # letters of another font can be wider; the figure is then drawn all the same
            raise ValueError(msg)
        warnings.warn(msg)
    os.makedirs(os.path.dirname(os.path.abspath(stem)), exist_ok=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fig.savefig(stem + ".pdf", metadata={"Creator": None, "Producer": None, "CreationDate": None})
        with mpl.rc_context({"svg.hashsalt": "figures"}):
            fig.savefig(stem + ".svg", metadata={"Date": None, "Creator": None})
        fig.savefig(stem + ".png", dpi=dpi, metadata={"Software": None})
    _small_png(stem + ".png", dpi)
    files = {e: stem + e for e in (".pdf", ".svg", ".png")}
    side = {"schema": "figure/1", "label": label, "alt": alt, "size_in": [round(float(v), 4) for v in fig.get_size_inches()], "dpi": dpi, "background": mpl.colors.to_hex(fig.get_facecolor()),
            "sha256": {os.path.basename(p): _sha(p) for p in files.values()}, "texts": [], "artists": {"series": _series(fig)}, "made_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if source:
        side["source"] = source
    if status:
        side["status"] = status
    side["grey"] = grey(fig)
    for a, b, d in side["grey"]:
        warnings.warn(f"{stem}: the fills {a} and {b} look alike in grey print (difference of L* {d}, 10 wanted): use fs.RAMP steps, a hatch, or write the name into the area")
    roles = _roles(fig)
    for t, _ in _texts(fig):
        q = {"text": re.sub(r"[${}]|\\mathdefault", "", t.get_text()), "pt": round(float(t.get_fontsize()), 2), "role": roles.get(id(t), "annotation")}
        side["texts"].append(q)
    if data is not None:
        d = _jsonable(data)
        rows = d if isinstance(d, list) and d and all(isinstance(r, dict) for r in d) else [dict(zip(d, r)) for r in zip(*d.values())] if isinstance(d, dict) and d and all(isinstance(v, list) for v in d.values()) and len({len(v) for v in d.values()}) == 1 else None
        if rows:
            p = stem + ".data.csv"
            keys = list(dict.fromkeys(k for r in rows for k in r))
            with open(p, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, keys)
                w.writeheader()
                w.writerows(rows)
        else:
            p = stem + ".data.json"
            with open(p, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=1, ensure_ascii=False)
        side["data_file"], side["data_sha256"] = os.path.basename(p), _sha(p)
    else:
        warnings.warn(f"{stem}: no data given; every figure needs the numbers it shows beside it")
    with open(stem + ".audit.json", "w", encoding="utf-8") as f:
        json.dump(side, f, indent=1, ensure_ascii=False)
    return files


def _small_png(p, dpi):
    """Stores the picture with a palette when that loses nothing visible."""
    try:
        from PIL import Image
    except ImportError:
        return
    im = Image.open(p).convert("RGB")
    q = im.quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    q.save(p, "PNG", optimize=True, dpi=(dpi, dpi))


def _roles(fig):
    r = {}
    for ax in fig.axes:
        for axis in (ax.xaxis, ax.yaxis):
            for t in axis.get_ticklabels() + axis.get_ticklabels(minor=True) + [axis.offsetText]:
                r[id(t)] = "tick"
            r[id(axis.label)] = "label"
        for t in (ax.title, ax._left_title, ax._right_title):
            r[id(t)] = "title"
        lg = ax.get_legend()
        for t in (lg.get_texts() + [lg.get_title()]) if lg else []:
            r[id(t)] = "legend"
    return r


def _num(a):
    out = []
    for v in np.ravel(np.asarray(a, dtype=object)):
        try:
            v = float(v)
            out.append(v if math.isfinite(v) else None)
        except (TypeError, ValueError):
            out.append(str(v))
    return out


def _series(fig):
    out = []
    for ax in fig.axes:
        f = getattr(ax, "_fs", {"lines": [], "bars": []})
        for n, ln in f["lines"]:
            out.append({"name": n, "kind": "line", "x": _num(ln.get_xdata()), "y": _num(ln.get_ydata()), "color": mpl.colors.to_hex(ln.get_color()), "linestyle": str(ln.get_linestyle()) if isinstance(ln.get_linestyle(), str) else "custom", "marker": str(ln.get_marker())})
        for n, b in f["bars"]:
            ho = getattr(b, "orientation", "vertical") == "horizontal"
            ti = ax.get_yticklabels() if ho else ax.get_xticklabels()
            out.append({"name": n, "kind": "bar", "x": [t.get_text() for t in ti], "y": _num([p.get_width() if ho else p.get_height() for p in b.patches])})
        for c in ax.collections:
            if type(c).__name__ == "PathCollection" and len(c.get_offsets()):
                o = np.asarray(c.get_offsets())
                out.append({"name": str(c.get_label()), "kind": "scatter", "x": _num(o[:, 0]), "y": _num(o[:, 1])})
    return out
