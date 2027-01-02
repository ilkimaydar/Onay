# PLAN of run CP5-U3: the random comparisons once more, after the last change of the planner

*This is a cleaned copy of the plan written before the run. Names of the AI sessions and of local folders are taken out; nothing else of substance is changed. Run names, seeds and numbers are as written then.*

Written 2027-01-01T21:46Z, before the run was started.

**Why.** After run CP5-U2 the planner's clock check was widened: SQLite reads a double-quoted "now" as the text 'now', and the check passed it (code/watch/plan.py, unfollowed()). The manuscript says that the random comparisons were repeated with the supplied code, so they are made once more with that code.

**What.** code/exp/run_exact.py, unchanged, with the arguments of CP5-R1 and CP5-U2: seeds 1 to 8, 80 seconds of processor time each, half in SQLite and half in DuckDB, one after the other (code/jobs/CP5-U3.sh). The hashes of the four files that decide the answers are in results/CP5-U3/code.sha256.

**Expected.** As in CP5-U2: no answer of the watcher differs from a new run of the preview query where the log decides, and no change is missed where it does not. The number of comparisons depends on the speed of the machine and is no outcome.

**Report.** Whatever comes: the counts of compared, wrong and needless cases go into the manuscript, in place of those of CP5-U2, or, if any answer is wrong, the claim changes. The results of CP5-U2 are kept.
