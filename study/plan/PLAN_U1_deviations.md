# CP5 run plan U1: deviations

*This is a cleaned copy of the deviations from plan U1, written as the run went. Names of the AI sessions and of local folders are taken out; nothing else of substance is changed. Run names, seeds and numbers are as written then.*

PLAN_U1.md is unchanged. Everything here was written before the first measured run.

- D1 (part C, large table). The plan says "copies of rows under new numbers and a product that no preview names". The added rows
  instead carry the value "pad" in every governed column and a made title, so that no condition of any preview can list them.
- D2 (engine). The table is loaded into DBSP in parts of 100,000 rows, not in one batch, to keep peak memory under the limit.
- D3 (part A, added). The watcher on DuckDB is also timed at n = 1 and n = 100 (200 and 100 changes). Descriptive only.
- D4 (part B, added). At n = 100, repetition 0 also runs every preview query again after every change, as a check of the notices.
- D5 (part B, way WR). The measured way brings its copy of the read rows up to date from the changes just read. The service in
  code/watch/service.py reads the tables again after each confirming run. The measured way is to be put into the service;
  if it is not, the paper must say that the times are not those of the service.
- D6 (code version). The library is measured from jobs/CP5-U1/code_snapshot (checksums in jobs/CP5-U1/code_snapshot.sha256),
  taken while code/watch was still being changed.
- D7 (order of running). The parts and repetitions run in the fixed order A0, B0, C0, A1, B1, C1, A2, B2, C2 under one entry of the
  shared lock (the queue was long), not as nine entries. The order of settings and ways inside a part is random, as planned.
- D8 (engine, after part B had run twice). The check of the initial views failed for the templates: the DBSP views of T1 and T3 began
  without 987 rows that the database lists at n = 10 and n = 100 (weight -1), although the notices of all ways were the same. Cause
  in our harness: a transaction of joins and aggregates can give its change in several pieces, and the output operator kept only one.
  The template circuit now uses the accumulated output (the first program is not in this copy). The selection circuits of parts A
  and C are unchanged, and their checks held. The DBSP rows of part B of repetitions 0 and 1 are run again with the repaired
  program (partB_dbsp_rep0.json and _rep1.json) and replace those of the first program, which stay on file.
- D9 (part B, number of previews; found after the runs). The generator finds only 10 previews that list 1 to 500 rows and differ
  from each other, because only three products give such a preview of template T2. The setting named n = 100 therefore held the same
  10 previews as n = 10, with 200 changes instead of 60. It is reported as 10 previews with 200 changes; n = 100 is not measured.
- D10 (checks). The notices of the DuckDB watcher in part A were not compared: it ran fewer changes and only a hash is stored.
  The check of the notices of "n = 100" in part B compares DBSP with one run of "again".
- D11 (software, found after the runs). The plan names SQLite 3.55.0. The Rust program of the DBSP rows links the
  SQLite of the system (3.45.1, through rusqlite 0.32) and reads the log and applies the changes with it; the watcher
  and the reruns use Python's SQLite 3.55.0. The times of the DBSP rows include its read of the log. The supplement
  says so.
