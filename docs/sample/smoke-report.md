# S3 stress and lakehouse layout report


All data is synthetic. Every number comes from the runs listed below; nothing is estimated.

| Run | Client | Host | Cores | RAM GiB | Endpoint | Steps done | Steps failed |
|---|---|---|---|---|---|---|---|
| smoke-v5 | sandbox | vm | 4 | 15.7 | http://127.0.0.1:5555 | 22 | 0 |


Read first: Run smoke-v5: 1 load sweep(s) stopped early (error limit or throughput plateau); see the notes.


**1,127 MiB/s** Peak download (large objects) · **352 MiB/s** Peak upload (large objects) · **456/s** Peak GET rate · **5,672/s** Keys listed per second · **none** Lowest parallelism with errors


## Raw S3: throughput and latency

How fast can this client move data, and how does latency respond to parallelism?


### Link ceiling (large objects)

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| get | 4 MiB | 1 | 175 | 701 | 5.6 | 7.0 | 17.3 | 0 | 33 |
| get | 4 MiB | 4 | 282 | 1,127 | 13.9 | 20.1 | 26.8 | 0 | 57 |
| put | 4 MiB | 1 | 61.7 | 247 | 15.9 | 20.5 | 21.8 | 0 | 29 |
| put | 4 MiB | 4 | 88.0 | 352 | 45.8 | 58.9 | 63.9 | 0 | 49 |


### Object size sweep

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| get | 1 KiB | 1 | 386 | 0.4 | 2.4 | 4.2 | 11.7 | 0 | 28 |
| get | 1 KiB | 8 | 456 | 0.4 | 17.2 | 23.5 | 28.1 | 0 | 41 |
| put | 1 KiB | 1 | 355 | 0.3 | 2.7 | 4.6 | 68.0 | 0 | 28 |
| put | 1 KiB | 8 | 408 | 0.4 | 17.8 | 33.3 | 44.2 | 0 | 38 |
| get | 256 KiB | 1 | 364 | 91.0 | 2.7 | 3.5 | 11.4 | 0 | 27 |
| get | 256 KiB | 8 | 427 | 107 | 17.9 | 28.3 | 31.9 | 0 | 43 |
| put | 256 KiB | 1 | 263 | 65.8 | 3.6 | 6.0 | 55.0 | 0 | 28 |
| put | 256 KiB | 8 | 319 | 79.8 | 25.1 | 31.6 | 33.9 | 0 | 42 |


### Ranged reads inside one large object

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| range | 64 KiB | 1 | 216 | 13.5 | 4.4 | 7.3 | 18.5 | 0 | 27 |
| range | 64 KiB | 8 | 315 | 19.7 | 24.7 | 33.7 | 44.8 | 0 | 48 |
| range | 1 MiB | 1 | 204 | 204 | 4.8 | 6.9 | 17.8 | 0 | 27 |
| range | 1 MiB | 8 | 250 | 250 | 31.2 | 69.1 | 101 | 0 | 52 |


## Raw S3: listing and deleting

What does it cost to find out what is in the bucket as the key count grows?

| Key shape | Keys | List all, s | Keys listed/s | ms per page of 1,000 | Tiny PUTs/s (64 parallel) | Batch deletes/s |
|---|---|---|---|---|---|---|
| flat | 500 | 0.093 | 5,367 | 93.3 | 376 | 20,555 |
| flat | 2,000 | 0.496 | 4,030 | 248 | 369 | 19,700 |
| nested | 500 | 0.094 | 5,342 | 93.6 | 385 | 22,453 |
| nested | 2,000 | 0.372 | 5,393 | 186 | 314 | 26,835 |


## Raw S3: ramp to saturation

At what parallelism does mixed read/write throughput stop growing, or errors begin?

| Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Errors % | Throttled | Client CPU % |
|---|---|---|---|---|---|---|---|
| 1 | 318 | 19.9 | 3.1 | 4.8 | 0 | 0 | 28 |
| 2 | 407 | 25.4 | 4.1 | 16.5 | 0 | 0 | 38 |
| 4 | 418 | 26.1 | 8.5 | 22.8 | 0 | 0 | 42 |
| 8 | 414 | 25.9 | 18.2 | 33.7 | 0 | 0 | 42 |


The ramp stopped at 8 parallel requests: throughput plateau.


## Raw S3: soak

Is performance steady over time, or does it drift and spike?


3 intervals. Throughput mean 25.2 MiB/s, lowest 24.7, highest 25.9, variation 1.8 % of the mean. Worst single request 160 ms.


## Layouts: the same files found four ways

With identical data files, what does each way of finding them cost, and how does that change as files get smaller and more numerous?


Cold runs (DuckDB caches off), median of the repeats. Hive queries include the date and packet path predicates a careful client would add; 'Hive, no path predicates' shows what happens without them. 'Hive, computed paths' is a client that builds the directory names itself from the channel or packet and the dates, and lists only those directories. The DuckLake catalog here is a local DuckDB file, so its lookups do not cross the network.


### Client profile: full


### q1_point_1h: One channel, one hour (a plot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 60.3 | 19.7 | 4 | 0 | 0.41 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 41.1 | 18.4 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 42.9 | 19.2 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 44.8 | 21.1 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 43.8 | 8.3 | 9 | 0 | 0.45 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 51.4 | 23.3 | 9 | 0 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 37.8 | 16.4 | 6 | 0 | 0.44 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 48.9 | 15.8 | 5 | 0 | 0.36 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 30.9 | 14.7 | 7 | 1 | 0.38 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 36.6 | 16.7 | 7 | 1 | 0.38 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 45.0 | 16.3 | 11 | 1 | 0.50 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 37.9 | 8.7 | 10 | 0 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 38.8 | 18.7 | 10 | 0 | 0.38 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 36.9 | 16.3 | 7 | 0 | 0.38 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 41.6 | 18.9 | 3 | 0 | 0.30 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 20.3 | 10.4 | 4 | 1 | 0.31 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 20.3 | 9.9 | 4 | 1 | 0.31 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 52.9 | 13.1 | 13 | 1 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 28.5 | 10.1 | 7 | 0 | 0.32 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 22.8 | 10.2 | 7 | 0 | 0.32 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 18.5 | 8.1 | 4 | 0 | 0.31 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 37.7 | 17.8 | 3 | 0 | 0.30 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 24.5 | 12.1 | 5 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 16.2 | 7.5 | 4 | 1 | 0.31 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 69.3 | 11.3 | 23 | 1 | 0.63 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 33.0 | 10.5 | 7 | 0 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 204 | 11.4 | 7 | 0 | 0.32 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 16.4 | 6.8 | 4 | 0 | 0.31 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 37.5 | 18.1 | 3 | 0 | 0.21 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 36.9 | 28.7 | 4 | 1 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 16.0 | 7.8 | 4 | 1 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 398 | 30.0 | 166 | 1 | 1.84 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 42.5 | 11.1 | 7 | 0 | 0.27 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 25.0 | 12.2 | 7 | 0 | 0.23 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 17.1 | 7.3 | 4 | 0 | 0.22 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 41.6 | 21.7 | 3 | 0 | 0.06 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 99.5 | 42.4 | 27 | 1 | 0.45 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 70.2 | 11.0 | 27 | 1 | 0.45 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 679 | 41.0 | 243 | 1 | 3.74 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 38.5 | 9.1 | 7 | 0 | 0.15 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 20.6 | 10.7 | 7 | 0 | 0.09 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 16.5 | 7.8 | 4 | 0 | 0.08 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 71.3 | 17.6 | 18 | 0 | 0.08 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 714 | 374 | 169 | 13 | 2.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 443 | 32.8 | 157 | 1 | 2.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,577 | 363 | 1,465 | 13 | 17.94 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 126 | 8.8 | 22 | 0 | 0.57 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 59.9 | 10.1 | 26 | 0 | 0.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 56.2 | 5.9 | 24 | 0 | 0.16 |


### q2_multi_1h: Five channels in five packets, one hour

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 86.6 | 3.5 | 15 | 0 | 0.70 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 82.7 | 18.2 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 85.4 | 19.7 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 96.6 | 21.1 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 90.4 | 8.9 | 20 | 0 | 0.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 101 | 24.7 | 20 | 0 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 82.8 | 17.5 | 17 | 0 | 0.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 64.8 | 2.9 | 18 | 0 | 0.76 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 74.6 | 14.1 | 22 | 1 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 92.2 | 25.0 | 24 | 3 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 84.5 | 17.3 | 22 | 1 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 79.5 | 8.6 | 25 | 0 | 0.82 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 85.9 | 18.7 | 27 | 0 | 0.82 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 97.5 | 17.4 | 24 | 0 | 0.81 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 46.2 | 3.4 | 10 | 0 | 0.40 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 41.3 | 10.3 | 11 | 1 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 60.8 | 28.5 | 15 | 5 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 58.0 | 11.4 | 16 | 1 | 0.54 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 54.0 | 11.4 | 14 | 0 | 0.47 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 48.6 | 9.9 | 18 | 0 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 47.5 | 7.2 | 15 | 0 | 0.46 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 41.8 | 3.1 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 43.7 | 10.9 | 12 | 1 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 50.5 | 22.4 | 15 | 5 | 0.46 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 81.7 | 12.7 | 26 | 1 | 0.70 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 53.0 | 10.7 | 14 | 0 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 48.6 | 10.0 | 18 | 0 | 0.46 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 48.1 | 7.6 | 15 | 0 | 0.46 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 38.7 | 3.2 | 10 | 0 | 0.13 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 51.3 | 27.3 | 11 | 1 | 0.17 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 48.4 | 22.5 | 15 | 5 | 0.17 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 410 | 30.1 | 169 | 1 | 1.76 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 49.7 | 8.7 | 14 | 0 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 54.5 | 12.0 | 18 | 0 | 0.18 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 39.1 | 6.2 | 15 | 0 | 0.17 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 43.6 | 3.6 | 10 | 0 | 0.13 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 314 | 39.2 | 126 | 1 | 1.97 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 324 | 38.5 | 130 | 5 | 1.97 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 612 | 41.9 | 246 | 1 | 3.80 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 53.0 | 8.1 | 14 | 0 | 0.27 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 46.7 | 10.1 | 18 | 0 | 0.21 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 46.7 | 7.4 | 15 | 0 | 0.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 141 | 3.0 | 60 | 0 | 0.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 1,988 | 372 | 763 | 13 | 9.39 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 1,822 | 132 | 755 | 5 | 9.39 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,741 | 366 | 1,483 | 13 | 18.02 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 231 | 9.1 | 64 | 0 | 0.95 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 199 | 10.7 | 93 | 0 | 0.58 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 195 | 5.9 | 90 | 0 | 0.54 |


### q3_rollup: One channel, hourly min/max/mean over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 44.5 | 3.5 | 4 | 0 | 0.23 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 43.4 | 17.6 | 6 | 1 | 0.27 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 46.0 | 18.8 | 6 | 1 | 0.27 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 48.5 | 8.6 | 9 | 0 | 0.28 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 58.8 | 24.7 | 9 | 0 | 0.27 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 44.6 | 16.1 | 6 | 0 | 0.27 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 39.1 | 2.8 | 6 | 0 | 0.37 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 40.3 | 14.6 | 8 | 1 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 47.6 | 17.3 | 8 | 1 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 47.9 | 8.9 | 11 | 0 | 0.40 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 46.7 | 16.8 | 11 | 0 | 0.40 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 47.5 | 15.9 | 8 | 0 | 0.39 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 32.0 | 3.7 | 3 | 0 | 0.18 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 27.4 | 10.1 | 4 | 1 | 0.19 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 31.5 | 10.8 | 4 | 1 | 0.19 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 36.2 | 10.6 | 7 | 0 | 0.21 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 29.6 | 10.2 | 7 | 0 | 0.20 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 27.6 | 8.2 | 4 | 0 | 0.19 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 36.0 | 3.1 | 6 | 0 | 0.37 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 36.9 | 11.5 | 7 | 1 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 39.0 | 12.7 | 8 | 2 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 47.6 | 11.4 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 38.6 | 10.2 | 11 | 0 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 37.2 | 7.6 | 8 | 0 | 0.39 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 25.6 | 3.3 | 3 | 0 | 0.12 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 45.8 | 29.6 | 4 | 1 | 0.14 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 25.1 | 8.6 | 4 | 1 | 0.14 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 41.4 | 9.7 | 7 | 0 | 0.19 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 30.8 | 11.2 | 7 | 0 | 0.15 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 22.6 | 6.3 | 4 | 0 | 0.14 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 185 | 3.3 | 72 | 0 | 1.05 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 212 | 40.3 | 73 | 1 | 1.42 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 169 | 11.4 | 73 | 1 | 1.42 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 189 | 9.1 | 76 | 0 | 1.49 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 208 | 9.4 | 99 | 0 | 1.42 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 223 | 6.7 | 96 | 0 | 1.42 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 639 | 3.3 | 288 | 0 | 2.12 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 1,018 | 375 | 301 | 13 | 4.05 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 618 | 25.4 | 289 | 1 | 4.05 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 727 | 9.2 | 292 | 0 | 4.46 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 959 | 12.9 | 435 | 0 | 4.08 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 947 | 8.3 | 432 | 0 | 4.05 |


### q4_asof: Latest value of every channel at an instant (a display snapshot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 365 | 3.4 | 91 | 0 | 7.71 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 351 | 17.5 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 323 | 18.8 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 360 | 19.1 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 322 | 8.8 | 96 | 0 | 7.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 386 | 23.9 | 96 | 0 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 347 | 17.0 | 93 | 0 | 7.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 774 | 3.3 | 277 | 0 | 13.62 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 879 | 15.6 | 285 | 1 | 13.67 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 756 | 15.9 | 280 | 1 | 13.58 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 856 | 17.9 | 280 | 1 | 13.62 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 820 | 9.5 | 282 | 0 | 13.50 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 756 | 18.4 | 276 | 0 | 13.46 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 854 | 15.7 | 281 | 0 | 13.42 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 296 | 3.0 | 101 | 0 | 5.39 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 256 | 8.4 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 295 | 11.4 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 289 | 10.5 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 286 | 10.2 | 105 | 0 | 5.50 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 270 | 10.2 | 114 | 0 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 325 | 7.2 | 111 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 267 | 3.2 | 100 | 0 | 5.38 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 269 | 11.1 | 102 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 271 | 8.9 | 101 | 1 | 5.48 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 292 | 11.3 | 111 | 1 | 5.65 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 291 | 10.2 | 104 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 271 | 11.1 | 113 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 291 | 6.6 | 110 | 0 | 5.48 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 755 | 4.1 | 326 | 0 | 5.50 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 707 | 27.2 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 751 | 30.5 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 781 | 30.3 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 745 | 10.2 | 330 | 0 | 6.98 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 1,073 | 13.3 | 492 | 0 | 6.93 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 1,107 | 8.5 | 489 | 0 | 6.92 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 55.2 | 3.4 | 20 | 0 | 0.26 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 644 | 39.9 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 606 | 38.5 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 611 | 41.8 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 69.5 | 8.2 | 24 | 0 | 0.47 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 70.3 | 9.2 | 33 | 0 | 0.41 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 67.3 | 5.9 | 30 | 0 | 0.40 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 58.6 | 3.1 | 20 | 0 | 0.07 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 3,626 | 371 | 1,463 | 13 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 3,755 | 360 | 1,462 | 12 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,493 | 366 | 1,463 | 13 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 131 | 9.2 | 24 | 0 | 0.58 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 72.4 | 9.8 | 33 | 0 | 0.21 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 70.4 | 6.0 | 30 | 0 | 0.18 |


### q5_day_scan: Every channel for one day (scan throughput)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 351 | 3.4 | 91 | 0 | 7.71 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 334 | 17.9 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 348 | 17.9 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 344 | 9.0 | 96 | 0 | 7.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 391 | 23.2 | 96 | 0 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 350 | 16.8 | 93 | 0 | 7.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 557 | 3.1 | 184 | 0 | 14.51 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 579 | 15.1 | 188 | 1 | 14.56 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 515 | 14.3 | 188 | 1 | 14.56 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 590 | 9.3 | 191 | 0 | 14.57 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 527 | 17.7 | 193 | 0 | 14.57 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 588 | 15.0 | 190 | 0 | 14.56 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 272 | 2.8 | 105 | 0 | 5.39 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 256 | 8.6 | 106 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 295 | 18.9 | 106 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 292 | 9.3 | 109 | 0 | 5.50 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 284 | 10.5 | 118 | 0 | 5.50 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 356 | 8.4 | 115 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 275 | 2.9 | 105 | 0 | 5.39 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 283 | 10.8 | 107 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 314 | 10.6 | 106 | 1 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 297 | 8.9 | 109 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 312 | 10.9 | 118 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 312 | 6.5 | 115 | 0 | 5.49 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 728 | 3.4 | 326 | 0 | 5.50 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 749 | 28.7 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 757 | 28.8 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 740 | 8.8 | 330 | 0 | 6.98 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 1,087 | 14.4 | 492 | 0 | 6.93 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 1,088 | 9.0 | 489 | 0 | 6.92 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 1,116 | 3.6 | 480 | 0 | 6.35 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 1,155 | 40.6 | 481 | 1 | 9.71 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 1,101 | 42.8 | 481 | 1 | 9.71 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 1,132 | 9.4 | 484 | 0 | 9.78 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 1,792 | 15.4 | 723 | 0 | 9.72 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 1,617 | 10.6 | 720 | 0 | 9.71 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 6,517 | 3.3 | 2,880 | 0 | 9.76 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 6,674 | 377 | 2,893 | 13 | 25.70 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 6,542 | 364 | 2,892 | 12 | 25.70 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 6,334 | 9.8 | 2,884 | 0 | 26.10 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 9,356 | 29.7 | 4,323 | 0 | 25.72 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 9,326 | 25.4 | 4,320 | 0 | 25.70 |


### q6_packet_week: One packet's 30 channels over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 68.0 | 3.0 | 13 | 0 | 1.02 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 70.0 | 18.5 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 75.5 | 19.1 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 79.0 | 21.3 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 74.7 | 8.3 | 18 | 0 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 90.4 | 28.8 | 18 | 0 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 72.9 | 16.0 | 15 | 0 | 1.06 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 75.5 | 3.5 | 23 | 0 | 1.66 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 88.9 | 15.7 | 27 | 1 | 1.71 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 70.4 | 12.5 | 25 | 1 | 1.67 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 99.7 | 16.2 | 29 | 1 | 1.79 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 106 | 10.7 | 28 | 0 | 1.68 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 82.7 | 19.2 | 28 | 0 | 1.68 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 74.1 | 12.6 | 25 | 0 | 1.67 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 40.3 | 3.4 | 12 | 0 | 0.59 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 40.0 | 8.5 | 14 | 1 | 0.62 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 35.5 | 7.6 | 13 | 1 | 0.60 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 81.5 | 12.1 | 22 | 1 | 0.75 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 43.0 | 8.1 | 16 | 0 | 0.61 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 45.4 | 12.6 | 16 | 0 | 0.61 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 44.4 | 8.8 | 13 | 0 | 0.60 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 71.6 | 3.8 | 24 | 0 | 1.19 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 71.3 | 10.7 | 26 | 1 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 91.5 | 15.3 | 26 | 2 | 1.20 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 114 | 10.7 | 43 | 1 | 1.50 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 82.5 | 9.0 | 28 | 0 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 88.3 | 14.6 | 29 | 0 | 1.21 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 71.0 | 6.2 | 26 | 0 | 1.20 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 139 | 3.3 | 60 | 0 | 0.62 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 176 | 33.9 | 62 | 1 | 0.85 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 234 | 104 | 90 | 30 | 0.83 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 523 | 29.8 | 194 | 1 | 2.22 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 151 | 8.7 | 64 | 0 | 0.89 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 219 | 14.4 | 93 | 0 | 0.84 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 206 | 6.8 | 90 | 0 | 0.83 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 121 | 3.2 | 48 | 0 | 0.73 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 167 | 42.9 | 50 | 1 | 1.11 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 106 | 10.6 | 49 | 1 | 1.09 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 659 | 40.4 | 265 | 1 | 4.38 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 134 | 9.2 | 52 | 0 | 1.17 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 198 | 16.1 | 75 | 0 | 1.10 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 153 | 5.7 | 72 | 0 | 1.09 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 656 | 3.3 | 288 | 0 | 1.12 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 1,013 | 373 | 302 | 13 | 3.30 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 647 | 27.4 | 289 | 1 | 3.28 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,702 | 358 | 1,597 | 13 | 18.78 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 729 | 9.8 | 292 | 0 | 3.69 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 927 | 16.1 | 435 | 0 | 3.31 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 963 | 9.6 | 432 | 0 | 3.28 |


### q7_count_all: Row count of the whole table

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 7.2 |  | 0 | 0 | 0.00 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 16.8 |  | 3 | 1 | 0.09 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 8.1 |  | 3 | 0 | 0.00 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 26.7 | 5.9 | 6 | 0 | 0.09 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 6.2 |  | 0 | 0 | 0.00 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 32.3 | 14.9 | 7 | 1 | 0.16 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 8.9 |  | 3 | 0 | 0.00 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 39.6 | 17.1 | 12 | 0 | 0.16 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 6.5 |  | 0 | 0 | 0.00 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 30.7 | 7.9 | 11 | 1 | 0.16 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 7.1 |  | 3 | 0 | 0.00 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 54.9 | 9.6 | 23 | 0 | 0.17 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 6.8 |  | 0 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 57.9 | 9.6 | 21 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 8.7 |  | 3 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 101 | 10.8 | 43 | 0 | 0.33 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 6.6 |  | 0 | 0 | 0.00 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 397 | 30.2 | 164 | 1 | 1.64 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 8.7 |  | 3 | 0 | 0.00 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 731 | 12.5 | 329 | 0 | 1.64 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 6.7 |  | 0 | 0 | 0.00 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 707 | 48.7 | 241 | 1 | 3.68 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 8.0 |  | 3 | 0 | 0.00 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 1,092 | 13.4 | 483 | 0 | 3.69 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 8.7 |  | 0 | 0 | 0.00 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 3,392 | 360 | 1,453 | 13 | 17.86 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 8.6 |  | 3 | 0 | 0.00 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 6,072 | 28.6 | 2,883 | 0 | 17.88 |


### Client profile: ops


### q1_point_1h: One channel, one hour (a plot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 55.7 | 35.0 | 3 | 0 | 0.30 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 26.7 | 13.5 | 5 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 20.6 | 9.5 | 4 | 1 | 0.31 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 27.4 | 9.6 | 7 | 0 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 34.7 | 17.6 | 7 | 0 | 0.32 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 17.2 | 7.9 | 4 | 0 | 0.31 |


### q2_multi_1h: Five channels in five packets, one hour

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 38.5 | 2.8 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 45.8 | 13.9 | 12 | 1 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 62.2 | 26.7 | 15 | 5 | 0.46 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 47.2 | 9.9 | 14 | 0 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 60.0 | 14.3 | 18 | 0 | 0.46 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 42.8 | 5.8 | 15 | 0 | 0.46 |


### q3_rollup: One channel, hourly min/max/mean over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 35.6 | 3.3 | 6 | 0 | 0.37 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 41.4 | 13.0 | 7 | 1 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 40.2 | 12.6 | 8 | 2 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 53.1 | 11.0 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 46.5 | 12.8 | 11 | 0 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 36.0 | 7.3 | 8 | 0 | 0.39 |


### q4_asof: Latest value of every channel at an instant (a display snapshot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 266 | 2.8 | 100 | 0 | 5.38 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 291 | 14.1 | 102 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 280 | 11.9 | 101 | 1 | 5.48 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 280 | 9.7 | 104 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 299 | 11.3 | 113 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 289 | 6.5 | 110 | 0 | 5.48 |


### q5_day_scan: Every channel for one day (scan throughput)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 285 | 3.0 | 105 | 0 | 5.39 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 318 | 13.2 | 107 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 285 | 9.9 | 106 | 1 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 287 | 9.8 | 109 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 325 | 13.8 | 118 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 303 | 6.7 | 115 | 0 | 5.49 |


### q6_packet_week: One packet's 30 channels over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 67.9 | 3.3 | 24 | 0 | 1.19 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 77.5 | 12.7 | 26 | 1 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 75.4 | 12.1 | 26 | 2 | 1.20 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 77.0 | 9.0 | 28 | 0 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 87.7 | 15.8 | 29 | 0 | 1.21 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 70.1 | 6.0 | 26 | 0 | 1.20 |


### q7_count_all: Row count of the whole table

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 6.7 |  | 0 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 55.9 | 10.8 | 21 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 7.9 |  | 3 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 101 | 10.5 | 43 | 0 | 0.33 |


### Cost of connecting, before the first query

| Variant | Layout | Open ms | Requests |
|---|---|---|---|
| 10min_pkt | DuckLake | 169 | 0 |
| 10min_pkt | Hive (no catalog) | 52.5 | 0 |
| 10min_pkt | Hive, computed paths | 55.4 | 0 |
| 10min_pkt | Hive, no path predicates | 56.4 | 0 |
| 10min_pkt | Iceberg | 139 | 0 |
| 10min_pkt | Hive + index file | 52.2 | 0 |
| 10min_pkt | Fixed scheme (exact keys) | 54.3 | 0 |
| base | DuckLake | 219 | 0 |
| base | Hive (no catalog) | 72.2 | 0 |
| base | Hive, computed paths | 68.7 | 0 |
| base | Hive, no path predicates | 52.8 | 0 |
| base | Iceberg | 178 | 0 |
| base | Hive + index file | 73.1 | 0 |
| base | Fixed scheme (exact keys) | 299 | 0 |
| ch_day | DuckLake | 188 | 0 |
| ch_day | Hive (no catalog) | 51.8 | 0 |
| ch_day | Hive, computed paths | 54.5 | 0 |
| ch_day | Hive, no path predicates | 56.0 | 0 |
| ch_day | Iceberg | 133 | 0 |
| ch_day | Hive + index file | 54.2 | 0 |
| ch_day | Fixed scheme (exact keys) | 53.1 | 0 |
| day | DuckLake | 176 | 0 |
| day | Hive (no catalog) | 65.2 | 0 |
| day | Hive, computed paths | 53.6 | 0 |
| day | Hive, no path predicates | 55.8 | 0 |
| day | Iceberg | 132 | 0 |
| day | Hive + index file | 55.7 | 0 |
| day | Fixed scheme (exact keys) | 56.9 | 0 |
| day_pkt | DuckLake | 168 | 0 |
| day_pkt | Hive (no catalog) | 54.4 | 0 |
| day_pkt | Hive, computed paths | 54.5 | 0 |
| day_pkt | Hive, no path predicates | 77.6 | 0 |
| day_pkt | Iceberg | 138 | 0 |
| day_pkt | Hive + index file | 51.1 | 0 |
| day_pkt | Fixed scheme (exact keys) | 75.1 | 0 |
| hour_pkt | DuckLake | 169 | 0 |
| hour_pkt | Hive (no catalog) | 53.4 | 0 |
| hour_pkt | Hive, computed paths | 55.5 | 0 |
| hour_pkt | Hive, no path predicates | 55.5 | 0 |
| hour_pkt | Iceberg | 152 | 0 |
| hour_pkt | Hive + index file | 53.1 | 0 |
| hour_pkt | Fixed scheme (exact keys) | 59.2 | 0 |
| pg4_2d | DuckLake | 189 | 0 |
| pg4_2d | Hive (no catalog) | 55.4 | 0 |
| pg4_2d | Hive, computed paths | 70.2 | 0 |
| pg4_2d | Hive, no path predicates | 53.9 | 0 |
| pg4_2d | Iceberg | 164 | 0 |
| pg4_2d | Hive + index file | 67.5 | 0 |
| pg4_2d | Fixed scheme (exact keys) | 58.0 | 0 |


### Cost of building each layout's metadata

| Variant | Layout | Files | Data GB | Metadata bytes | Build s |
|---|---|---|---|---|---|
| day | DuckLake | 1 | 0.017 | 376,832 | 0.4 |
| day | Hive (no catalog) | 1 | 0.017 | 0 | 0.0 |
| day | Iceberg | 1 | 0.017 | 11,662 | 0.2 |
| day | Hive + index file | 1 | 0.017 | 3,131 | 0.0 |
| pg4_2d | DuckLake | 3 | 0.031 | 376,832 | 0.5 |
| pg4_2d | Hive (no catalog) | 3 | 0.031 | 0 | 0.0 |
| pg4_2d | Iceberg | 3 | 0.031 | 10,907 | 0.2 |
| pg4_2d | Hive + index file | 3 | 0.031 | 3,336 | 0.0 |
| day_pkt | DuckLake | 10 | 0.014 | 376,832 | 0.4 |
| day_pkt | Hive (no catalog) | 10 | 0.014 | 0 | 0.0 |
| day_pkt | Iceberg | 10 | 0.014 | 14,358 | 0.2 |
| day_pkt | Hive + index file | 10 | 0.014 | 3,613 | 0.0 |
| base | DuckLake | 20 | 0.027 | 409,600 | 0.7 |
| base | Hive (no catalog) | 20 | 0.027 | 0 | 0.0 |
| base | Iceberg | 20 | 0.027 | 17,403 | 1.2 |
| base | Hive + index file | 20 | 0.027 | 3,809 | 0.1 |
| ch_day | DuckLake | 163 | 0.013 | 565,248 | 1.8 |
| ch_day | Hive (no catalog) | 163 | 0.013 | 0 | 0.0 |
| ch_day | Iceberg | 163 | 0.013 | 54,019 | 1.3 |
| ch_day | Hive + index file | 163 | 0.013 | 5,768 | 0.0 |
| hour_pkt | DuckLake | 240 | 0.019 | 630,784 | 2.1 |
| hour_pkt | Hive (no catalog) | 240 | 0.019 | 0 | 0.0 |
| hour_pkt | Iceberg | 240 | 0.019 | 77,463 | 2.4 |
| hour_pkt | Hive + index file | 240 | 0.019 | 6,591 | 0.0 |
| 10min_pkt | DuckLake | 1,440 | 0.026 | 1,736,704 | 11.1 |
| 10min_pkt | Hive (no catalog) | 1,440 | 0.026 | 0 | 0.0 |
| 10min_pkt | Iceberg | 1,440 | 0.026 | 408,906 | 10.8 |
| 10min_pkt | Hive + index file | 1,440 | 0.026 | 21,687 | 0.0 |


### Cost of re-cutting the data to each strategy (repartitioning)

| Variant | Minutes per file | Files written | GB | Bytes per row | Seconds | M rows/s |
|---|---|---|---|---|---|---|
| day | 1440 | 1 | 0.017 | 1.51 | 0.8 | 13.11 |
| pg4_2d | 1440 | 3 | 0.031 | 1.39 | 1.9 | 11.90 |
| day_pkt | 1440 | 10 | 0.014 | 1.24 | 1.4 | 8.12 |
| ch_day | 1440 | 163 | 0.013 | 1.21 | 1.6 | 6.94 |
| hour_pkt | 60 | 240 | 0.019 | 1.71 | 1.8 | 6.25 |
| 10min_pkt | 10 | 1,440 | 0.026 | 2.36 | 4.7 | 2.36 |


## Maintenance: compaction with a reader running

What does it cost to compact small files back into large ones, and does a reader ever see a wrong or failed result meanwhile?

| Layout | Compaction s | Data files before | after | GB before | at peak | after cleanup | Reads ok | Reads WRONG | Reads FAILED | Reader p50 ms | Reader max ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| DuckLake | 2.1 | 240 | 1 | 0.019 | 0.052 | 0.033 | 7 | 0 | 0 | 259 | 277 |
| Hive (no catalog) | 2.7 | 240 | 10 | 0.019 |  | 0.016 | 16 | 0 | 1 | 112 | 231 |
| Iceberg | 7.9 | 240 | 250 | 0.019 | 0.093 | 0.093 | 53 | 0 | 0 | 75.4 | 207 |
| Hive + index file | 3.6 | 240 | 10 | 0.019 | 0.035 | 0.016 | 11 | 0 | 0 | 290 | 355 |


DuckLake: ducklake_merge_adjacent_files on this table only (files merge up to the target file size).


Hive (no catalog): rewrite with DuckDB, one file per day and packet. First reader error: HTTPException: HTTP Error: HTTP GET error reading 's3://s3-test-lakehouse/s3stress/lake/tmp-smoke-v5-compact-hive/telemetry/date=2026-01-01/pkt=1/part-0002.parquet' (HTTP 404 Not Found) NoSuchKey: The specified key does 


Iceberg: rewrite with PyIceberg overwrite, one commit per day and packet (PyIceberg has no native compaction; production Iceberg would use Spark or Trino rewrite_data_files).


Hive + index file: rewrite with DuckDB, one file per day and packet.


### Query cost before and after compaction

| Query | Layout | Phase | Wall ms | Requests | MB read |
|---|---|---|---|---|---|
| q1_point_1h | DuckLake | before | 37.9 | 3 | 0.06 |
| q1_point_1h | DuckLake | after | 185 | 13 | 1.25 |
| q1_point_1h | Hive (no catalog) | before | 109 | 27 | 0.45 |
| q1_point_1h | Hive (no catalog) | after | 21.1 | 5 | 0.37 |
| q1_point_1h | Iceberg | before | 34.8 | 7 | 0.16 |
| q1_point_1h | Iceberg | after | 46.2 | 16 | 3.35 |
| q1_point_1h | Hive + index file | before | 23.5 | 7 | 0.09 |
| q1_point_1h | Hive + index file | after | 27.4 | 8 | 0.37 |
| q4_asof | DuckLake | before | 73.1 | 20 | 0.26 |
| q4_asof | DuckLake | after | 316 | 36 | 4.29 |
| q4_asof | Hive (no catalog) | before | 625 | 251 | 3.93 |
| q4_asof | Hive (no catalog) | after | 248 | 102 | 7.74 |
| q4_asof | Iceberg | before | 70.4 | 24 | 0.48 |
| q4_asof | Iceberg | after | 176 | 62 | 36.70 |
| q4_asof | Hive + index file | before | 72.4 | 33 | 0.41 |
| q4_asof | Hive + index file | after | 287 | 114 | 7.74 |
| q5_day_scan | DuckLake | before | 1,027 | 480 | 6.35 |
| q5_day_scan | DuckLake | after | 646 | 106 | 15.10 |
| q5_day_scan | Hive (no catalog) | before | 1,132 | 481 | 9.71 |
| q5_day_scan | Hive (no catalog) | after | 263 | 106 | 7.74 |
| q5_day_scan | Iceberg | before | 1,088 | 484 | 9.79 |
| q5_day_scan | Iceberg | after | 189 | 62 | 36.70 |
| q5_day_scan | Hive + index file | before | 1,586 | 723 | 9.72 |
| q5_day_scan | Hive + index file | after | 296 | 118 | 7.75 |


## Maintenance: many small commits

Does adding one small file at a time get slower as commits pile up, and how much metadata is left behind?

| Layout | Commits | First ms | Last ms | Total s | Metadata bytes | Count query ms after | Requests |
|---|---|---|---|---|---|---|---|
| DuckLake | 20 | 22.3 | 17.4 | 0.4 | 409,600 | 29.9 | 0 |
| Hive (no catalog) | 20 | 3.2 | 2.7 | 0.1 | 351 | 51.5 | 22 |
| Iceberg | 20 | 61.2 | 67.7 | 1.3 | 393,722 | 9.0 | 3 |
| Hive + index file | 20 | 6.4 | 6.7 | 0.1 | 4,113 | 92.5 | 45 |


## Ingest policies: never compact, compact on a schedule, or inline

As small flushes keep arriving, what happens to query time, file count, metadata and bytes written under each policy?


One flush every 2 min for 3 packets. 'compact' rewrites and 'inline' flushes to files every 10 flushes. 'inline' keeps new rows in the DuckLake catalog database until then.


Live = files the table's current state names. Left over = objects still in the bucket that no reader needs (for the fixed scheme, one cycle of replaced files kept on purpose so a reader mid-query still finds them). Written / live counts object bytes only; 'with catalog' adds what the DuckLake catalog was made to write, which is where inlining pays.

| Layout:policy | Flushes | Commit p50 ms | Commit p99 ms | Maintenance s | Live files | Left-over files | MB written | MB live | MB left over | Written / live | Catalog MB written | Written / live with catalog | Metadata MB at end | Metadata MB peak | Total s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| hive:none | 30 | 11.5 | 22.2 | 0.0 | 90 | 0 | 0.56 | 0.56 | 0.00 | 1.00x |  | 1.00x | 0.000 | 0.000 | 2.4 |
| hive:compact | 30 | 11.1 | 23.4 | 0.7 | 9 | 0 | 1.08 | 0.52 | 0.00 | 2.08x |  | 2.08x | 0.000 | 0.000 | 2.0 |
| index:compact | 30 | 15.5 | 29.2 | 0.7 | 9 | 0 | 1.08 | 0.52 | 0.00 | 2.08x |  | 2.08x | 0.004 | 0.004 | 2.3 |
| ducklake:none | 30 | 48.3 | 65.0 | 0.0 | 90 | 0 | 0.56 | 0.56 | 0.00 | 1.00x | 0.13 | 1.24x | 0.500 | 0.500 | 2.9 |
| ducklake:compact | 30 | 48.8 | 75.2 | 0.7 | 1 | 0 | 1.55 | 0.47 | 0.00 | 3.31x | 0.20 | 3.75x | 0.500 | 0.500 | 2.9 |
| ducklake:inline | 30 | 37.0 | 59.3 | 0.3 | 3 | 0 | 0.58 | 0.58 | 0.00 | 1.00x | 14.53 | 26.06x | 11.657 | 11.657 | 2.0 |
| iceberg:none | 30 | 95.2 | 114 | 0.0 | 90 | 0 | 0.56 | 0.56 | 0.00 | 1.00x |  | 1.00x | 0.709 | 0.709 | 5.6 |
| iceberg:compact | 30 | 92.4 | 108 | 3.9 | 9 | 0 | 0.96 | 0.40 | 0.00 | 2.38x |  | 2.38x | 1.171 | 1.171 | 8.4 |
| scheme:compact | 30 | 11.3 | 25.1 | 0.7 | 9 | 30 | 1.08 | 0.52 | 0.19 | 2.08x |  | 2.08x | 0.000 | 0.000 | 2.0 |
| ducklake:inline_part | 30 | 35.9 | 60.4 | 0.3 | 9 | 0 | 0.54 | 0.54 | 0.00 | 1.00x | 14.54 | 27.74x | 11.698 | 11.698 | 2.1 |


Catalog MB written is postgres WAL bytes (whole server).


### Where the time and compute went: commits, maintenance, queries

| Layout:policy | Phase | Times | Wall s | Client CPU s | Postgres CPU s | Network in | Network out | Loopback |
|---|---|---|---|---|---|---|---|---|
| hive:none | commit | 30 | 0.41 | 0.29 | 0.00 | 0 B | 0 B | 1.40 MiB |
| hive:none | probe | 6 | 1.97 | 0.82 | 0.00 | 0 B | 0 B | 9.51 MiB |
| hive:compact | commit | 30 | 0.42 | 0.24 | 0.00 | 0 B | 0 B | 1.40 MiB |
| hive:compact | maintenance | 3 | 0.73 | 0.29 | 0.00 | 0 B | 0 B | 3.99 MiB |
| hive:compact | probe | 6 | 0.76 | 0.47 | 0.00 | 0 B | 0 B | 3.85 MiB |
| index:compact | commit | 30 | 0.51 | 0.29 | 0.00 | 0 B | 0 B | 1.73 MiB |
| index:compact | maintenance | 3 | 0.71 | 0.27 | 0.00 | 0 B | 0 B | 4.02 MiB |
| index:compact | probe | 6 | 0.95 | 0.55 | 0.00 | 0 B | 0 B | 3.13 MiB |
| ducklake:none | commit | 30 | 1.41 | 1.28 | 0.05 | 0 B | 0 B | 3.61 MiB |
| ducklake:none | probe | 6 | 1.20 | 0.61 | 0.07 | 0 B | 0 B | 2.65 MiB |
| ducklake:compact | commit | 30 | 1.41 | 1.30 | 0.06 | 0 B | 0 B | 3.61 MiB |
| ducklake:compact | maintenance | 3 | 0.65 | 0.36 | 0.03 | 0 B | 0 B | 5.14 MiB |
| ducklake:compact | probe | 6 | 0.70 | 0.52 | 0.03 | 0 B | 0 B | 2.16 MiB |
| ducklake:inline | commit | 30 | 1.13 | 1.10 | 0.14 | 0 B | 0 B | 21.01 MiB |
| ducklake:inline | maintenance | 3 | 0.30 | 0.22 | 0.11 | 0 B | 0 B | 22.42 MiB |
| ducklake:inline | probe | 6 | 0.53 | 0.51 | 0.07 | 0 B | 0 B | 19.35 MiB |
| iceberg:none | commit | 30 | 2.84 | 1.43 | 0.00 | 0 B | 0 B | 7.88 MiB |
| iceberg:none | probe | 6 | 2.54 | 1.65 | 0.00 | 0 B | 0 B | 11.48 MiB |
| iceberg:compact | commit | 30 | 2.72 | 1.30 | 0.00 | 66 B | 291 B | 7.23 MiB |
| iceberg:compact | maintenance | 3 | 3.88 | 1.89 | 0.00 | 0 B | 0 B | 12.37 MiB |
| iceberg:compact | probe | 6 | 1.50 | 0.93 | 0.00 | 0 B | 0 B | 6.42 MiB |
| scheme:compact | commit | 30 | 0.41 | 0.23 | 0.00 | 0 B | 0 B | 1.40 MiB |
| scheme:compact | maintenance | 3 | 0.71 | 0.26 | 0.00 | 156 B | 160 B | 4.02 MiB |
| scheme:compact | probe | 6 | 0.77 | 0.39 | 0.00 | 0 B | 0 B | 2.94 MiB |
| ducklake:inline_part | commit | 30 | 1.09 | 1.04 | 0.10 | 160 B | 164 B | 21.03 MiB |
| ducklake:inline_part | maintenance | 3 | 0.33 | 0.27 | 0.11 | 0 B | 0 B | 22.43 MiB |
| ducklake:inline_part | probe | 6 | 0.55 | 0.50 | 0.09 | 0 B | 0 B | 19.38 MiB |


### Query cost after the last flush

| Query | Layout:policy | Wall ms | Requests |
|---|---|---|---|
| Latest value of every channel | hive:none | 223 | 100 |
| Latest value of every channel | hive:compact | 32.4 | 13 |
| Latest value of every channel | index:compact | 28.9 | 12 |
| Latest value of every channel | ducklake:none | 45.8 | 18 |
| Latest value of every channel | ducklake:compact | 13.0 | 3 |
| Latest value of every channel | ducklake:inline | 11.5 | 2 |
| Latest value of every channel | iceberg:none | 114 | 51 |
| Latest value of every channel | iceberg:compact | 47.7 | 18 |
| Latest value of every channel | scheme:compact | 22.9 | 10 |
| Latest value of every channel | ducklake:inline_part | 17.0 | 6 |
| One channel, everything ingested so far | hive:none | 137 | 61 |
| One channel, everything ingested so far | hive:compact | 25.3 | 10 |
| One channel, everything ingested so far | index:compact | 30.9 | 15 |
| One channel, everything ingested so far | ducklake:none | 140 | 60 |
| One channel, everything ingested so far | ducklake:compact | 13.7 | 3 |
| One channel, everything ingested so far | ducklake:inline | 28.4 | 9 |
| One channel, everything ingested so far | iceberg:none | 203 | 93 |
| One channel, everything ingested so far | iceberg:compact | 44.5 | 18 |
| One channel, everything ingested so far | scheme:compact | 28.3 | 13 |
| One channel, everything ingested so far | ducklake:inline_part | 27.0 | 9 |
| One channel, the last 10 minutes | hive:none | 88.6 | 36 |
| One channel, the last 10 minutes | hive:compact | 23.4 | 8 |
| One channel, the last 10 minutes | index:compact | 16.5 | 7 |
| One channel, the last 10 minutes | ducklake:none | 34.8 | 10 |
| One channel, the last 10 minutes | ducklake:compact | 38.1 | 3 |
| One channel, the last 10 minutes | ducklake:inline | 38.3 | 3 |
| One channel, the last 10 minutes | iceberg:none | 95.4 | 43 |
| One channel, the last 10 minutes | iceberg:compact | 42.4 | 14 |
| One channel, the last 10 minutes | scheme:compact | 12.6 | 5 |
| One channel, the last 10 minutes | ducklake:inline_part | 33.2 | 3 |


hive:compact: rewrite per packet with DuckDB; replaced files deleted at once.


scheme:compact: rewrite per packet with DuckDB; marker PUT commits; replaced files deleted one cycle later.


ducklake:compact: ducklake_merge_adjacent_files, expire snapshots, clean up old files.


ducklake:inline: ducklake_flush_inlined_data, expire snapshots, clean up old files.


iceberg:compact: PyIceberg overwrite per packet, expire snapshots, 30 orphaned data files deleted by the harness.


index:compact: rewrite per packet with DuckDB; replaced files deleted at once.


ducklake:inline_part: ducklake_flush_inlined_data, expire snapshots, clean up old files.


## Catalog growth: size against days of data, by partitioning strategy

How large does each layout's metadata become per day of data, and how does the partitioning strategy change that?


Each layout's metadata was built one day at a time over the same data files (one commit a day). Index = the sidecar file; DuckLake = the catalog (Postgres schema, tables and indexes); Iceberg = every metadata object in the bucket (snapshots are kept, none expired). Hive has no metadata. Sizes at each day are [measured]; the per-year column is [arithmetic]: growth per day between the first and last day measured, times 365.

| Variant | A file holds | A file spans | Layout | Days | Files | Files a day | Metadata | Bytes per file | Metadata % of data | Growth a day | A year at this rate [arithmetic] | Commit s per day of data |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pg4_2d | packets:4 | 2 days | Hive (no catalog) | 2 | 3 | 1.5 | 0 B | 0 | 0.000 | 0 B | 0 B | 0.00 |
| pg4_2d | packets:4 | 2 days | Hive + index file | 2 | 3 | 1.5 | 3.26 KiB | 1,112 | 0.011 | 1.63 KiB | 594.55 KiB | 0.00 |
| pg4_2d | packets:4 | 2 days | DuckLake | 2 | 3 | 1.5 | 368.00 KiB | 125,611 | 1.234 | 184.00 KiB | 65.59 MiB | 0.05 |
| pg4_2d | packets:4 | 2 days | Iceberg | 2 | 3 | 1.5 | 10.63 KiB | 3,627 | 0.036 | 5.31 KiB | 1.89 MiB | 0.04 |
| base | one packet | 1 day | Hive (no catalog) | 2 | 20 | 10.0 | 0 B | 0 | 0.000 | 0 B | 0 B | 0.00 |
| base | one packet | 1 day | Hive + index file | 2 | 20 | 10.0 | 3.72 KiB | 190 | 0.014 | 210 B | 74.85 KiB | 0.00 |
| base | one packet | 1 day | DuckLake | 2 | 20 | 10.0 | 400.00 KiB | 20,480 | 1.501 | 32.00 KiB | 11.41 MiB | 0.11 |
| base | one packet | 1 day | Iceberg | 2 | 20 | 10.0 | 26.80 KiB | 1,372 | 0.101 | 12.77 KiB | 4.55 MiB | 0.13 |
| ch_day | one channel | 1 day | Hive (no catalog) | 1 | 163 | 163 | 0 B | 0 | 0.000 | 0 B | 0 B | 0.00 |
| ch_day | one channel | 1 day | Hive + index file | 1 | 163 | 163 | 5.63 KiB | 35 | 0.043 | 5.63 KiB | 2.01 MiB | 0.00 |
| ch_day | one channel | 1 day | DuckLake | 1 | 163 | 163 | 552.00 KiB | 3,468 | 4.255 | 552.00 KiB | 196.76 MiB | 1.25 |
| ch_day | one channel | 1 day | Iceberg | 1 | 163 | 163 | 52.78 KiB | 332 | 0.407 | 52.78 KiB | 18.81 MiB | 1.11 |


## Compute per query: CPU seconds and memory

How much processor time and memory does each kind of query cost the client under each layout and strategy?


Cold runs, median of the repeats. CPU s = processor seconds (user + system) the query used across every DuckDB thread; divide by the wall time for cores kept busy. A query with a long wall time and few CPU seconds was waiting on storage, not computing. Buffer = DuckDB's peak buffer memory for the query; spill = the most it wrote to its temp directory.

| Query | Variant | Profile | Hive (no catalog) CPU s | Fixed scheme (exact keys) CPU s | Hive + index file CPU s | DuckLake CPU s | Iceberg CPU s | Hive (no catalog) cores busy | Fixed scheme (exact keys) cores busy | Hive + index file cores busy | DuckLake cores busy | Iceberg cores busy | Peak buffer (worst layout) | Spill (worst layout) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q1_point_1h | day | full | 0.015 | 0.020 | 0.020 | 0.040 | 0.020 | 0.37 | 0.53 | 0.39 | 0.66 | 0.46 | 1.58 MiB | 0 B |
| q1_point_1h | pg4_2d | full | 0.010 | 0.015 | 0.020 | 0.040 | 0.020 | 0.32 | 0.41 | 0.52 | 0.82 | 0.53 | 1.56 MiB | 0 B |
| q1_point_1h | day_pkt | full | 0.005 | 0.015 | 0.005 | 0.040 | 0.015 | 0.25 | 0.81 | 0.22 | 0.96 | 0.53 | 1.09 MiB | 0 B |
| q1_point_1h | base | full | 0.010 | 0.010 | 0.190 | 0.035 | 0.020 | 0.41 | 0.61 | 0.93 | 0.93 | 0.61 | 1.08 MiB | 0 B |
| q1_point_1h | base | ops | 0.010 | 0.010 | 0.020 | 0.050 | 0.020 | 0.37 | 0.58 | 0.58 | 0.90 | 0.73 | 1.06 MiB | 0 B |
| q1_point_1h | ch_day | full | 0.010 | 0.005 | 0.020 | 0.035 | 0.035 | 0.27 | 0.29 | 0.80 | 0.93 | 0.82 | 1,018.52 KiB | 0 B |
| q1_point_1h | hour_pkt | full | 0.040 | 0.010 | 0.005 | 0.040 | 0.025 | 0.40 | 0.61 | 0.24 | 0.96 | 0.65 | 873.01 KiB | 0 B |
| q1_point_1h | 10min_pkt | full | 0.160 | 0.015 | 0.030 | 0.045 | 0.100 | 0.22 | 0.27 | 0.50 | 0.63 | 0.79 | 3.28 MiB | 0 B |
| q2_multi_1h | day | full | 0.035 | 0.030 | 0.045 | 0.050 | 0.045 | 0.42 | 0.36 | 0.44 | 0.58 | 0.50 | 4.56 MiB | 0 B |
| q2_multi_1h | pg4_2d | full | 0.045 | 0.055 | 0.045 | 0.045 | 0.050 | 0.60 | 0.56 | 0.52 | 0.69 | 0.63 | 4.66 MiB | 0 B |
| q2_multi_1h | day_pkt | full | 0.020 | 0.035 | 0.030 | 0.035 | 0.035 | 0.48 | 0.74 | 0.62 | 0.76 | 0.65 | 4.09 MiB | 0 B |
| q2_multi_1h | base | full | 0.025 | 0.025 | 0.025 | 0.030 | 0.030 | 0.57 | 0.52 | 0.51 | 0.72 | 0.57 | 4.14 MiB | 0 B |
| q2_multi_1h | base | ops | 0.020 | 0.020 | 0.020 | 0.020 | 0.030 | 0.44 | 0.47 | 0.33 | 0.52 | 0.64 | 3.16 MiB | 0 B |
| q2_multi_1h | ch_day | full | 0.025 | 0.030 | 0.030 | 0.030 | 0.035 | 0.49 | 0.77 | 0.55 | 0.78 | 0.70 | 3.73 MiB | 0 B |
| q2_multi_1h | hour_pkt | full | 0.100 | 0.025 | 0.020 | 0.025 | 0.045 | 0.32 | 0.54 | 0.43 | 0.57 | 0.85 | 4.16 MiB | 0 B |
| q2_multi_1h | 10min_pkt | full | 0.605 | 0.075 | 0.075 | 0.065 | 0.165 | 0.30 | 0.39 | 0.38 | 0.46 | 0.71 | 5.42 MiB | 0 B |
| q3_rollup | day | full | 0.030 | 0.025 | 0.035 | 0.020 | 0.030 | 0.69 | 0.56 | 0.60 | 0.45 | 0.62 | 3.37 MiB | 0 B |
| q3_rollup | pg4_2d | full | 0.025 | 0.035 | 0.035 | 0.035 | 0.040 | 0.62 | 0.74 | 0.75 | 0.90 | 0.84 | 3.91 MiB | 0 B |
| q3_rollup | day_pkt | full | 0.010 | 0.015 | 0.025 | 0.025 | 0.025 | 0.36 | 0.54 | 0.85 | 0.78 | 0.69 | 3.34 MiB | 0 B |
| q3_rollup | base | full | 0.035 | 0.035 | 0.030 | 0.030 | 0.050 | 0.95 | 0.94 | 0.78 | 0.83 | 1.05 | 4.00 MiB | 0 B |
| q3_rollup | base | ops | 0.040 | 0.040 | 0.040 | 0.030 | 0.040 | 0.97 | 1.11 | 0.86 | 0.84 | 0.75 | 5.76 MiB | 0 B |
| q3_rollup | ch_day | full | 0.015 | 0.020 | 0.015 | 0.020 | 0.035 | 0.33 | 0.88 | 0.49 | 0.78 | 0.85 | 3.75 MiB | 0 B |
| q3_rollup | hour_pkt | full | 0.075 | 0.090 | 0.075 | 0.080 | 0.085 | 0.35 | 0.40 | 0.36 | 0.43 | 0.45 | 5.79 MiB | 0 B |
| q3_rollup | 10min_pkt | full | 0.290 | 0.320 | 0.330 | 0.245 | 0.335 | 0.28 | 0.34 | 0.34 | 0.38 | 0.46 | 6.62 MiB | 0 B |
| q4_asof | day | full | 0.115 | 0.120 | 0.130 | 0.135 | 0.120 | 0.33 | 0.35 | 0.34 | 0.37 | 0.37 | 8.55 MiB | 0 B |
| q4_asof | pg4_2d | full | 0.290 | 0.280 | 0.255 | 0.260 | 0.275 | 0.33 | 0.33 | 0.34 | 0.34 | 0.34 | 8.54 MiB | 0 B |
| q4_asof | day_pkt | full | 0.110 | 0.150 | 0.130 | 0.145 | 0.135 | 0.43 | 0.46 | 0.48 | 0.49 | 0.47 | 6.56 MiB | 0 B |
| q4_asof | base | full | 0.120 | 0.135 | 0.125 | 0.125 | 0.145 | 0.45 | 0.46 | 0.46 | 0.47 | 0.50 | 6.61 MiB | 0 B |
| q4_asof | base | ops | 0.130 | 0.130 | 0.120 | 0.130 | 0.140 | 0.45 | 0.45 | 0.40 | 0.49 | 0.50 | 6.12 MiB | 0 B |
| q4_asof | ch_day | full | 0.255 | 0.395 | 0.390 | 0.300 | 0.315 | 0.36 | 0.36 | 0.36 | 0.40 | 0.42 | 6.56 MiB | 0 B |
| q4_asof | hour_pkt | full | 0.220 | 0.030 | 0.025 | 0.030 | 0.045 | 0.34 | 0.45 | 0.36 | 0.54 | 0.65 | 5.47 MiB | 0 B |
| q4_asof | 10min_pkt | full | 1.245 | 0.025 | 0.035 | 0.025 | 0.110 | 0.34 | 0.36 | 0.48 | 0.43 | 0.84 | 5.95 MiB | 0 B |
| q5_day_scan | day | full | 0.130 | 0.145 | 0.150 | 0.150 | 0.175 | 0.39 | 0.41 | 0.38 | 0.43 | 0.51 | 8.39 MiB | 0 B |
| q5_day_scan | pg4_2d | full | 0.305 | 0.305 | 0.265 | 0.270 | 0.295 | 0.53 | 0.52 | 0.50 | 0.48 | 0.50 | 8.31 MiB | 0 B |
| q5_day_scan | day_pkt | full | 0.165 | 0.225 | 0.175 | 0.125 | 0.190 | 0.64 | 0.63 | 0.62 | 0.46 | 0.65 | 6.52 MiB | 0 B |
| q5_day_scan | base | full | 0.175 | 0.205 | 0.200 | 0.160 | 0.195 | 0.62 | 0.66 | 0.64 | 0.58 | 0.66 | 6.58 MiB | 0 B |
| q5_day_scan | base | ops | 0.210 | 0.180 | 0.210 | 0.160 | 0.190 | 0.66 | 0.59 | 0.65 | 0.56 | 0.66 | 6.07 MiB | 0 B |
| q5_day_scan | ch_day | full | 0.340 | 0.435 | 0.430 | 0.295 | 0.365 | 0.45 | 0.40 | 0.40 | 0.41 | 0.49 | 6.56 MiB | 0 B |
| q5_day_scan | hour_pkt | full | 0.505 | 0.625 | 0.670 | 0.435 | 0.530 | 0.44 | 0.39 | 0.37 | 0.39 | 0.47 | 6.63 MiB | 0 B |
| q5_day_scan | 10min_pkt | full | 2.310 | 2.990 | 2.955 | 2.230 | 2.350 | 0.35 | 0.32 | 0.32 | 0.34 | 0.37 | 6.71 MiB | 0 B |
| q6_packet_week | day | full | 0.030 | 0.030 | 0.050 | 0.025 | 0.035 | 0.43 | 0.41 | 0.55 | 0.37 | 0.47 | 5.35 MiB | 0 B |
| q6_packet_week | pg4_2d | full | 0.055 | 0.040 | 0.045 | 0.050 | 0.065 | 0.62 | 0.54 | 0.54 | 0.66 | 0.61 | 5.86 MiB | 0 B |
| q6_packet_week | day_pkt | full | 0.030 | 0.025 | 0.025 | 0.030 | 0.035 | 0.75 | 0.56 | 0.55 | 0.75 | 0.81 | 5.42 MiB | 0 B |
| q6_packet_week | base | full | 0.050 | 0.055 | 0.060 | 0.045 | 0.060 | 0.70 | 0.77 | 0.68 | 0.63 | 0.73 | 6.07 MiB | 0 B |
| q6_packet_week | base | ops | 0.040 | 0.050 | 0.060 | 0.040 | 0.050 | 0.52 | 0.71 | 0.68 | 0.59 | 0.65 | 5.78 MiB | 0 B |
| q6_packet_week | ch_day | full | 0.075 | 0.085 | 0.090 | 0.065 | 0.080 | 0.43 | 0.41 | 0.41 | 0.47 | 0.53 | 5.35 MiB | 0 B |
| q6_packet_week | hour_pkt | full | 0.080 | 0.060 | 0.090 | 0.060 | 0.075 | 0.48 | 0.39 | 0.46 | 0.50 | 0.56 | 6.28 MiB | 0 B |
| q6_packet_week | 10min_pkt | full | 0.290 | 0.325 | 0.315 | 0.245 | 0.330 | 0.29 | 0.34 | 0.34 | 0.37 | 0.45 | 6.74 MiB | 0 B |
| q7_count_all | day | full | 0.010 |  | 0.010 | 0.005 | 0.005 | 0.59 |  | 0.37 | 0.70 | 0.62 | 57.92 KiB | 0 B |
| q7_count_all | pg4_2d | full | 0.020 |  | 0.020 | 0.000 | 0.000 | 0.62 |  | 0.51 | 0.00 | 0.00 | 93.00 KiB | 0 B |
| q7_count_all | day_pkt | full | 0.015 |  | 0.030 | 0.005 | 0.000 | 0.49 |  | 0.55 | 0.77 | 0.00 | 151.05 KiB | 0 B |
| q7_count_all | base | full | 0.020 |  | 0.050 | 0.010 | 0.005 | 0.35 |  | 0.49 | 1.47 | 0.57 | 257.09 KiB | 0 B |
| q7_count_all | base | ops | 0.020 |  | 0.030 | 0.010 | 0.000 | 0.36 |  | 0.30 | 1.49 | 0.00 | 348.12 KiB | 0 B |
| q7_count_all | ch_day | full | 0.140 |  | 0.220 | 0.005 | 0.000 | 0.35 |  | 0.30 | 0.76 | 0.00 | 356.15 KiB | 0 B |
| q7_count_all | hour_pkt | full | 0.235 |  | 0.340 | 0.005 | 0.000 | 0.33 |  | 0.31 | 0.74 | 0.00 | 440.15 KiB | 0 B |
| q7_count_all | 10min_pkt | full | 1.035 |  | 1.755 | 0.000 | 0.005 | 0.31 |  | 0.29 | 0.00 | 0.58 | 430.15 KiB | 0 B |


## Scaling with query workers

When several query clients run at once on this machine, how do throughput, latency, CPU and memory respond?


Each worker is its own process with its own DuckDB, running the query set cold in a loop; all workers start together. The DuckDB thread budget is shared out between the workers of a level, so a level with more workers has the same threads in more processes. Memory is the peak resident memory of all workers together. Catalog CPU is what Postgres processes on this machine spent per query (blank or zero when the catalog is a file or on another machine).


### base, profile full, 4 DuckDB threads in total

| Layout | Workers | Threads each | Queries/s | p50 ms | p99 ms | CPU s per query | Cores busy | Cores busy (peak) | Peak memory | Host CPU % | Network in MiB/s | Catalog CPU s per query | Same answers |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| DuckLake | 1 | 4 | 10.22 | 54.8 | 236 | 0.064 | 0.65 | 0.65 | 241.01 MiB | 35 | 0.00 | 0.0000 | yes |
| DuckLake | 2 | 2 | 12.87 | 69.0 | 461 | 0.058 | 0.75 | 0.77 | 508.80 MiB | 44 | 0.00 | 0.0000 | yes |
| Hive (no catalog) | 1 | 4 | 9.82 | 42.2 | 267 | 0.062 | 0.61 | 0.61 | 200.48 MiB | 38 | 0.00 | 0.0000 | yes |
| Hive (no catalog) | 2 | 2 | 11.96 | 63.1 | 502 | 0.060 | 0.72 | 0.76 | 418.90 MiB | 44 | 0.00 | 0.0000 | yes |
| Iceberg | 1 | 4 | 9.64 | 47.4 | 259 | 0.070 | 0.68 | 1.44 | 245.56 MiB | 37 | 0.00 | 0.0000 | yes |
| Iceberg | 2 | 2 | 11.68 | 73.3 | 482 | 0.063 | 0.74 | 0.74 | 478.66 MiB | 43 | 0.00 | 0.0000 | yes |
| Hive + index file | 1 | 4 | 8.91 | 51.1 | 271 | 0.068 | 0.61 | 0.88 | 218.49 MiB | 36 | 0.00 | 0.0000 | yes |
| Hive + index file | 2 | 2 | 11.61 | 63.7 | 505 | 0.062 | 0.72 | 0.73 | 420.53 MiB | 43 | 0.00 | 0.0000 | yes |
| Fixed scheme (exact keys) | 1 | 4 | 9.81 | 42.0 | 276 | 0.062 | 0.61 | 0.61 | 200.07 MiB | 37 | 0.00 | 0.0000 | yes |
| Fixed scheme (exact keys) | 2 | 2 | 12.06 | 51.1 | 527 | 0.057 | 0.69 | 0.71 | 419.32 MiB | 43 | 0.00 | 0.0000 | yes |


### Per query: median latency and CPU seconds at each level

| Variant | Query | Layout | p50 ms, 1 workers | p50 ms, 2 workers | CPU s, 1 workers | CPU s, 2 workers | Peak buffer |
|---|---|---|---|---|---|---|---|
| base | q1_point_1h | Hive (no catalog) | 24.8 | 56.6 | 0.020 | 0.015 | 1.04 MiB |
| base | q1_point_1h | Hive + index file | 27.8 | 53.1 | 0.010 | 0.005 | 1.08 MiB |
| base | q1_point_1h | DuckLake | 54.8 | 66.4 | 0.050 | 0.025 | 1.07 MiB |
| base | q1_point_1h | Iceberg | 30.1 | 68.1 | 0.020 | 0.020 | 1.06 MiB |
| base | q1_point_1h | Fixed scheme (exact keys) | 16.9 | 33.6 | 0.010 | 0.010 | 1.09 MiB |
| base | q2_multi_1h | Hive (no catalog) | 42.2 | 52.9 | 0.030 | 0.020 | 3.99 MiB |
| base | q2_multi_1h | Hive + index file | 51.1 | 59.0 | 0.050 | 0.025 | 3.78 MiB |
| base | q2_multi_1h | DuckLake | 37.8 | 61.2 | 0.030 | 0.040 | 4.05 MiB |
| base | q2_multi_1h | Iceberg | 47.4 | 58.3 | 0.030 | 0.020 | 4.00 MiB |
| base | q2_multi_1h | Fixed scheme (exact keys) | 42.0 | 51.1 | 0.030 | 0.020 | 3.80 MiB |
| base | q3_rollup | Hive (no catalog) | 34.8 | 45.2 | 0.030 | 0.035 | 5.71 MiB |
| base | q3_rollup | Hive + index file | 41.0 | 51.1 | 0.030 | 0.030 | 3.38 MiB |
| base | q3_rollup | DuckLake | 32.0 | 52.5 | 0.040 | 0.030 | 5.72 MiB |
| base | q3_rollup | Iceberg | 39.7 | 64.9 | 0.040 | 0.040 | 3.38 MiB |
| base | q3_rollup | Fixed scheme (exact keys) | 32.9 | 38.1 | 0.030 | 0.035 | 5.71 MiB |
| base | q4_asof | Hive (no catalog) | 275 | 494 | 0.120 | 0.130 | 6.50 MiB |
| base | q4_asof | Hive + index file | 279 | 469 | 0.130 | 0.115 | 6.48 MiB |
| base | q4_asof | DuckLake | 243 | 443 | 0.120 | 0.105 | 1.69 MiB |
| base | q4_asof | Iceberg | 267 | 458 | 0.120 | 0.125 | 6.39 MiB |
| base | q4_asof | Fixed scheme (exact keys) | 285 | 511 | 0.130 | 0.125 | 6.53 MiB |
| base | q6_packet_week | Hive (no catalog) | 72.3 | 122 | 0.050 | 0.050 | 6.10 MiB |
| base | q6_packet_week | Hive + index file | 79.0 | 149 | 0.050 | 0.055 | 6.12 MiB |
| base | q6_packet_week | DuckLake | 63.8 | 96.8 | 0.040 | 0.040 | 1.18 MiB |
| base | q6_packet_week | Iceberg | 75.8 | 141 | 0.060 | 0.050 | 6.13 MiB |
| base | q6_packet_week | Fixed scheme (exact keys) | 69.8 | 130 | 0.050 | 0.045 | 6.01 MiB |


## Resource use on this client, step by step

What did each step cost the machine that ran it: processor, memory, network, disk, and the catalog server?


Sampled every second on vm (4 cores, 15.7 GiB). 'Tool' is this harness and every process it started; 'host' is the whole machine, so other tenants show up there. Cores busy = CPU seconds divided by duration. Postgres columns cover Postgres processes on this machine only. The full time series is in records.parquet as op = 'resource_sample'.

| Step | Profile | Duration s | Tool CPU s | Cores busy | Cores busy (peak) | Host CPU % avg | Host CPU % peak | Tool memory peak | Host memory peak | Network in (no loopback) | Network out (no loopback) | Disk read | Disk written | Postgres CPU s | Postgres memory peak | Work dir peak |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| raw.net | full | 20.2 | 8.7 | 0.43 | 1.39 | 30 | 58 | 426.36 MiB | 2.75 GiB | 14.62 KiB | 20.01 KiB | 108.00 KiB | 688.00 KiB | 0.0 | 87.72 MiB | 440.97 KiB |
| raw.sizes | full | 40.5 | 17.3 | 0.43 | 1.27 | 26 | 51 | 431.46 MiB | 2.62 GiB | 1.79 KiB | 3.87 KiB | 0 B | 1.21 MiB | 0.0 | 87.72 MiB | 440.97 KiB |
| raw.range | full | 20.3 | 8.2 | 0.40 | 0.85 | 28 | 52 | 457.31 MiB | 2.15 GiB | 385 B | 550 B | 0 B | 100.00 KiB | 0.0 | 87.72 MiB | 440.97 KiB |
| raw.list | full | 17.2 | 10.2 | 0.60 | 0.90 | 38 | 46 | 218.00 MiB | 2.03 GiB | 222 B | 449 B | 0 B | 836.00 KiB | 0.0 | 87.72 MiB | 440.97 KiB |
| raw.ramp | full | 24.8 | 12.5 | 0.50 | 1.38 | 28 | 46 | 466.18 MiB | 2.23 GiB | 385 B | 393 B | 0 B | 1.05 MiB | 0.0 | 87.72 MiB | 440.97 KiB |
| raw.soak | full | 20.5 | 11.3 | 0.55 | 1.46 | 30 | 62 | 467.01 MiB | 2.24 GiB | 385 B | 552 B | 0 B | 108.00 KiB | 0.0 | 87.72 MiB | 440.97 KiB |
| layout.stage | full | 0.3 | 0.2 | 0.78 | 0.78 | 33 | 33 | 226.71 MiB | 2.12 GiB | 0 B | 0 B | 0 B | 40.00 KiB | 0.0 | 87.72 MiB | 440.97 KiB |
| variant.day_pkt | full | 1.5 | 3.4 | 2.32 | 3.33 | 82 | 89 | 1.85 GiB | 3.52 GiB | 0 B | 0 B | 0 B | 0 B | 0.0 | 87.72 MiB | 440.97 KiB |
| variant.hour | full | 1.9 | 3.1 | 1.64 | 3.01 | 85 | 85 | 1.47 GiB | 3.13 GiB | 0 B | 0 B | 0 B | 44.00 KiB | 0.0 | 87.72 MiB | 440.97 KiB |
| variant.10min | full | 5.0 | 7.1 | 1.40 | 2.67 | 61 | 72 | 1.76 GiB | 3.63 GiB | 156 B | 160 B | 0 B | 1,000.00 KiB | 0.0 | 87.72 MiB | 440.97 KiB |
| variant.day | full | 0.9 | 2.1 | 2.29 | 2.29 | 69 | 69 | 249.56 MiB | 2.50 GiB | 0 B | 0 B | 0 B | 0 B | 0.0 | 87.72 MiB | 440.97 KiB |
| variant.ch_day | full | 1.7 | 3.3 | 1.97 | 3.29 | 84 | 88 | 1.83 GiB | 3.55 GiB | 0 B | 0 B | 0 B | 0 B | 0.0 | 87.72 MiB | 440.97 KiB |
| variant.pg4_2d | full | 2.0 | 4.4 | 2.25 | 2.62 | 69 | 74 | 1,017.32 MiB | 3.20 GiB | 0 B | 0 B | 0 B | 60.00 KiB | 0.0 | 87.72 MiB | 440.97 KiB |
| layout.build | full | 36.0 | 28.9 | 0.80 | 1.29 | 37 | 43 | 478.98 MiB | 2.68 GiB | 836 B | 1.21 KiB | 4.31 MiB | 60.36 MiB | 0.0 | 141.75 MiB | 440.97 KiB |
| layout.query | full | 435 | 223 | 0.51 | 1.44 | 37 | 54 | 584.75 MiB | 2.59 GiB | 44.89 KiB | 39.10 KiB | 170.25 MiB | 56.46 MiB | 0.0 | 111.39 MiB | 454.91 KiB |
| layout.query.ops | ops | 7.2 | 5.4 | 0.76 | 0.94 | 36 | 38 | 525.95 MiB | 2.56 GiB | 0 B | 0 B | 0 B | 564.00 KiB | 0.0 | 119.61 MiB | 448.02 KiB |
| maint.compact | full | 38.6 | 32.4 | 0.84 | 1.52 | 42 | 62 | 1.41 GiB | 3.95 GiB | 538 B | 709 B | 15.65 MiB | 7.33 MiB | 0.0 | 141.96 MiB | 475.42 KiB |
| maint.commits | full | 4.3 | 4.5 | 1.03 | 1.99 | 35 | 51 | 1,020.89 MiB | 3.63 GiB | 292 B | 521 B | 588.00 KiB | 2.64 MiB | 0.0 | 120.56 MiB | 447.96 KiB |
| maint.ingest | full | 34.9 | 24.2 | 0.69 | 1.23 | 33 | 40 | 1.02 GiB | 3.57 GiB | 538 B | 709 B | 2.22 MiB | 27.00 MiB | 0.0 | 155.51 MiB | 466.18 KiB |
| layout.growth | full | 4.9 | 5.4 | 1.11 | 1.36 | 42 | 44 | 1,005.43 MiB | 3.54 GiB | 0 B | 0 B | 44.00 KiB | 4.75 MiB | 0.0 | 122.59 MiB | 466.11 KiB |
| layout.workers | full | 14.1 | 14.3 | 1.02 | 2.13 | 47 | 64 | 1.46 GiB | 3.81 GiB | 156 B | 160 B | 25.46 MiB | 1.62 MiB | 0.0 | 142.67 MiB | 561.19 KiB |
| ingest.part | full | 2.8 | 3.0 | 1.07 | 1.23 | 34 | 36 | 1.02 GiB | 3.66 GiB | 160 B | 164 B | 128.00 KiB | 17.22 MiB | 0.0 | 153.62 MiB | 560.85 KiB |


### What the catalog database did, from Postgres's own statistics


Asked of the server, so it holds wherever Postgres runs. WAL is everything the server wrote in the step (all databases). Statement time needs pg_stat_statements; blank means it is not installed.

| Step | WAL written | Commits | Rows inserted | Rows deleted | Blocks read from disk | Statement time s | Database size at end |
|---|---|---|---|---|---|---|---|
| raw.net | 0 B | 14 | 0 | 0 | 0 |  | 16.33 MiB |
| raw.sizes | 0 B | 8 | 0 | 0 | 0 |  | 16.33 MiB |
| raw.range | 0 B | 6 | 0 | 0 | 0 |  | 16.33 MiB |
| raw.list | 0 B | 8 | 0 | 0 | 0 |  | 16.33 MiB |
| raw.ramp | 0 B | 6 | 0 | 0 | 0 |  | 16.33 MiB |
| raw.soak | 0 B | 6 | 0 | 0 | 0 |  | 16.33 MiB |
| layout.stage | 0 B | 0 | 0 | 0 | 0 |  | 16.33 MiB |
| variant.day_pkt | 0 B | 17 | 0 | 0 | 0 |  | 16.33 MiB |
| variant.hour | 0 B | 8 | 0 | 0 | 0 |  | 16.33 MiB |
| variant.10min | 0 B | 8 | 0 | 0 | 0 |  | 16.33 MiB |
| variant.day | 0 B | 0 | 0 | 0 | 0 |  | 16.33 MiB |
| variant.ch_day | 0 B | 16 | 0 | 0 | 0 |  | 16.33 MiB |
| variant.pg4_2d | 0 B | 8 | 0 | 0 | 0 |  | 16.33 MiB |
| layout.build | 6.43 MiB | 389 | 20,286 | 6,999 | 509 |  | 16.43 MiB |
| layout.query | 675.11 KiB | 1,014 | 112 | 1 | 252 |  | 16.47 MiB |
| layout.query.ops | 0 B | 48 | 0 | 0 | 0 |  | 16.47 MiB |
| maint.compact | 1.17 MiB | 173 | 3,076 | 3,031 | 15 |  | 16.47 MiB |
| maint.commits | 599.75 KiB | 211 | 1,332 | 1,108 | 12 |  | 16.47 MiB |
| maint.ingest | 15.72 MiB | 1,082 | 89,276 | 88,395 | 72 |  | 16.52 MiB |
| layout.growth | 1.53 MiB | 283 | 4,367 | 2,952 | 20 |  | 16.72 MiB |
| layout.workers | 2.05 KiB | 103 | 0 | 0 | 0 |  | 16.72 MiB |
| ingest.part | 14.33 MiB | 398 | 85,833 | 85,696 | 5 |  | 16.88 MiB |

