# Onay

**Tells a person who is reading a proposed change of a database, at once, when what the preview shows is no longer true.**

Kept by Ilkim Aydar, University of the District of Columbia. A manuscript that describes the method is in preparation.

<!-- project: badges -->
[![Code: MIT](https://img.shields.io/badge/Code-MIT-blue.svg)](LICENSE)
[![verification](https://github.com/ilkimaydar/Onay/actions/workflows/ci.yml/badge.svg)](https://github.com/ilkimaydar/Onay/actions/workflows/ci.yml)
[![Quickstart in Colab](https://img.shields.io/badge/Colab-Quickstart-F9AB00)](https://colab.research.google.com/github/ilkimaydar/Onay/blob/main/Onay_Quickstart.ipynb)
[![Demo](https://img.shields.io/badge/Hugging_Face-Demo-FFD21E)](https://huggingface.co/spaces/ilkimaydar/Onay-demo)
<!-- end -->

**Onay** (Turkish for "approval") is for people who approve what AI agents want to write into a database. An agent proposes an UPDATE, DELETE or INSERT, a person reads a preview of its effect and decides, perhaps hours later. Meanwhile others go on writing. Onay says at once when the preview has stopped being true, which row differs, and when it is true again.

1. **An exact notice from the log** (`Approvals.news`). After every transaction the watcher looks at the changed rows alone, never at the table. For previews that list their rows it needs only the new values from the log. For which previews this is possible can be proved, and the package says for each statement whether it is one of them.
2. **The check at the end stays** (`Approvals.approve`). The preview is computed again inside the transaction that writes. If it is not the one that was shown, nothing is written.

## Installation and quick start

```bash
pip install git+https://github.com/ilkimaydar/Onay      # Python 3.10 or newer; needs sqlglot, and SQLite from Python itself
python -m onay.selftest  # a second or two
```

```python
import os, sqlite3, tempfile
from onay import Approvals

path = os.path.join(tempfile.mkdtemp(), "tracker.db")
others = sqlite3.connect(path, isolation_level=None)                     # somebody else who writes
others.executescript("""CREATE TABLE bug(id INTEGER PRIMARY KEY, title TEXT, owner TEXT, status TEXT);
    INSERT INTO bug VALUES (12, 'login fails', 'Ann', 'open'), (17, 'menu flickers', 'Ann', 'open')""")

desk = Approvals(path, {"bug": ("id", ["id", "title", "owner", "status"])})      # table: (primary key, columns)
preview, _ = desk.propose("UPDATE bug SET owner = 'Ben' WHERE owner = 'Ann' AND status = 'open'")
print(desk.look(preview)["listing"])                                     # what the person reads

others.execute("UPDATE bug SET status = 'closed' WHERE id = 17")
print(desk.news(), desk.look(preview)["differs"])                        # the notice, and the row that differs
print("written:", desk.approve(preview))                                 # nobody approved this effect, so nothing is written
desk.refresh(preview)
print("written:", desk.approve(preview))                                 # the new preview is approved
```

### As a tool of an agent

`onay.service` is a server for the Model Context Protocol with four tools (propose, approve, refresh, withdraw). Every open preview is a resource, and the server sends the protocol's own message when it changes:

```bash
pip install mcp
python -m onay.service tracker.db '{"bug": ["id", ["id", "title", "owner", "status"]]}'
```

### Inside a program of your own

`Plan` turns a statement into its preview, `Watch` follows many previews, and `SQLiteHost` or `DuckHost` reads the log of changes that triggers write. `Plan(sql, schema).exact` says whether the log alone decides; if not, each possible change costs one run of the preview query.

## Notebooks for Google Colab

`Onay_Quickstart.ipynb` lets an agent propose, others write, and shows every notice.

## Repeating the experiments

### Hardware

| part | machine | time |
|---|---|---|
| package, verification, tables, figures | any computer with Python | minutes |
| all runs | Google Colab, high-memory runtime without a graphics processor: 8 virtual processors (AMD EPYC 7B12), 51 GB of memory, Python 3.13 | see the table below |

No graphics processor was used.

### 1. Set-up and verification

```bash
git clone https://github.com/ilkimaydar/Onay && cd Onay
pip install ".[dev]"                  # pip install duckdb adds the tests in DuckDB
python verify_onay_theory.py       # both theorems against first principles, 31 kinds of previews in SQLite
python verify_onay_harness.py      # sources, unit tests, tables, figures
```

### 2. The runs

`python run_onay_benchmarks.py --list` names every run with its command, `--run NAME` starts one inside `study/`, the complete archive of the experiments. The data come from their public addresses with checksums.

| run | what | minutes |
|---|---|---|
| trackers | bulk writes of the Eclipse and Mozilla trackers, waiting times of persons | 3.4 |
| musicbrainz | voted edits of MusicBrainz, the first part of the export | 19.1 |
| cost | cost of the notice in SQLite and DuckDB, the service (the machine must be alone) | follows |
| statements | classes of the statements of a public corpus, random test of the watchers | follows |

### 3. Tables and figures from the stored results

```bash
python export_onay_tables.py       # results_onay/tables/tables.md
python plot_onay_figures.py        # results_onay/figures/*.pdf and *.png
```

## Results in this repository

* `results_onay/tables/`: which previews the log decides alone, and for the others the smallest pair of tables that proves the contrary, as CSV, with `tables.json` (how each table is printed) and `tables.md`. Both come from `study/code/theory/`, which every computer repeats in seconds.
* `results_onay/figures/`: the running example and the parts of the service.
* **The results of our four runs follow.** What each run measures and what we expect of it was written down before it started (`study/plan/`, with checksums). Its result is added when it has been read, whatever it says.

## Structure

* `onay/`: the package. `plan.py` (from a statement to its preview and its class), `watcher.py` (the two watchers), `hosts.py` (log and queries in SQLite and DuckDB), `service.py` (approvals, server for the Model Context Protocol), `selftest.py`.
* `study/`: programs, plan and tests of the experiments; start with `study/README.md` and `study/DATA_SOURCES.md` (addresses, checksums and licences of all public data).
* `project.json` with name, author, version and addresses; `sync_metadata.py` writes them into all other files.
* `verify_onay_theory.py`, `verify_onay_harness.py`, `run_onay_benchmarks.py`, `export_onay_tables.py`, `plot_onay_figures.py`, `figures/`.

## Where it does not help

* **An answer within a minute.** Who sits beside the agent and answers at once has little use for a notice. It pays where a proposal waits for hours or days.
* **Previews that the log cannot decide.** A condition on other tables or on an average is outside. The package then watches what the statement reads, and asks the database once for every change that may matter.
* **A column that the preview leaves out.** If its value changes, nobody is told: the comparison covers what the person sees, no more.
* **Writes past the log.** If somebody changes the data where the log does not see it, only the check at the commit remains.

## Citation

<!-- project: citation -->
```bibtex
@software{aydar2026onay,
  author = {Aydar, Ilkim},
  title = {Onay: tells you when the preview of a database change that you are reading is no longer true},
  year = {2026},
  version = {0.1.0},
  url = {https://github.com/ilkimaydar/Onay},
  note = {a manuscript that describes the method is in preparation}
}
```
<!-- end -->

## Licence

Programs: [MIT](LICENSE). Texts, plans, figures and results: [CC BY 4.0](LICENSE-TEXTS.md). `THIRD_PARTY.md` names the data of others.

## How it was made

Claude (Anthropic), a generative artificial intelligence system, wrote and ran the programs under the direction of the authors, who take full responsibility for the content.
