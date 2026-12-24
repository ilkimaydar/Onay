# Our tables
Written by `export_onay_tables.py` from the files in this folder. "open": this run was not finished when the version was made.

**previews** (`previews.csv`)

| Preview | new | both |
|---|---|---|
| selected rows, condition on the row alone | yes | yes |
| insertion of rows with given keys | yes | yes |
| all rows that a statement reads | yes | yes |
| first rows of an order, ordering value shown | yes | yes |
| rows with the largest value, value shown | yes | yes |
| condition with a looked-up value, value shown | yes | yes |
| rows found or missing in another table, those rows recorded | yes | yes |
| number of selected rows, sums (empty sum: 0) | no | yes |
| first rows of an order and the number of all | no | yes |
| average and the number of its values | no | yes |
| the second block without what it records | no | no |
| averages, extreme values alone, distinct counts | no | no |
| rows compared with an average or a count | no | no |
| rows found or missing in another table | no | no |
| all duplicates but the first | no | no |

**signals** (`signals.csv`)

| Signal | Eclipse: missed | Eclipse: false | Mozilla: missed | Mozilla: false |
|---|---|---|---|---|
| **Watcher (ours)** | 0 | 0 | 0 | 0 |
| any write to the table | 0 | 100 | 0 | 100 |
| write under the condition | 0 | 4 [0, 8] | 0 | 5 [1, 12] |
| versions of listed rows | 39 [17, 58] | 3 [0, 6] | 40 [21, 61] | 4 [0, 9] |
| run again every 10 minutes | 0 | 1 [0, 5] | 4 [0, 13] | 3 [0, 8] |
| run again every hour | 11 [0, 27] | 3 [0, 7] | 12 [0, 24] | 3 [0, 9] |
| commit only | 100 | 0 | 100 | 0 |

**held** (`held.csv`)

| Engine | While the person reads | Other writers | A listed bug is closed | A matching bug is filed | A change is undone |
|---|---|---|---|---|---|
| SQLite | write transaction stays open | are refused | cannot happen | cannot happen | cannot happen |
|  | snapshot stays open, write after the approval | go on | refused, database is locked | refused, database is locked | refused, database is locked |
|  | nothing stays open, check at the commit | go on | refused | refused | commits what was shown |
| DuckDB | write transaction stays open | go on | commits the outdated view | commits the outdated view | commits what was shown |
|  | snapshot stays open, write after the approval | go on | commits the outdated view | commits the outdated view | commits what was shown |
|  | nothing stays open, check at the commit | go on | refused | refused | commits what was shown |

**reach** (`reach.csv`)

| Class | Example | Number | Percent | Exact |
|---|---|---|---|---|
| condition on the row | status = 'open' | 5,625 | 92.2 | yes |
| first n rows in an order | ORDER BY price LIMIT 5 | 1 | 0.0 | yes |
| largest or smallest value | year = (SELECT MIN(year) ...) | 28 | 0.5 | yes |
| rows or value of an inner selection, recorded | customer IN (SELECT id ...) | 266 | 4.4 | yes |
| totals, groups, other joins | price > (SELECT AVG(price) ...) | 182 | 3.0 | no |

**counterexamples print** (`counterexamples_print.csv`)

| Preview | Log | Start in which the preview stays valid | Start in which it becomes outdated | Same write in both |
|---|---|---|---|---|
| first row of an order, ordering value not shown | old and new rows | t: 3(0,0) | t: 3(0,1) | t1 becomes (NULL,1) |
| rows with the largest value, value not shown | old and new rows | t: 3(0,1) | t: 3(0,0) | t1 becomes (NULL,0) |
| rows above the average | old and new rows | t: empty | t: 2(0,0) | t1 becomes (NULL,1) |
| condition on the number of rows | old and new rows | t: empty | t: 2(0,0) | t1 becomes (NULL,0) |
| all duplicates but the first | old and new rows | t: empty | t: 2(0,0) | t1 becomes (0,0) |
| number of selected rows | new rows | t: 1(1,0) 2(0,0) | t: 1(0,0) | delete t1 |
| number and sum | new rows | t: 1(1,0) 2(0,0) | t: 1(0,0) | delete t1 |
| sum | new rows | t: 1(0,0) 2(0,1) | t: 1(0,1) | delete t1 |
| first row and number of all | new rows | t: 1(0,0) 2(1,0) 3(0,0) | t: 1(0,0) 2(0,0) | delete t2 |
| average | old and new rows | t: 1(0,0) 2(0,0) | t: 1(0,0) | delete t1 |
| largest value alone | old and new rows | t: 1(0,0) 2(0,0) | t: 1(0,0) | delete t1 |
| number of different values | old and new rows | t: 2(0,0) | t: 2(0,1) | t1 becomes (0,0) |
| whether a row is selected | old and new rows | t: 1(0,0) 2(0,0) | t: 1(0,0) | delete t1 |
| rows found in another table | old and new rows | t: empty; u: empty | t: empty; u: 0(1) | t1 becomes (0,0) |
| rows missing in another table | old and new rows | t: empty; u: 0(0) | t: empty; u: empty | t1 becomes (0,0) |
| looked-up value not shown | old and new rows | t: empty; u: empty | t: empty; u: 0(0) | t1 becomes (0,0) |

**previews** (`previews.csv`)

| Preview | new | both |
|---|---|---|
| selected rows, condition on the row alone | yes | yes |
| insertion of rows with given keys | yes | yes |
| all rows that a statement reads | yes | yes |
| first rows of an order, ordering value shown | no | no |
| rows with the largest value, value shown | no | no |
| condition with a looked-up value, value shown | no | no |
| rows found or missing in another table, those rows recorded | no | no |
| number of selected rows, sums (empty sum: 0) | no | yes |
| first rows of an order and the number of all | no | no |
| average and the number of its values | no | yes |
| the second block without what it records | no | no |
| averages, extreme values alone, distinct counts | no | no |
| rows compared with an average or a count | no | no |
| rows found or missing in another table | no | no |
| all duplicates but the first | no | no |

**expectations** (`expectations.csv`)

| No. | Expected | Result | Held |
|---|---|---|---|
| 1 | At least 0.5 percent of the voted edits are overtaken before the decision. | 1.26 percent, by other editors 0.43 percent | yes |
| 2 | For half of them at least a quarter of the wait is still to come. | 47 percent | no |
| 3 | At least one overtaken edit in ten receives a further vote. | not measured, the votes stand behind the part of the dump that was read | -- |
| 4 | The log alone finds at least 80 percent of the recorded failures and marks at most 0.5 percent of the applied edits. | 77 and 0.17 percent | no |
| 5 | Mozilla, statements with a condition: below 1 percent overtaken after one minute, at least 5 percent after one day. | 0.0 and 25 percent | yes |
| 6 | Mozilla, one day: a signal on any write is false for at least 90 percent of the valid previews, a signal for writes under the condition for at least 5 percent. | 100 and 5.3 percent | yes |
| 7 | Mozilla, one day: row versions miss at least 20 percent of the outdated previews. | 40 percent | yes |
| 8 | With 100 open previews watching adds less than one millisecond per change in SQLite. | 107 microseconds (median) | yes |
| 9 | With 100 open previews watching is cheaper than running all previews every ten seconds, up to at least 100 changes per second in both engines. | 3,564 and 1 changes per second | no |
| 10 | 95 percent of the notices arrive within 100 milliseconds. | 14.5 milliseconds | yes |
| 11 | At least 75 percent of the generated UPDATE and DELETE statements need only the new rows. | 93 percent | yes |
| 12 | No statement of these classes gives a counterexample. | 0 counterexamples | yes |

**variants** (`variants.csv`)

| Waiting time | Eclipse: our main count | Eclipse: without title | Eclipse: all columns | Eclipse: general condition | Mozilla: our main count | Mozilla: without title | Mozilla: all columns | Mozilla: general condition |
|---|---|---|---|---|---|---|---|---|
| 1 min | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| 10 min | 5 | 5 | 5 | 5 | 2 | 2 | 2 | 2 |
| 1 h | 5 | 5 | 5 | 6 | 6 | 6 | 6 | 6 |
| 8 h | 10 | 10 | 9 | 12 | 14 | 13 | 16 | 14 |
| 1 day | 19 | 19 | 17 | 20 | 25 | 23 | 27 | 26 |
| 3 days | 27 | 28 | 27 | 32 | 31 | 30 | 31 | 32 |
| 7 days | 39 | 40 | 40 | 40 | 42 | 41 | 44 | 43 |
| 30 days | 53 | 53 | 56 | 57 | 63 | 63 | 64 | 61 |

**moments** (`moments.csv`)

| Waiting time | Eclipse: whole history | Eclipse: 90 days around the write | Mozilla: whole history | Mozilla: 90 days around the write |
|---|---|---|---|---|
| 1 min | 1 [0, 1] | 0 [0, 1] | 0 [0, 1] | 0 [0, 2] |
| 10 min | 1 [0, 2] | 1 [1, 2] | 1 [0, 2] | 1 [0, 2] |
| 1 h | 4 [2, 6] | 3 [2, 6] | 1 [1, 2] | 2 [1, 3] |
| 8 h | 11 [8, 15] | 9 [6, 13] | 8 [6, 12] | 8 [5, 12] |
| 1 day | 21 [16, 26] | 18 [13, 24] | 19 [14, 25] | 15 [9, 22] |
| 3 days | 32 [25, 40] | 27 [20, 36] | 33 [27, 43] | 27 [17, 39] |
| 7 days | 42 [34, 49] | 34 [26, 43] | 48 [40, 59] | 38 [25, 52] |
| 30 days | 57 [50, 64] | 45 [37, 54] | 68 [60, 76] | 48 [36, 64] |

**rival** (`rival.csv`)

| Engine | Open previews | Watcher: mean | Watcher: median | Watcher: 99th percentile | Touched previews again: mean | Touched previews again: median | Touched previews again: 99th percentile | Changes | Touching a preview |
|---|---|---|---|---|---|---|---|---|---|
| SQLite | 1 | 26 | 24 | 47 | 25 | 24 | 49 | 10,000 | 1 |
|  | 10 | 34 | 32 | 65 | 35 | 31 | 66 | 10,000 | 18 |
|  | 100 | 107 | 102 | 175 | 111 | 92 | 485 | 8,000 | 118 |
|  | 1,000 | 834 | 820 | 1,115 | 876 | 752 | 2,181 | 600 | 120 |
| DuckDB | 1 | 2,973 | 2,856 | 4,461 | 2,957 | 2,883 | 4,273 | 200 | 0 |
|  | 10 | 5,376 | 5,252 | 7,248 | 5,365 | 5,237 | 6,903 | 200 | 0 |
|  | 100 | 29,640 | 29,347 | 39,395 | 29,813 | 29,405 | 37,252 | 100 | 3 |
|  | 1,000 | 292,709 | 295,582 | 318,206 | 289,710 | 292,265 | 312,543 | 16 | 3 |

**indexes** (`indexes.csv`)

| Way and indexes | 1 preview | 10 previews | 100 previews | 1,000 previews | Indexes for 100 previews | Write with 100 previews |
|---|---|---|---|---|---|---|
| watcher, no index | 26 | 34 | 107 | 834 | 0 | 70 |
| no index | 27 | 91 | 602 | 8,957 | 0 | 71 |
| one on each column | 35 | 117 | 899 | 11,648 | 9 | 202 |
| one combined | 25 | 35 | 111 | 1,268 | 1 | 121 |
| one combined for each type | 25 | 37 | 131 | 876 | 9 | 629 |
