#!/usr/bin/env python3
"""Render the Icon layer of Modelica classes as SVG, from modelica-json output (format `json`).

A class's icon is drawn the way a Modelica tool draws it:
  * the graphics of its base classes (extends, recursively; skipped for IconMap(primitivesVisible=false)),
  * its own Icon graphics,
  * the icons of its public connector components, placed by their iconTransformation (or transformation),
with %name replaced by the class name and %<parameter> by the parameter's value where it is a literal.
Primitives: Line (arrows, Bezier smoothing), Polygon, Rectangle (radius, cylinder/sphere gradients),
Ellipse (arcs), Text (fitted into its extent), Bitmap (library resources, embedded images).

Used as a module by json2hugo.py; on its own:
  icons.py --json DIR [--json DIR ...] --missing           print referenced MSL classes not in the JSON
  icons.py --json DIR [...] --missing --msl MSLDIR          print instead the MSL files that define them
  icons.py --json DIR [--json DIR ...] --render CLASS      print the SVG of one class
Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
from pathlib import Path

# ---------------------------------------------------------------- index of classes

def _mods(annotation):
    out = {}
    for a in annotation or []:
        em = (a.get("element_modification_or_replaceable") or {}).get("element_modification") or {}
        if "name" in em:
            out[em["name"]] = em
        else:
            for k, v in em.items():           # Placement / IconMap etc. come as {key: value}
                out[k] = v
    return out


def _icon(annotation):
    """(coordinate extent, graphics list) of an Icon annotation, or (None, None)."""
    ic = _mods(annotation).get("Icon")
    if not ic:
        return None, None
    ext, graphics = None, []
    for cm in (ic.get("modification") or {}).get("class_modification", []):
        em = (cm.get("element_modification_or_replaceable") or {}).get("element_modification") or {}
        if "coordinateSystem" in em:
            e = em["coordinateSystem"].get("extent")
            if isinstance(e, list) and len(e) == 2:
                ext = ((e[0]["x"], e[0]["y"]), (e[1]["x"], e[1]["y"]))
        if "graphics" in em and isinstance(em["graphics"], list):
            graphics = em["graphics"]
    return ext, graphics


def _value(mod):
    expr = ((mod or {}).get("expression") or {}).get("simple_expression")
    return expr if isinstance(expr, str) else None


EXPR = object()   # marks a binding to an expression that is not a plain literal
LITERAL = re.compile(r'^(?:[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|true|false|"(?:[^"\\]|\\.)*")$')


def _binding(mod):
    """None (no binding), the literal text, or EXPR."""
    m = mod or {}
    if not m.get("equal") or "expression" not in m:
        return None
    v = _value(m)
    return v.strip() if isinstance(v, str) and LITERAL.match(v.strip()) else EXPR


class C:
    __slots__ = ("full", "kind", "extent", "graphics", "extends", "components", "imports", "has_icon")

    def __init__(self, full, kind):
        self.full, self.kind = full, kind
        self.extent, self.graphics, self.has_icon = None, [], False
        self.extends = []      # (name, primitivesVisible, {modified name: binding})
        self.components = []   # dict(name, type, placement, condition, protected, value)
        self.imports = {}      # alias -> full name


class Index:
    def __init__(self, json_dirs):
        self.classes: dict[str, C] = {}
        for d in json_dirs:
            for f in sorted(Path(d).rglob("*.json")):
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                within = data.get("within") or ""
                for cd in data.get("stored_class_definitions", []) or []:
                    self._add(cd, within)

    def _add(self, cd, within):
        kind = cd.get("class_prefixes", "")
        spec = cd.get("class_specifier", {})
        if "long_class_specifier" in spec:
            ls = spec["long_class_specifier"]
            full = f"{within}.{ls.get('identifier')}" if within else ls.get("identifier")
            c = C(full, kind)
            comp = ls.get("composition", {}) or {}
            ext, gr = _icon(comp.get("annotation"))
            if ext is not None or gr:
                c.extent, c.graphics, c.has_icon = ext, gr or [], True
            lists = [(comp.get("element_list"), False)]
            for sec in comp.get("element_sections", []) or []:
                if "protected_element_list" in sec:
                    lists.append((sec["protected_element_list"], True))
                if "public_element_list" in sec:
                    lists.append((sec["public_element_list"], False))
            for el, prot in lists:
                for e in el or []:
                    if "class_definition" in e:
                        self._add(e["class_definition"], full)
                    elif "extends_clause" in e:
                        ec = e["extends_clause"]
                        im = _mods(ec.get("annotation")).get("IconMap") or {}
                        visible = str(im.get("primitivesVisible", "true")).lower() != "false"
                        mods = {}
                        for cm in ec.get("class_modification") or []:
                            em = (cm.get("element_modification_or_replaceable") or {}).get("element_modification") or {}
                            if em.get("name"):
                                b = _binding(em.get("modification"))
                                if b is not None:
                                    mods[em["name"]] = b
                        c.extends.append((ec.get("name", ""), visible, mods))
                    elif "import_clause" in e:
                        ic = e["import_clause"]
                        name = ic.get("name", "")
                        alias = ic.get("identifier") or name.rsplit(".", 1)[-1]
                        if name:
                            c.imports[alias] = name
                    elif "component_clause" in e:
                        cc = e["component_clause"]
                        for comp_ in cc.get("component_list", []):
                            decl = comp_.get("declaration", {})
                            ann = _mods((comp_.get("description") or {}).get("annotation"))
                            c.components.append({
                                "name": decl.get("identifier", ""),
                                "type": cc.get("type_specifier", ""),
                                "prefix": cc.get("type_prefix") or "",
                                "placement": ann.get("Placement"),
                                "condition": _value(comp_.get("condition_attribute") and
                                                    {"expression": comp_["condition_attribute"].get("expression", {})}),
                                "protected": prot,
                                "value": _binding(decl.get("modification")),
                            })
        else:
            ss = spec.get("short_class_specifier", {})
            full = f"{within}.{ss.get('identifier')}" if within else ss.get("identifier")
            c = C(full, kind)
            value = ss.get("value", {}) or {}
            d = value.get("description", {}) or {}
            ext, gr = _icon(d.get("annotation"))
            if ext is not None or gr:
                c.extent, c.graphics, c.has_icon = ext, gr or [], True
            base = value.get("name")
            if base and base not in ("Real", "Integer", "Boolean", "String"):
                c.extends.append((base, True, {}))
        self.classes[full] = c

    def resolve(self, name, scope):
        """Full name of a class referred to as `name` inside class `scope`."""
        if not name:
            return None
        head, _, rest = name.partition(".")
        s = scope
        while s:
            c = self.classes.get(s)
            if c and head in c.imports:
                full = c.imports[head] + ("." + rest if rest else "")
                return full
            cand = f"{s}.{name}"
            if cand in self.classes:
                return cand
            s = s.rpartition(".")[0]
        return name

    def missing(self, prefix="Modelica"):
        """Referenced classes (base classes, connector component types) that are not in the index."""
        out = set()
        for c in list(self.classes.values()):
            refs = [e[0] for e in c.extends] + [x["type"] for x in c.components
                                                 if not x["protected"] and x["placement"]]
            for r in refs:
                full = self.resolve(r, c.full)
                if full and full.startswith(prefix + ".") and full not in self.classes:
                    out.add(full)
        return sorted(out)


# ---------------------------------------------------------------- geometry

def mat_mul(a, b):
    return (a[0]*b[0] + a[2]*b[1], a[1]*b[0] + a[3]*b[1],
            a[0]*b[2] + a[2]*b[3], a[1]*b[2] + a[3]*b[3],
            a[0]*b[4] + a[2]*b[5] + a[4], a[1]*b[4] + a[3]*b[5] + a[5])


def apply(m, p):
    return (m[0]*p[0] + m[2]*p[1] + m[4], m[1]*p[0] + m[3]*p[1] + m[5])


def rot(deg):
    r = math.radians(deg)
    return (math.cos(r), math.sin(r), -math.sin(r), math.cos(r), 0, 0)


def trans(x, y):
    return (1, 0, 0, 1, x, y)


IDENT = (1, 0, 0, 1, 0, 0)


def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _pt(p):
    return (_num(p.get("x")), _num(p.get("y"))) if isinstance(p, dict) else (0.0, 0.0)


def placement_matrix(pl, comp_extent):
    """Matrix from a component's icon coordinates to the enclosing class's coordinates."""
    t = (pl or {}).get("iconTransformation") or (pl or {}).get("transformation")
    if not t or not isinstance(t.get("extent"), list) or len(t["extent"]) != 2:
        return None
    (x1, y1), (x2, y2) = _pt(t["extent"][0]), _pt(t["extent"][1])
    (cx1, cy1), (cx2, cy2) = comp_extent or ((-100, -100), (100, 100))
    sx = (x2 - x1) / ((cx2 - cx1) or 1)
    sy = (y2 - y1) / ((cy2 - cy1) or 1)
    m = (sx, 0, 0, sy, x1 - cx1*sx, y1 - cy1*sy)
    o = _pt(t["origin"]) if isinstance(t.get("origin"), dict) else (0.0, 0.0)
    m = mat_mul(rot(_num(t.get("rotation"))), m)
    return mat_mul(trans(*o), m)


# ---------------------------------------------------------------- rendering

def _color(c, default):
    if isinstance(c, dict) and all(k in c for k in "rgb"):
        return "rgb({},{},{})".format(int(_num(c["r"])), int(_num(c["g"])), int(_num(c["b"])))
    return default


def _enum(v, default):
    return v.rsplit(".", 1)[-1] if isinstance(v, str) else default


class Renderer:
    def __init__(self, index: Index, resolve_url=None):
        self.ix = index
        self.resolve_url = resolve_url or (lambda u: None)

    def svg(self, full, size=None):
        c = self.ix.classes.get(full)
        if not c:
            return None
        self.out, self.defs, self.pts, self.nid = [], [], [], 0
        self.root_name = full.rsplit(".", 1)[-1]
        ext = self._extent(full) or ((-100, -100), (100, 100))
        self.minw = 0.007 * max(abs(ext[1][0] - ext[0][0]), abs(ext[1][1] - ext[0][1]))
        flip = (1, 0, 0, -1, 0, 0)
        self._draw(full, flip, params={}, depth=0)
        if not self.out:
            return None
        xs = [p[0] for p in self.pts] + [ext[0][0], ext[1][0]]
        ys = [p[1] for p in self.pts] + [-ext[0][1], -ext[1][1]]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        pad = 0.03 * max(x1 - x0, y1 - y0)
        vb = f"{x0-pad:.1f} {y0-pad:.1f} {x1-x0+2*pad:.1f} {y1-y0+2*pad:.1f}"
        dim = f' width="{size}" height="{size}"' if size else ""
        defs = f"<defs>{''.join(self.defs)}</defs>" if self.defs else ""
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}"{dim} '
                f'font-family="Arial,Helvetica,sans-serif">{defs}{"".join(self.out)}</svg>')

    def _extent(self, full, seen=None):
        seen = seen or set()
        c = self.ix.classes.get(full)
        if not c or full in seen:
            return None
        seen.add(full)
        if c.extent:
            return c.extent
        for n, *_ in c.extends:
            e = self._extent(self.ix.resolve(n, full), seen)
            if e:
                return e
        return None

    def _params(self, full, seen=None):
        """{variable: text shown for %variable}: a literal value as is, the name of an unbound
        parameter or variable, nothing for a variable bound to an expression or a connector."""
        seen = seen or set()
        c = self.ix.classes.get(full)
        if not c or full in seen:
            return {}
        seen.add(full)
        out = {}
        for n, _, mods in c.extends:
            out.update(self._params(self.ix.resolve(n, full), seen))
            for k, b in mods.items():
                out[k] = "" if b is EXPR else b
        for x in c.components:
            b = x["value"]
            if b is EXPR:
                out[x["name"]] = ""
            elif b is not None:
                out[x["name"]] = b
            else:
                tc = self.ix.classes.get(self.ix.resolve(x["type"], full))
                out[x["name"]] = "" if tc and "connector" in tc.kind else x["name"]
        return out

    def _draw(self, full, m, params, depth, primitives=True):
        c = self.ix.classes.get(full)
        if not c or depth > 12:
            return
        if depth == 0:
            params = self._params(full)
        for n, visible, _ in c.extends:
            self._draw(self.ix.resolve(n, full), m, params, depth + 1, primitives and visible)
        if primitives:
            for g in c.graphics:
                if isinstance(g, dict):
                    self._graphic(g, m, params)
        for x in c.components:
            if x["protected"] or not x["placement"]:
                continue
            if x["condition"] is not None:
                cond = x["condition"].strip()
                val = params.get(cond, cond)
                if str(val).strip().lower() == "false":
                    continue
            tfull = self.ix.resolve(x["type"], full)
            tc = self.ix.classes.get(tfull)
            if not tc or "connector" not in tc.kind:
                continue
            pm = placement_matrix(x["placement"], self._extent(tfull))
            if pm:
                self._draw(tfull, mat_mul(m, pm), {}, depth + 1)

    # -- primitives
    def _style(self, a, lm, line_default="rgb(0,0,0)", fill=True):
        pattern = _enum(a.get("pattern"), "Solid")
        stroke = "none" if pattern == "None" else _color(a.get("lineColor", a.get("color")), line_default)
        th = _num(a.get("thickness", a.get("lineThickness")), 0.25)
        w = max(th * math.sqrt(abs(lm[0] * lm[3] - lm[1] * lm[2])), self.minw)
        unit = {"Dash": (4, 2), "Dot": (1, 2), "DashDot": (4, 2, 1, 2), "DashDotDot": (4, 2, 1, 2, 1, 2)}.get(pattern)
        s = f'stroke="{stroke}" stroke-width="{w:.2f}" stroke-linejoin="round"'
        if unit:
            s += ' stroke-dasharray="' + " ".join(f"{u * w * 1.5:.2f}" for u in unit) + '"'
        if fill:
            s += f' fill="{self._fill(a)}"'
        return s

    def _fill(self, a):
        fp = _enum(a.get("fillPattern"), "None")
        if fp == "None":
            return "none"
        fc = _color(a.get("fillColor"), "rgb(0,0,0)")
        lc = _color(a.get("lineColor"), "rgb(0,0,0)")
        if fp in ("HorizontalCylinder", "VerticalCylinder", "Sphere"):
            self.nid += 1
            gid = f"g{self.nid}"
            stops = f'<stop offset="0" stop-color="{lc}"/><stop offset="0.5" stop-color="{fc}"/><stop offset="1" stop-color="{lc}"/>'
            if fp == "Sphere":
                self.defs.append(f'<radialGradient id="{gid}"><stop offset="0" stop-color="{fc}"/>'
                                 f'<stop offset="1" stop-color="{lc}"/></radialGradient>')
            else:
                xy = 'x1="0" y1="0" x2="0" y2="1"' if fp == "HorizontalCylinder" else 'x1="0" y1="0" x2="1" y2="0"'
                self.defs.append(f'<linearGradient id="{gid}" {xy}>{stops}</linearGradient>')
            return f"url(#{gid})"
        return fc

    def _local(self, a, m):
        o = _pt(a["origin"]) if isinstance(a.get("origin"), dict) else (0.0, 0.0)
        return mat_mul(m, mat_mul(trans(*o), rot(_num(a.get("rotation")))))

    def _path(self, pts, closed, smooth):
        self.pts.extend(pts)
        f = lambda p: f"{p[0]:.2f},{p[1]:.2f}"
        if smooth and len(pts) > 2:
            if closed:
                mids = [((pts[i][0]+pts[(i+1) % len(pts)][0])/2, (pts[i][1]+pts[(i+1) % len(pts)][1])/2)
                        for i in range(len(pts))]
                d = f"M{f(mids[-1])}" + "".join(f" Q{f(pts[i])} {f(mids[i])}" for i in range(len(pts))) + " Z"
            else:
                mids = [((pts[i][0]+pts[i+1][0])/2, (pts[i][1]+pts[i+1][1])/2) for i in range(len(pts)-1)]
                d = f"M{f(pts[0])} L{f(mids[0])}" + "".join(
                    f" Q{f(pts[i])} {f(mids[i])}" for i in range(1, len(pts)-1)) + f" L{f(pts[-1])}"
            return d
        return "M" + " L".join(f(p) for p in pts) + (" Z" if closed else "")

    def _marker(self, kind, color, size):
        self.nid += 1
        mid = f"a{self.nid}"
        fill = color if kind == "Filled" else "none"
        pts = "0,0 10,5 0,10" if kind != "Half" else "0,0 10,5 0,5"
        self.defs.append(f'<marker id="{mid}" viewBox="0 0 10 10" refX="10" refY="5" markerUnits="userSpaceOnUse" '
                         f'markerWidth="{size*2:.1f}" markerHeight="{size*2:.1f}" orient="auto-start-reverse">'
                         f'<polyline points="{pts}" fill="{fill}" stroke="{color}"/></marker>')
        return f"url(#{mid})"

    def _graphic(self, g, m, params):
        name, a = g.get("name"), g.get("attribute") or {}
        if str(a.get("visible", "true")).strip().lower() == "false":
            return
        lm = self._local(a, m)
        if name == "Line":
            pts = [apply(lm, _pt(p)) for p in a.get("points") or [] if isinstance(p, dict)]
            if len(pts) < 2:
                return
            d = self._path(pts, False, _enum(a.get("smooth"), "None") == "Bezier")
            style = self._style({**a, "lineColor": a.get("color")}, lm, fill=False)
            extra = ""
            arrows = a.get("arrow")
            if isinstance(arrows, list) and len(arrows) == 2:
                color = _color(a.get("color"), "rgb(0,0,0)")
                size = _num(a.get("arrowSize"), 3) * abs(lm[0] or lm[2] or 1)
                for end, which in ((arrows[0], "marker-start"), (arrows[1], "marker-end")):
                    kind = _enum(end, "None")
                    if kind != "None":
                        extra += f' {which}="{self._marker(kind, color, size)}"'
            self.out.append(f'<path d="{d}" fill="none" {style}{extra}/>')
        elif name == "Polygon":
            pts = [apply(lm, _pt(p)) for p in a.get("points") or [] if isinstance(p, dict)]
            if len(pts) < 2:
                return
            d = self._path(pts, True, _enum(a.get("smooth"), "None") == "Bezier")
            self.out.append(f'<path d="{d}" {self._style(a, lm)}/>')
        elif name in ("Rectangle", "Ellipse", "Text", "Bitmap"):
            e = a.get("extent")
            if not (isinstance(e, list) and len(e) == 2):
                return
            p1, p2 = _pt(e[0]), _pt(e[1])
            if name == "Rectangle":
                corners = [apply(lm, p) for p in ((p1[0], p1[1]), (p2[0], p1[1]), (p2[0], p2[1]), (p1[0], p2[1]))]
                r = _num(a.get("radius"), 0) * math.hypot(lm[0], lm[1])
                xs, ys = [p[0] for p in corners], [p[1] for p in corners]
                self.pts.extend(corners)
                border = _enum(a.get("borderPattern"), "None")
                if border in ("Raised", "Sunken", "Engraved"):
                    a = {**a, "lineThickness": 0}
                if r > 0 and abs(lm[1]) < 1e-9 and abs(lm[2]) < 1e-9:
                    self.out.append(f'<rect x="{min(xs):.2f}" y="{min(ys):.2f}" width="{max(xs)-min(xs):.2f}" '
                                    f'height="{max(ys)-min(ys):.2f}" rx="{r:.2f}" {self._style(a, lm)}/>')
                else:
                    self.out.append(f'<path d="{self._path(corners, True, False)}" {self._style(a, lm)}/>')
                if border in ("Raised", "Sunken", "Engraved"):
                    self._bevel(min(xs), min(ys), max(xs), max(ys), border)
            elif name == "Ellipse":
                c0 = ((p1[0]+p2[0])/2, (p1[1]+p2[1])/2)
                rx, ry = abs(p2[0]-p1[0])/2, abs(p2[1]-p1[1])/2
                a0, a1 = _num(a.get("startAngle"), 0), _num(a.get("endAngle"), 360)
                n = max(8, int(abs(a1 - a0) / 6))
                pts = [apply(lm, (c0[0] + rx*math.cos(math.radians(a0 + (a1-a0)*k/n)),
                                  c0[1] + ry*math.sin(math.radians(a0 + (a1-a0)*k/n)))) for k in range(n + 1)]
                full = abs(a1 - a0) >= 360
                closure = _enum(a.get("closure"), "Chord" if full else "Radial")
                if not full and closure == "Radial":
                    pts = [apply(lm, c0)] + pts
                d = self._path(pts, full or closure != "None", False)
                self.out.append(f'<path d="{d}" {self._style(a, lm)}/>')
            elif name == "Text":
                self._text(a, lm, p1, p2, params)
            else:
                self._bitmap(a, lm, p1, p2)

    def _bevel(self, x0, y0, x1, y1, border):
        w = 1.6 * self.minw
        light, dark = "rgb(255,255,255)", "rgb(113,111,100)"
        if border == "Sunken":
            light, dark = dark, light
        i = w
        self.out.append(f'<path d="M{x0+i:.2f},{y1-i:.2f} L{x0+i:.2f},{y0+i:.2f} L{x1-i:.2f},{y0+i:.2f}" fill="none" stroke="{light}" stroke-width="{w:.2f}"/>')
        self.out.append(f'<path d="M{x1-i:.2f},{y0+i:.2f} L{x1-i:.2f},{y1-i:.2f} L{x0+i:.2f},{y1-i:.2f}" fill="none" stroke="{dark}" stroke-width="{w:.2f}"/>')

    def _text(self, a, lm, p1, p2, params):
        raw = a.get("textString", a.get("string", ""))
        if not isinstance(raw, str):
            return
        s = raw.strip()
        if not (len(s) >= 2 and s.startswith('"') and s.endswith('"') and '"' not in s[1:-1].replace('\\"', '')):
            return
        s = s[1:-1].replace('\\"', '"')
        def sub(mm):
            key = mm.group(1)
            if key == "name":
                return self.root_name
            if key == "class":
                return self.root_name
            v = params.get(key)
            if v is None:
                return key
            v = v.strip()
            if v in ("true", "false"):
                return v
            return v[1:-1] if v.startswith('"') and v.endswith('"') else v
        s = re.sub(r"%\{?(\w+)\}?", sub, s).replace("%%", "%")
        if not s:
            return
        corners = [apply(lm, p) for p in (p1, (p2[0], p1[1]), p2, (p1[0], p2[1]))]
        self.pts.extend(corners)
        cx = sum(p[0] for p in corners) / 4
        cy = sum(p[1] for p in corners) / 4
        w = math.hypot(corners[1][0]-corners[0][0], corners[1][1]-corners[0][1])
        h = math.hypot(corners[3][0]-corners[0][0], corners[3][1]-corners[0][1])
        ang = math.degrees(math.atan2(corners[1][1]-corners[0][1], corners[1][0]-corners[0][0]))
        if p2[0] < p1[0]:
            ang += 180
        if 90 < (ang % 360) < 270:          # keep text upright, as tools do
            ang -= 180
        fs = _num(a.get("fontSize"), 0)
        size = h * 0.85
        if fs > 0:
            size = min(size, fs * 1.4 * math.hypot(lm[0], lm[1]) / 2.83 * 2)
        size = min(size, w / max(1, 0.56 * len(s)))
        align = _enum(a.get("horizontalAlignment"), "Center")
        anchor, x = {"Left": ("start", cx - w/2), "Right": ("end", cx + w/2)}.get(align, ("middle", cx))
        color = _color(a.get("textColor"), None) or _color(a.get("lineColor"), "rgb(0,0,0)")
        style = ""
        ts = a.get("textStyle")
        if isinstance(ts, str) and "Bold" in ts:
            style += ' font-weight="bold"'
        if isinstance(ts, str) and "Italic" in ts:
            style += ' font-style="italic"'
        tr = f' transform="rotate({ang:.1f} {cx:.2f} {cy:.2f})"' if abs(ang) > 0.5 else ""
        self.out.append(f'<text x="{x:.2f}" y="{cy:.2f}" font-size="{size:.2f}" text-anchor="{anchor}" '
                        f'dominant-baseline="central" fill="{color}"{style}{tr}>{html.escape(s)}</text>')

    def _bitmap(self, a, lm, p1, p2):
        src = a.get("imageSource")
        href = None
        if isinstance(src, str) and src.strip('"'):
            href = "data:image/png;base64," + src.strip('"')
        else:
            fn = a.get("fileName")
            if isinstance(fn, str) and fn.strip('"').startswith("modelica://"):
                href = self.resolve_url(fn.strip('"')[len("modelica://"):])
        if not href:
            return
        corners = [apply(lm, p) for p in (p1, p2)]
        self.pts.extend(corners)
        x0, x1 = sorted(p[0] for p in corners)
        y0, y1 = sorted(p[1] for p in corners)
        self.out.append(f'<image href="{html.escape(href)}" x="{x0:.2f}" y="{y0:.2f}" width="{x1-x0:.2f}" '
                        f'height="{y1-y0:.2f}" preserveAspectRatio="xMidYMid meet"/>')


def defining_file(full, msl: Path):
    """The file of the MSL checkout that defines class `full` (the deepest existing one)."""
    parts = full.split(".")
    for k in range(len(parts), 0, -1):
        base = msl.joinpath(*parts[:k])
        for f in (base.with_suffix(".mo"), base / "package.mo"):
            if f.is_file():
                return f
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="append", required=True, type=Path)
    ap.add_argument("--missing", action="store_true")
    ap.add_argument("--render")
    ap.add_argument("--msl", type=Path, help="folder holding the MSL's Modelica/ (with --missing)")
    a = ap.parse_args()
    ix = Index(a.json)
    if a.missing:
        miss = ix.missing()
        if a.msl:
            miss = sorted({str(f) for f in (defining_file(m, a.msl) for m in miss) if f})
        print("\n".join(miss))
    if a.render:
        print(Renderer(ix).svg(a.render) or "")


if __name__ == "__main__":
    main()
