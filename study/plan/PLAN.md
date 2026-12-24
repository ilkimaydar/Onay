# PLAN of CP5, version 2, written before any run
the design step, 2026-12-24T03:00Z (clock read before writing).
For the design `DESIGN.md` (version 2) and the theory `theory/THEORY.md`. It replaces PLAN.md of 26 November and its six amendments, none of whose version-2 runs came back. Nothing of the old results is used in the new paper.

## 0. What I had seen before writing this
Sizes and formats of the inputs only: the Eclipse tracker has 165,547 bugs, 812,586 later changes of ten columns in 9.6 years, and 706 runs of ten or more equal changes by one person with at most 5 seconds between neighbours (734 with 15 s, 917 with 60 s). The public page of TraceLab (all waits for a person: median 1.4 minutes, 90 percent under 15 minutes). The documentation and the source code of MusicBrainz. No share of outdated previews, no error of any method, no time was computed.
Development data: Eclipse. Confirmation: Mozilla (its files are only counted, not analysed, until the code is hashed). The method has no parameter to tune.

## 1. MusicBrainz: real approvals (RQ1, job CP5-05 after the probe CP5-01)
- Source: newest `mbdump-edit.tar.bz2` of data.metabrainz.org, SHA-256 compared with its SHA256SUMS; CC BY-NC-SA 3.0; only sums leave the job, no names, no editor numbers.
- Proposals: edits of the types "Edit" of artist, label, release group, release, work, place, recording, area, instrument, series, event (2, 11, 21, 32, 42, 62, 72, 82, 132, 141, 151), not automatic, opened from 2011-06-01, closed before 2026-12-01.
- Changes: applied edits of the same types, automatic ones included, at their closing time, column by column; applied merges and deletions make an entity vanish.
- A proposal is **overtaken** at t if at t the current value of a column that it changes is neither its stored old nor its new value, or the entity is gone. (The site's own three-way rule; the stricter rule "not the old value" is reported beside it.)
- Reported: share overtaken before the decision, per year and per length of the wait; for these the part of the wait still to come and the votes cast afterwards; votes on overtaken proposals as a share of all votes; agreement between "overtaken at the decision", computed from the log alone, and the recorded outcome (failed dependency 4, failed prerequisite 6) among proposals that came to be applied (2, 4, 6).
- Hypotheses. **H1** at least 0.5 percent of the decided proposals are overtaken. **H2** half of them are overtaken with at least a quarter of the wait still to come. **H3** at least one in ten gets a vote afterwards. **H4** the log alone finds at least 80 percent of the recorded failures and marks at most 0.5 percent of the applied proposals.
- It is a census, so no test is made; the spread is shown by year.

## 2. Bulk writes in bug trackers (RQ1 and RQ2, job CP5-02)
- Source: github.com/ansymo/msr2013-bug_dataset, commit f5084232f88b1b92d60c8492be5f0737fac320f7, files data/v02 with SHA-256. Mail addresses of owners become numbers when the file is read. The column cc is left out (a list of people).
- Table bug(id, product, component, version, op_sys, priority, severity, status, resolution, owner, title). The row appears at `opening` with its first values. Changes of one bug by one person in one second are one transaction; order by second, person, bug.
- **Bulk write**: one person gives at least ten bugs the same new value in the same column, with at most five seconds between neighbours. Runs of the same person on the same bugs within a minute are one write with several columns; of two runs that share more than half of the smaller one, the larger stays. Its time t is that of its first change.
- **Statement**: UPDATE with the conjunction of all columns (title excepted) that have at most three different values among the bugs just before t, plus "column differs from the new value". If this condition selects exactly these bugs, the write is a *condition write*, otherwise a *list write* (`id IN (...)`). Taking the most special condition lets as few rows enter as possible. Second reading: conditions are dropped one by one (op_sys, severity, priority, version, resolution, component, product, status, owner) while the selection stays the same.
- **Preview**: id, title, the columns of the condition, old and new values. Variants: without title; all columns.
- **Question for each write and each window w**: the preview was taken at t - w; does it hold at t, when was it first outdated? Windows: 1 and 10 minutes, 1 and 8 hours, 1, 3, 7 and 30 days, and the measured ones of Section 3 (their 100 percentiles).
- Main count: rows whose listing was changed last by somebody else than the writer. (People prepare their own bulk writes.) All changes: beside it.
- **Ways to notice**: ours; any write to the table; any changed row that satisfies the condition before or after, fires once; the same if a used column changed, fires once (our version 1); versions of the listed rows, any column; versions of the listed rows, listed columns; run the preview again every 1 min, 10 min, 1 h; nothing before the commit. Errors at the decision: *missed* (outdated, not said) and *false* (holds, said to be outdated), delay after the first difference.
- **Without a check**: rows that a re-run changes though the preview did not list them so; rows that a replay overwrites though their values had changed.
- Control: for 200 writes drawn with seed 1 the statements are run by SQLite on the rebuilt table before and after, and must give the same answers.
- Hypotheses (Mozilla, condition writes, others' changes). **H5** overtaken: below 1 percent at one minute, at least 5 percent at one day. **H6** at one day the table notice is false for at least 90 percent, the predicate notice for at least 5 percent of the previews that hold. **H7** versions of the listed rows miss at least 20 percent of the outdated previews. The watcher itself makes no error; that follows from Theorem 1 and only tests the program.
- Intervals: 95 percent, bootstrap over persons, 2,000 samples, seed 1.

## 3. How long people take (job CP5-04)
- TraceLab v0.0.1 (CC BY 4.0, SHA-256 of the release): time from the call of `ExitPlanMode` (the agent shows a plan and waits for a yes) to its result; `AskUserQuestion` beside it. AIDev (Hugging Face hao-li/AIDev, CC BY 4.0, revision printed): from opening to merge of pull requests by agents. Reported: percentiles. No hypothesis.

## 4. Cost (RQ3, jobs CP5-03 and CP5-06, alone on the machine)
- Table and stream: Mozilla tracker without its last 20,000 transactions, which are then replayed. SQLite (file, WAL) and DuckDB (file). Open previews n = 1, 10, 100, 1,000 drawn (seed 1) from the mined statements.
- Compared: writes alone; with log; with our watcher on new rows (each preview query on the changed rows); with the same behind a hash table on one constant of each condition; with the fingerprint on old and new rows; every preview run again after each transaction; every tau seconds. For the re-runs the tables have an index on every column of the conditions, and the better of with and without index counts.
- Reported: time per committed transaction (median, 95th percentile), bytes per open preview, the write rate at which watching costs as much as re-running every 10 s. Five repetitions in changing order; median and range.
- Held transactions: two connections in one process; ways: write transaction open from preview to approval; snapshot open, write at approval; check at commit; events: other row written, listed row changed, listed row deleted, new matching row, change undone. Reported: who waits, who fails, does the commit equal what was shown and what a run at that moment would do.
- Service: MCP server over stdio (Python SDK, version printed), a preview is a resource; two writer processes, 50 commits per second, 1, 10 and 100 open previews, 60 s each, three repetitions: delay from commit to arrival of the update message.
- Hypotheses. **H8** at 100 open previews the watcher adds less than 1 ms per transaction in SQLite. **H9** at 100 open previews watching is cheaper than re-running every 10 s up to at least 100 writes per second in both engines. **H10** 95 percent of the messages arrive within 100 ms.

## 5. Reach (RQ4, job CP5-04)
- Corpus: gretelai/synthetic_text_to_sql (Apache-2.0, written by language models), all statements that parse as UPDATE, DELETE or INSERT, revision and SHA-256 printed.
- Classes by syntax: row condition; first n; largest or smallest value; looked-up value; rows of other tables (join, semi-join, anti-join); totals of other rows; rest. Assumed: the preview shows the compared columns.
- Test of the classifier: statements whose own table definitions can be built are run by SQLite on random small contents; pairs of states with equal previews are mixed (Theorem 1). A counterexample in a class that should be mixable is an error of the classifier.
- Hypotheses. **H11** at least 75 percent of the UPDATE and DELETE statements need only the new rows. **H12** no counterexample in these classes.

## 6. Test of the program (in every job, and larger in CP5-04)
Random statements of all watchable classes, random histories with NULLs, deletions, re-insertions, key changes and changes that undo each other; after every transaction the watcher is compared with a full re-run in SQLite and in DuckDB. Goal 100,000 comparisons, none wrong.

## 7. Rules
- One run per job counts. A crashed job is repeated with the same code after the cause is written down. Any later change of definitions is an amendment with date and reason, and the manuscript says it if it changes a reading.
- Stop rules: those of DESIGN.md, Section 6.
- All hypotheses are reported, also those that fail.
