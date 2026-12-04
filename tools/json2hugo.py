#!/usr/bin/env python3
"""Turn modelica-json output (format `json`) of a Modelica library into Hugo documentation pages.

  json2hugo.py --json .cache/docs-json/json --library library --site . --repo MBILLC/Requirements --ref v0.21.0

For every class of the library one page is written under content/docs/: packages (classes with
nested classes) as section pages (_index.html), the others as leaf pages. The page body is the
class's Documentation info (and revisions); the front matter carries the class's description
string, kind, extends clauses and components (name, type, prefixes, description), which the
layouts in layouts/docs/ render as tables. Links modelica://Lib.A.B become site links,
modelica://Lib/Resources/... links to copies of the files under static/docs-resources/, and
modelica://Modelica.X links to the MSL 4.1.0 documentation at doc.modelica.org.

Order: package.order of each directory package in the library checkout, then source order.
Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script's folder out
import icons  # noqa: E402  (tools/icons.py)

MSL_DOC = "https://doc.modelica.org/Modelica%204.1.0/Resources/helpDymola/"


def modelica_string(expr: str) -> str:
    """Value of a Modelica string expression as modelica-json gives it ("..." [+ "..."])."""
    parts = re.findall(r'"((?:\\.|[^"\\])*)"', expr, re.S)
    return "".join(re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), p)
                   for p in parts)


def mods(annotation) -> dict:
    """name -> element_modification for a list of element_modification_or_replaceable."""
    out = {}
    for a in annotation or []:
        em = (a.get("element_modification_or_replaceable") or {}).get("element_modification")
        if em:
            out[em.get("name")] = em
    return out


def documentation(annotation) -> tuple[str, str]:
    doc = mods(annotation).get("Documentation")
    if not doc:
        return "", ""
    inner = mods((doc.get("modification") or {}).get("class_modification"))
    def val(name):
        em = inner.get(name)
        if not em:
            return ""
        expr = ((em.get("modification") or {}).get("expression") or {}).get("simple_expression", "")
        return modelica_string(expr) if isinstance(expr, str) else ""
    return val("info"), val("revisions")


class Cls:
    def __init__(self, name, full, kind, description, info, revisions, file):
        self.name, self.full, self.kind = name, full, kind
        self.description, self.info, self.revisions, self.file = description, info, revisions, file
        self.children: list[Cls] = []
        self.extends: list[str] = []
        self.components: list[dict] = []
        self.short_of = ""


def component_rows(element_list, protected):
    rows = []
    for e in element_list or []:
        cc = e.get("component_clause")
        if not cc:
            continue
        prefix = " ".join(x for x in (("inner" if e.get("inner") else ""), ("outer" if e.get("outer") else ""),
                                      cc.get("type_prefix") or "") if x)
        for c in cc.get("component_list", []):
            decl = c.get("declaration", {})
            dims = decl.get("array_subscripts")
            rows.append({
                "name": decl.get("identifier", ""),
                "type": cc.get("type_specifier", ""),
                "prefix": prefix,
                "array": bool(dims) or bool(cc.get("array_subscripts")),
                "description": (c.get("description") or {}).get("description_string", ""),
                "protected": protected,
            })
    return rows


def build(cd: dict, within: str, file: str) -> Cls:
    kind = cd.get("class_prefixes", "")
    spec = cd.get("class_specifier", {})
    if "long_class_specifier" in spec:
        ls = spec["long_class_specifier"]
        name = ls.get("identifier", "")
        full = f"{within}.{name}" if within else name
        comp = ls.get("composition", {})
        info, rev = documentation(comp.get("annotation"))
        c = Cls(name, full, kind, ls.get("description_string", ""), info, rev, file)
        lists = [(comp.get("element_list"), False)]
        for sec in comp.get("element_sections", []) or []:
            if "protected_element_list" in sec:
                lists.append((sec["protected_element_list"], True))
            if "public_element_list" in sec:
                lists.append((sec["public_element_list"], False))
        for el, prot in lists:
            for e in el or []:
                if "class_definition" in e and not prot:
                    c.children.append(build(e["class_definition"], full, file))
                elif "extends_clause" in e:
                    c.extends.append(e["extends_clause"].get("name", ""))
            c.components += component_rows(el, prot)
        return c
    ss = spec.get("short_class_specifier", {})
    name = ss.get("identifier", "")
    full = f"{within}.{name}" if within else name
    value = ss.get("value", {}) or {}
    d = value.get("description", {}) or {}
    info, rev = documentation(d.get("annotation"))
    c = Cls(name, full, kind, d.get("description_string", ""), info, rev, file)
    c.short_of = value.get("name") or ("enumeration" if "enum_list" in value else "")
    return c


def load(json_root: Path, lib: str, libdir: Path) -> Cls:
    by_full: dict[str, Cls] = {}
    files = sorted((json_root / lib).rglob("*.json"))
    tops = []
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        within = data.get("within") or ""
        mo = data.get("modelicaFile", "")
        for cd in data.get("stored_class_definitions", []):
            c = build(cd, within, mo)
            tops.append(c)
    def index(c):
        by_full[c.full] = c
        for ch in c.children:
            index(ch)
    for c in tops:
        index(c)
    # attach classes stored in their own files to their enclosing package
    for c in tops:
        parent = c.full.rpartition(".")[0]
        if parent and parent in by_full and c not in by_full[parent].children:
            by_full[parent].children.append(c)
    # order: package.order of directory packages
    for full, c in by_full.items():
        d = libdir.joinpath(*full.split(".")[1:]) if full != lib else libdir
        order_file = d / "package.order"
        if order_file.is_file():
            order = order_file.read_text(encoding="utf-8").split()
            rank = {n: i for i, n in enumerate(order)}
            c.children.sort(key=lambda x: rank.get(x.name, len(rank)))
    if lib not in by_full:
        sys.exit(f"no class {lib} in {json_root}")
    return by_full[lib]


class Linker:
    def __init__(self, lib, libdir: Path, static_dir: Path, known: set[str], msl: Path | None = None):
        self.lib, self.libdir, self.static_dir, self.known = lib, libdir, static_dir, known
        # Hugo matches page paths case-insensitively: of classes whose names differ only in
        # case (Units.Conversions.from_MOhm / from_mOhm), the second gets the segment Name-2
        self.segment = {}
        groups = {}
        for full in sorted(known):
            groups.setdefault(full.lower(), []).append(full)
        for names in groups.values():
            for i, full in enumerate(names[1:], 2):
                self.segment[full] = f"{full.rpartition('.')[2]}-{i}"
        self.msl = msl
        self.copied, self.unresolved = set(), set()

    def msl_url(self, name, frag=""):
        """doc.modelica.org page of an MSL class: packages have their own page, other classes
        are anchors in the page of their nearest enclosing package. Without an MSL checkout
        every name is taken for a package."""
        parts = name.split(".")
        if self.msl is None:
            return MSL_DOC + "_".join(parts) + ".html" + frag
        path, i, text = self.msl / "Modelica", 1, None
        pkg = ["Modelica"]
        while i < len(parts):
            if (path / parts[i]).is_dir():
                path = path / parts[i]; pkg = parts[:i + 1]; i += 1
            elif (path / f"{parts[i]}.mo").is_file():
                text = (path / f"{parts[i]}.mo").read_text(encoding="utf-8", errors="replace")
                if re.search(rf"^\s*(?:\w+\s+)*package\s+{parts[i]}\b", text, re.M):
                    pkg = parts[:i + 1]
                i += 1
                break
            else:
                break
        while text is not None and i < len(parts) and len(pkg) == i:
            if re.search(rf"^\s*(?:\w+\s+)*package\s+{parts[i]}\b", text, re.M):
                pkg = parts[:i + 1]; i += 1
            else:
                break
        page = MSL_DOC + "_".join(pkg) + ".html"
        return page + (frag or ("" if pkg == parts else "#" + name))

    def parts(self, full):
        """Path segments of the class's page below /docs/."""
        names = full.split(".")
        return [self.segment.get(".".join(names[:k + 1]), names[k]) for k in range(1, len(names))]

    def class_url(self, full):
        return "/docs/" + "".join(p + "/" for p in self.parts(full))

    def resolve(self, target):
        frag = ""
        if "#" in target:
            target, frag = target.split("#", 1)
            frag = "#" + frag
        if target.startswith(self.lib + "/"):
            rel = target[len(self.lib) + 1:]
            src = self.libdir / rel
            if not src.is_file():
                self.unresolved.add("modelica://" + target)
                return None
            if rel not in self.copied:
                dst = self.static_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                self.copied.add(rel)
            return "/docs-resources/" + rel + frag
        if target == self.lib or target.startswith(self.lib + "."):
            name = target.rstrip("/.")
            while name and name not in self.known:
                name = name.rpartition(".")[0]
            if not name:
                self.unresolved.add("modelica://" + target)
                return None
            return self.class_url(name) + frag
        if target.startswith("Modelica/Resources/"):
            return "https://doc.modelica.org/Modelica%204.1.0/" + target[len("Modelica/"):] + frag
        if target == "Modelica" or target.startswith("Modelica."):
            return self.msl_url(target, frag)
        self.unresolved.add("modelica://" + target)
        return None

    def rewrite(self, html):
        def sub(m):
            url = self.resolve(m.group(3))
            return f"{m.group(1)}={m.group(2)}{url or '#'}{m.group(2)}"
        html = re.sub(r"""(href|src)\s*=\s*(["'])modelica://([^"']*)\2""", sub, html, flags=re.I)
        return unlink_private(html)

    def type_link(self, typ, scope):
        """Site or MSL URL of a type name used in class `scope` (best effort lookup)."""
        if typ.startswith("SI."):
            typ = "Modelica.Units." + typ
        if typ.startswith("Modelica."):
            return self.msl_url(typ)
        cands = [typ] if typ.startswith(self.lib + ".") else []
        s = scope
        while s:
            cands.append(f"{s}.{typ}")
            s = s.rpartition(".")[0]
        for c in cands:
            if c in self.known:
                return self.class_url(c)
        return ""


def clean_html(html):
    html = re.sub(r"(?is)<head>.*?</head>", "", html)
    html = re.sub(r"(?is)</?(html|body)\b[^>]*>", "", html)
    return html.replace("{{", "&#123;&#123;").strip()


def read_excludes(path):
    """Class names, one per line, # comments; a class excludes its nested classes too."""
    if not path or not path.is_file():
        return set()
    return {l.split("#")[0].strip() for l in path.read_text(encoding="utf-8").splitlines()} - {""}


def is_excluded(full, excluded):
    return any(full == e or full.startswith(e + ".") for e in excluded)


# Links into private repositories are not shown on the public site: the anchor is replaced by
# its text. ModCheck (the regression harness) is private.
PRIVATE_LINK = re.compile(r"""<a\b[^>]*\bhref\s*=\s*["']https?://github\.com/MBILLC/ModCheck\b[^"']*["'][^>]*>(.*?)</a>""",
                          re.I | re.S)


def unlink_private(html):
    return PRIVATE_LINK.sub(r"\1", html)


def walk(c):
    yield c
    for ch in c.children:
        yield from walk(ch)


def write(root: Cls, site: Path, linker: Linker, repo: str, ref: str, icon_of=lambda full: ""):
    out = site / "content" / "docs"
    n = 0
    for c in walk(root):
        parts = linker.parts(c.full)
        if c.children or not parts:
            path = out.joinpath(*parts, "_index.html")
        else:
            path = out.joinpath(*parts[:-1], parts[-1] + ".html")
        path.parent.mkdir(parents=True, exist_ok=True)
        parent = c.full.rpartition(".")[0]
        siblings = [x.name for x in next((p.children for p in walk(root) if p.full == parent), [])]
        weight = siblings.index(c.name) + 1 if c.name in siblings else 1
        body = clean_html(linker.rewrite(c.info))
        if c.revisions.strip():
            body += '\n<h2 id="revisions">Revisions</h2>\n' + clean_html(linker.rewrite(c.revisions))
        comps = [dict(r, link=linker.type_link(r["type"], c.full)) for r in c.components]
        fm = {
            "title": c.name,
            "fullname": c.full,
            "description": c.description,
            "classKind": c.kind,
            "weight": weight,
            "source": f"https://github.com/{repo}/blob/{ref}/{c.file}" if c.file else "",
            "extends": [{"name": e, "link": linker.type_link(e, c.full)} for e in c.extends],
            "shortOf": c.short_of,
            "shortOfLink": linker.type_link(c.short_of, c.full) if c.short_of else "",
            "components": comps,
            "icon": icon_of(c.full),
            "type": "docs",
        }
        # JSON is valid YAML: Hugo reads it as front matter between --- lines
        path.write_text("---\n" + json.dumps(fm, ensure_ascii=False, indent=1) + "\n---\n" + body + "\n",
                        encoding="utf-8")
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", required=True, type=Path, help="modelica-json output folder (…/json)")
    ap.add_argument("--library", required=True, type=Path, help="library checkout (holds LIB/package.mo)")
    ap.add_argument("--site", required=True, type=Path)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--lib", default="Requirements", help="top-level package name")
    ap.add_argument("--msl", type=Path, help="folder holding the MSL's Modelica/ (for MSL link targets)")
    ap.add_argument("--exclude", type=Path, help="file of classes left off the site (exclude.txt)")
    ap.add_argument("--msl-json", type=Path, action="append", default=[],
                    help="modelica-json output of the MSL classes the icons build on (tools/icons.py)")
    a = ap.parse_args()
    libdir = (a.library / a.lib).resolve()
    root = load(a.json, a.lib, libdir)
    excluded = read_excludes(a.exclude)
    for c in walk(root):
        c.children = [ch for ch in c.children if not is_excluded(ch.full, excluded)]
    icon_dir = a.site / "static" / "docs-icons"
    for d in (a.site / "content" / "docs", a.site / "static" / "docs-resources", icon_dir):
        if d.exists():
            shutil.rmtree(d)
    known = {c.full for c in walk(root)}
    linker = Linker(a.lib, libdir, a.site / "static" / "docs-resources", known, a.msl)
    renderer = icons.Renderer(icons.Index([a.json, *a.msl_json]),
                              resolve_url=lambda u: linker.resolve(u))
    drawn = []

    def icon_of(full):
        """Write the class's icon as static/docs-icons/<full name>.svg; '' if it has none."""
        try:
            svg = renderer.svg(full)
        except Exception as e:      # a drawing problem must not stop the documentation
            print(f"icon of {full} not drawn: {e}", file=sys.stderr)
            return ""
        if not svg:
            return ""
        icon_dir.mkdir(parents=True, exist_ok=True)
        (icon_dir / (full + ".svg")).write_text(svg, encoding="utf-8")
        drawn.append(full)
        return "/docs-icons/" + full + ".svg"

    n = write(root, a.site, linker, a.repo, a.ref, icon_of)
    print(f"{n} class pages, {len(drawn)} icons, {len(linker.copied)} resource files")
    if linker.unresolved:
        print(f"{len(linker.unresolved)} modelica:// targets not resolved (rendered as '#'):", file=sys.stderr)
        for u in sorted(linker.unresolved):
            print("  " + u, file=sys.stderr)


if __name__ == "__main__":
    main()
