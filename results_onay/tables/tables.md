# Our tables
Written by `export_onay_tables.py` from the files in this folder. "open": this run was not finished when the version was made.

**previews** (`previews.csv`)

| Preview | Holds?: new | Holds?: both | Live?: new | Live?: both |
|---|---|---|---|---|
| selected rows, condition on the row alone | yes | yes | yes | yes |
| insertion of rows with given keys | yes | yes | yes | yes |
| all rows that a statement reads | yes | yes | yes | yes |
| first rows of an order, ordering value shown | yes | yes | no | no |
| rows with the largest value, value shown | yes | yes | no | no |
| condition with a looked-up value, value shown | yes | yes | no | no |
| number of selected rows, sums (empty sum: 0) | no | yes | no | yes |
| first rows of an order and the number of all | no | yes | no | no |
| the second block without the deciding value | no | no | no | no |
| averages, extreme values alone, distinct counts | no | no | no | no |
| rows compared with an average or a count | no | no | no | no |
| rows found or missing in another table | no | no | no | no |
| all duplicates but the first | no | no | no | no |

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
