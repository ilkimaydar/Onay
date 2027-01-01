# The experiments behind Onay: programs, plan, data sources, results

Maintained by Ilkim Aydar, University of the District of Columbia. A manuscript that describes the method is in preparation. Contact: ilkim.aydar@udc.edu

This folder holds what is behind our measurements: the service and its watchers, the programs of all experiments with their seeds, the raw result of every run, the plan that was fixed before the runs, and programs that try to break the theorems.

## Start here
The notebook `Onay_Benchmarks.ipynb` at the top of the repository repeats the main measurements and says PASS or FAIL for each number. `python verify_onay_theory.py` and `python verify_onay_harness.py` run the tests and count our numbers again from the stored rows.

`code/` holds the programs as they ran. The package in [`../onay/`](../onay) has been repaired since: its planner and service refuse statements whose preview would not be true to them (see the front page).

## Folders
| folder | content |
|---|---|
| `code/watch/` | the library: `plan.py` (from a statement to its preview and its class), `watcher.py` (the two watchers), `hosts.py` (log and queries in SQLite and DuckDB), `service.py` (server for the Model Context Protocol) |
| `code/server_log/` | the run on the log of a PostgreSQL server: `pgoutput.py` reads the server's log, `pgwatch.py` connects it with the watcher, `run.py` is the whole measurement, `evaluate.py` prints every number from `results/CP5-60c/result.json`. `python3 run.py out --rehearsal` runs the course without a server, on a stand-in. `bash job.sh` installs PostgreSQL and starts it, but only in a Colab machine with eight processors and with the variable `PGLOG_GO` set to a line such as `GO 2026-12-25T22:38:00Z`; everywhere else it only rehearses |
| `code/exp/` | the experiments: `bugs.py`, `run_bugs.py` (bulk writes in two bug trackers), `windows.py` (how long people take to answer), `mb.cpp`, `run_mb.py` (voted edits of MusicBrainz), `count_notices.py` (when the first notice came after a day, and which ones were taken back; counted afterwards from the public files of the trackers), `run_moments.py` (the same conditions at random moments), `run_cost.py`, `run_rival.py`, `run_combined.py`, `held.py`, `run_service.py` (cost, cost against a service that runs the touched previews again, the same service with four choices of indexes, held transactions, delay of the notice), `reach.py` (classes of a public corpus of statements), `run_exact.py` (random test of the watchers) |
| `code/verify_theory.py`, `code/theory/` | both theorems checked by numbers in ten seconds; `check_criteria.py` decides random previews on small sets of states from first principles, `check_sql_previews.py` runs 34 kinds of previews in SQLite on every database of a small complete set, `make_examples.py` finds the smallest counterexamples |
| `code/tests/` | tests of the watchers, of the reader of the trackers, and of the MusicBrainz reader against a slow second program |
| `code/jobs/` | one script per run, as it was started |
| `code/recompute.py` | counts our numbers a second way from the raw rows; it shares no code with the program that wrote them first |
| `results/` | one folder per run with `result.json` and its raw rows: `CP5-60c` the run on PostgreSQL with messages recorded from the server, `CP5-S1` bug trackers and waiting times (`notices_*.json`: the notices of every preview within a day), `CP5-S2` MusicBrainz, `CP5-S3` cost, held transactions and service, `CP5-R1` the cost against the strongest rival, the statements of the corpus and random tests, `CP5-R3` the conditions at random moments, `CP5-R4` the strongest rival with no index, one index per column, one combined index, and one for each type of statement (its times for SQLite take the place of those in `CP5-R1`), `CP5-S4` an earlier count of the statements (no number of ours comes from it); `numbers.json` names the file behind each number |
| `tables/`, `theory/` | rows behind the tables and plots, and what the checks of the theorems wrote |
| `plan/` | the plan, its amendments, the plan of the run on PostgreSQL (`PLAN_server_log.md`), the addenda for the short runs (S) and for the later runs (R, R3, and `PLAN_R4.md`), and the checksums that were taken before the runs |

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
python3 recompute.py ../results                                             # our numbers once more from the raw rows
python3 exp/run_bugs.py eclipse out --data data                             # downloads the trackers once (180 MB)
python3 -m watch.service my.db '{"bug": ["id", ["id", "owner", "status"]]}'  # the service over stdio, needs mcp
```
The exact commands of the runs stand in `code/jobs/`, the versions of all packages in the results and in `code/requirements.txt`.

## Data
All data are public and are fetched from their official addresses (`data_files.csv`). Nothing of them is stored here except counts and rows of our own analysis. In our own rows a person is a running number. See `DATA_SOURCES.md`.

## Licence
Programs: MIT. Texts, plans and results: CC BY 4.0. See the front page of the repository; the data keep the licences of their owners.

## How this was made
Claude (Anthropic), a generative artificial intelligence system, wrote and ran the programs under the direction of the authors, who take full responsibility for the content.
