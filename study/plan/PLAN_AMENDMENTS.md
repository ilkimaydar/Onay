# Amendments to PLAN.md of CP5 (PLAN.md itself stays as hashed)

## Amendment 1 (2026-12-24T03:02Z, before any run of the experiments)
Seen before: nothing new except the measured answer times of TraceLab (319 plan answers, median 100 s; 666 answers to questions), which are inputs.
1. *Could the write have been proposed at t - w?* A pair of write and window counts only if at t - w the condition already selected at least half of the bugs of the write (list write: at least half of them existed). Without this rule a statement about a version that did not exist yet would count as an outdated preview. List writes are judged on the listed bugs that existed at t - w. The number of pairs that remain is reported.
2. *Changed last by somebody else.* A listed or newly listed row counts in the main count if the last transaction of the window that changed its listing is by another person than the writer. A preview is outdated by others from the first moment at which such a row exists.
3. Entries of the source that repeat the old value are dropped and counted.
4. First Eclipse (development), then the code is hashed, then Mozilla.

## Amendment 2 (2026-12-24T03:31Z, before any run of the cost experiment; seen before: tries on an invented small table, which showed that the program runs)
1. The conditions of the open previews take their columns from the real bulk writes, but their constants from the table as it stands at the start of the replay, and list 1 to 500 rows. The old constants select nothing any more, which would make watching and re-running look cheaper than they are.
2. Watching is measured in three forms: one query for each open preview, one query that evaluates the conditions of all open previews on the changed rows, one number for each preview (old and new rows). The second is the form that hypotheses H8 and H9 are about.
3. Each setting replays the changes for at most four seconds; the number of transactions is reported. In addition to reading the log after every transaction it is read after every tenth.
4. The service is the MCP revision of 28 July 2026 (Python SDK 2.3.0): a preview is a resource, the notice is its message "resource updated", the server looks at the log every 10 ms. Table: 100,000 invented bugs. One change in ten hits a listed row.
5. Two parts of experiment 1 (Eclipse, Mozilla) that were not in the plan are reported as pictures only: a curve over 18 windows, and real examples chosen by a fixed rule.

## Amendment 3 (2026-12-24T03:50Z, before any run of the jobs concerned)
1. DuckDB 2.0.1, the current release, is installed in the job's own package folder instead of using the 1.3.2 that Colab carries. Tried here: the 23 tests of the watchers pass and the 18 cases of held transactions give the same outcomes with both versions.
2. The large random test of the two theorems runs a fixed number of previews (one million in each of eight processes, seeds 101 to 108) instead of a fixed time, so that a second run gives the same counts.
Jobs CP-503b and CP-504c replace CP-503 and CP-504b, which had not started. Everything else is unchanged.

## Amendment 4 (2026-12-24T04:13Z, before any run of the job concerned)
The service now reads the log and the tables in one snapshot, and for statements that the log cannot decide it runs the preview query once before it sends a notice, as the design says. The delay is still measured with previews that the log decides. Job CP-503c replaces CP-503b, which had not started; nothing else is changed.
