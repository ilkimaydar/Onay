# Data sources, checksums and licences

`data_files.csv` lists every file that our runs have fetched, with its size in bytes (where the source states it) and its SHA-256 as our runs read it. The programs print both again at every run.

| Data in our experiments | Source | What is fetched | Licence | Where the licence stands |
|---|---|---|---|---|
| Bulk writes: Eclipse and Mozilla bug trackers | A. Lamkanfi, J. Perez, S. Demeyer, The Eclipse and Mozilla defect tracking dataset, MSR 2013; `https://github.com/ansymo/msr2013-bug_dataset`, commit f5084232f88b1b92d60c8492be5f0737fac320f7, folder `data/v02` | one archive of 180 MB; 22 JSON files are read (the list of people in copy is not) | the repository states no licence; its authors offer the data for research and ask to be cited | README of the repository |
| Voted edits: MusicBrainz | MetaBrainz Foundation, `https://data.metabrainz.org/pub/musicbrainz/data/fullexport/`, file `mbdump-edit.tar.bz2` of the export named in `results/CP5-S2/result.json` | 17.5 GB as a stream, or its first part; nothing is stored but counts | CC BY-NC-SA 3.0 | https://musicbrainz.org/doc/MusicBrainz_Database/Download |
| Answers to plans of agents: TraceLab | SyFI Lab, University of Washington, release v0.0.1 on GitHub, `syfi_coding_trace.jsonl.gz` | one file, 54 MB, sha256 9d265eae... | CC BY 4.0 | `LICENSE-DATASET.md` of https://github.com/uw-syfi/TraceLab |
| Pull requests of agents: AIDev | H. Li, H. Zhang, A. E. Hassan, `https://huggingface.co/datasets/hao-li/AIDev` | five columns of the table of all pull requests, revision printed by the run | CC BY 4.0 | page of the data set |
| Statements written by a language model | Gretel, `https://huggingface.co/datasets/gretelai/synthetic_text_to_sql` | two Parquet files, revision printed by the run | Apache License 2.0 | page of the data set |

**Persons.** The bug trackers name persons by numbers, except in the column of the assigned developer, which holds mail addresses. The reader replaces each address by a number while it reads, and no address, no title of a bug, and no name is written anywhere. Of MusicBrainz only counts leave the program.
