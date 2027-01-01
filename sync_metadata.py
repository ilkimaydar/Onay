#!/usr/bin/env python3
"""One file holds name, author, version and addresses: project.json. This program writes them into all other files (pyproject.toml, CITATION.cff, CITATION.bib,
the version of the package, badges and citation in the README), so that no two files can disagree.

Usage: python3 sync_metadata.py                    writes the files
       python3 sync_metadata.py --check            writes nothing; ends with 1 if a file differs (the verification runs this)
       python3 sync_metadata.py --version 0.1.1    sets a new version first"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
j = lambda x: json.dumps(x, ensure_ascii=False)                          # noqa: E731


def pyproject(p):
    at, L = p["addresses"], []
    L += ["[build-system]", 'requires = ["setuptools>=77.0", "wheel"]', 'build-backend = "setuptools.build_meta"', "", "[project]", f"name = {j(p['package'])}", f"version = {j(p['version'])}", f"description = {j(p['summary'])}",
          'readme = "README.md"', f"requires-python = {j(p['python'])}", f"license = {j(p['license'])}", 'license-files = ["LICENSE*", "THIRD_PARTY*"]']
    if p["authors"]:
        L.append("authors = [" + ", ".join("{name = " + j(f"{a['given']} {a['family']}") + "}" for a in p["authors"]) + "]")
    L += [f"keywords = {j(p['keywords'])}", f"dependencies = {j(p['needs'])}", "", "[project.optional-dependencies]", f"dev = {j(p['dev'])}"]
    if p.get("tested"):                                                  # exact versions, for a second run in the same surroundings; the package itself asks for lower bounds only, or nobody could install it beside other packages
        L += ["tested = [" + ", ".join(j(f"{x}; python_version == '{v}'") for v, xs in p["tested"].items() for x in xs) + "]"]
    urls = [f"{k} = {j(at[a])}" for k, a in (("Homepage", "github"), ("Repository", "github"), ("Paper", "arxiv"), ("Demo", "space")) if at[a]]
    L += ["", "[project.urls]", *urls] if urls else []
    L += ["", "[tool.setuptools]", f"packages = {j(p['packages'])}"]
    L += ["", "[tool.setuptools.package-data]", *(f"{j(k)} = {j(v)}" for k, v in p["package_data"].items())] if p["package_data"] else []
    return "\n".join(L) + "\n"


def cff_authors(p, space):
    return "".join(f'{space}- family-names: {j(a["family"])}\n{space}  given-names: {j(a["given"])}\n' + (f'{space}  orcid: {j(a["orcid"])}\n' if a.get("orcid") else "") + f'{space}  affiliation: {j(a["affiliation"])}\n' for a in p["authors"]) \
        or f'{space}- name: "Anonymous authors (nameless review)"\n'


def cff(p):
    at = p["addresses"]
    return (f'cff-version: 1.2.0\nmessage: {j("If you use " + p["name"] + ", please cite the software. A manuscript that describes the method is in preparation.")}\ntitle: {j(p["name"] + ": " + p["summary"])}\ntype: software\nversion: {j(p["version"])}\nlicense: {p["license"]}\nauthors:\n{cff_authors(p, "  ")}'
            + (f'repository-code: {j(at["github"])}\n' if at["github"] else "") + (f'doi: {j(at["doi_software"])}\n' if at["doi_software"] else ""))


def bib(p):
    at, who = p["addresses"], " and ".join(f"{a['family']}, {a['given']}" for a in p["authors"])
    soft = [f"  author = {{{who}}}", f"  title = {{{p['name']}: {p['summary']}}}", f"  year = {{{p['year']}}}", f"  version = {{{p['version']}}}"]
    soft += [f"  doi = {{{at['doi_software']}}}"] if at["doi_software"] else []
    soft += [f"  url = {{{at['github']}}}"] if at["github"] else []
    soft += ["  note = {a manuscript that describes the method is in preparation}"]
    return f"@software{{{p['authors'][0]['family'].lower()}{p['year']}{p['package']},\n" + ",\n".join(soft) + "\n}\n"


def badges(p):
    at, b, low = p["addresses"], [], p["package"]
    if at.get("website"):
        b.append(f"[![Website](https://img.shields.io/badge/Website-open-1f4b7a)]({at['website']})")
    if at["pypi"]:
        b.append(f"[![PyPI](https://img.shields.io/pypi/v/{low}.svg)]({at['pypi']})")
    if at["arxiv"]:
        b.append(f"[![arXiv](https://img.shields.io/badge/arXiv-{at['arxiv'].rstrip('/').split('/')[-1]}-b31b1b.svg)]({at['arxiv']})")
    for k, t in (("doi_preprint", "Preprint"), ("doi_software", "Software")):
        if at[k]:
            b.append(f"[![{t} DOI](https://img.shields.io/badge/{t}_DOI-{at[k].replace('/', '%2F').replace('-', '--')}-blue.svg)](https://doi.org/{at[k]})")
    if at["github"]:
        r = at["github"].rstrip("/").replace("https://github.com/", "")
        b += ["[![Code: MIT](https://img.shields.io/badge/Code-MIT-blue.svg)](LICENSE)", f"[![verification](https://github.com/{r}/actions/workflows/ci.yml/badge.svg)](https://github.com/{r}/actions/workflows/ci.yml)"]
        b += [f"[![{t} in Colab](https://img.shields.io/badge/Colab-{t}-F9AB00)](https://colab.research.google.com/github/{r}/blob/main/{p['name']}_{t}.ipynb)" for t in p["notebooks"]]
    if at["space"]:
        b.append(f"[![Demo](https://img.shields.io/badge/Hugging_Face-Demo-FFD21E)]({at['space']})")
    return "\n".join(b) or f"Version {p['version']}"


def files(p, root=ROOT):
    """{file: text as it has to be}"""
    out = {"pyproject.toml": pyproject(p), "CITATION.cff": cff(p), "CITATION.bib": bib(p)}
    f = f"{p['package']}/__init__.py"
    with open(os.path.join(root, f), encoding="utf-8") as g:
        out[f] = re.sub(r'^__version__ = ".*"$', f'__version__ = "{p["version"]}"', g.read(), flags=re.M)
    if os.path.isfile(os.path.join(root, "README.md")):
        with open(os.path.join(root, "README.md"), encoding="utf-8") as g:
            s = g.read()
        for name, text in (("badges", badges(p)), ("citation", "```bibtex\n" + bib(p).strip() + "\n```")):
            s, n = re.subn(rf"(<!-- project: {name} -->\n).*?(\n<!-- end -->)", lambda m: m.group(1) + text + m.group(2), s, flags=re.S)
            if n != 1:
                raise SystemExit(f"README.md needs the marks <!-- project: {name} --> and <!-- end --> exactly once")
        out["README.md"] = s
    return out


def main():
    path = os.path.join(ROOT, "project.json")
    with open(path, encoding="utf-8") as f:
        p = json.load(f)
    if "--version" in sys.argv:
        p["version"] = sys.argv[sys.argv.index("--version") + 1]
        if not re.fullmatch(r"\d+\.\d+\.\d+", p["version"]):
            raise SystemExit("a version looks like 0.1.1")
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(p, indent=1, ensure_ascii=False) + "\n")
    bad = []
    for name, text in files(p).items():
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            if f.read() == text:
                continue
        bad.append(name)
        if "--check" not in sys.argv:
            with open(os.path.join(ROOT, name), "w", encoding="utf-8") as f:
                f.write(text)
    print(("differ from project.json: " if "--check" in sys.argv else "written: ") + (", ".join(bad) or "none"))
    return 1 if bad and "--check" in sys.argv else 0


if __name__ == "__main__":
    sys.exit(main())
