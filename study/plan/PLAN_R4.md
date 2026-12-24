# CP5, plan R4: the strongest rival with combined indexes

Written by the repair step on 2026-12-24 after a last reading of the text and before the job was started. All earlier results are known.

**Question.** The strongest rival tests the conditions as the watcher does and runs each touched preview again on the table. In CP5-R1 it had no index or one index on each column of the conditions. The conditions compare a median of six columns, so an administrator who knows the statements would create combined indexes. What does the watcher save against the rival then?

**What was known.** CP5-R1, SQLite, mean time per change, watcher against rival: 105 against 599 microseconds with 100 open previews (factor 5.7), 826 against 8,980 with 1,000 (10.9); 119 new runs in 8,000 changes. DuckDB: no difference, 3 new runs in 100 changes. The auditor measured one new run on the real Mozilla table with invented conditions: 43 milliseconds without an index, 67 with one per column, 7.0 on average and 0.14 in the median with one combined index more, 3.7 with three. From this he estimates a factor of about 2. Not known: the factor for the conditions of the experiment, and what the indexes add to each write.

**Setting.** `exp/run_combined.py` (copied from `run_rival.py`, which stays as it is): the same table (Mozilla, 388,806 bugs), the same 1,000 previews from the same seed, the same transactions and numbers of them, three repetitions, alone on the machine, the order of the ways by chance in each repetition. Ways: the watcher; the rival with no index, with one index per column, with one combined index, and with one combined index for each type of statement.
- *Type of a statement*: the set of columns that its condition compares with "=".
- *One combined index*: the columns that at least half of the open previews compare with "=", the most frequent first.
- *One for each type*: every type is the beginning of one index. The types are split into the smallest number of chains of nested sets, one index for each chain; within a step the column with more different values comes first; the columns excluded with "<>" stand at the end. This is the most favorable choice for the rival: it knows every open statement beforehand, and the indexes exist before the first change.
- SQLite with 100, 1,000, 10, and 1 open previews in this order, then DuckDB with 100 previews (watcher, no index, one for each type). At most 15 minutes; a setting counts only with all its repetitions.

**What is read off.** (1) As in R1: mean time per committed change after the commit; the fastest way of the rival counts, for each setting. (2) New: the mean time of the write itself in each way, because each index makes every write slower. (3) Whether all ways sent the same notices after the same changes. (4) Number of combined indexes and the share of previews that search with an index.

**What each outcome means for the text.** F is the factor of the fastest way of the rival against the watcher in SQLite with 100 open previews.

| Outcome | Text |
|---|---|
| two ways send different notices in one setting | a fault; nothing is printed before it is found |
| F below 1.25 | Section VI-D says that with combined indexes the rival is about as fast, and names what these indexes add to each write; the factors 5.7 and 10.9 leave the text; the gain that remains is that the watcher reads no table and needs no index |
| F from 1.25 to 3 | VI-D prints the new factors for 100 and 1,000 previews and what the indexes add to each write, in the same sentence |
| F above 3 | the same with the new factors |
| combined indexes are not faster than none | VI-D says "with no index, one on each column, or combined ones, whichever is faster", with the factors of this run |

In every case (a) the sentence "A combined index would narrow the gap." leaves, and the sentence on the strongest rival names the kinds of index that were tried; (b) the lines of SQLite in Fig. 5 for the watcher and the rival and the rows of SQLite in Table S6 come from this run, with the kind of index in the note; (c) abstract, introduction, and conclusion claim no speed against this rival, as before; (d) if DuckDB with 100 previews stays between 0.8 and 1.25, "both took the same time" stays, otherwise the factor is printed. If the job does not come back before the pause, the text of today stands, which names the indexes that were tried and says that a combined index would narrow the gap.

**Amendment 1, 2026-12-24T17:10:14Z, while the job runs and before its result was seen.** The time below which watching after each change is cheaper than a run of all previews every ten seconds (about 3,600 changes per second in SQLite) also rests on runs without an index or with one on each column. The job does not measure the run of all previews with combined indexes. So this sentence gets the words "without combined indexes", whatever the job shows.
