# CP5, plan R5: all times of the section on cost once more, in one run and with one statistic

Written by the repair step on 25 December 2026 after the second reading (DELTA_CP5.csv, findings 01 to 06) and before the job was started. All earlier results are known.

**Why.** The times of Section VI-D come from three runs (CP5-S3, CP5-R1, CP5-R4). They mix medians and means, the run of all previews again had no combined indexes while the strongest rival had them, and in DuckDB the watcher took 1.7 and 2.5 times as long as the rival in two of the six repetitions with one hundred open previews. Words can name these gaps. One clean run can close them.

**What is known.** With 100 open previews, mean time per change after the commit, median of three repetitions:

| Run | SQLite, watcher | SQLite, rival | DuckDB, watcher | DuckDB, rival |
|---|---|---|---|---|
| CP5-S3 | 123 microseconds | not measured | 41 milliseconds | not measured |
| CP5-R1 | 105 | 599 (no index) | 29.6 | 29.8 |
| CP5-R4 | 107 | 111 (one combined index) | 67.3 (30.3, 67.3, 77.1) | 31.3 (29.8, 39.5, 31.3) |

In CP5-R4 the two slow repetitions of the watcher followed each other directly. In both the write itself, in which no way of watching takes part, also took twice as long (medians 11.3 and 11.9 milliseconds instead of 6.0), and in the repetition of the rival shortly before them one change in twenty took more than 96 milliseconds, against 34 otherwise. This points to the machine and proves nothing.

**Setting.** `exp/run_repeat.py`; table (Mozilla, 388,806 bugs), 1,000 previews, transactions, and numbers of transactions as in CP5-R1 and CP5-R4; alone on a machine of the same type (AMD EPYC 7B12), one process, one thread; at most 25 minutes.
- *Rounds.* Every round holds every setting once, DuckDB with 100 previews four times. The order of the settings in a round and of the ways in a setting is drawn by a random generator with the seed 5. Five rounds; no round is started that would not end in time; a setting counts with at least three rounds. So DuckDB with 100 previews gets up to 20 pairs of watcher and rival.
- *Ways.* The watcher; the strongest rival (tests the conditions, runs the touched previews again) with no index, one on each column, one combined, one combined for each type of statement; all previews again after each change with no index, one combined, one combined for each type; the write alone without the log, with the log, and with the log and each choice of indexes; the watcher that looks at the log after every tenth change; the watcher with fingerprints. DuckDB: no index, and once in each round the combined indexes for each type.
- *Warm-up.* The first five changes of a repetition fill the caches and are not counted, for "all previews again" the first one.
- *Statistic.* For every way the mean per committed change in a repetition, and of the repetitions the median, lowest, and highest. The cost of the log is the mean time of the write with the log minus the same without it. The cost of the indexes is the mean time of the write with log and indexes minus the same with the log. All of them over the same first 8,000 changes.
- *The machine.* Between any two repetitions the program does a fixed piece of work (a loop in Python, and the test of 100 conditions on one fixed row in DuckDB). For each repetition it stores processor time, waiting, garbage collections, and checkpoints, for DuckDB with 100 previews also the time of every single change.

**What is read off, and what each outcome means for the text**

1. *DuckDB, 100 previews.* q is the watcher's median over the rival's median (no index). If q lies between 0.9 and 1.1, the article says that both took about the same time. Otherwise it prints the factor. In both cases the article also says that in two repetitions of an earlier run the watcher took 1.7 and 2.5 times as long, and the supplement prints all times.
2. *The cause.* A repetition is slow if its mean is above 1.25 times the median of its setting and way. If the fixed work directly before or after it was slow too (above 1.25 times its median), the machine was slow. If not, the repetition itself was slow, and the supplement says what the stored counters show. If no repetition is slow, the supplement says that the slow ones did not come back in so many repetitions, names the facts above, and says that the cause was not proven.
3. *SQLite, strongest rival.* F is the fastest rival over the watcher, with 100 previews. F from 0.8 to 1.25: "about as fast". Otherwise the factor is printed.
4. *All previews again.* The article prints the time with the fastest choice of indexes and names the choice, Fig. 5 draws the fastest choice for each number of previews, and the comparison with a run of all previews every ten seconds uses the same value, also if watching is then cheaper only up to a few changes per second.
5. *Log and indexes.* Both are printed as differences of means, side by side.
6. *Which run is printed.* The values of this run replace those of CP5-S3, CP5-R1, and CP5-R4 in Sections V and VI-D, Fig. 5, and the tables on cost in the supplement, whatever they show. From CP5-S3 stay the delay of the notice over the protocol, the open transactions, and the judgment of the twelve expected outcomes, which were written for that run. If a value printed from this run differs from the earlier one by more than a factor of 1.25, the supplement names both.
7. *Faults.* If two ways send different notices for the same changes, nothing is printed before the fault is found. If fewer than three rounds end, the old values stay, with the words that the second reading asks for.

No outcome brings back a claim of speed. The manuscript claims exact notice without reading the tables and without an index of its own.
