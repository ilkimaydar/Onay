# CP5, addendum R3 to PLAN.md: the recovered conditions at random moments

Written by the design step on 2026-12-24 after a second reading of the text and before the job was started.

**Question.** A recovered condition fits the state at the moment of the write. A preview that is taken a day earlier can differ for this reason alone. How often is a preview with the same condition outdated after a day when it is taken at a moment that has nothing to do with the write?
**Setting.** `exp/run_moments.py`, both trackers, every statement with a condition (122 in Eclipse, 107 in Mozilla). The program follows how many bugs the condition selects through the whole history and draws 20 moments uniformly from the time in which it selects at least ten bugs, the size of a bulk write. It takes the preview there (same columns as in the article) and looks at it again after the eight waits of the article, and for the first reading also after the measured waits of agents. A row counts if the last change of its entry came from another person than the writer, as in the main count; the share with changes by anybody is stored too. Every statement has the same weight, intervals are bootstrap intervals over persons. First reading: the whole history but its last 30 days. Second reading: the 90 days before and after the write.
**Control.** For 60 of the looks the table is rebuilt at both moments, and the number of selected bugs, the answer and the number of different entries are compared. On random small trackers every answer is compared with a slow walk through the transactions (`tests/test_moments.py`).
**What is read off.** The share for a wait of one day, changes by others, first reading. The second reading and the other waits go to the supplement.
**What was known.** The main count: 19 percent [10, 29] in Eclipse and 25 percent [16, 37] in Mozilla after one day. Nothing was known about random moments; the program has only run on invented trackers.
**What each outcome means for the text.**
| Outcome | Text |
|---|---|
| a wrong answer in a control | nothing is printed before the fault is found |
| the share lies inside the interval of the main count in both trackers | the sentence about the fitted conditions in Section VII is replaced by the two shares |
| the share lies below the interval in at least one tracker | both shares stand beside the main ones in Section VI-B, Section VII says that the writes fall into busier times or that the fitted conditions exaggerate, and the abstract names the lower share too |
| the share lies above the interval in at least one tracker | both shares stand in Section VI-B; abstract and introduction do not change |
