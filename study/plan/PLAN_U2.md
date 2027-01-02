# PLAN of run CP5-U2: the random comparisons again, on the code as supplied

*This is a cleaned copy of the plan written while the run was going, before any of its logs was read. Names of the AI sessions and of local folders are taken out; nothing else of substance is changed. Run names, seeds and numbers are as written then.*

Written 2027-01-01T20:57Z, while the run was already started and before any of its eight logs was read. Seen before: one trial of 6 seconds of the same program (5,040 comparisons, none wrong).

**Why.** A second test reader of our own (an AI session) noted that the random comparisons of the manuscript (348,144 and 32,448, run CP5-R1) were made before the planner was repaired. This run repeats them on the supplied code.

**What.** code/exp/run_exact.py, unchanged, with the arguments of CP5-R1: seeds 1 to 8, 80 seconds of processor time each, half in SQLite and half in DuckDB, one after the other (code/jobs/CP5-U2.sh). The hashes of the four files that decide the answers are in results/CP5-U2/code.sha256.

**Expected.** No answer of the watcher differs from a new run of the preview query where the log decides, and no change is missed where it does not. The number of comparisons depends on the speed of the machine and is no outcome.

**Report.** Whatever comes: the counts of compared, wrong and needless cases go into the manuscript or, if any answer is wrong, the claim changes.
