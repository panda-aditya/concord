# Scale

`realistic`, seed 100, sized for about 1k, 10k and 100k records. Timings are medians of the repeats; the data and results don't change between them. Records per second is end to end: reading the three files plus the full match.

- Generated: 2026-12-18 05:14 UTC
- Versions: code 0.1.0, matcher 1, generator 5
- Machine: cpu: AMD Ryzen 9 8945HS w/ Radeon 780M Graphics, logical_cpus: 16, memory: 15 GB, os: Windows-11, python: 3.12.13

| Records | Orders | Repeats | Ingest | S1 | S1+S2 | S1+S2+S3 | Records / s | Match rate | Precision |
|---|---|---|---|---|---|---|---|---|---|
| 997 | 456 | 3 | 19 ms | 85 ms | 80 ms | 89 ms | 9,231 | 95.28% | 100.00% |
| 9,992 | 4,566 | 3 | 399 ms | 1,119 ms | 1,541 ms | 1,637 ms | 4,907 | 96.38% | 100.00% |
| 100,087 | 45,662 | 3 | 3,582 ms | 21,237 ms | 26,179 ms | 26,925 ms | 3,280 | 96.31% | 100.00% |
