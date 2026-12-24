# The experiments behind Onay: programs, plan, data sources

Kept by Ilkim Aydar, University of the District of Columbia. A manuscript that describes the method is in preparation. Contact: ilkim.aydar@udc.edu

This folder holds what is behind our measurements: the service and its watchers, the programs of all experiments with their seeds, the plan that was fixed before the runs, and programs that try to break the theorems. **The results of the four runs follow**; each is added when it has been read.

## Start here
`python verify_onay_theory.py` and `python verify_onay_harness.py` at the top of the repository run the tests. A notebook that repeats the measurements comes with the results.

## Folders
| folder | content |
|---|---|
| `code/watch/` | the library: `plan.py` (from a statement to its preview and its class), `watcher.py` (the two watchers), `hosts.py` (log and queries in SQLite and DuckDB), `service.py` (server for the Model Context Protocol) |
| `code/exp/` | the experiments: `bugs.py`, `run_bugs.py` (bulk writes in two bug trackers), `windows.py` (how long people take to answer), `mb.cpp`, `run_mb.py` (voted edits of MusicBrainz), `run_cost.py`, `held.py`, `run_service.py` (cost, held transactions, delay of the notice), `reach.py` (classes of a public corpus of statements), `run_exact.py` (random test of the watchers) |
| `code/verify_theory.py`, `code/theory/` | both theorems checked by numbers in ten seconds; `check_criteria.py` decides random previews on small sets of states from first principles, `check_sql_previews.py` runs 31 kinds of previews in SQLite on every database of a small complete set, `make_examples.py` finds the smallest counterexamples |
| `code/tests/` | tests of the watchers, of the reader of the trackers, and of the MusicBrainz reader against a slow second program |
| `code/jobs/` | one script per run, as it was started |
| `code/recompute.py` | counts the printed numbers a second way from the raw rows, as soon as they are here |
| `tables/`, `theory/` | the finished tables on previews, and what the checks of the theorems wrote |
| `plan/` | the plan, its amendments, the addendum for the short runs, and the checksums that were taken before the runs |

## The library on its own
```python
import sqlite3
from watch.plan import Plan
from watch.hosts import SQLiteHost, Watch
db = sqlite3.connect(":memory:", isolation_level=None)
db.execute("CREATE TABLE bug(id INTEGER PRIMARY KEY, owner TEXT, status TEXT)")
db.executemany("INSERT INTO bug VALUES (?,?,?)", [(12, "ann", "open"), (17, "ann", "open"), (40, "ben", "open")])
schema = {"bug": ("id", ["id", "owner", "status"])}; host = SQLiteHost(db, schema); host.govern("bug")      # triggers write the log
plan = Plan("UPDATE bug SET owner = 'ben' WHERE owner = 'ann' AND status = 'open'", schema)
rows, parts = plan.preview(host.run); watch = Watch(host); watch.add(1, plan, parts); print(rows)            # what the approver reads
db.execute("UPDATE bug SET status = 'done' WHERE id = 17"); print(watch.step(), watch.open[1][2].diff)      # {1: False}: the preview does not hold any more, because of bug 17
db.execute("UPDATE bug SET status = 'open' WHERE id = 17"); print(watch.step())                              # {1: True}: it holds again
```

## By hand
```
cd code
python3 -m pytest -q tests                                                  # needs sqlglot, duckdb, pytest, hypothesis, numpy, g++
python3 verify_theory.py                                                    # both theorems, checked by numbers
python3 exp/run_bugs.py eclipse out --data data                             # downloads the trackers once (180 MB)
python3 -m watch.service my.db '{"bug": ["id", ["id", "owner", "status"]]}'  # the service over stdio, needs mcp
```
The exact commands of the runs stand in `code/jobs/`, the versions of all packages in `code/requirements.txt`.

## Data
All data are public and are fetched from their official addresses. Nothing of them is stored here. In our own rows a person is a running number. See `DATA_SOURCES.md`.

## Licence
Programs: MIT. Texts, plans and results: CC BY 4.0. See the front page of the repository; the data keep the licences of their owners.

## How this was made
Claude (Anthropic), a generative artificial intelligence system, wrote and ran the programs under the direction of the authors, who take full responsibility for the content.
