# Our tables
Written by `export_onay_tables.py` from the files in this folder.

**does the log alone tell whether the preview still holds?** (`previews.csv`)

| Preview | new rows | old and new |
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
| as in the second group, but values or rows not shown | no | no |
| averages, extreme values alone, distinct counts | no | no |
| rows compared with an average or a count | no | no |
| rows found or missing in another table | no | no |
| all duplicates but the first | no | no |

**how often a signal misses a changed preview or raises a false alarm, percent** (`signals.csv`)

| Signal | Eclipse: missed | Eclipse: false | Mozilla: missed | Mozilla: false |
|---|---|---|---|---|
| **Watcher (ours)** | 0 | 0 | 0 | 0 |
| any write to the table | 0 | 100 | 0 | 100 |
| write under the condition | 0 | 4 [0, 8] | 0 | 5 [1, 12] |
| versions of listed rows | 39 [17, 58] | 3 [0, 6] | 40 [21, 61] | 4 [0, 9] |
| run again every 10 minutes | 0 | 1 [0, 5] | 4 [0, 13] | 3 [0, 8] |
| run again every hour | 11 [0, 27] | 3 [0, 7] | 12 [0, 24] | 3 [0, 9] |
| commit only | 100 | 0 | 100 | 0 |

**what SQLite and DuckDB do while a person reads the preview** (`held.csv`)

| Engine | While the person reads | Other writers | A listed bug is closed | A matching bug is filed | A change is undone |
|---|---|---|---|---|---|
| SQLite | write transaction stays open | are refused | cannot happen | cannot happen | cannot happen |
|  | snapshot stays open, write after the approval | go on | refused, database is locked | refused, database is locked | refused, database is locked |
|  | nothing stays open, check at the commit | go on | refused | refused | commits what was shown |
| DuckDB | write transaction stays open | go on | commits though outdated | commits though outdated | commits what was shown |
|  | snapshot stays open, write after the approval | go on | commits though outdated | commits though outdated | commits what was shown |
|  | nothing stays open, check at the commit | go on | refused | refused | commits what was shown |

**conditions of real change statements, and how many of them our watcher covers** (`reach.csv`)

| Class | Example | Number | Percent | Suffice |
|---|---|---|---|---|
| condition on the row | status = 'open' | 5,625 | 92.2 | yes |
| first n rows in an order | ORDER BY price LIMIT 5 | 1 | <0.1 | yes |
| largest or smallest value | year = (SELECT MIN(year) ...) | 28 | 0.5 | yes |
| rows or value of a subquery, recorded | customer IN (SELECT id ...) | 266 | 4.4 | yes |
| totals, groups, other joins | price > (SELECT AVG(price) ...) | 182 | 3.0 | no |

**one log, two starts: in one the preview still holds, in the other it does not** (`counterexamples_print.csv`)

| Preview | Rows in the log | Start in which the preview stays valid | Start in which it becomes outdated | Same write in both |
|---|---|---|---|---|
| first row of an order, ordering value not shown | old, new | t: 3(0,0) | t: 3(0,1) | t1 becomes (NULL,1) |
| rows with the largest value, value not shown | old, new | t: 3(0,1) | t: 3(0,0) | t1 becomes (NULL,0) |
| rows above the average | old, new | t: empty | t: 2(0,0) | t1 becomes (NULL,1) |
| condition on the number of rows | old, new | t: empty | t: 2(0,0) | t1 becomes (NULL,0) |
| all duplicates but the first | old, new | t: empty | t: 2(0,0) | t1 becomes (0,0) |
| number of selected rows | new | t: 1(1,0) 2(0,0) | t: 1(0,0) | delete t1 |
| number and sum | new | t: 1(1,0) 2(0,0) | t: 1(0,0) | delete t1 |
| sum | new | t: 1(0,0) 2(0,1) | t: 1(0,1) | delete t1 |
| first row and number of all | new | t: 1(0,0) 2(1,0) 3(0,0) | t: 1(0,0) 2(0,0) | delete t2 |
| average | old, new | t: 1(0,0) 2(0,0) | t: 1(0,0) | delete t1 |
| largest value alone | old, new | t: 1(0,0) 2(0,0) | t: 1(0,0) | delete t1 |
| number of different values | old, new | t: 2(0,0) | t: 2(0,1) | t1 becomes (0,0) |
| whether a row is selected | old, new | t: 1(0,0) 2(0,0) | t: 1(0,0) | delete t1 |
| rows found in another table | old, new | t: empty; u: empty | t: empty; u: 0(1) | t1 becomes (0,0) |
| rows missing in another table | old, new | t: empty; u: 0(0) | t: empty; u: empty | t1 becomes (0,0) |
| looked-up value not shown | old, new | t: empty; u: empty | t: empty; u: 0(0) | t1 becomes (0,0) |

**is the log alone enough to bring the preview up to date?** (`previews.csv`)

| Preview | new rows | old and new |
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
| as in the second group, but values or rows not shown | no | no |
| averages, extreme values alone, distinct counts | no | no |
| rows compared with an average or a count | no | no |
| rows found or missing in another table | no | no |
| all duplicates but the first | no | no |

**what we expected, and what came** (`expectations.csv`)

| No. | Expected | Result | Held |
|---|---|---|---|
| 1 | At least 0.5 percent of the voted edits are overtaken before the decision. | 1.26 percent, by other editors 0.43 percent | yes |
| 2 | For half of them at least a quarter of the wait is still to come. | 47 percent | no |
| 3 | At least one overtaken edit in ten receives a further vote. | not measured, the votes stand behind the part of the dump that was read | -- |
| 4 | The log alone finds at least 80 percent of the recorded failures and marks at most 0.5 percent of the applied edits. | 77 and 0.17 percent | no |
| 5 | A condition in the statement, Mozilla: fewer than 1 percent overtaken after a minute, 5 percent or more after a day. | 0.0 and 25 percent | yes |
| 6 | Mozilla, one day: a signal on any write is false for at least 90 percent of the valid previews, a signal for writes under the condition for at least 5 percent. | 100 and 5.3 percent | yes |
| 7 | The versions of the rows shown, Mozilla, after a day: 20 percent or more of the outdated previews go unnoticed. | 40 percent | yes |
| 8 | With 100 open previews watching adds less than one millisecond per change in SQLite. | 107 microseconds (median) | yes |
| 9 | With 100 open previews watching is cheaper than running all previews every ten seconds, up to at least 100 changes per second in both engines. | 3,564 and 1 changes per second, without combined indexes | no |
| 10 | 95 percent of the notices arrive within 100 milliseconds. | 14.5 milliseconds | yes |
| 11 | At least 75 percent of the generated UPDATE and DELETE statements need only the new rows. | 93 percent | yes |
| 12 | No statement of these classes gives a counterexample. | 0 counterexamples | yes |

**share of previews that are out of date after a waiting time, for four ways to count, percent** (`variants.csv`)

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

**the same over the whole history and in the 90 days around each write** (`moments.csv`)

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

**microseconds after a commit: our watcher, and asking only the touched previews again** (`rival.csv`)

| Engine | Open previews | Watcher: mean | Watcher: median | Watcher: 99th percentile | Affected previews again: mean | Affected previews again: median | Affected previews again: 99th percentile | Changes | Affecting a preview |
|---|---|---|---|---|---|---|---|---|---|
| SQLite | 1 | 28 | 25 | 67 | 28 | 24 | 92 | 10,000 | 1 |
|  | 10 | 36 | 33 | 80 | 39 | 31 | 142 | 10,000 | 18 |
|  | 100 | 113 | 106 | 242 | 119 | 96 | 585 | 8,000 | 118 |
|  | 1,000 | 872 | 841 | 1,629 | 926 | 775 | 2,532 | 600 | 120 |
| DuckDB | 1 | 4,347 | 4,266 | 5,679 | 4,174 | 4,167 | 5,500 | 200 | 0 |
|  | 10 | 7,308 | 7,173 | 10,398 | 7,239 | 7,171 | 9,863 | 200 | 0 |
|  | 100 | 34,033 | 33,764 | 41,784 | 34,215 | 33,952 | 43,082 | 100 | 3 |
|  | 1,000 | 354,687 | 357,049 | 379,389 | 365,179 | 360,858 | 392,874 | 16 | 3 |

**the same with other indexes on the table** (`indexes.csv`)

| Way | Indexes | After the commit, by open previews: 1 | After the commit, by open previews: 10 | After the commit, by open previews: 100 | After the commit, by open previews: 1,000 | 100 previews: indexes | 100 previews: write | 1,000 previews: indexes | 1,000 previews: write |
|---|---|---|---|---|---|---|---|---|---|
| watcher | no index | 28 | 36 | 113 | 872 | 0 | 80 | 0 | 80 |
| affected previews again | no index | 29 | 99 | 652 | 9,568 | 0 | 80 | 0 | 80 |
|  | one on each column | 38 | 127 | 946 | 12,336 | 9 | 242 | 9 | 242 |
|  | one combined | 28 | 39 | 119 | 1,344 | 1 | 146 | 1 | 146 |
|  | one combined for each type | 28 | 43 | 137 | 926 | 9 | 740 | 12 | 1,029 |
| all previews again | no index | 29,975 | 361,298 | 3,611,751 | not run | 0 | 80 | 0 | 80 |
|  | one combined | 47 | 23,704 | 237,222 | 2,028,521 | 1 | 146 | 1 | 146 |
|  | one combined for each type | 48 | 2,369 | 16,136 | 151,109 | 9 | 740 | 12 | 1,029 |

**the same measurements in an earlier run** (`earlier.csv`)

| Engine | Time | Open previews | Earlier run | Earlier | Here | Ratio |
|---|---|---|---|---|---|---|
| SQLite | write without the log | – | of the plan | 48 | 35 | 1.35 |
|  | watcher with fingerprints | 100 | of the plan | 2,786 | 1,741 | 1.60 |
|  | watcher | 1,000 | of the plan | 1,178 | 872 | 1.35 |
|  | upkeep of the indexes, one combined | 100 | second comparison | 51 | 65 | 0.78 |
| DuckDB | write without the log | – | of the plan | 9,357 | 6,631 | 1.41 |
|  | write with the log | – | of the plan | 12,414 | 8,861 | 1.40 |
|  | watcher | 1 | of the plan | 6,302 | 4,347 | 1.45 |
|  | all previews again, no index | 1 | of the plan | 6,021 | 4,739 | 1.27 |
|  | watcher | 1 | first comparison | 2,973 | 4,347 | 0.68 |
|  | affected previews again, no index | 1 | first comparison | 2,957 | 4,174 | 0.71 |
|  | watcher | 10 | of the plan | 9,136 | 7,308 | 1.25 |
|  | all previews again, no index | 10 | of the plan | 63,845 | 49,155 | 1.30 |
|  | watcher | 10 | first comparison | 5,376 | 7,308 | 0.74 |
|  | affected previews again, no index | 10 | first comparison | 5,378 | 7,239 | 0.74 |
|  | watcher | 100 | second comparison | 67,324 | 34,033 | 1.98 |
|  | watcher | 1,000 | of the plan | 446,472 | 354,687 | 1.26 |
|  | affected previews again, no index | 1,000 | first comparison | 291,119 | 365,179 | 0.80 |

**one hundred open previews on the log of a PostgreSQL server, beside SQLite: microseconds, and milliseconds where the cell says so** (`server.csv`)

| One hundred open previews | SQLite | PostgreSQL: median | PostgreSQL: lowest to highest |
|---|---|---|---|
| write without this log | 35 | 334 | 278 to 369 |
| the log adds | -- | 2 | −25 to 176 |
| the log and its reader add | -- | 14 | −52 to 59 |
| the log with old rows adds | -- | 36 | −13 to 151 |
| triggers add | 45 | 74 | −12 to 117 |
| a second equal server adds | -- | 20 | −76 to 135 |
| watching | 113 | 256 | 226 to 729 |
| its processor time | -- | 308 | 267 to 821 |
| affected previews again | 119 | 250 | 235 to 775 |
| their processor time | -- | 301 | 281 to 831 |
| all previews again, once (ms) | 16 | 25 | 24 to 42 |
| half of the notices (ms) | 7.8 | 3.4 | 3.3 to 3.5 |
| 95 percent of the notices (ms) | 14.5 | 4.4 | 3.8 to 5.2 |
