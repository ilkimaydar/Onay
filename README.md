# Onay

**Tells a person who is reading a proposed change of a database, at once, when what the preview shows is no longer true.**

Kept by Ilkim Aydar, University of the District of Columbia. A manuscript that describes the method is in preparation.

<!-- project: badges -->
[![Code: MIT](https://img.shields.io/badge/Code-MIT-blue.svg)](LICENSE)
[![verification](https://github.com/ilkimaydar/Onay/actions/workflows/ci.yml/badge.svg)](https://github.com/ilkimaydar/Onay/actions/workflows/ci.yml)
[![Quickstart in Colab](https://img.shields.io/badge/Colab-Quickstart-F9AB00)](https://colab.research.google.com/github/ilkimaydar/Onay/blob/main/Onay_Quickstart.ipynb)
[![Benchmarks in Colab](https://img.shields.io/badge/Colab-Benchmarks-F9AB00)](https://colab.research.google.com/github/ilkimaydar/Onay/blob/main/Onay_Benchmarks.ipynb)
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

`Plan` turns a statement into its preview, `Watch` follows many previews, and `SQLiteHost` or `DuckHost` reads the log of changes that triggers write. `Plan(sql, schema).exact` says whether the log alone decides, `.cls` names the class of the statement:

| class | the condition uses | log alone decides |
|---|---|---|
| `row` | the row itself: `status = 'open'` | yes |
| `first` | the first rows of an order: `ORDER BY price LIMIT 5` | yes, the preview shows the price |
| `extreme` | the largest or smallest value | yes, the preview shows it |
| `lookup` | a value of one row with a given key | yes, the preview shows it |
| `chain` | rows found in other tables: `owner IN (SELECT name FROM account WHERE closed)` | yes, the preview records what was found there |
| `reads` | averages, groups, joins | no: each change that may matter costs one run of the preview query |

## Notebooks for Google Colab

`Onay_Quickstart.ipynb` lets an agent propose, others write, and shows every notice. `Onay_Benchmarks.ipynb` repeats our measurements: it runs the tests in SQLite and DuckDB, checks both theorems on random previews, classifies all statements of the public corpus again and repeats the analysis of the Eclipse tracker from the public file, one line each, PASS or FAIL. A processor is enough, and no sign-in to any service is needed.

## Repeating the experiments

### Hardware

| part | machine | time |
|---|---|---|
| package, verification, tables, figures | any computer with Python | minutes |
| all runs | Google Colab, high-memory runtime without a graphics processor: 8 virtual processors (AMD EPYC 7B12), 51 GB of memory, Python 3.13 | 60 minutes together |

No graphics processor was used.

### 1. Set-up and verification

```bash
git clone https://github.com/ilkimaydar/Onay && cd Onay
pip install ".[dev]"                  # pip install duckdb adds the tests in DuckDB
python verify_onay_theory.py       # both theorems against first principles, 34 kinds of previews in SQLite
python verify_onay_harness.py      # sources, unit tests, our numbers again from the raw rows, tables, figures
```

### 2. The runs

`python run_onay_benchmarks.py --list` names every run with its command, `--run NAME` starts one inside `study/`, the complete archive of the experiments. The data come from their public addresses with checksums.

| run | what | minutes |
|---|---|---|
| trackers | bulk writes of the Eclipse and Mozilla trackers, waiting times of persons | 3.4 |
| musicbrainz | voted edits of MusicBrainz, the first part of the export | 19.1 |
| cost | cost of the notice in SQLite and DuckDB, the service (the machine must be alone) | 13.4 |
| rival | cost against a service that runs the touched previews again, classes of the statements of a public corpus, random test of the watchers | 8.3 |
| moments | the conditions of the bulk writes at random moments | 1.2 |
| combined | cost against the same service with four choices of indexes (the machine must be alone) | 6.7 |
| statements | an earlier count of the statements, before selections through other tables could be watched | 7.5 |

### 3. Tables and figures from the stored results

```bash
python export_onay_tables.py       # results_onay/tables/tables.md
python plot_onay_figures.py        # results_onay/figures/*.pdf and *.png
```

## Results in this repository

* `results_onay/tables/`: which previews the log decides alone, and for the others the smallest pair of tables that proves the contrary; the errors of the signals; what happens if a transaction stays open; the classes of the statements; what we had expected before the runs and what came. All as CSV, with `tables.json` (how each table is printed) and `tables.md`.
* `results_onay/figures/`: the running example, the parts of the service, and three plots of the measurements.
* `study/results/`: what every run wrote, one row per bulk write and waiting time and one per repetition of a time (not only means); `study/results/numbers.json` names the file behind each number.

## What we measured

How long do approvals wait, and how often does the data change under them? We took four public records: voted edits of MusicBrainz, bulk writes in the Eclipse and Mozilla bug trackers, answers of persons to the plans of coding agents, and pull requests that agents wrote.

* **Minutes are safe, days are not.** In both trackers no preview with a condition was overtaken within one minute. After one day it was 19 percent in Eclipse and 25 percent in Mozilla, after a week 39 and 42 percent. We count changes by other persons only.
* **Votes.** Of 2,456,840 edits, 1.3 percent were overtaken before the vote was over. In 47 percent of these cases a quarter of the wait or more was still ahead.
* **Not only when somebody writes in bulk.** The same conditions, asked at random moments, are out of date after a day in 21 (Eclipse) and 19 percent (Mozilla) of the cases.
* **Other signals miss or cry wolf.** The versions of the listed rows miss 39 percent (Eclipse) and 40 percent (Mozilla) of the previews that are outdated after a day, because a row that enters the selection was never listed. A notice at any write to the table is wrong for every preview that still holds. The watcher made no error in 348,144 comparisons with a new run of the preview.
* **Cost.** With 100 open previews on a table of 388,806 bugs, a change costs 107 microseconds more in SQLite and 29.6 milliseconds more in DuckDB. Half of the notices reach a client of the service within 8 milliseconds.
* **Not faster than a rival with the right indexes.** The strongest rival tests the same conditions and then runs the touched previews again. With combined indexes made for the open statements it takes 111 microseconds in SQLite (1.04 times ours), and with 1,000 open previews 876 against 834 (1.05 times). Without an index it takes 602. What the watcher saves are the indexes, which make every write 51 microseconds longer with 100 open previews and 1,071 with 1,000, and it reads no table. In DuckDB both took about 30 milliseconds in our first run. In the second the watcher was slower in two of three repetitions (67 and 77 milliseconds against 39 and 31); we do not know why.
* **Reach.** The new values in the log are enough for 93 percent of 6,102 generated UPDATE and DELETE statements, and for 97 percent if the preview records the rows that were found in other tables.
* **Three of twelve expectations failed, and one could not be measured.** `results_onay/tables/expectations.csv` lists all of them.

## Structure

* `onay/`: the package. `plan.py` (from a statement to its preview and its class), `watcher.py` (the two watchers), `hosts.py` (log and queries in SQLite and DuckDB), `service.py` (approvals, server for the Model Context Protocol), `selftest.py`.
* `study/`: programs, plan, tests and results of the experiments; start with `study/README.md` and `study/DATA_SOURCES.md` (addresses, checksums and licences of all public data).
* `project.json` with name, author, version and addresses; `sync_metadata.py` writes them into all other files.
* `verify_onay_theory.py`, `verify_onay_harness.py`, `run_onay_benchmarks.py`, `export_onay_tables.py`, `plot_onay_figures.py`, `figures/`.

## Where it does not help

* **An answer within a minute.** Who sits beside the agent and answers at once has little use for a notice, and half of the answers to plans of agents came within 100 seconds. It pays where a proposal waits for hours or days.
* **As a way to save time where combined indexes are cheap.** If somebody knows the open statements beforehand and can afford the indexes for them, running the touched previews again is as fast (see above).
* **Previews that the log cannot decide.** A condition on an average, a group or a join is outside. The package then watches what the statement reads, and asks the database once for every change that may matter.
* **A column that the preview leaves out.** If its value changes, nobody is told: the comparison covers what the person sees, no more.
* **Many changes per second in DuckDB.** There a step of the watcher takes tens of milliseconds, for ten changes hardly longer than for one (1.1 times). Let it read the log once per second, not after every change.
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
