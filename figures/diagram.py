"""diagram: drawings for method figures (trees, page layouts, time lines, flows) in the look of figstyle. Units are inches at printed size,
the origin is the lower left corner, y grows upwards.

    import diagram as dg
    c = dg.Canvas("column", 1.8)
    a = c.box(0.1, 1.2, 0.9, 0.35, "query")
    b = c.box(1.6, 1.2, 0.9, 0.35, "root page", kind=0)
    c.arrow(a, b, "reads")
    c.save("figs/flow", alt="...")
"""
import matplotlib as mpl
import numpy as np
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Polygon, Rectangle

import figstyle as fs
from figstyle import AXIS, INK, SLOTS, SOFT, TINT, WHITE


class Box:
    """A placed shape: x, y (lower left), w, h; points on its border by name."""

    def __init__(self, x, y, w, h, text=None):
        self.x, self.y, self.w, self.h, self.text = x, y, w, h, text

    def at(self, side):
        x, y, w, h = self.x, self.y, self.w, self.h
        return {"left": (x, y + h / 2), "right": (x + w, y + h / 2), "top": (x + w / 2, y + h), "bottom": (x + w / 2, y), "center": (x + w / 2, y + h / 2)}[side]


class Canvas:
    def __init__(self, width="column", height=1.8):
        fs.use()
        w = {"column": fs.COLUMN, "page": fs.PAGE}.get(width, width)
        self.fig = fs.plt.figure(figsize=(w, height), layout="none")
        self.ax = self.fig.add_axes((0, 0, 1, 1))
        self.ax.set_xlim(0, w)
        self.ax.set_ylim(0, height)
        self.ax.axis("off")
        self.w, self.h = w, height

    # ---------------------------------------------------------------- shapes
    def box(self, x, y, w, h, text="", kind=None, round_=True, dashed=False, bold=False, size=8, color=None, ha="center", hatch=""):
        """kind: None grey, 0 our own part (blue), 1 to 4 the colours of the rivals."""
        edge = SLOTS[kind]["color"] if kind is not None else AXIS
        fill = color or (TINT[kind] if kind is not None else "#f6f6f6")
        st = f"round,pad=0,rounding_size={0.04 if round_ else 0}"
        self.ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=st if round_ else "square,pad=0", facecolor=fill, edgecolor=edge, linewidth=0.9, linestyle=(0, (3, 2)) if dashed else "-", hatch=hatch, zorder=2))
        t = None
        if text:
            tx = {"center": x + w / 2, "left": x + 0.05, "right": x + w - 0.05}[ha]
            t = self.ax.text(tx, y + h / 2, text, ha=ha, va="center" if "\n" in text else "center_baseline", fontsize=size, fontweight="bold" if bold else "normal", color=INK, linespacing=1.12, zorder=4)
        return Box(x, y, w, h, t)

    def text(self, x, y, s, ha="center", va="center", size=8, soft=False, bold=False, italic=False, rotation=0):
        if "\n" not in str(s):                              # letters such as g and p must not move the line
            va = {"center": "center_baseline", "bottom": "baseline"}.get(va, va)
        return self.ax.text(x, y, s, ha=ha, va=va, fontsize=size, color=SOFT if soft else INK, fontweight="bold" if bold else "normal", fontstyle="italic" if italic else "normal", linespacing=1.12, zorder=5, rotation=rotation)

    def arrow(self, a, b, text="", kind=None, dashed=False, sides=None, bend=0.0, tip=True, lw=1.0, gap=0.03, where=0.5, offset=(0, 0.07)):
        """From one box (or point) to another. sides: ("right", "left") chooses the borders; by default the nearest ones."""
        if isinstance(a, Box) and isinstance(b, Box) and sides is None:
            ca, cb = a.at("center"), b.at("center")
            dx, dy = cb[0] - ca[0], cb[1] - ca[1]
            sides = ("right", "left") if abs(dx) * 0.8 >= abs(dy) and dx > 0 else ("left", "right") if abs(dx) * 0.8 >= abs(dy) else ("top", "bottom") if dy > 0 else ("bottom", "top")
        p = a.at(sides[0] if sides else "center") if isinstance(a, Box) else a
        q = b.at(sides[1] if sides else "center") if isinstance(b, Box) else b
        col = SLOTS[kind]["color"] if kind is not None else SOFT
        self.ax.add_patch(FancyArrowPatch(p, q, arrowstyle="-|>,head_length=3.2,head_width=1.7" if tip else "-", connectionstyle=f"arc3,rad={bend}", color=col, linewidth=lw, linestyle=(0, (3, 2)) if dashed else "-",
                                          shrinkA=gap * 72, shrinkB=gap * 72, zorder=3, joinstyle="miter"))
        if text:
            self.text(p[0] + where * (q[0] - p[0]) + offset[0], p[1] + where * (q[1] - p[1]) + offset[1], text, size=8)

    def route(self, points, text="", kind=None, dashed=False, lw=1.0, radius=0.07, at=None):
        """An arrow along straight pieces with rounded corners, for ways around other boxes. points: [(x, y), ...]; at: place of the text."""
        from matplotlib.path import Path
        P = [np.asarray(p, float) for p in points]
        v, c = [P[0]], [Path.MOVETO]
        for a, b, d in zip(P, P[1:], P[2:]):
            r = min(radius, np.linalg.norm(b - a) / 2, np.linalg.norm(d - b) / 2)
            v += [b + (a - b) / np.linalg.norm(a - b) * r, b, b + (d - b) / np.linalg.norm(d - b) * r]
            c += [Path.LINETO, Path.CURVE3, Path.CURVE3]
        v.append(P[-1])
        c.append(Path.LINETO)
        col = SLOTS[kind]["color"] if kind is not None else SOFT
        self.ax.add_patch(FancyArrowPatch(path=Path(v, c), arrowstyle="-|>,head_length=3.2,head_width=1.7", color=col, linewidth=lw, linestyle=(0, (3, 2)) if dashed else "-", shrinkA=0, shrinkB=0, zorder=3))
        if text:
            q = at or ((P[0] + P[-1]) / 2)
            self.text(q[0], q[1], text, size=8)

    def cells(self, x, y, widths, h, texts, kinds=None, size=8, heads=None, unit=None, hatch=None):
        """A row of touching cells: the layout of a page or of an index entry. widths in inches; heads stand above, unit below each cell."""
        out = []
        for i, (w, t) in enumerate(zip(widths, texts)):
            k = kinds[i] if kinds else None
            col = SLOTS[k]["color"] if k is not None else AXIS
            self.ax.add_patch(Rectangle((x, y), w, h, facecolor=TINT[k], edgecolor=col if False else "#777777", linewidth=0.7, hatch=hatch[i] if hatch else "", zorder=2))
            if t:
                self.ax.text(x + w / 2, y + h / 2, t, ha="center", va="center" if "\n" in t else "center_baseline", fontsize=size, zorder=4, linespacing=1.05,
                             bbox=dict(facecolor=TINT[k], edgecolor="none", pad=0.8) if hatch and hatch[i] else None)
            if heads and heads[i]:
                self.text(x + w / 2, y + h + 0.07, heads[i], size=8, soft=True)
            if unit and unit[i]:
                self.text(x + w / 2, y - 0.08, unit[i], size=8, soft=True)
            out.append(Box(x, y, w, h))
            x += w
        return out

    def brace(self, x0, x1, y, text="", below=True, size=8):
        """A flat bracket over or under a range, with its name."""
        d = -0.05 if below else 0.05
        self.ax.plot([x0, x0, x1, x1], [y, y + d, y + d, y], color=SOFT, lw=0.8, solid_joinstyle="miter", zorder=3)
        if text:
            self.text((x0 + x1) / 2, y + 2.6 * d, text, size=size, va="top" if below else "bottom")

    def tree(self, spec, x0, x1, y_top, dy, w, h, size=8, line=0.9):
        """spec: (text, kind, [children]) nested. Children share the width of their parent in proportion to their leaves. Returns {text: Box}."""
        out = {}

        def leaves(n):
            return sum(leaves(c) for c in n[2]) if len(n) > 2 and n[2] else 1

        def rec(n, a, b, lv):
            cx = (a + b) / 2
            bw = min(w, (b - a) * 0.94)
            q = self.box(cx - bw / 2, y_top - lv * dy - h, bw, h, n[0], kind=n[1], size=size)
            out[n[0]] = q
            if len(n) > 2 and n[2]:
                tot, p = leaves(n), a
                for c in n[2]:
                    e = p + (b - a) * leaves(c) / tot
                    r = rec(c, p, e, lv + 1)
                    self.ax.plot([q.at("bottom")[0], r.at("top")[0]], [q.at("bottom")[1], r.at("top")[1]], color=SLOTS[c[1]]["color"] if c[1] == 0 and n[1] == 0 else AXIS, lw=line * (1.7 if c[1] == 0 and n[1] == 0 else 1), zorder=1)
                    p = e
            return q
        rec(spec, x0, x1, 0)
        return out

    def timeline(self, rows, t0, t1, x0, x1, y_top, dy, ticks=(), tick_names=None, height=0.2, axis_name="", label_x=None):
        """Rows of (name, [(start, end, text, kind)], [(time, text, kind)]): bars are windows, points are events. end=None runs to the right edge
        (still true) and ends in an arrow. Returns a function that turns a time into an x position."""
        X = lambda t: x0 + (t - t0) / (t1 - t0) * (x1 - x0)   # noqa: E731
        y = y_top
        for name, spans, events in rows:
            self.text(label_x if label_x is not None else x0 - 0.08, y, name, ha="right")
            self.ax.plot([x0, x1], [y, y], color="#dcdcdc", lw=0.6, zorder=0)
            for a, b, text, kind in spans:
                e = X(b) if b is not None else x1
                col = SLOTS[kind]["color"] if kind is not None else AXIS
                if b is None:
                    self.ax.add_patch(Polygon([(X(a), y - height / 2), (e - 0.09, y - height / 2), (e, y), (e - 0.09, y + height / 2), (X(a), y + height / 2)], closed=True, facecolor=TINT[kind], edgecolor=col, lw=0.9, zorder=2))
                else:
                    self.ax.add_patch(Rectangle((X(a), y - height / 2), e - X(a), height, facecolor=TINT[kind], edgecolor=col, lw=0.9, zorder=2, hatch="" if kind != 1 else "////"))
                if text:
                    self.ax.text((X(a) + e) / 2, y, text, ha="center", va="center_baseline", fontsize=8, zorder=7, bbox=dict(facecolor=TINT[kind], edgecolor="none", pad=0.8))
            for t, text, kind in events:
                s = SLOTS[kind] if kind is not None else fs.CONTEXT
                self.ax.plot([X(t)], [y], marker=s["marker"], ms=5, color=s["color"], mec=WHITE if s["marker"] != "x" else s["color"], mew=0.6, zorder=6)
                if text:
                    self.text(X(t), y + height / 2 + 0.07, text, size=8)
            y -= dy
        ya = y + dy - height / 2 - 0.12
        self.ax.annotate("", (x1 + 0.05, ya), (x0, ya), arrowprops=dict(arrowstyle="-|>,head_length=0.28,head_width=0.13", color=SOFT, lw=0.8, shrinkA=0, shrinkB=0))
        for k, t in enumerate(ticks):
            self.ax.plot([X(t)] * 2, [ya, ya - 0.04], color=SOFT, lw=0.8)
            self.text(X(t), ya - 0.11, str(tick_names[k] if tick_names else t), size=8, soft=True)
        if axis_name:
            self.text(x1 + 0.05, ya + 0.07, axis_name, size=8, soft=True, ha="right", va="bottom")
        return X

    def moment(self, x, y0, y1, text="", kind=None):
        """Dashed vertical line through a drawing, for example 'question asked in July'."""
        col = SLOTS[kind]["color"] if kind is not None else INK
        self.ax.plot([x, x], [y0, y1], color=col, lw=1.0, ls=(0, (3, 2)), zorder=5)
        if text:
            self.text(x, y1 + 0.03, text, va="bottom", size=8)

    def demo_mark(self):
        self.ax.text(self.w - 0.03, 0.03, "DEMO, invented", ha="right", va="bottom", fontsize=8, color="#952300", zorder=20)

    def save(self, stem, data=None, alt="", label=None, strict=True, source=None, status=None):
        return fs.save(self.fig, stem, data=data if data is not None else {"drawing": "no measured data"}, alt=alt, label=label, strict=strict, source=source, status=status)


def linear(*a):
    return np.linspace(*a)


assert mpl                                                  # imported for users who set rcParams through this module
