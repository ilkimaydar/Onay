# CP5, addendum S to PLAN.md: the short set of runs

Written by the design step on 2026-12-24 before any of these runs. PLAN.md and its four amendments stay as they were hashed. The long jobs CP-502, CP-505, CP-504c, and CP-503c stay in the queue. Order 3 of the owner asks for runs that end early, so that the manuscript can be filled.

**What had been seen.** The development results on Eclipse (the first run of 24 December, 03:06Z), the answer times of the agent trace, trials of the programs on invented data, and one probe (CP5-S0): the edit dump of MusicBrainz has 17.5 GB and comes at 3 MB per second over one connection and at 8 MB per second over four; it is one single bzip2 stream; its first table, the edits, has 18 GB unpacked. No Mozilla result, no MusicBrainz share, no time of the cost experiment, and no class of a corpus statement had been seen.

## 1. Runs
| Name | Limit | Content |
|---|---|---|
| CP5-S1 | 30 min | Job CP-502 as it stands: waiting times, Eclipse, Mozilla. The four readings run in four processes and are saved one by one. |
| CP5-S2 | 29 min | Job CP-505 on a part of the edit dump: the download ends after 18 minutes. |
| CP5-S3 | 24 min | Job CP-503c, alone on its machine: held transactions, cost on the Mozilla tracker, delay of the notice. |
| CP5-S4 | 16 min | Job CP-504c: classes of the model-written statements, test of the classes, of the watchers, and of the two theorems. |

## 2. What is different from the plan
- **S1.** Nothing in the definitions. The intervals of the three other readings use their own seed, because these readings no longer run one after the other.
- **S2.** The part of the dump is fixed by a rule that does not look at any result (`mb.cpp`). The table of the changes lies in stretches of rising edit numbers. We take the longest stretch in which at most one row in 10,000 is missing, and count the proposals that were decided before its last edit was opened and opened at least 15 days after its first one (no such limit if it starts with the first edit). A change that took effect before the end was proposed before the end, and a proposal stays open for at most 14 days, so all changes that could overtake a counted proposal are known; exceptions are counted and printed. The votes stand at the end of the file. If they are not reached, nothing is said about votes. The manuscript names the part by its two dates.
- **S3.** Three repetitions of two seconds instead of five of four; both engines are measured in every repetition. The previews are taken once per engine and used again. Running the previews again is also measured on tables with an index on every column of the conditions, and the better way counts, as the plan says. The service runs twice for 25 seconds with 1, 10, and 100 open previews.
- **S4.** All statements are classified. At most 700 statements per class (plan: 3,000) are tested with walks of 40 states (60); the watchers are compared for 80 CPU seconds in each of eight processes (240), and the theorems on 60,000 previews in each of eight processes (1,000,000).

## 3. Which expected outcomes the short set can decide
| | In the short set | If it fails, the manuscript prints |
|---|---|---|
| H1, H2 | decided for the part of the dump that was read | the measured share; if fewer than one edit in 200 is overtaken, the introduction and the discussion say that voted edits are rarely overtaken |
| H3 | decided only if the whole file is read; otherwise the sentence about votes goes out | the measured share |
| H4 | decided for the part | both shares, and no sentence that calls the record of the site a confirmation |
| H5, H6, H7 | decided as in the plan, on all bulk writes of Mozilla | the table as it is; the text names the signal that does better than we expected |
| H8, H9 | decided, with wider ranges | up to which rate of changes watching is cheaper than running the previews again, for each engine |
| H10 | decided on two repetitions of 25 seconds | the measured delay |
| H11 | decided as in the plan (every statement is classified) | the measured share |
| H12 | decided on the smaller sample | the counterexample; the class is corrected in the text and the share is counted again |
The watchers must agree with a new run of the preview query in every comparison. One wrong answer stops the manuscript until its cause is found.

## 4. When a run is cut
S1 saves after each reading, S3 after each repetition of an engine. A reading or a repetition that is not complete does not count. If Mozilla does not end, the manuscript reports Eclipse as what it is, the tracker on which the analysis was developed.

## 5. Short and long
If the long runs end later, they replace the short ones where they are the better evidence (the whole dump with its votes, more repetitions); both are kept, and the manuscript says which one it prints.
