# Our runs
`python3 run_onay_benchmarks.py --run NAME` starts one of them inside [`study/`](../study); `--dry` only prints its command. The minutes are those of our machine: Google Colab, high-memory runtime without a graphics processor: 8 virtual processors (AMD EPYC 7B12), 51 GB of memory, Python 3.13.

| name | what | minutes | command |
|---|---|---|---|
| trackers | bulk writes of the Eclipse and Mozilla trackers, waiting times of persons | 3.4 | `` cd code; bash jobs/CP5-S1.sh `` |
| musicbrainz | voted edits of MusicBrainz, the first part of the export | 19.1 | `` cd code; bash jobs/CP5-S2.sh `` |
| cost | cost of the notice in SQLite and DuckDB, the service (the machine must be alone) | 13.4 | `` cd code; bash jobs/CP5-S3.sh `` |
| rival | cost against a service that runs the touched previews again, classes of the statements of a public corpus, random test of the watchers | 8.3 | `` cd code; bash jobs/CP5-R1.sh `` |
| moments | the conditions of the bulk writes at random moments | 1.2 | `` cd code; bash jobs/CP5-R3.sh `` |
| combined | cost against the same service with four choices of indexes (the machine must be alone) | 6.7 | `` cd code; bash jobs/CP5-R4.sh `` |
| server | the watcher on the log that a PostgreSQL server writes itself (started only in Colab and with PGLOG_GO set, elsewhere a rehearsal without a server) | 34.2 | `` cd code/server_log; bash job.sh `` |
| repeat | all times of the notice in one run, five rounds, twenty repetitions in DuckDB (the machine must be alone) | 20.4 | `` cd code; bash jobs/CP5-R5.sh `` |
| statements | an earlier count of the statements, before selections through other tables could be watched | 7.5 | `` cd code; bash jobs/CP5-S4.sh `` |
