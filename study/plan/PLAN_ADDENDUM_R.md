# CP5, addendum R to PLAN.md: two runs after the blind review

Written by the design step on 2026-12-24 after a second reading of the text and before the job was started. All earlier results are known; what is known about the two questions here is said below.

## R1. The strongest rival
**Question.** A service can test the conditions of all open previews on the changed rows, as the watcher does, and then run each touched preview again on the tables. Its answers are right as well. What does the watcher save against it?
**Setting.** `exp/run_rival.py`: table, previews and transactions of the cost experiment (Mozilla, 388,806 bugs, 1, 10, 100 and 1,000 open previews). A change touches a preview if the new row satisfies its condition or if its key is among the rows that were shown or that the preview selects now. The watcher then runs the row query on the changed rows, the rival the whole preview query on the table, once without and once with an index on every column of the conditions; the faster way counts. Both replay the same first transactions (SQLite 10,000, 10,000, 8,000, 600; DuckDB 200, 200, 100, 16), three repetitions, alone on the machine.
**What is read off.** Mean time per committed change (the median hides the rare repeats; it is stored too), number of previews run again per change, and whether both ways sent the same notices at the same changes.
**What was known.** From the earlier runs that reading estimates at least 0.15 milliseconds more per change in SQLite with 100 previews and nothing visible in DuckDB. A rehearsal on an invented table of 4,000 bugs gave the same notices for both ways.
**What each outcome means for the text.**
| Outcome (100 previews) | Text |
|---|---|
| the two ways send different notices in one setting | a fault; nothing is printed before it is found |
| the rival needs less than 1.25 times the mean time of the watcher in both engines | the manuscript says that this rival is as exact and about as fast, and that the watcher's gain is that it reads no table |
| it needs 1.25 to 3 times the time in SQLite and less than 1.25 times in DuckDB | the factor for SQLite and "no difference in DuckDB", in the section on cost; abstract and introduction claim no speed against this rival |
| it needs more than 3 times the time in both engines | the factors, and one clause in the introduction |
In every case the rival gets a line in Fig. 5 or a sentence with its numbers, and Section VI-C says that it avoids both kinds of error.

## R4. Selections through other tables
**Claim, to be added as (e) of Proposition 1.** If a statement runs as a sequence of selections, each of which judges a row by the row itself and by the results of the earlier ones, the preview is mixable when it records all these results with their keys. Proof idea: with the recorded results fixed, every key has a set of contents of its own.
**Program.** `watch/plan.py`, class "chain": subqueries behind IN, NOT IN, EXISTS and NOT EXISTS (one equality with the outer row) and single values, inner joins on one equality each, nested to any depth; no groups, totals, first rows, outer joins, windows, no join in the statement itself. The inner results are recorded and watched like shown rows.
**What is read off.** (1) How many of the 448 UPDATE and DELETE statements of the last class have this form. (2) The mixing test of the corpus on up to 700 of them with the recorded results as a part of the preview: every counterexample is printed, and the class is then corrected. (3) The random test of the watchers (eight processes of 80 seconds) with such statements among the others: no wrong answer. (4) `check_sql_previews.py` with three new lines (rows found, rows missing in another table, with the inner rows recorded; average with the number of its values).
**What was known.** On complete small sets of databases the two new kinds of previews are decided by the new rows (this program, here, 10 seconds), and that reading found the same for chains of two inner selections. A random test of 24 seconds here gave no wrong answer. The number in (1) is not known.
**What each outcome means for the text.** The share of statements for which the new rows suffice is printed twice: as before (93 percent, only the shown rows and values), and with the inner rows recorded. Table II, Table V, Proposition 1, the abstract and the introduction say that selections through other tables qualify when the preview also records the rows found there, and that such a notice also comes when a recorded row changes and the selection does not. If (2) finds a counterexample that the form explains, the form is narrowed and the number counted again; if (3) finds a wrong answer, nothing of R4 is printed.
