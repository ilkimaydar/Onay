# Onay

**An AI agent proposes a database change and a person reads the preview. Onay tells that person, the moment it happens, that the preview is no longer true and which row differs.**

Maintained by Ilkim Aydar, University of the District of Columbia. A manuscript that describes the method is in preparation.

<!-- project: badges -->
[![Website](https://img.shields.io/badge/Website-open-1f4b7a)](https://ilkimaydar.github.io/Onay/)
[![Code: MIT](https://img.shields.io/badge/Code-MIT-blue.svg)](LICENSE)
[![verification](https://github.com/ilkimaydar/Onay/actions/workflows/ci.yml/badge.svg)](https://github.com/ilkimaydar/Onay/actions/workflows/ci.yml)
[![Quickstart in Colab](https://img.shields.io/badge/Colab-Quickstart-F9AB00)](https://colab.research.google.com/github/ilkimaydar/Onay/blob/main/Onay_Quickstart.ipynb)
[![Benchmarks in Colab](https://img.shields.io/badge/Colab-Benchmarks-F9AB00)](https://colab.research.google.com/github/ilkimaydar/Onay/blob/main/Onay_Benchmarks.ipynb)
[![Demo](https://img.shields.io/badge/Hugging_Face-Demo-FFD21E)](https://huggingface.co/spaces/ilkimaydar/Onay-demo)
<!-- end -->

**Onay** (Turkish for "approval") is for people who approve what AI agents want to write into a database. An agent proposes an UPDATE, DELETE or INSERT, a person reads a preview of its effect and decides, perhaps hours later. Meanwhile others go on writing. Onay says at once when the preview has stopped being true, which row differs, and when it is true again.

<p align="center"><img src="results_onay/figures/example.png" width="560" alt="A person reads a preview of four bugs for thirty minutes. After five minutes another user closes one of them, after ten minutes a new one is filed. A check at the commit refuses after thirty minutes; with a notice the person sees both changes at once."></p>

1. **An exact notice from the log** (`Approvals.news`). At each look the watcher reads the rows that have changed since the last one; for previews that the log can decide, it reads the table only after a condition or a new value has raised an error on a changed row. If several transactions lie between two looks, it answers for the last one, so a change that was undone in between is not reported. For previews whose listed rows can each be judged one by one (looked-up rows and subquery results recorded), it needs only the new values from the log; averages and groups are not among them. For which previews this is possible can be proved. The package recognizes the common forms and says which of them a statement has; others it treats as not decidable from the log.
2. **The check at the end stays** (`Approvals.approve`). The preview is computed again inside the transaction that writes. If it is not the one that was shown, nothing is written. The write is kept only if it changed exactly the listed rows, to the listed values. Each preview has a version, a mark of its listed rows: an approval that names the version that the person read is refused if a refresh has replaced it since, and the server's tool `approve` requires it.

**Older work.** Warning a reader early is an old idea. A display lock (Stathatos and others, 1996, [doi 10.1109/ICDE.1996.492211](https://doi.org/10.1109/ICDE.1996.492211)) reports each change of an object that stands on a screen, after the commit or already when a writer asks for the lock. Crystal (Brun and others, 2013, [doi 10.1109/TSE.2013.28](https://doi.org/10.1109/TSE.2013.28)) tries merges in the background and tells developers about conflicts. Onay checks everything that was shown, so it also reports a row that newly meets the condition, and it stays quiet when a column outside the listing changes. The mathematics behind the test is a textbook fact about rectangles in communication complexity, and keeping rows of other tables next to a result is known from auxiliary views (Quass and others, 1996, [doi 10.1109/PDIS.1996.568677](https://doi.org/10.1109/PDIS.1996.568677)).

## Installation and quick start

```bash
# Python 3.10 or newer; needs sqlglot, and SQLite from Python itself
pip install git+https://github.com/ilkimaydar/Onay
python -m onay.selftest  # a second or two
```

```python
import os, sqlite3, tempfile
from onay import Approvals

path = os.path.join(tempfile.mkdtemp(), "tracker.db")
# somebody else who writes
others = sqlite3.connect(path, isolation_level=None)
others.executescript("""
    CREATE TABLE bug(id INTEGER PRIMARY KEY, title TEXT, owner TEXT, status TEXT);
    INSERT INTO bug VALUES (12, 'login fails', 'Ann', 'open'),
                           (17, 'menu flickers', 'Ann', 'open')""")

# table: (primary key, columns)
desk = Approvals(path, {"bug": ("id", ["id", "title", "owner", "status"])})
preview, _ = desk.propose(
    "UPDATE bug SET owner = 'Ben' WHERE owner = 'Ann' AND status = 'open'")
# what the person reads, and the version of it
shown = desk.look(preview)
print(shown["listing"])

others.execute("UPDATE bug SET status = 'closed' WHERE id = 17")
# the notice, and the row that differs
print(desk.news(), desk.look(preview)["differs"])
# nobody approved this effect, so nothing is written
print("written:", desk.approve(preview, shown["version"]))
desk.refresh(preview)
# the person reads the new preview and approves that version
print("written:", desk.approve(preview, desk.look(preview)["version"]))
# takes the log and the triggers out of the file again
desk.leave()
```

prints

```text
[(12, 'Ann', 'open', 'Ben'), (17, 'Ann', 'open', 'Ben')]
{'1': False} [{'row': 17, 'shown': ('Ann', 'open', 'Ben'), 'now': None}]
written: False
written: True
```

Preview 1 does not hold any more, because row 17 has left the selection. The listing shows the key, the columns that the statement uses and the new values. For a DELETE this can be the key alone, so name the columns that matter in its condition. `look` returns every listed row, every row that differs, and the version; `look(preview, listing=20)` cuts the listing for a program that shows it in pages. A program of its own may call `approve(preview)` without a version, which approves the preview that is open.

**What it does to your database.** `Approvals` adds a table `_log_<table>` and four triggers to every table that you name, and switches the file to write-ahead logging. Each later write adds one row to the log, whoever writes. It also switches foreign keys on for its own connection (SQLite leaves them off by default), so that the constraints of your schema hold for an approved write; the connections of others are not changed. `desk.tidy()` removes the rows that were read, and `desk.leave()` takes the table and the triggers out again (a file that was in use may stay in write-ahead mode). Use one `Approvals` per file.

### As a tool of an agent

`python -m onay` starts a server for the Model Context Protocol with four tools (`propose_write`, `approve`, `refresh`, `withdraw`). `approve` takes the number of the preview and the version that was read. Every open preview is a resource, and the server sends the protocol's own message "resource updated" when a preview stops being true or becomes true again, and after every refresh:

```bash
pip install "mcp>=2"
# a file to try it with; or take your own
python - <<'END'
import sqlite3
sqlite3.connect("tracker.db").executescript("""
    CREATE TABLE bug(id INTEGER PRIMARY KEY, title TEXT, owner TEXT, status TEXT);
    INSERT INTO bug VALUES (12, 'login fails', 'Ann', 'open')""")
END
python -m onay tracker.db '{"bug": ["id", ["id", "title", "owner", "status"]]}'
```

`approve` belongs to the person: set your client to ask before it runs this tool (most clients can do so for each tool). With `--no-approve` the server has no such tool, and nothing is ever written.

### Inside a program of your own

`Plan` turns a statement into its preview, `Watch` follows many previews, and `SQLiteHost` or `DuckHost` reads the log of changes that triggers write. `Plan(sql, schema).exact` says whether the package can decide from the log alone, `.cls` names the class of the statement:

| class | the condition uses | log alone decides |
|---|---|---|
| `row` | the row itself: `status = 'open'` | yes |
| `first` | the first rows of an order: `ORDER BY price LIMIT 5` | yes, the preview shows the price |
| `extreme` | the largest or smallest value | yes, the preview shows it |
| `lookup` | a value of one row with a given key | yes, the preview shows it |
| `chain` | rows found in other tables: `owner IN (SELECT name FROM account WHERE closed)` | yes, the preview records what was found there |
| `reads` | averages, groups, joins | not in this package: each change that may matter costs one run of the preview query |

`ORDER BY ... LIMIT` is read as SQLite reads it, including `NULLS FIRST` and `NULLS LAST`, `LIMIT -1` (no limit) and values of several types in one column. Where a subquery that is used as one value returns several rows, SQLite takes one of them, and the preview is of class `reads` (`.cls` after `preview()`); so is a statement that compares a value found in another table with a column of another type, or takes one from a column without a type (or of type BLOB).

### What is refused

The rule is to refuse rather than guess. `propose` raises `Refused` with the reason, and the server answers `{"refused": ...}`, when the preview would not be true to the statement:

* `WITH`; a conflict clause in the statement (`OR REPLACE`, `OR IGNORE`, `ON CONFLICT` and the like); for an UPDATE or INSERT, `ON CONFLICT REPLACE` or `IGNORE` in the definition of the table;
* a write that would run a trigger of yours, or a foreign-key action that changes a table;
* a table name with a schema prefix, a table of the same name in another schema, `DEFAULT VALUES`, `IN table_name`, `rowid`, `_rowid_` or `oid` where the table declares no column of that name, a column that you did not name to `Approvals`;
* functions that read the clock or the connection (`CURRENT_DATE`, `changes()`), and random ones;
* a date function of SQLite that has no time value (`date()`, `unixepoch()`), one that is `now`, `subsec` or `subsecond` in any quoting, or one that the statement works out, such as `date('no' || 'w')`: a time value has to be a column, a number, a text or NULL. A column is followed only while none of its rows holds such a word; `propose`, `refresh` and `approve` look. Between them, a `now` that somebody writes into the column is judged by the clock at that moment, and a later change of the clock alone raises no notice (the approval is refused);
* a subquery in `SET` that reads the table that is changed and may be worked out after rows have changed;
* a new value that a column of floating-point numbers would round; an `UPDATE ... FROM` that gives a row several new values;
* an `OFFSET` other than in `LIMIT 0, n`, a `LIMIT` that is not a whole number, `LIMIT` beside `FROM` or `USING`, `ORDER BY` without `LIMIT`, a column number in `ORDER BY`, and in the class `first` a `COLLATE` in `ORDER BY` or an `ORDER BY` that SQLite itself rejects;
* any statement that SQLite compiles differently from what the preview reads in it.

`approve` runs the statement inside its transaction and keeps it only if the log and the count of changed rows show exactly the listed rows, with the listed new values; otherwise it raises `Refused` and nothing is written. A constraint of the database (a key that is taken, for one) shows at this point. These checks belong to `Approvals`; `Plan` alone makes those that follow from the statement and the rows.

## What we measured

How long do approvals wait, and how often does the data change under them? We took four public records: voted edits of MusicBrainz, bulk writes in the Eclipse and Mozilla bug trackers, answers of persons to the plans of coding agents, and pull requests that agents wrote.

* **Few previews are outdated within minutes, many after days.** We could recover the condition of 122 of 510 bulk writes in Eclipse and 107 of 869 in Mozilla. No preview of these was overtaken within one minute. For each waiting time we kept the writes for which at least 50 percent of the bugs met the condition by then. For one day these are 95 previews in Eclipse and 101 in Mozilla, of which 19 percent (95 percent interval 10 to 29) and 25 percent (16 to 37) were outdated; after a week it was 39 and 42 percent. With the waits of today's coding agents it would have been 0.6 to 3.3 percent. We count changes by other persons only.
* **How early the notice comes.** Counted afterwards, for a wait of one day: when the first notice came, a quarter of the wait or more was still ahead for 13 of the 18 outdated previews in Eclipse and 18 of 25 in Mozilla. Of the 77 and 76 previews that held in the end, 3 and 2 had had a notice that was taken back, because somebody had undone the change.
* **Votes.** Of 2,456,840 edits in MusicBrainz, taken from the 44 percent of the dump that was read, 1.3 percent were overtaken before the vote was over, and in 47 percent of these cases a quarter of the wait or more was still ahead. Here changes by the proposer count, too. Another editor made 34 percent of them: that is 0.4 percent of all edits, with a quarter of the wait or more ahead in 79 percent of the cases (we had not planned to look at them apart).
* **What other signals miss.** The versions of the listed rows, which is what a display lock reports, miss 39 percent (Eclipse) and 40 percent (Mozilla) of the previews that are outdated after a day, because a row that enters the selection was never listed. A notice at each write that falls under the condition misses none and is wrong for 4 and 5 percent of the previews that still hold. For previews that the log can decide, the watcher made no error in 348,144 comparisons with a new run of the preview (with the code as it ran; repeated on later code, run CP5-U3, it agreed in all 452,054 such cases and missed no change in 43,090 comparisons of the other previews).
* **Reach.** In a synthetic corpus of generated UPDATE and DELETE statements, the new values in the log are enough for 93 percent of the 6,102 that we could read (of 6,455) if the preview shows the ordering or extreme value, and for 97 percent if it also records the rows that were found in other tables. Statements that call the clock (such as `CURRENT_DATE`) are counted there with the time of the preview. The package refuses them and other forms (see above), so its own share is lower; we did not count by how much. The corpus is synthetic and simple, so the share in real use may be lower, and with rows of other tables recorded the notice is exact for what was recorded, not always for the list.

What one change costs in SQLite, in microseconds, on a table of 388,806 bugs:

| open previews | 100 | 1,000 |
|---|---|---|
| **Onay**, from the log alone | 113 | 872 |
| the affected previews run again, with combined indexes made for the open statements | 119 | 926 |
| the same, with the upkeep of its cheapest indexes | 184 | 1,410 |
| the same without an index | 652 | 9,568 |
| all previews run again, with the same indexes | 16,136 | 151,109 |

Of the ways that run previews again, the strongest takes 6 and 11 times as long as our watcher without an index, and is as fast with the right indexes; what we save are these indexes and their upkeep. Both read the same log, which makes a write 45 microseconds longer. In DuckDB, on one thread, both take about 34.0 milliseconds with 100 open previews. In SQLite, with fifty changes a second on one machine, half of the notices reach a client of the service within 8 milliseconds of the commit.

A view maintenance engine (DBSP, circuits that we wrote by hand, compiled Rust beside our Python programs, on another and smaller machine than the table above) was 3.7 times as fast as the watcher with 100 previews when it could also read old rows. When it had to keep a copy of the table, its mean time was 1.45 times the watcher's with 100 previews and a fifth of it with 1,000, and its median time was lower at both. Programs, plan and results of this run are in [`study/code/view_maintenance/`](study/code/view_maintenance), [`study/plan/PLAN_U1.md`](study/plan/PLAN_U1.md) and [`study/results/CP5-U1/`](study/results/CP5-U1).

**On the log of a database server.** In one run there were no triggers: the watcher read what a PostgreSQL 16.16 server puts into its log anyway. All 746,722 comparisons with a new run of the preview agreed, and half of the notices were known 3.4 milliseconds after the commit. Three conditions belong to these numbers:

* The server recorded complete new rows, which made the records of the log 30 percent longer. Previews with totals need the old rows as well, and with them it was 68 percent. The images of whole pages, which the log also holds, are not counted. A write took 334 microseconds without waiting for the disk, and what the setting adds to it is less than we could measure.
* A log of new rows alone leaves out long values that an update has not changed. In such a case one run of the preview query decides, as it did for 1,262 of these comparisons.
* The package itself works with SQLite and DuckDB. The programs of this run are in [`study/code/server_log/`](study/code/server_log), its plan is [`study/plan/PLAN_server_log.md`](study/plan/PLAN_server_log.md).

Three of twelve expectations failed, and one could not be measured ([`results_onay/tables/expectations.csv`](results_onay/tables/expectations.csv)). All tables with intervals: [`results_onay/tables/tables.md`](results_onay/tables/tables.md).

## Where it does not help

* **An answer within a minute.** Who sits beside the agent and answers at once has little use for a notice, and half of the answers to plans of agents came within 100 seconds. It is worth most where a proposal waits for a day or longer.
* **Averages, groups and joins.** Our service does not decide them from the log. It keeps a copy of the rows that the statement reads, brings it up to date from the log, and runs the preview query once for every change that may matter. The same holds for a selection through another table, unless the preview records the rows that were found there. With such a record a notice can also come while the list on the screen has stayed the same. Following the rows that were read saved nothing over running the previews again in a run with ten previews of three such kinds of our own, and it takes memory for every preview; a view maintenance engine was far faster there (1.3 against 70 milliseconds per change). With one preview of one of the kinds, watching was faster.
* **What the log must give.** Complete rows, in the order of the commits, and no transaction in the log before a new query sees it.
* **A column that the preview leaves out.** If its value changes, nobody is told: the comparison covers the preview as recorded, with the recorded rows of other tables, and no more.
* **An answer every ten seconds is enough.** Running all open previews again every ten seconds costs less than watching every change as soon as more than about 14 changes per second arrive in SQLite (100 previews, combined indexes), or 260 with a single index if the upkeep of log and index counts, more than about 9 in PostgreSQL, and more than one in DuckDB. We had expected at least one hundred for SQLite and DuckDB.
* **Many changes per second in DuckDB.** A step of the watcher takes tens of milliseconds there, for ten changes hardly longer than for one. Let it read the log once per second, not after every change. In two of six earlier repetitions it had been 1.7 and 2.5 times as slow as the rival; in the last run, planned for this question, no repetition was slow.
* **A statement that fails on the new data.** If a changed row makes a condition or a new value raise an error (`json_extract` on a text that is no JSON, for one), the preview does not hold, and until all previews are closed `news()` runs all of them again after each change.
* **Writes past the log.** If somebody changes the data where the log does not see it, only the check at the commit remains. One way in SQLite: an `INSERT OR REPLACE` or `UPDATE OR REPLACE` of another connection that removes a second row, through a UNIQUE column, writes no line for that row unless the connection has `PRAGMA recursive_triggers = ON`.

## Notebooks for Google Colab

[`Onay_Quickstart.ipynb`](Onay_Quickstart.ipynb) lets an agent propose, others write, and shows every notice. [`Onay_Benchmarks.ipynb`](Onay_Benchmarks.ipynb) repeats our measurements: it runs the tests in SQLite and DuckDB, checks both theorems on random previews, counts our numbers again from the stored rows, classifies all statements of the public corpus and repeats the analysis of the Eclipse tracker from the public file, one line each, PASS or FAIL. A processor is enough, and no sign-in to any service is needed.

## Repeating the experiments

### Hardware

| part | machine | time |
|---|---|---|
| package, verification, tables, figures | any computer with Python | minutes |
| all runs | Google Colab, high-memory runtime without a graphics processor: 8 virtual processors (AMD EPYC 7B12), 51 GB of memory, Python 3.13 | 114 minutes together |

No graphics processor was used.

### 1. Set-up and verification

```bash
git clone https://github.com/ilkimaydar/Onay && cd Onay
pip install ".[dev]"                  # pip install duckdb adds the tests in DuckDB
# both theorems against first principles, 34 kinds of previews in SQLite
python verify_onay_theory.py
# sources, unit tests, our numbers again from the raw rows, tables, figures
python verify_onay_harness.py
```

### 2. The runs

[`results_onay/runs.md`](results_onay/runs.md) is the table of the 9 runs with their commands and minutes, 114 minutes together. `python run_onay_benchmarks.py --run NAME` starts one inside [`study/`](study), the complete archive of the experiments. The data come from their public addresses with checksums.

### 3. Tables and figures from the stored results

```bash
python export_onay_tables.py       # results_onay/tables/tables.md
python plot_onay_figures.py        # results_onay/figures/*.pdf and *.png
```

### 4. Later runs

Three runs were made after the repository was first built, on another machine (2 virtual processors, 8 GB, shared with other work). [`study/README.md`](study/README.md#later-runs) says what each needs.

| run | what it computes | how to run it | what cannot be had from public files |
|---|---|---|---|
| CP5-U1 | a view maintenance engine (DBSP) against the watcher and against running previews again; previews that the log cannot decide; three sizes of the table | `python3 -B analyze.py ../../results/CP5-U1` in [`study/code/view_maintenance/`](study/code/view_maintenance) gives the table from the stored files; a new measurement uses `prep.py`, `run_u1.py` and Rust | the tracker data are fetched from their own public address, not stored here; times depend on the machine |
| CP5-U2, CP5-U3 | random histories: the watchers against a new run of the preview query, on the code supplied at that time | `sh study/code/jobs/CP5-U3.sh` (about 11 minutes, needs sqlglot and duckdb) | the planner of U2, which differs from that of U3 by one check, is not included; the number of comparisons depends on the machine |

`python tests/test_random_statements.py 2000` is a test of the package, not a run of ours behind a number: it draws databases and statements, runs each accepted statement for real on a copy of the database, and holds the preview and every notice against it.

## Results in this repository

* [`results_onay/tables/`](results_onay/tables): which previews the log decides alone, and for the others the smallest pair of tables that proves the contrary; the errors of the signals; what happens if a transaction stays open; the classes of the statements; what we had expected before the runs and what came. All as CSV, with `tables.json` (how each table is printed) and `tables.md`.
* [`results_onay/figures/`](results_onay/figures): the running example, the parts of the service, and three plots of the measurements.
* [`study/results/`](study/results): what every run wrote, one row per bulk write and waiting time and one per repetition of a time (not only means); [`study/results/numbers.json`](study/results/numbers.json) names the file behind each number of the runs before the later ones.

## Structure

* [`onay/`](onay): the package. `plan.py` (from a statement to its preview and its class), `watcher.py` (the two watchers), `hosts.py` (log and queries in SQLite and DuckDB), `service.py` (approvals, server for the Model Context Protocol), `guard.py` (what only the database can say about a statement), `selftest.py`.
* [`study/`](study): programs, plan, tests and results of the experiments; start with [`study/README.md`](study/README.md) and [`study/DATA_SOURCES.md`](study/DATA_SOURCES.md) (addresses, checksums and licences of all public data).
* [`project.json`](project.json) with name, author, version and addresses; [`sync_metadata.py`](sync_metadata.py) writes them into all other files.
* [`verify_onay_theory.py`](verify_onay_theory.py), [`verify_onay_harness.py`](verify_onay_harness.py), [`run_onay_benchmarks.py`](run_onay_benchmarks.py), [`export_onay_tables.py`](export_onay_tables.py), [`plot_onay_figures.py`](plot_onay_figures.py), [`figures/`](figures), [`tests/`](tests) (the notice against the statement itself, run on a copy of the database, on statements and writes that hypothesis draws, and on random databases and statements; the refused forms; versions, foreign keys, the server's messages; `python -m pytest tests`, where the test of the server is skipped without the package `mcp`).

## Questions and faults

Open an issue at https://github.com/ilkimaydar/Onay/issues with the statement, the output and the versions of Python, SQLite and sqlglot, or write to ilkim.aydar@udc.edu.

## Citation

<!-- project: citation -->
```bibtex
@software{aydar2026onay,
  author = {Aydar, Ilkim},
  title = {Onay: tells a person at once when the preview of a database change by an AI agent is no longer true},
  year = {2026},
  version = {0.1.0},
  url = {https://github.com/ilkimaydar/Onay},
  note = {a manuscript that describes the method is in preparation}
}
```
<!-- end -->

## Licence

Programs: [MIT](LICENSE). Texts, plans, figures and results: [CC BY 4.0](LICENSE-TEXTS.md), except the counts from MusicBrainz ([`study/results/CP5-S2/`](study/results/CP5-S2), [`study/tables/waiting_rows.csv`](study/tables/waiting_rows.csv) and the plot `waiting`), which stand under CC BY-NC-SA 3.0; [`THIRD_PARTY.md`](THIRD_PARTY.md) names all data of others.

## How it was made

Claude (Anthropic), a generative artificial intelligence system, wrote and ran the programs under the direction of the authors, who take full responsibility for the content.
