# CP5 run plan U1: view maintenance baseline, watching of read rows, table size

*This is a cleaned copy of the plan written before the measured runs. Names of the AI sessions and of local folders are taken out; nothing else of substance is changed. Run names, seeds and numbers are as written then.*

Written 2027-01-01T15:06Z, before any measured run of this plan. A compile of the DBSP crate and a probe of which
queries Turso 0.8.4 can keep as materialized views came before it; neither measured anything on the tracker data.

Why: a test reader of our own (an AI session) asked for (a) an incremental view maintenance engine that
keeps the preview and compares it, and (b) the cost of watching the read rows, which was never timed. The paper also
states that the size of the table plays no role for a step of the watcher, which no run had measured.

## Machine and software
One machine: 2 virtual CPUs (Intel Xeon at 2.30 GHz), 8 GB, shared with other work. Python 3.13, SQLite 3.55.0,
DuckDB 2.0.1 (one thread), Rust 1.100.1, DBSP crate 0.401.0 (MIT or Apache-2.0), one worker, in-process circuit.
Every measured command runs under one lock for measured work, with `nice -n 19`. Times of this run are compared
only with times of this run.

## Data
github.com/ansymo/msr2013-bug_dataset, commit f5084232f88b1b92d60c8492be5f0737fac320f7, Mozilla, data/v02. The 24
file checksums equal those of CP5-S1. Table: the tracker before its last 20,000 transactions (388,806 rows). The
replayed changes are the first transactions after that point, in commit order, as in CP5-R1/R5.

## Engine of view maintenance: why DBSP
The test reader named DBSP and pg_ivm. pg_ivm needs a database server, which may not run on this machine. Turso 0.8.4
(DBSP-based materialized views inside an SQLite rewrite, experimental) rejected HAVING, subqueries in IN and joins
with a grouped subquery in a probe, so it cannot express part B. DBSP is the engine the paper already cites; its
circuits are written by hand here (no SQL compiler), which is the favorable case for the rival.

## Part A. Previews of the log-decidable kind (same workload as Table S5)
Previews: those of run_cost.statements(seed 1), n in {1, 10, 100, 1000}. Log with old and new rows in SQLite.
Ways: (W) the watcher, one query for all conditions; (R) affected previews again, once with no index and once with
the single combined index (run_combined.design "one"), the better one reported per n; (D-old) DBSP reading old and
new rows, no table inside the engine; (D-new) DBSP reading new rows only, which keeps the table inside the engine.
DBSP evaluates all n conditions in one operator, as the watcher's single query does.
Measured per committed change: time after the commit, including the reading of the log. Per way: resident memory added
by the open previews, and the time to open them. Replayed changes: 10,000 (n = 1, 10), 8,000 (n = 100), 600
(n = 1,000), for every way. 3 repetitions, random order within a repetition; reported: median over repetitions of the
mean per change after 5 warm-up changes, with lowest and highest.

## Part B. Previews that the log cannot decide
Three templates, named in the paper's Table II as "no": (T1) rows of a component whose owner has more than k rows in
the same status; (T2) all duplicates (equal title) in a product but the first; (T3) rows of a product and status
older (smaller number) than the average of that group. Constants: product, component, status of random bugs, k in
{1, 5, 20}; kept if the preview lists 1 to 500 rows; seed 1. The templates are ours, not observed statements.
n in {1, 10} for all ways, n = 100 for DBSP.
Ways: (WR) the service: watch the rows read, run the preview query to confirm; SQLite and DuckDB. (RA) run every
preview again after every commit; SQLite with and without an index per template, DuckDB. (D) one DBSP circuit per
template with incremental joins and aggregates, new rows only (table inside).
Measured as in part A, and the confirming runs per change and the share of them that found the preview unchanged.
Changes per repetition: as many as fit the limit, at most 200, the same for all ways of one n. 3 repetitions.

## Part C. Size of the table
n = 100 previews of part A, ways W, R (single combined index) and D-new, table of about 80,000, 389,000 and
1,500,000 rows. The small table keeps every bug that a preview lists or a replayed change touches and fills up with
random others; the large table adds copies of rows under new numbers and a product that no preview names. 3
repetitions of 4,000 changes.

## Checks
Every way must send the same notices (change number, preview, holds) as the others at the same n; in part B the
ground truth is RA, a full run of the preview query after every change. A difference stops the analysis until found.

## Expectations, fixed here (reported whether they hold or not)
1. All ways send the same notices.
2. D-old takes less time after a change than W for every n.
3. D-new adds at least ten times the memory of W at n = 100.
4. In part B at n = 10, D takes at most a tenth of the time of WR.
5. In part B at least half of the confirming runs find the preview unchanged.
6. In part C, W at 1,500,000 rows takes at most 1.25 times as long as at 80,000 rows.

## What counts for or against the paper
The claim that qualifying previews need no table and no view engine counts as supported if W sends the notices of D
and R (1) while holding no table (3). If D-old or D-new is more than twice as fast as W at n = 100, the paper must say
that view maintenance is the faster way and not present the watcher as the cheapest. If expectation 4 holds, the paper
must say that for previews the log cannot decide, view maintenance is the better tool than watching read rows. If
expectation 6 fails, the sentence on table size is removed or narrowed.

## Limit
About 60 minutes of compute in all, compile included; memory under 2.5 GB. A way that does not fit is reported as not
measured.
