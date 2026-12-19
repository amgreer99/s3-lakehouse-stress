# S3 stress and lakehouse layout report


All data is synthetic. Every number comes from the runs listed below; nothing is estimated.

| Run | Client | Host | Cores | RAM GiB | Endpoint | Steps done | Steps failed |
|---|---|---|---|---|---|---|---|
| smoke-v4 | sandbox | vm | 4 | 15.7 | http://127.0.0.1:5555 | 22 | 0 |


No failed steps, no client-limited load steps, and every layout returned identical answers.


**1,363 MiB/s** Peak download (large objects) · **420 MiB/s** Peak upload (large objects) · **481/s** Peak GET rate · **6,205/s** Keys listed per second · **none** Lowest parallelism with errors


## Raw S3: throughput and latency

How fast can this client move data, and how does latency respond to parallelism?


### Link ceiling (large objects)

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| get | 4 MiB | 1 | 175 | 700 | 5.7 | 7.5 | 18.7 | 0 | 23 |
| get | 4 MiB | 4 | 341 | 1,363 | 11.5 | 17.4 | 21.1 | 0 | 38 |
| put | 4 MiB | 1 | 65.3 | 261 | 15.4 | 18.9 | 22.2 | 0 | 22 |
| put | 4 MiB | 4 | 105 | 420 | 38.0 | 53.6 | 57.5 | 0 | 35 |


### Object size sweep

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| get | 1 KiB | 1 | 370 | 0.4 | 2.6 | 3.7 | 10.2 | 0 | 20 |
| get | 1 KiB | 8 | 441 | 0.4 | 18.1 | 22.5 | 33.8 | 0 | 30 |
| put | 1 KiB | 1 | 356 | 0.3 | 2.7 | 4.3 | 16.1 | 0 | 21 |
| put | 1 KiB | 8 | 364 | 0.4 | 20.9 | 34.4 | 195 | 0 | 28 |
| get | 256 KiB | 1 | 360 | 89.9 | 2.7 | 4.0 | 13.1 | 0 | 21 |
| get | 256 KiB | 8 | 481 | 120 | 16.5 | 20.3 | 28.5 | 0 | 30 |
| put | 256 KiB | 1 | 286 | 71.4 | 3.5 | 4.3 | 18.1 | 0 | 21 |
| put | 256 KiB | 8 | 312 | 77.9 | 25.7 | 29.8 | 31.5 | 0 | 29 |


### Ranged reads inside one large object

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| range | 64 KiB | 1 | 194 | 12.1 | 5.1 | 7.0 | 18.6 | 0 | 20 |
| range | 64 KiB | 8 | 343 | 21.4 | 23.5 | 30.2 | 41.3 | 0 | 35 |
| range | 1 MiB | 1 | 177 | 177 | 5.6 | 7.5 | 13.1 | 0 | 20 |
| range | 1 MiB | 8 | 315 | 315 | 25.2 | 34.3 | 44.1 | 0 | 37 |


## Raw S3: listing and deleting

What does it cost to find out what is in the bucket as the key count grows?

| Key shape | Keys | List all, s | Keys listed/s | ms per page of 1,000 | Tiny PUTs/s (64 parallel) | Batch deletes/s |
|---|---|---|---|---|---|---|
| flat | 500 | 0.086 | 5,803 | 86.3 | 428 | 24,117 |
| flat | 2,000 | 0.326 | 6,138 | 163 | 401 | 27,412 |
| nested | 500 | 0.086 | 5,828 | 85.8 | 401 | 27,033 |
| nested | 2,000 | 0.366 | 5,486 | 183 | 366 | 29,272 |


## Raw S3: ramp to saturation

At what parallelism does mixed read/write throughput stop growing, or errors begin?

| Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Errors % | Throttled | Client CPU % |
|---|---|---|---|---|---|---|---|
| 1 | 311 | 19.5 | 3.1 | 4.9 | 0 | 0 | 21 |
| 2 | 446 | 27.9 | 3.7 | 15.4 | 0 | 0 | 26 |
| 4 | 472 | 29.5 | 7.5 | 20.5 | 0 | 0 | 29 |
| 8 | 471 | 29.4 | 15.8 | 30.6 | 0 | 0 | 29 |


## Raw S3: soak

Is performance steady over time, or does it drift and spike?


3 intervals. Throughput mean 28.7 MiB/s, lowest 27.5, highest 30.3, variation 4.2 % of the mean. Worst single request 33.0 ms.


## Layouts: the same files found four ways

With identical data files, what does each way of finding them cost, and how does that change as files get smaller and more numerous?


Cold runs (DuckDB caches off), median of the repeats. Hive queries include the date and packet path predicates a careful client would add; 'Hive, no path predicates' shows what happens without them. 'Hive, computed paths' is a client that builds the directory names itself from the channel or packet and the dates, and lists only those directories. The DuckLake catalog here is a local DuckDB file, so its lookups do not cross the network.


### Client profile: full


### q1_point_1h: One channel, one hour (a plot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 38.3 | 15.1 | 4 | 0 | 0.41 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 34.3 | 16.8 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 36.3 | 16.3 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 32.9 | 15.0 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 34.7 | 7.1 | 9 | 0 | 0.45 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 38.5 | 17.1 | 9 | 0 | 0.44 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 48.7 | 19.9 | 5 | 0 | 0.36 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 26.5 | 12.7 | 7 | 1 | 0.38 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 31.5 | 14.3 | 7 | 1 | 0.38 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 45.6 | 15.0 | 11 | 1 | 0.50 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 29.8 | 6.4 | 10 | 0 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 36.2 | 17.7 | 10 | 0 | 0.38 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 32.6 | 16.5 | 3 | 0 | 0.30 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 16.5 | 7.9 | 4 | 1 | 0.31 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 13.2 | 5.7 | 4 | 1 | 0.31 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 38.4 | 8.6 | 13 | 1 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 25.2 | 8.4 | 7 | 0 | 0.32 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 19.9 | 9.0 | 7 | 0 | 0.32 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 37.7 | 20.2 | 3 | 0 | 0.30 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 22.8 | 11.3 | 5 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 16.3 | 7.2 | 4 | 1 | 0.31 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 68.2 | 9.9 | 23 | 1 | 0.63 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 26.6 | 7.8 | 7 | 0 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 21.6 | 10.4 | 7 | 0 | 0.32 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 35.0 | 18.2 | 3 | 0 | 0.21 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 34.9 | 27.1 | 4 | 1 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 14.6 | 6.6 | 4 | 1 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 354 | 25.4 | 166 | 1 | 1.84 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 31.5 | 7.3 | 7 | 0 | 0.27 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 21.1 | 9.9 | 7 | 0 | 0.23 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 31.9 | 16.4 | 3 | 0 | 0.06 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 99.4 | 36.4 | 27 | 1 | 0.45 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 72.0 | 10.2 | 27 | 1 | 0.45 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 639 | 36.5 | 243 | 1 | 3.74 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 32.8 | 7.6 | 7 | 0 | 0.15 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 106 | 8.0 | 7 | 0 | 0.09 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 64.6 | 16.3 | 18 | 0 | 0.08 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 663 | 345 | 169 | 13 | 2.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 345 | 23.1 | 157 | 1 | 2.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,590 | 352 | 1,465 | 13 | 17.94 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 111 | 6.9 | 22 | 0 | 0.57 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 58.9 | 9.2 | 26 | 0 | 0.20 |


### q2_multi_1h: Five channels in five packets, one hour

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 57.8 | 2.1 | 15 | 0 | 0.70 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 64.5 | 12.4 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 198 | 15.8 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 63.2 | 13.4 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 67.6 | 6.9 | 20 | 0 | 0.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 74.3 | 17.1 | 20 | 0 | 0.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 61.9 | 2.4 | 18 | 0 | 0.76 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 60.8 | 10.0 | 22 | 1 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 82.3 | 20.1 | 24 | 3 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 69.9 | 12.2 | 22 | 1 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 64.5 | 6.4 | 25 | 0 | 0.82 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 85.0 | 16.4 | 27 | 0 | 0.82 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 32.9 | 2.3 | 10 | 0 | 0.40 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 34.2 | 7.6 | 11 | 1 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 39.3 | 15.9 | 15 | 5 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 48.7 | 8.0 | 16 | 1 | 0.54 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 199 | 8.0 | 14 | 0 | 0.47 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 46.7 | 9.0 | 18 | 0 | 0.46 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 38.7 | 3.0 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 39.0 | 9.1 | 12 | 1 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 48.3 | 21.0 | 15 | 5 | 0.46 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 75.3 | 9.8 | 26 | 1 | 0.70 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 46.2 | 8.7 | 14 | 0 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 49.2 | 9.8 | 18 | 0 | 0.46 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 35.0 | 2.4 | 10 | 0 | 0.13 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 53.5 | 26.7 | 11 | 1 | 0.17 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 49.2 | 21.9 | 15 | 5 | 0.17 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 380 | 25.3 | 169 | 1 | 1.76 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 42.8 | 6.8 | 14 | 0 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 45.6 | 9.8 | 18 | 0 | 0.18 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 33.3 | 2.1 | 10 | 0 | 0.13 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 329 | 36.8 | 126 | 1 | 1.97 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 307 | 34.3 | 130 | 5 | 1.97 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 649 | 37.3 | 246 | 1 | 3.80 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 51.0 | 7.3 | 14 | 0 | 0.27 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 42.8 | 9.1 | 18 | 0 | 0.21 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 130 | 1.9 | 60 | 0 | 0.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 1,886 | 344 | 763 | 13 | 9.39 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 1,661 | 104 | 755 | 5 | 9.39 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,931 | 348 | 1,483 | 13 | 18.02 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 196 | 6.3 | 64 | 0 | 0.95 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 207 | 9.9 | 93 | 0 | 0.58 |


### q3_rollup: One channel, hourly min/max/mean over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 29.6 | 2.2 | 4 | 0 | 0.23 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 35.5 | 13.3 | 6 | 1 | 0.27 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 41.9 | 17.2 | 6 | 1 | 0.27 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 43.0 | 7.0 | 9 | 0 | 0.28 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 40.9 | 16.0 | 9 | 0 | 0.27 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 33.1 | 2.5 | 6 | 0 | 0.37 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 30.3 | 9.6 | 8 | 1 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 40.7 | 14.5 | 8 | 1 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 38.1 | 6.3 | 11 | 0 | 0.40 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 43.3 | 15.5 | 11 | 0 | 0.40 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 21.7 | 2.3 | 3 | 0 | 0.18 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 24.0 | 8.1 | 4 | 1 | 0.19 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 22.2 | 6.1 | 4 | 1 | 0.19 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 34.2 | 9.7 | 7 | 0 | 0.21 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 27.2 | 8.9 | 7 | 0 | 0.20 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 33.0 | 2.9 | 6 | 0 | 0.37 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 32.9 | 9.4 | 7 | 1 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 33.9 | 10.0 | 8 | 2 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 40.2 | 8.3 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 35.3 | 9.2 | 11 | 0 | 0.39 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 23.6 | 2.6 | 3 | 0 | 0.12 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 42.5 | 26.5 | 4 | 1 | 0.14 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 22.0 | 6.5 | 4 | 1 | 0.14 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 34.6 | 6.7 | 7 | 0 | 0.19 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 27.1 | 9.2 | 7 | 0 | 0.15 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 153 | 2.3 | 72 | 0 | 1.05 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 195 | 36.6 | 73 | 1 | 1.42 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 170 | 9.6 | 73 | 1 | 1.42 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 180 | 7.3 | 76 | 0 | 1.49 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 222 | 9.7 | 99 | 0 | 1.42 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 602 | 2.2 | 288 | 0 | 2.12 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 942 | 341 | 301 | 13 | 4.05 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 641 | 23.3 | 289 | 1 | 4.05 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 664 | 6.5 | 292 | 0 | 4.46 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 941 | 12.3 | 435 | 0 | 4.08 |


### q4_asof: Latest value of every channel at an instant (a display snapshot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 273 | 2.4 | 91 | 0 | 7.71 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 310 | 13.5 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 346 | 16.0 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 300 | 13.3 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 297 | 6.8 | 96 | 0 | 7.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 293 | 16.3 | 96 | 0 | 7.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 831 | 2.9 | 276 | 0 | 13.48 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 664 | 10.3 | 280 | 1 | 13.64 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 846 | 14.7 | 282 | 1 | 13.72 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 826 | 14.3 | 280 | 1 | 13.51 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 701 | 6.7 | 288 | 0 | 13.62 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 692 | 13.8 | 292 | 0 | 13.62 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 265 | 2.3 | 101 | 0 | 5.39 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 275 | 8.1 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 223 | 6.7 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 278 | 8.4 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 296 | 8.8 | 105 | 0 | 5.50 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 257 | 8.8 | 114 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 264 | 2.8 | 100 | 0 | 5.38 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 252 | 9.1 | 102 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 263 | 7.5 | 101 | 1 | 5.48 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 312 | 9.7 | 111 | 1 | 5.65 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 282 | 8.0 | 104 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 257 | 8.8 | 113 | 0 | 5.49 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 735 | 2.7 | 326 | 0 | 5.50 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 716 | 25.9 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 752 | 26.9 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 778 | 26.0 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 701 | 6.8 | 330 | 0 | 6.98 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 1,018 | 10.6 | 492 | 0 | 6.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 45.3 | 2.1 | 20 | 0 | 0.26 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 596 | 36.4 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 569 | 36.1 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 598 | 36.1 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 67.4 | 7.3 | 24 | 0 | 0.47 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 74.7 | 10.7 | 33 | 0 | 0.41 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 51.0 | 1.9 | 20 | 0 | 0.07 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 3,415 | 345 | 1,463 | 13 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 3,336 | 333 | 1,462 | 12 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,459 | 344 | 1,463 | 13 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 117 | 7.1 | 24 | 0 | 0.58 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 70.8 | 8.9 | 33 | 0 | 0.21 |


### q5_day_scan: Every channel for one day (scan throughput)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 282 | 2.7 | 91 | 0 | 7.71 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 313 | 15.2 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 335 | 17.3 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 314 | 7.0 | 96 | 0 | 7.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 296 | 17.2 | 96 | 0 | 7.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 571 | 3.2 | 184 | 0 | 14.51 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 555 | 13.9 | 188 | 1 | 14.56 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 573 | 14.7 | 188 | 1 | 14.56 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 560 | 7.7 | 191 | 0 | 14.57 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 476 | 13.7 | 193 | 0 | 14.57 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 302 | 2.7 | 105 | 0 | 5.39 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 291 | 8.3 | 106 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 240 | 7.0 | 106 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 298 | 8.4 | 109 | 0 | 5.50 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 260 | 8.5 | 118 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 275 | 2.4 | 105 | 0 | 5.39 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 237 | 8.5 | 107 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 272 | 8.7 | 106 | 1 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 293 | 9.0 | 109 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 270 | 8.9 | 118 | 0 | 5.49 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 655 | 2.3 | 326 | 0 | 5.50 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 711 | 26.3 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 700 | 25.1 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 686 | 6.5 | 330 | 0 | 6.98 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 984 | 9.7 | 492 | 0 | 6.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 1,158 | 2.6 | 480 | 0 | 6.35 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 1,015 | 36.0 | 481 | 1 | 9.71 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 1,034 | 35.4 | 481 | 1 | 9.71 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 1,089 | 7.4 | 484 | 0 | 9.78 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 1,477 | 12.2 | 723 | 0 | 9.72 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 6,602 | 2.6 | 2,880 | 0 | 9.76 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 7,014 | 341 | 2,893 | 13 | 25.70 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 7,177 | 342 | 2,892 | 12 | 25.70 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 6,375 | 7.7 | 2,884 | 0 | 26.10 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 8,894 | 26.0 | 4,323 | 0 | 25.72 |


### q6_packet_week: One packet's 30 channels over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 52.9 | 2.3 | 13 | 0 | 1.02 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 56.1 | 13.5 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 66.3 | 16.3 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 66.1 | 16.2 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 65.4 | 7.7 | 18 | 0 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 64.5 | 18.2 | 18 | 0 | 1.06 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 71.6 | 3.0 | 23 | 0 | 1.66 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 79.9 | 13.7 | 27 | 1 | 1.71 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 72.9 | 12.3 | 25 | 1 | 1.67 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 83.2 | 12.4 | 29 | 1 | 1.79 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 83.1 | 7.9 | 28 | 0 | 1.68 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 71.1 | 14.7 | 28 | 0 | 1.68 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 43.9 | 3.0 | 12 | 0 | 0.59 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 42.1 | 7.7 | 14 | 1 | 0.62 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 32.2 | 6.1 | 13 | 1 | 0.60 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 58.6 | 8.0 | 22 | 1 | 0.75 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 45.0 | 8.4 | 16 | 0 | 0.61 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 41.7 | 11.5 | 16 | 0 | 0.61 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 65.3 | 2.4 | 24 | 0 | 1.19 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 65.8 | 8.6 | 26 | 1 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 72.4 | 11.7 | 26 | 2 | 1.20 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 120 | 10.0 | 43 | 1 | 1.50 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 69.9 | 8.1 | 28 | 0 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 74.4 | 11.4 | 29 | 0 | 1.21 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 120 | 1.9 | 60 | 0 | 0.62 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 157 | 29.0 | 62 | 1 | 0.85 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 206 | 86.0 | 90 | 30 | 0.83 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 445 | 26.4 | 194 | 1 | 2.22 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 133 | 6.4 | 64 | 0 | 0.89 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 187 | 10.6 | 93 | 0 | 0.84 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 121 | 3.2 | 48 | 0 | 0.73 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 134 | 36.6 | 50 | 1 | 1.11 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 109 | 9.0 | 49 | 1 | 1.09 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 620 | 38.4 | 265 | 1 | 4.38 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 128 | 7.8 | 52 | 0 | 1.17 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 149 | 11.0 | 75 | 0 | 1.10 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 640 | 2.8 | 288 | 0 | 1.12 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 1,012 | 353 | 302 | 13 | 3.30 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 723 | 24.8 | 289 | 1 | 3.28 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,607 | 341 | 1,597 | 13 | 18.78 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 664 | 6.9 | 292 | 0 | 3.69 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 1,030 | 15.6 | 435 | 0 | 3.31 |


### q7_count_all: Row count of the whole table

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 4.7 |  | 0 | 0 | 0.00 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 13.4 |  | 3 | 1 | 0.09 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 7.0 |  | 3 | 0 | 0.00 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 18.9 | 4.2 | 6 | 0 | 0.09 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 6.1 |  | 0 | 0 | 0.00 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 28.6 | 13.0 | 7 | 1 | 0.16 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 8.5 |  | 3 | 0 | 0.00 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 34.6 | 14.1 | 12 | 0 | 0.16 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 6.7 |  | 0 | 0 | 0.00 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 29.7 | 7.4 | 11 | 1 | 0.16 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 7.5 |  | 3 | 0 | 0.00 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 47.7 | 8.1 | 23 | 0 | 0.17 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 5.6 |  | 0 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 47.9 | 7.8 | 21 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 7.8 |  | 3 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 99.9 | 10.5 | 43 | 0 | 0.33 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 4.5 |  | 0 | 0 | 0.00 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 365 | 25.4 | 164 | 1 | 1.64 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 6.1 |  | 3 | 0 | 0.00 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 659 | 9.4 | 329 | 0 | 1.64 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 6.8 |  | 0 | 0 | 0.00 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 521 | 33.4 | 241 | 1 | 3.68 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 7.0 |  | 3 | 0 | 0.00 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 1,060 | 10.3 | 483 | 0 | 3.69 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 6.6 |  | 0 | 0 | 0.00 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 3,484 | 369 | 1,453 | 13 | 17.86 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 9.0 |  | 3 | 0 | 0.00 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 6,529 | 28.0 | 2,883 | 0 | 17.88 |


### Client profile: ops


### q1_point_1h: One channel, one hour (a plot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 44.5 | 28.3 | 3 | 0 | 0.30 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 21.9 | 9.9 | 5 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 16.5 | 7.7 | 4 | 1 | 0.31 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 22.9 | 7.5 | 7 | 0 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 22.9 | 10.9 | 7 | 0 | 0.32 |


### q2_multi_1h: Five channels in five packets, one hour

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 35.0 | 2.3 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 44.9 | 11.9 | 12 | 1 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 46.7 | 20.8 | 15 | 5 | 0.46 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 41.8 | 7.8 | 14 | 0 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 53.0 | 10.1 | 18 | 0 | 0.46 |


### q3_rollup: One channel, hourly min/max/mean over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 31.9 | 1.9 | 6 | 0 | 0.37 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 36.5 | 10.6 | 7 | 1 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 34.3 | 10.5 | 8 | 2 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 36.3 | 7.0 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 45.2 | 10.8 | 11 | 0 | 0.39 |


### q4_asof: Latest value of every channel at an instant (a display snapshot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 256 | 2.1 | 100 | 0 | 5.38 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 278 | 9.7 | 102 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 252 | 7.4 | 101 | 1 | 5.48 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 252 | 6.9 | 104 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 310 | 10.8 | 113 | 0 | 5.49 |


### q5_day_scan: Every channel for one day (scan throughput)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 265 | 2.1 | 105 | 0 | 5.39 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 304 | 10.1 | 107 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 264 | 7.2 | 106 | 1 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 292 | 7.1 | 109 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 301 | 10.0 | 118 | 0 | 5.49 |


### q6_packet_week: One packet's 30 channels over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 61.2 | 2.2 | 24 | 0 | 1.19 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 75.9 | 9.9 | 26 | 1 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 64.2 | 10.5 | 26 | 2 | 1.20 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 73.2 | 7.8 | 28 | 0 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 84.0 | 12.4 | 29 | 0 | 1.21 |


### q7_count_all: Row count of the whole table

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 5.5 |  | 0 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 59.2 | 9.1 | 21 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 7.7 |  | 3 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 99.4 | 10.6 | 43 | 0 | 0.33 |


### Cost of connecting, before the first query

| Variant | Layout | Open ms | Requests |
|---|---|---|---|
| 10min_pkt | DuckLake | 167 | 0 |
| 10min_pkt | Hive (no catalog) | 48.8 | 0 |
| 10min_pkt | Hive, computed paths | 48.8 | 0 |
| 10min_pkt | Hive, no path predicates | 53.5 | 0 |
| 10min_pkt | Iceberg | 128 | 0 |
| 10min_pkt | Hive + index file | 48.9 | 0 |
| base | DuckLake | 254 | 0 |
| base | Hive (no catalog) | 105 | 0 |
| base | Hive, computed paths | 66.5 | 0 |
| base | Hive, no path predicates | 64.3 | 0 |
| base | Iceberg | 198 | 0 |
| base | Hive + index file | 58.6 | 0 |
| ch_day | DuckLake | 168 | 0 |
| ch_day | Hive (no catalog) | 49.3 | 0 |
| ch_day | Hive, computed paths | 48.8 | 0 |
| ch_day | Hive, no path predicates | 46.2 | 0 |
| ch_day | Iceberg | 131 | 0 |
| ch_day | Hive + index file | 49.3 | 0 |
| day | DuckLake | 153 | 0 |
| day | Hive (no catalog) | 52.6 | 0 |
| day | Hive, computed paths | 49.8 | 0 |
| day | Hive, no path predicates | 49.0 | 0 |
| day | Iceberg | 130 | 0 |
| day | Hive + index file | 48.1 | 0 |
| day_pkt | DuckLake | 158 | 0 |
| day_pkt | Hive (no catalog) | 48.2 | 0 |
| day_pkt | Hive, computed paths | 56.2 | 0 |
| day_pkt | Hive, no path predicates | 48.8 | 0 |
| day_pkt | Iceberg | 127 | 0 |
| day_pkt | Hive + index file | 59.2 | 0 |
| hour_pkt | DuckLake | 159 | 0 |
| hour_pkt | Hive (no catalog) | 52.2 | 0 |
| hour_pkt | Hive, computed paths | 50.7 | 0 |
| hour_pkt | Hive, no path predicates | 64.1 | 0 |
| hour_pkt | Iceberg | 128 | 0 |
| hour_pkt | Hive + index file | 47.2 | 0 |
| pg4_2d | DuckLake | 164 | 0 |
| pg4_2d | Hive (no catalog) | 49.1 | 0 |
| pg4_2d | Hive, computed paths | 66.0 | 0 |
| pg4_2d | Hive, no path predicates | 53.7 | 0 |
| pg4_2d | Iceberg | 128 | 0 |
| pg4_2d | Hive + index file | 64.7 | 0 |


### Cost of building each layout's metadata

| Variant | Layout | Files | Data GB | Metadata bytes | Build s |
|---|---|---|---|---|---|
| day | DuckLake | 1 | 0.017 | 376,832 | 0.4 |
| day | Hive (no catalog) | 1 | 0.017 | 0 | 0.0 |
| day | Iceberg | 1 | 0.017 | 11,662 | 0.2 |
| day | Hive + index file | 1 | 0.017 | 3,131 | 0.0 |
| pg4_2d | DuckLake | 3 | 0.031 | 376,832 | 0.4 |
| pg4_2d | Hive (no catalog) | 3 | 0.031 | 0 | 0.0 |
| pg4_2d | Iceberg | 3 | 0.031 | 10,903 | 0.2 |
| pg4_2d | Hive + index file | 3 | 0.031 | 3,336 | 0.0 |
| day_pkt | DuckLake | 10 | 0.014 | 376,832 | 0.5 |
| day_pkt | Hive (no catalog) | 10 | 0.014 | 0 | 0.0 |
| day_pkt | Iceberg | 10 | 0.014 | 14,364 | 0.2 |
| day_pkt | Hive + index file | 10 | 0.014 | 3,613 | 0.0 |
| base | DuckLake | 20 | 0.027 | 409,600 | 0.5 |
| base | Hive (no catalog) | 20 | 0.027 | 0 | 0.0 |
| base | Iceberg | 20 | 0.027 | 17,399 | 1.0 |
| base | Hive + index file | 20 | 0.027 | 3,809 | 0.0 |
| ch_day | DuckLake | 163 | 0.013 | 565,248 | 1.6 |
| ch_day | Hive (no catalog) | 163 | 0.013 | 0 | 0.0 |
| ch_day | Iceberg | 163 | 0.013 | 54,000 | 1.2 |
| ch_day | Hive + index file | 163 | 0.013 | 5,768 | 0.0 |
| hour_pkt | DuckLake | 240 | 0.019 | 630,784 | 2.3 |
| hour_pkt | Hive (no catalog) | 240 | 0.019 | 0 | 0.0 |
| hour_pkt | Iceberg | 240 | 0.019 | 77,240 | 1.8 |
| hour_pkt | Hive + index file | 240 | 0.019 | 6,591 | 0.0 |
| 10min_pkt | DuckLake | 1,440 | 0.026 | 1,736,704 | 10.3 |
| 10min_pkt | Hive (no catalog) | 1,440 | 0.026 | 0 | 0.0 |
| 10min_pkt | Iceberg | 1,440 | 0.026 | 407,433 | 9.1 |
| 10min_pkt | Hive + index file | 1,440 | 0.026 | 21,687 | 0.0 |


### Cost of re-cutting the data to each strategy (repartitioning)

| Variant | Minutes per file | Files written | GB | Bytes per row | Seconds | M rows/s |
|---|---|---|---|---|---|---|
| day | 1440 | 1 | 0.017 | 1.51 | 0.8 | 13.47 |
| pg4_2d | 1440 | 3 | 0.031 | 1.39 | 1.6 | 14.02 |
| day_pkt | 1440 | 10 | 0.014 | 1.24 | 1.2 | 9.31 |
| ch_day | 1440 | 163 | 0.013 | 1.21 | 1.5 | 7.56 |
| hour_pkt | 60 | 240 | 0.019 | 1.71 | 1.5 | 7.13 |
| 10min_pkt | 10 | 1,440 | 0.026 | 2.36 | 4.8 | 2.30 |


## Maintenance: compaction with a reader running

What does it cost to compact small files back into large ones, and does a reader ever see a wrong or failed result meanwhile?

| Layout | Compaction s | Data files before | after | GB before | at peak | after cleanup | Reads ok | Reads WRONG | Reads FAILED | Reader p50 ms | Reader max ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| DuckLake | 2.3 | 240 | 1 | 0.019 | 0.052 | 0.033 | 6 | 0 | 0 | 334 | 473 |
| Hive (no catalog) | 2.7 | 240 | 10 | 0.019 |  | 0.016 | 16 | 0 | 1 | 113 | 295 |
| Iceberg | 7.1 | 240 | 250 | 0.019 | 0.093 | 0.093 | 48 | 0 | 0 | 62.7 | 280 |
| Hive + index file | 3.4 | 240 | 10 | 0.019 | 0.035 | 0.016 | 11 | 0 | 0 | 285 | 334 |


DuckLake: ducklake_merge_adjacent_files on this table only (files merge up to the target file size).


Hive (no catalog): rewrite with DuckDB, one file per day and packet. First reader error: HTTPException: HTTP Error: HTTP GET error reading 's3://s3-test-lakehouse/s3stress/lake/tmp-smoke-v4-compact-hive/telemetry/date=2026-01-01/pkt=1/part-0000.parquet' (HTTP 404 Not Found) NoSuchKey: The specified key does 


Iceberg: rewrite with PyIceberg overwrite, one commit per day and packet (PyIceberg has no native compaction; production Iceberg would use Spark or Trino rewrite_data_files).


Hive + index file: rewrite with DuckDB, one file per day and packet.


### Query cost before and after compaction

| Query | Layout | Phase | Wall ms | Requests | MB read |
|---|---|---|---|---|---|
| q1_point_1h | DuckLake | before | 34.2 | 3 | 0.06 |
| q1_point_1h | DuckLake | after | 120 | 13 | 1.25 |
| q1_point_1h | Hive (no catalog) | before | 97.3 | 27 | 0.45 |
| q1_point_1h | Hive (no catalog) | after | 19.0 | 5 | 0.37 |
| q1_point_1h | Iceberg | before | 58.2 | 7 | 0.16 |
| q1_point_1h | Iceberg | after | 47.8 | 16 | 3.35 |
| q1_point_1h | Hive + index file | before | 19.9 | 7 | 0.09 |
| q1_point_1h | Hive + index file | after | 21.1 | 8 | 0.37 |
| q4_asof | DuckLake | before | 63.0 | 20 | 0.26 |
| q4_asof | DuckLake | after | 214 | 38 | 4.31 |
| q4_asof | Hive (no catalog) | before | 647 | 251 | 3.93 |
| q4_asof | Hive (no catalog) | after | 245 | 102 | 7.74 |
| q4_asof | Iceberg | before | 64.1 | 24 | 0.48 |
| q4_asof | Iceberg | after | 204 | 62 | 36.70 |
| q4_asof | Hive + index file | before | 71.8 | 33 | 0.41 |
| q4_asof | Hive + index file | after | 260 | 114 | 7.74 |
| q5_day_scan | DuckLake | before | 1,130 | 480 | 6.35 |
| q5_day_scan | DuckLake | after | 575 | 106 | 15.09 |
| q5_day_scan | Hive (no catalog) | before | 1,196 | 481 | 9.71 |
| q5_day_scan | Hive (no catalog) | after | 240 | 106 | 7.74 |
| q5_day_scan | Iceberg | before | 1,050 | 484 | 9.79 |
| q5_day_scan | Iceberg | after | 221 | 62 | 36.70 |
| q5_day_scan | Hive + index file | before | 1,577 | 723 | 9.72 |
| q5_day_scan | Hive + index file | after | 266 | 118 | 7.75 |


## Maintenance: many small commits

Does adding one small file at a time get slower as commits pile up, and how much metadata is left behind?

| Layout | Commits | First ms | Last ms | Total s | Metadata bytes | Count query ms after | Requests |
|---|---|---|---|---|---|---|---|
| DuckLake | 20 | 19.8 | 17.9 | 0.4 | 409,600 | 34.4 | 0 |
| Hive (no catalog) | 20 | 3.4 | 3.0 | 0.1 | 351 | 53.1 | 22 |
| Iceberg | 20 | 56.6 | 72.4 | 1.4 | 393,676 | 8.1 | 3 |
| Hive + index file | 20 | 6.9 | 6.2 | 0.1 | 4,113 | 101 | 45 |


## Ingest policies: never compact, compact on a schedule, or inline

As small flushes keep arriving, what happens to query time, file count, metadata and bytes written under each policy?


One flush every 2 min for 3 packets. 'compact' rewrites and 'inline' flushes to files every 10 flushes. 'inline' keeps new rows in the DuckLake catalog database until then.

| Layout:policy | Flushes | Commit p50 ms | Commit p99 ms | Maintenance s | Data files at end | MB written | MB kept | Written / kept | Metadata MB | Total s |
|---|---|---|---|---|---|---|---|---|---|---|
| hive:none | 30 | 15.8 | 21.0 | 0.0 | 90 | 0.56 | 0.56 | 1.00x | 0.000 | 2.4 |
| hive:compact | 30 | 10.8 | 21.2 | 0.8 | 9 | 1.08 | 0.52 | 2.08x | 0.000 | 2.0 |
| index:compact | 30 | 13.8 | 24.6 | 0.8 | 9 | 1.08 | 0.52 | 2.08x | 0.004 | 2.2 |
| ducklake:none | 30 | 39.7 | 66.8 | 0.0 | 90 | 0.56 | 0.56 | 1.00x | 0.500 | 2.4 |
| ducklake:compact | 30 | 45.4 | 56.2 | 0.6 | 1 | 1.55 | 0.47 | 3.31x | 0.500 | 2.7 |
| ducklake:inline | 30 | 34.1 | 54.4 | 0.2 | 3 | 0.58 | 0.58 | 1.00x | 11.665 | 1.7 |
| iceberg:none | 30 | 99.8 | 115 | 0.0 | 90 | 0.56 | 0.56 | 1.00x | 0.709 | 5.3 |
| iceberg:compact | 30 | 105 | 217 | 4.0 | 99 | 0.96 | 0.96 | 1.00x | 1.554 | 8.9 |
| ducklake:inline_part | 30 | 36.2 | 59.5 | 0.2 | 9 | 0.54 | 0.54 | 1.00x | 11.682 | 2.0 |


### Query cost after the last flush

| Query | Layout:policy | Wall ms | Requests |
|---|---|---|---|
| Latest value of every channel | hive:none | 227 | 100 |
| Latest value of every channel | hive:compact | 30.8 | 13 |
| Latest value of every channel | index:compact | 28.2 | 12 |
| Latest value of every channel | ducklake:none | 39.5 | 18 |
| Latest value of every channel | ducklake:compact | 14.7 | 3 |
| Latest value of every channel | ducklake:inline | 10.7 | 2 |
| Latest value of every channel | iceberg:none | 135 | 51 |
| Latest value of every channel | iceberg:compact | 54.5 | 19 |
| Latest value of every channel | ducklake:inline_part | 22.4 | 6 |
| One channel, everything ingested so far | hive:none | 155 | 61 |
| One channel, everything ingested so far | hive:compact | 22.6 | 10 |
| One channel, everything ingested so far | index:compact | 33.7 | 15 |
| One channel, everything ingested so far | ducklake:none | 137 | 60 |
| One channel, everything ingested so far | ducklake:compact | 15.6 | 3 |
| One channel, everything ingested so far | ducklake:inline | 29.5 | 9 |
| One channel, everything ingested so far | iceberg:none | 223 | 93 |
| One channel, everything ingested so far | iceberg:compact | 53.8 | 19 |
| One channel, everything ingested so far | ducklake:inline_part | 31.5 | 9 |
| One channel, the last 10 minutes | hive:none | 91.1 | 36 |
| One channel, the last 10 minutes | hive:compact | 22.3 | 8 |
| One channel, the last 10 minutes | index:compact | 16.6 | 7 |
| One channel, the last 10 minutes | ducklake:none | 28.6 | 10 |
| One channel, the last 10 minutes | ducklake:compact | 41.0 | 3 |
| One channel, the last 10 minutes | ducklake:inline | 16.4 | 3 |
| One channel, the last 10 minutes | iceberg:none | 102 | 43 |
| One channel, the last 10 minutes | iceberg:compact | 45.8 | 15 |
| One channel, the last 10 minutes | ducklake:inline_part | 17.9 | 3 |


ducklake:inline_part: ducklake_flush_inlined_data.


hive:compact: rewrite per packet with DuckDB.


ducklake:inline: ducklake_flush_inlined_data.


index:compact: rewrite per packet with DuckDB.


ducklake:compact: ducklake_merge_adjacent_files, expire snapshots, clean up.


iceberg:compact: PyIceberg overwrite per packet (old data files are not deleted).


## Catalog growth: size against days of data, by partitioning strategy

How large does each layout's metadata become per day of data, and how does the partitioning strategy change that?


Each layout's metadata was built one day at a time over the same data files (one commit a day). Index = the sidecar file; DuckLake = the catalog (Postgres schema, tables and indexes); Iceberg = every metadata object in the bucket (snapshots are kept, none expired). Hive has no metadata. Sizes at each day are [measured]; the per-year column is [arithmetic]: growth per day between the first and last day measured, times 365.

| Variant | A file holds | A file spans | Layout | Days | Files | Files a day | Metadata | Bytes per file | Metadata % of data | Growth a day | A year at this rate [arithmetic] | Commit s per day of data |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pg4_2d | packets:4 | 2 days | Hive (no catalog) | 2 | 3 | 1.5 | 0 B | 0 | 0.000 | 0 B | 0 B | 0.00 |
| pg4_2d | packets:4 | 2 days | Hive + index file | 2 | 3 | 1.5 | 3.26 KiB | 1,112 | 0.011 | 1.63 KiB | 594.55 KiB | 0.00 |
| pg4_2d | packets:4 | 2 days | DuckLake | 2 | 3 | 1.5 | 368.00 KiB | 125,611 | 1.234 | 184.00 KiB | 65.59 MiB | 0.04 |
| pg4_2d | packets:4 | 2 days | Iceberg | 2 | 3 | 1.5 | 10.63 KiB | 3,628 | 0.036 | 5.31 KiB | 1.89 MiB | 0.03 |
| base | one packet | 1 day | Hive (no catalog) | 2 | 20 | 10.0 | 0 B | 0 | 0.000 | 0 B | 0 B | 0.00 |
| base | one packet | 1 day | Hive + index file | 2 | 20 | 10.0 | 3.72 KiB | 190 | 0.014 | 210 B | 74.85 KiB | 0.00 |
| base | one packet | 1 day | DuckLake | 2 | 20 | 10.0 | 400.00 KiB | 20,480 | 1.501 | 32.00 KiB | 11.41 MiB | 0.13 |
| base | one packet | 1 day | Iceberg | 2 | 20 | 10.0 | 26.82 KiB | 1,373 | 0.101 | 12.78 KiB | 4.55 MiB | 0.14 |
| ch_day | one channel | 1 day | Hive (no catalog) | 1 | 163 | 163 | 0 B | 0 | 0.000 | 0 B | 0 B | 0.00 |
| ch_day | one channel | 1 day | Hive + index file | 1 | 163 | 163 | 5.63 KiB | 35 | 0.043 | 5.63 KiB | 2.01 MiB | 0.00 |
| ch_day | one channel | 1 day | DuckLake | 1 | 163 | 163 | 552.00 KiB | 3,468 | 4.255 | 552.00 KiB | 196.76 MiB | 1.13 |
| ch_day | one channel | 1 day | Iceberg | 1 | 163 | 163 | 52.78 KiB | 332 | 0.407 | 52.78 KiB | 18.81 MiB | 1.06 |


## Compute per query: CPU seconds and memory

How much processor time and memory does each kind of query cost the client under each layout and strategy?


Cold runs, median of the repeats. CPU s = processor seconds (user + system) the query used across every DuckDB thread; divide by the wall time for cores kept busy. A query with a long wall time and few CPU seconds was waiting on storage, not computing. Buffer = DuckDB's peak buffer memory for the query; spill = the most it wrote to its temp directory.

| Query | Variant | Profile | Hive (no catalog) CPU s | Hive + index file CPU s | DuckLake CPU s | Iceberg CPU s | Hive (no catalog) cores busy | Hive + index file cores busy | DuckLake cores busy | Iceberg cores busy | Peak buffer (worst layout) | Spill (worst layout) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q1_point_1h | day | full | 0.020 | 0.020 | 0.025 | 0.015 | 0.58 | 0.52 | 0.65 | 0.43 | 1.59 MiB | 0 B |
| q1_point_1h | pg4_2d | full | 0.010 | 0.025 | 0.040 | 0.015 | 0.38 | 0.69 | 0.82 | 0.50 | 1.61 MiB | 0 B |
| q1_point_1h | day_pkt | full | 0.000 | 0.005 | 0.030 | 0.015 | 0.00 | 0.25 | 0.92 | 0.60 | 1.09 MiB | 0 B |
| q1_point_1h | base | full | 0.010 | 0.015 | 0.035 | 0.020 | 0.44 | 0.69 | 0.93 | 0.75 | 1.08 MiB | 0 B |
| q1_point_1h | base | ops | 0.020 | 0.020 | 0.030 | 0.020 | 0.91 | 0.87 | 0.67 | 0.87 | 1.06 MiB | 0 B |
| q1_point_1h | ch_day | full | 0.010 | 0.015 | 0.035 | 0.035 | 0.29 | 0.71 | 1.00 | 1.11 | 1.01 MiB | 0 B |
| q1_point_1h | hour_pkt | full | 0.035 | 0.090 | 0.025 | 0.025 | 0.35 | 0.85 | 0.78 | 0.76 | 904.47 KiB | 0 B |
| q1_point_1h | 10min_pkt | full | 0.125 | 0.035 | 0.035 | 0.090 | 0.19 | 0.59 | 0.54 | 0.81 | 3.31 MiB | 0 B |
| q2_multi_1h | day | full | 0.025 | 0.035 | 0.025 | 0.030 | 0.39 | 0.47 | 0.43 | 0.44 | 4.57 MiB | 0 B |
| q2_multi_1h | pg4_2d | full | 0.035 | 0.045 | 0.045 | 0.045 | 0.58 | 0.53 | 0.73 | 0.70 | 4.53 MiB | 0 B |
| q2_multi_1h | day_pkt | full | 0.020 | 0.030 | 0.025 | 0.180 | 0.58 | 0.64 | 0.76 | 0.91 | 4.09 MiB | 0 B |
| q2_multi_1h | base | full | 0.020 | 0.020 | 0.025 | 0.030 | 0.51 | 0.41 | 0.65 | 0.65 | 4.15 MiB | 0 B |
| q2_multi_1h | base | ops | 0.030 | 0.020 | 0.020 | 0.030 | 0.67 | 0.38 | 0.57 | 0.72 | 3.16 MiB | 0 B |
| q2_multi_1h | ch_day | full | 0.025 | 0.025 | 0.025 | 0.030 | 0.47 | 0.55 | 0.71 | 0.70 | 3.92 MiB | 0 B |
| q2_multi_1h | hour_pkt | full | 0.110 | 0.025 | 0.030 | 0.035 | 0.33 | 0.58 | 0.90 | 0.69 | 4.17 MiB | 0 B |
| q2_multi_1h | 10min_pkt | full | 0.480 | 0.065 | 0.050 | 0.110 | 0.25 | 0.31 | 0.38 | 0.56 | 5.43 MiB | 0 B |
| q3_rollup | day | full | 0.025 | 0.025 | 0.020 | 0.025 | 0.70 | 0.61 | 0.67 | 0.58 | 3.03 MiB | 0 B |
| q3_rollup | pg4_2d | full | 0.035 | 0.035 | 0.040 | 0.035 | 1.16 | 0.81 | 1.21 | 0.92 | 3.68 MiB | 0 B |
| q3_rollup | day_pkt | full | 0.020 | 0.025 | 0.020 | 0.030 | 0.83 | 0.92 | 0.92 | 0.88 | 3.20 MiB | 0 B |
| q3_rollup | base | full | 0.035 | 0.025 | 0.040 | 0.040 | 1.07 | 0.71 | 1.21 | 1.00 | 3.33 MiB | 0 B |
| q3_rollup | base | ops | 0.030 | 0.040 | 0.030 | 0.030 | 0.82 | 0.88 | 0.94 | 0.83 | 5.77 MiB | 0 B |
| q3_rollup | ch_day | full | 0.010 | 0.015 | 0.020 | 0.025 | 0.24 | 0.55 | 0.85 | 0.72 | 3.20 MiB | 0 B |
| q3_rollup | hour_pkt | full | 0.060 | 0.075 | 0.060 | 0.080 | 0.31 | 0.34 | 0.39 | 0.44 | 5.79 MiB | 0 B |
| q3_rollup | 10min_pkt | full | 0.220 | 0.275 | 0.175 | 0.260 | 0.23 | 0.29 | 0.29 | 0.39 | 6.60 MiB | 0 B |
| q4_asof | day | full | 0.095 | 0.105 | 0.105 | 0.105 | 0.31 | 0.36 | 0.38 | 0.35 | 8.57 MiB | 0 B |
| q4_asof | pg4_2d | full | 0.200 | 0.210 | 0.255 | 0.215 | 0.30 | 0.30 | 0.31 | 0.31 | 8.53 MiB | 0 B |
| q4_asof | day_pkt | full | 0.120 | 0.110 | 0.115 | 0.130 | 0.44 | 0.43 | 0.43 | 0.44 | 6.68 MiB | 0 B |
| q4_asof | base | full | 0.115 | 0.115 | 0.125 | 0.130 | 0.46 | 0.45 | 0.47 | 0.46 | 6.55 MiB | 0 B |
| q4_asof | base | ops | 0.130 | 0.120 | 0.100 | 0.110 | 0.47 | 0.39 | 0.39 | 0.44 | 6.08 MiB | 0 B |
| q4_asof | ch_day | full | 0.230 | 0.280 | 0.255 | 0.240 | 0.32 | 0.28 | 0.35 | 0.34 | 6.57 MiB | 0 B |
| q4_asof | hour_pkt | full | 0.195 | 0.020 | 0.020 | 0.045 | 0.33 | 0.27 | 0.44 | 0.67 | 5.52 MiB | 0 B |
| q4_asof | 10min_pkt | full | 0.910 | 0.020 | 0.015 | 0.085 | 0.27 | 0.28 | 0.29 | 0.73 | 5.57 MiB | 0 B |
| q5_day_scan | day | full | 0.125 | 0.120 | 0.120 | 0.155 | 0.40 | 0.41 | 0.43 | 0.49 | 8.24 MiB | 0 B |
| q5_day_scan | pg4_2d | full | 0.260 | 0.240 | 0.265 | 0.270 | 0.47 | 0.50 | 0.46 | 0.48 | 8.44 MiB | 0 B |
| q5_day_scan | day_pkt | full | 0.175 | 0.155 | 0.130 | 0.180 | 0.60 | 0.60 | 0.43 | 0.60 | 6.62 MiB | 0 B |
| q5_day_scan | base | full | 0.150 | 0.160 | 0.155 | 0.180 | 0.63 | 0.59 | 0.56 | 0.61 | 6.51 MiB | 0 B |
| q5_day_scan | base | ops | 0.170 | 0.150 | 0.150 | 0.170 | 0.56 | 0.50 | 0.57 | 0.58 | 6.07 MiB | 0 B |
| q5_day_scan | ch_day | full | 0.275 | 0.305 | 0.205 | 0.280 | 0.39 | 0.31 | 0.31 | 0.41 | 6.50 MiB | 0 B |
| q5_day_scan | hour_pkt | full | 0.370 | 0.470 | 0.400 | 0.455 | 0.36 | 0.32 | 0.35 | 0.42 | 6.64 MiB | 0 B |
| q5_day_scan | 10min_pkt | full | 2.135 | 2.240 | 1.920 | 2.050 | 0.30 | 0.25 | 0.29 | 0.32 | 6.73 MiB | 0 B |
| q6_packet_week | day | full | 0.025 | 0.025 | 0.030 | 0.035 | 0.45 | 0.39 | 0.57 | 0.54 | 5.32 MiB | 0 B |
| q6_packet_week | pg4_2d | full | 0.045 | 0.035 | 0.035 | 0.050 | 0.56 | 0.49 | 0.49 | 0.60 | 5.99 MiB | 0 B |
| q6_packet_week | day_pkt | full | 0.030 | 0.015 | 0.030 | 0.030 | 0.71 | 0.36 | 0.68 | 0.67 | 5.35 MiB | 0 B |
| q6_packet_week | base | full | 0.045 | 0.055 | 0.035 | 0.055 | 0.68 | 0.74 | 0.54 | 0.79 | 6.19 MiB | 0 B |
| q6_packet_week | base | ops | 0.050 | 0.040 | 0.020 | 0.050 | 0.66 | 0.48 | 0.33 | 0.68 | 5.80 MiB | 0 B |
| q6_packet_week | ch_day | full | 0.065 | 0.065 | 0.045 | 0.055 | 0.41 | 0.35 | 0.37 | 0.41 | 5.32 MiB | 0 B |
| q6_packet_week | hour_pkt | full | 0.050 | 0.055 | 0.045 | 0.070 | 0.37 | 0.37 | 0.37 | 0.55 | 6.24 MiB | 0 B |
| q6_packet_week | 10min_pkt | full | 0.265 | 0.310 | 0.200 | 0.245 | 0.26 | 0.30 | 0.31 | 0.37 | 6.73 MiB | 0 B |
| q7_count_all | day | full | 0.000 | 0.015 | 0.010 | 0.000 | 0.00 | 0.79 | 2.11 | 0.00 | 55.95 KiB | 0 B |
| q7_count_all | pg4_2d | full | 0.010 | 0.010 | 0.005 | 0.005 | 0.35 | 0.29 | 0.82 | 0.58 | 85.61 KiB | 0 B |
| q7_count_all | day_pkt | full | 0.015 | 0.010 | 0.010 | 0.000 | 0.50 | 0.21 | 1.48 | 0.00 | 160.05 KiB | 0 B |
| q7_count_all | base | full | 0.025 | 0.035 | 0.010 | 0.000 | 0.52 | 0.35 | 1.80 | 0.00 | 396.14 KiB | 0 B |
| q7_count_all | base | ops | 0.030 | 0.030 | 0.000 | 0.010 | 0.51 | 0.30 | 0.00 | 1.31 | 288.10 KiB | 0 B |
| q7_count_all | ch_day | full | 0.100 | 0.170 | 0.010 | 0.000 | 0.27 | 0.26 | 2.23 | 0.00 | 342.14 KiB | 0 B |
| q7_count_all | hour_pkt | full | 0.140 | 0.225 | 0.015 | 0.000 | 0.27 | 0.21 | 2.22 | 0.00 | 445.14 KiB | 0 B |
| q7_count_all | 10min_pkt | full | 0.925 | 1.665 | 0.005 | 0.005 | 0.27 | 0.26 | 0.75 | 0.55 | 456.16 KiB | 0 B |


## Scaling with query workers

When several query clients run at once on this machine, how do throughput, latency, CPU and memory respond?


Each worker is its own process with its own DuckDB, running the query set cold in a loop; all workers start together. The DuckDB thread budget is shared out between the workers of a level, so a level with more workers has the same threads in more processes. Memory is the peak resident memory of all workers together. Catalog CPU is what Postgres processes on this machine spent per query (blank or zero when the catalog is a file or on another machine).


### base, profile full, 4 DuckDB threads in total

| Layout | Workers | Threads each | Queries/s | p50 ms | p99 ms | CPU s per query | Cores busy | Cores busy (peak) | Peak memory | Host CPU % | Network in MiB/s | Catalog CPU s per query | Same answers |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| DuckLake | 1 | 4 | 9.75 | 54.2 | 256 | 0.068 | 0.66 | 2.45 | 260.44 MiB | 41 | 14.87 | 0.0000 | yes |
| DuckLake | 2 | 2 | 11.72 | 74.7 | 539 | 0.064 | 0.75 | 0.81 | 506.88 MiB | 50 | 17.89 | -0.0010 | yes |
| Hive (no catalog) | 1 | 4 | 10.84 | 37.8 | 243 | 0.056 | 0.61 | 0.61 | 200.42 MiB | 40 | 16.99 | 0.0000 | yes |
| Hive (no catalog) | 2 | 2 | 12.16 | 66.2 | 478 | 0.061 | 0.74 | 0.88 | 423.58 MiB | 22 | 19.05 | 0.0000 | yes |
| Iceberg | 1 | 4 | 8.53 | 49.6 | 300 | 0.072 | 0.61 | 0.87 | 245.19 MiB | 40 | 13.36 | 0.0000 | yes |
| Iceberg | 2 | 2 | 10.86 | 76.7 | 545 | 0.066 | 0.72 | 0.72 | 477.49 MiB | 49 | 17.00 | 0.0000 | yes |
| Hive + index file | 1 | 4 | 9.12 | 52.2 | 268 | 0.068 | 0.62 | 1.38 | 216.94 MiB | 39 | 14.25 | 0.0000 | yes |
| Hive + index file | 2 | 2 | 11.39 | 67.8 | 529 | 0.063 | 0.72 | 0.75 | 418.46 MiB | 48 | 17.80 | 0.0000 | yes |


### Per query: median latency and CPU seconds at each level

| Variant | Query | Layout | p50 ms, 1 workers | p50 ms, 2 workers | CPU s, 1 workers | CPU s, 2 workers | Peak buffer |
|---|---|---|---|---|---|---|---|
| base | q1_point_1h | Hive (no catalog) | 21.5 | 42.2 | 0.010 | 0.015 | 1.04 MiB |
| base | q1_point_1h | Hive + index file | 23.5 | 47.7 | 0.020 | 0.015 | 1.09 MiB |
| base | q1_point_1h | DuckLake | 54.2 | 51.8 | 0.050 | 0.025 | 1.08 MiB |
| base | q1_point_1h | Iceberg | 32.8 | 70.8 | 0.020 | 0.015 | 1.05 MiB |
| base | q2_multi_1h | Hive (no catalog) | 37.8 | 53.5 | 0.030 | 0.020 | 4.04 MiB |
| base | q2_multi_1h | Hive + index file | 52.2 | 63.6 | 0.030 | 0.035 | 3.78 MiB |
| base | q2_multi_1h | DuckLake | 36.2 | 59.2 | 0.020 | 0.040 | 4.11 MiB |
| base | q2_multi_1h | Iceberg | 49.6 | 59.1 | 0.040 | 0.030 | 4.10 MiB |
| base | q3_rollup | Hive (no catalog) | 33.3 | 77.0 | 0.030 | 0.025 | 5.24 MiB |
| base | q3_rollup | Hive + index file | 40.9 | 53.7 | 0.030 | 0.030 | 5.74 MiB |
| base | q3_rollup | DuckLake | 29.9 | 31.7 | 0.030 | 0.040 | 5.81 MiB |
| base | q3_rollup | Iceberg | 44.6 | 56.8 | 0.050 | 0.035 | 5.76 MiB |
| base | q4_asof | Hive (no catalog) | 251 | 444 | 0.120 | 0.115 | 6.44 MiB |
| base | q4_asof | Hive + index file | 276 | 490 | 0.120 | 0.125 | 6.50 MiB |
| base | q4_asof | DuckLake | 264 | 533 | 0.120 | 0.125 | 1.90 MiB |
| base | q4_asof | Iceberg | 309 | 520 | 0.140 | 0.130 | 6.43 MiB |
| base | q6_packet_week | Hive (no catalog) | 69.4 | 130 | 0.050 | 0.045 | 5.79 MiB |
| base | q6_packet_week | Hive + index file | 78.4 | 143 | 0.060 | 0.050 | 6.07 MiB |
| base | q6_packet_week | DuckLake | 71.3 | 118 | 0.040 | 0.040 | 1.12 MiB |
| base | q6_packet_week | Iceberg | 86.7 | 147 | 0.060 | 0.050 | 6.16 MiB |


## Resource use on this client, step by step

What did each step cost the machine that ran it: processor, memory, network, disk, and the catalog server?


Sampled every second on vm (4 cores, 15.7 GiB). 'Tool' is this harness and every process it started; 'host' is the whole machine, so other tenants show up there. Cores busy = CPU seconds divided by duration. Postgres columns cover Postgres processes on this machine only. The full time series is in records.parquet as op = 'resource_sample'.

| Step | Profile | Duration s | Tool CPU s | Cores busy | Cores busy (peak) | Host CPU % avg | Host CPU % peak | Tool memory peak | Host memory peak | Network in | Network out | Disk read | Disk written | Postgres CPU s | Postgres memory peak | Work dir peak |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| raw.net | full | 20.3 | 8.4 | 0.42 | 1.24 | 28 | 58 | 383.65 MiB | 3.79 GiB | 8.56 GiB | 8.56 GiB | 2.98 MiB | 240.00 KiB | 0.0 | 80.95 MiB | 336.12 KiB |
| raw.sizes | full | 40.4 | 17.2 | 0.43 | 1.32 | 25 | 52 | 388.12 MiB | 3.44 GiB | 1.10 GiB | 1.10 GiB | 8.00 KiB | 1.85 MiB | 0.0 | 80.95 MiB | 336.12 KiB |
| raw.range | full | 20.3 | 8.3 | 0.41 | 0.80 | 28 | 54 | 414.39 MiB | 3.15 GiB | 1.56 GiB | 1.56 GiB | 0 B | 124.00 KiB | 0.0 | 80.95 MiB | 336.12 KiB |
| raw.list | full | 15.1 | 8.8 | 0.58 | 0.96 | 39 | 46 | 175.38 MiB | 3.01 GiB | 12.86 MiB | 12.86 MiB | 0 B | 952.00 KiB | 0.0 | 80.95 MiB | 336.12 KiB |
| raw.ramp | full | 24.8 | 11.3 | 0.46 | 1.38 | 26 | 43 | 428.02 MiB | 3.15 GiB | 394.58 MiB | 394.58 MiB | 264.00 KiB | 140.00 KiB | 0.0 | 80.95 MiB | 336.12 KiB |
| raw.soak | full | 20.4 | 9.8 | 0.48 | 1.29 | 28 | 57 | 427.79 MiB | 3.16 GiB | 332.35 MiB | 332.35 MiB | 0 B | 1.04 MiB | 0.0 | 80.95 MiB | 336.12 KiB |
| layout.stage | full | 0.3 | 0.2 | 0.77 | 0.77 | 34 | 34 | 184.95 MiB | 3.03 GiB | 107.72 KiB | 107.72 KiB | 0 B | 0 B | 0.0 | 80.95 MiB | 336.12 KiB |
| variant.day_pkt | full | 1.3 | 3.5 | 2.72 | 3.44 | 78 | 86 | 1.91 GiB | 4.63 GiB | 26.17 MiB | 26.20 MiB | 796.00 KiB | 48.00 KiB | 0.0 | 80.95 MiB | 336.12 KiB |
| variant.hour | full | 1.6 | 2.9 | 1.76 | 2.83 | 82 | 83 | 1.43 GiB | 4.02 GiB | 34.37 MiB | 34.37 MiB | 112.00 KiB | 4.00 KiB | 0.0 | 80.95 MiB | 336.12 KiB |
| variant.10min | full | 5.0 | 7.6 | 1.50 | 2.49 | 58 | 75 | 1.78 GiB | 4.54 GiB | 40.94 MiB | 40.94 MiB | 0 B | 72.00 KiB | 0.0 | 80.95 MiB | 336.12 KiB |
| variant.day | full | 0.9 | 2.0 | 2.17 | 2.17 | 66 | 66 | 237.70 MiB | 3.57 GiB | 29.42 MiB | 29.42 MiB | 0 B | 0 B | 0.0 | 80.95 MiB | 336.12 KiB |
| variant.ch_day | full | 1.6 | 3.3 | 2.14 | 3.30 | 80 | 82 | 2.12 GiB | 4.72 GiB | 27.51 MiB | 27.51 MiB | 0 B | 0 B | 0.0 | 80.95 MiB | 336.12 KiB |
| variant.pg4_2d | full | 1.7 | 3.7 | 2.20 | 2.49 | 67 | 68 | 1.07 GiB | 4.12 GiB | 56.71 MiB | 56.71 MiB | 0 B | 64.00 KiB | 0.0 | 80.95 MiB | 336.12 KiB |
| layout.build | full | 32.6 | 27.1 | 0.83 | 1.25 | 38 | 47 | 468.53 MiB | 3.64 GiB | 116.02 MiB | 116.02 MiB | 74.71 MiB | 40.51 MiB | 0.0 | 124.27 MiB | 336.12 KiB |
| maint.compact | full | 37.4 | 29.9 | 0.80 | 1.47 | 41 | 60 | 1.36 GiB | 4.30 GiB | 516.13 MiB | 516.13 MiB | 136.00 KiB | 7.76 MiB | 0.0 | 125.48 MiB | 370.55 KiB |
| maint.commits | full | 4.4 | 4.4 | 1.01 | 1.44 | 34 | 44 | 967.73 MiB | 4.01 GiB | 6.13 MiB | 6.13 MiB | 0 B | 2.76 MiB | 0.0 | 104.31 MiB | 336.12 KiB |
| maint.ingest | full | 31.7 | 21.6 | 0.68 | 1.21 | 33 | 41 | 991.22 MiB | 3.99 GiB | 81.94 MiB | 81.94 MiB | 32.00 KiB | 26.69 MiB | 0.0 | 139.62 MiB | 361.35 KiB |
| layout.growth | full | 4.7 | 5.2 | 1.10 | 1.66 | 40 | 42 | 983.98 MiB | 3.93 GiB | 22.61 MiB | 22.61 MiB | 0 B | 4.95 MiB | 0.0 | 105.59 MiB | 361.27 KiB |
| layout.workers | full | 11.3 | 13.3 | 1.17 | 1.51 | 48 | 54 | 1.42 GiB | 4.21 GiB | 93.76 MiB | 93.76 MiB | 0 B | 2.30 MiB | 0.0 | 104.05 MiB | 434.24 KiB |
| ingest.part | full | 2.7 | 3.0 | 1.09 | 1.24 | 34 | 38 | 1,018.79 MiB | 4.11 GiB | 35.40 MiB | 35.40 MiB | 0 B | 15.92 MiB | 0.0 | 137.80 MiB | 433.93 KiB |
| layout.query | full | 357 | 168 | 0.47 | 2.42 | 36 | 53 | 425.98 MiB | 3.33 GiB | 2.57 GiB | 2.57 GiB | 315.89 MiB | 40.38 MiB | 0.1 | 105.66 MiB | 445.51 KiB |
| layout.query.ops | ops | 5.7 | 4.3 | 0.76 | 0.89 | 37 | 38 | 385.42 MiB | 3.30 GiB | 66.78 MiB | 66.78 MiB | 0 B | 448.00 KiB | 0.0 | 103.82 MiB | 440.97 KiB |

