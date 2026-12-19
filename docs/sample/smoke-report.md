# S3 stress and lakehouse layout report


All data is synthetic. Every number comes from the runs listed below; nothing is estimated.

| Run | Client | Host | Cores | RAM GiB | Endpoint | Steps done | Steps failed |
|---|---|---|---|---|---|---|---|
| smoke-v2 | sandbox | vm | 4 | 15.7 | http://127.0.0.1:5555 | 19 | 0 |


No failed steps, no client-limited load steps, and every layout returned identical answers.


**1,261 MiB/s** Peak download (large objects) · **393 MiB/s** Peak upload (large objects) · **490/s** Peak GET rate · **6,246/s** Keys listed per second · **none** Lowest parallelism with errors


## Raw S3: throughput and latency

How fast can this client move data, and how does latency respond to parallelism?


### Link ceiling (large objects)

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| get | 4 MiB | 1 | 171 | 684 | 5.8 | 7.6 | 11.4 | 0 | 23 |
| get | 4 MiB | 4 | 315 | 1,261 | 12.8 | 17.7 | 21.5 | 0 | 38 |
| put | 4 MiB | 1 | 73.3 | 293 | 13.7 | 17.5 | 18.7 | 0 | 22 |
| put | 4 MiB | 4 | 98.3 | 393 | 41.1 | 57.5 | 62.4 | 0 | 34 |


### Object size sweep

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| get | 1 KiB | 1 | 357 | 0.3 | 2.7 | 3.5 | 17.2 | 0 | 21 |
| get | 1 KiB | 8 | 490 | 0.5 | 16.3 | 19.9 | 24.6 | 0 | 29 |
| put | 1 KiB | 1 | 330 | 0.3 | 3.0 | 4.1 | 17.7 | 0 | 21 |
| put | 1 KiB | 8 | 393 | 0.4 | 19.6 | 32.3 | 34.5 | 0 | 28 |
| get | 256 KiB | 1 | 311 | 77.8 | 3.0 | 4.5 | 154 | 0 | 20 |
| get | 256 KiB | 8 | 419 | 105 | 19.1 | 23.4 | 30.7 | 0 | 30 |
| put | 256 KiB | 1 | 311 | 77.8 | 3.1 | 4.2 | 11.5 | 0 | 20 |
| put | 256 KiB | 8 | 353 | 88.2 | 22.5 | 27.3 | 30.0 | 0 | 29 |


### Ranged reads inside one large object

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| range | 64 KiB | 1 | 254 | 15.9 | 3.7 | 6.1 | 12.2 | 0 | 21 |
| range | 64 KiB | 8 | 387 | 24.2 | 20.3 | 28.1 | 41.4 | 0 | 36 |
| range | 1 MiB | 1 | 208 | 208 | 4.6 | 6.5 | 17.7 | 0 | 21 |
| range | 1 MiB | 8 | 300 | 300 | 26.4 | 37.6 | 51.9 | 0 | 36 |


## Raw S3: listing and deleting

What does it cost to find out what is in the bucket as the key count grows?

| Key shape | Keys | List all, s | Keys listed/s | ms per page of 1,000 | Tiny PUTs/s (64 parallel) | Batch deletes/s |
|---|---|---|---|---|---|---|
| flat | 500 | 0.083 | 6,012 | 83.3 | 394 | 24,193 |
| flat | 2,000 | 0.333 | 6,012 | 166 | 412 | 29,387 |
| nested | 500 | 0.088 | 5,716 | 87.5 | 441 | 26,513 |
| nested | 2,000 | 0.355 | 5,648 | 177 | 363 | 29,418 |


## Raw S3: ramp to saturation

At what parallelism does mixed read/write throughput stop growing, or errors begin?

| Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Errors % | Throttled | Client CPU % |
|---|---|---|---|---|---|---|---|
| 1 | 331 | 20.7 | 3.0 | 4.0 | 0 | 0 | 21 |
| 2 | 403 | 25.2 | 4.0 | 16.0 | 0 | 0 | 26 |
| 4 | 483 | 30.2 | 7.3 | 20.9 | 0 | 0 | 28 |
| 8 | 413 | 25.8 | 18.2 | 32.9 | 0 | 0 | 29 |


## Raw S3: soak

Is performance steady over time, or does it drift and spike?


3 intervals. Throughput mean 29.1 MiB/s, lowest 27.9, highest 30.4, variation 3.6 % of the mean. Worst single request 24.9 ms.


## Layouts: the same files found four ways

With identical data files, what does each way of finding them cost, and how does that change as files get smaller and more numerous?


Cold runs (DuckDB caches off), median of the repeats. Hive queries include the date and packet path predicates a careful client would add; 'Hive, no path predicates' shows what happens without them. The DuckLake catalog here is a local DuckDB file, so its lookups do not cross the network.


### Client profile: full


### q1_point_1h: One channel, one hour (a plot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 44.5 | 16.3 | 4 | 0 | 0.41 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 29.2 | 13.5 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 37.6 | 18.2 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 46.4 | 8.5 | 9 | 0 | 0.45 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 35.9 | 16.3 | 9 | 0 | 0.44 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 36.3 | 15.1 | 5 | 0 | 0.36 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 24.2 | 10.9 | 7 | 1 | 0.38 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 44.7 | 14.2 | 11 | 1 | 0.50 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 30.5 | 6.6 | 10 | 0 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 41.4 | 19.2 | 10 | 0 | 0.38 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 34.8 | 17.7 | 3 | 0 | 0.30 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 15.9 | 7.6 | 4 | 1 | 0.31 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 45.0 | 9.3 | 13 | 1 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 22.3 | 7.5 | 7 | 0 | 0.32 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 19.1 | 8.9 | 7 | 0 | 0.32 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 38.2 | 19.4 | 3 | 0 | 0.30 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 25.0 | 11.8 | 5 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 65.2 | 9.4 | 23 | 1 | 0.63 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 24.5 | 7.8 | 7 | 0 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 27.2 | 13.1 | 7 | 0 | 0.32 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 36.0 | 18.4 | 3 | 0 | 0.21 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 34.0 | 26.3 | 4 | 1 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 360 | 25.8 | 166 | 1 | 1.84 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 31.0 | 7.4 | 7 | 0 | 0.27 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 21.9 | 10.3 | 7 | 0 | 0.23 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 33.8 | 17.5 | 3 | 0 | 0.06 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 93.7 | 36.4 | 27 | 1 | 0.45 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 595 | 37.4 | 243 | 1 | 3.74 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 34.0 | 8.1 | 7 | 0 | 0.15 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 18.9 | 9.5 | 7 | 0 | 0.09 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 70.7 | 16.1 | 18 | 0 | 0.08 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 683 | 347 | 169 | 13 | 2.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,749 | 349 | 1,465 | 13 | 17.94 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 116 | 7.1 | 22 | 0 | 0.57 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 65.4 | 9.8 | 27 | 0 | 0.20 |


### q2_multi_1h: Five channels in five packets, one hour

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 60.9 | 2.4 | 15 | 0 | 0.70 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 59.1 | 12.0 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 76.0 | 15.5 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 83.9 | 8.3 | 20 | 0 | 0.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 63.9 | 15.2 | 20 | 0 | 0.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 57.2 | 2.1 | 18 | 0 | 0.76 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 58.7 | 9.8 | 22 | 1 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 74.4 | 13.4 | 22 | 1 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 62.3 | 6.2 | 25 | 0 | 0.82 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 91.6 | 17.8 | 27 | 0 | 0.82 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 36.2 | 2.1 | 10 | 0 | 0.40 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 36.6 | 7.8 | 11 | 1 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 58.2 | 9.1 | 16 | 1 | 0.54 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 39.3 | 7.0 | 14 | 0 | 0.47 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 43.6 | 8.5 | 18 | 0 | 0.46 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 39.9 | 2.6 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 46.2 | 11.2 | 12 | 1 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 69.9 | 9.6 | 26 | 1 | 0.70 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 41.2 | 7.4 | 14 | 0 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 58.1 | 12.0 | 18 | 0 | 0.46 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 36.2 | 2.5 | 10 | 0 | 0.13 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 51.9 | 26.4 | 11 | 1 | 0.17 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 363 | 26.8 | 169 | 1 | 1.76 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 43.0 | 7.1 | 14 | 0 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 48.0 | 9.9 | 18 | 0 | 0.18 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 35.9 | 1.9 | 10 | 0 | 0.13 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 300 | 35.9 | 126 | 1 | 1.97 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 587 | 36.0 | 246 | 1 | 3.80 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 50.7 | 7.3 | 14 | 0 | 0.27 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 41.3 | 8.4 | 18 | 0 | 0.21 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 141 | 2.0 | 60 | 0 | 0.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 1,902 | 349 | 763 | 13 | 9.39 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,753 | 349 | 1,483 | 13 | 18.02 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 205 | 6.4 | 64 | 0 | 0.95 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 229 | 11.7 | 93 | 0 | 0.58 |


### q3_rollup: One channel, hourly min/max/mean over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 33.9 | 3.0 | 4 | 0 | 0.23 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 35.9 | 12.2 | 6 | 1 | 0.27 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 47.8 | 8.5 | 9 | 0 | 0.28 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 38.6 | 15.9 | 9 | 0 | 0.27 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 31.8 | 2.4 | 6 | 0 | 0.37 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 32.2 | 10.0 | 8 | 1 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 36.7 | 6.4 | 11 | 0 | 0.40 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 46.8 | 17.7 | 11 | 0 | 0.40 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 25.4 | 2.9 | 3 | 0 | 0.18 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 24.9 | 8.8 | 4 | 1 | 0.19 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 29.1 | 6.8 | 7 | 0 | 0.21 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 27.7 | 9.0 | 7 | 0 | 0.20 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 32.2 | 2.7 | 6 | 0 | 0.37 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 36.0 | 10.3 | 7 | 1 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 39.0 | 8.9 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 44.1 | 11.4 | 11 | 0 | 0.39 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 24.8 | 2.7 | 3 | 0 | 0.12 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 41.7 | 27.0 | 4 | 1 | 0.14 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 35.4 | 6.9 | 7 | 0 | 0.19 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 31.0 | 10.8 | 7 | 0 | 0.15 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 185 | 2.4 | 72 | 0 | 1.05 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 190 | 36.1 | 73 | 1 | 1.42 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 183 | 7.9 | 76 | 0 | 1.49 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 198 | 8.3 | 99 | 0 | 1.42 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 633 | 2.4 | 288 | 0 | 2.12 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 975 | 339 | 301 | 13 | 4.05 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 662 | 6.7 | 292 | 0 | 4.46 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 1,050 | 12.6 | 435 | 0 | 4.08 |


### q4_asof: Latest value of every channel at an instant (a display snapshot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 285 | 2.5 | 91 | 0 | 7.71 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 278 | 12.5 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 327 | 14.7 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 356 | 8.6 | 96 | 0 | 7.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 281 | 15.2 | 96 | 0 | 7.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 683 | 2.5 | 279 | 0 | 13.49 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 740 | 10.8 | 283 | 1 | 13.57 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 795 | 12.7 | 281 | 1 | 13.69 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 716 | 6.5 | 278 | 0 | 13.43 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 821 | 17.2 | 282 | 0 | 13.45 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 288 | 2.8 | 101 | 0 | 5.39 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 262 | 8.3 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 295 | 9.5 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 254 | 7.0 | 105 | 0 | 5.50 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 244 | 8.6 | 114 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 285 | 2.9 | 100 | 0 | 5.38 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 299 | 10.2 | 102 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 253 | 9.5 | 111 | 1 | 5.65 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 257 | 7.6 | 104 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 308 | 11.9 | 113 | 0 | 5.49 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 788 | 2.9 | 326 | 0 | 5.50 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 750 | 26.2 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 763 | 25.4 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 691 | 6.8 | 330 | 0 | 6.98 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 1,109 | 12.0 | 492 | 0 | 6.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 58.9 | 2.8 | 20 | 0 | 0.26 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 538 | 35.1 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 569 | 35.7 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 75.9 | 8.1 | 24 | 0 | 0.47 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 68.9 | 8.5 | 33 | 0 | 0.41 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 59.9 | 3.0 | 20 | 0 | 0.07 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 3,484 | 345 | 1,463 | 13 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,700 | 349 | 1,463 | 13 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 117 | 6.4 | 24 | 0 | 0.58 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 83.9 | 11.4 | 33 | 0 | 0.21 |


### q5_day_scan: Every channel for one day (scan throughput)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 289 | 2.8 | 91 | 0 | 7.71 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 276 | 12.5 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 371 | 8.6 | 96 | 0 | 7.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 276 | 16.8 | 96 | 0 | 7.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 467 | 2.5 | 184 | 0 | 14.51 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 536 | 14.4 | 188 | 1 | 14.56 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 569 | 8.7 | 191 | 0 | 14.57 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 517 | 15.5 | 193 | 0 | 14.57 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 296 | 3.1 | 105 | 0 | 5.39 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 248 | 7.7 | 106 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 284 | 8.3 | 109 | 0 | 5.50 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 259 | 8.3 | 118 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 276 | 3.3 | 105 | 0 | 5.39 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 313 | 10.7 | 107 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 283 | 7.9 | 109 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 332 | 11.1 | 118 | 0 | 5.49 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 709 | 3.0 | 326 | 0 | 5.50 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 797 | 27.8 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 709 | 7.2 | 330 | 0 | 6.98 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 1,025 | 10.4 | 492 | 0 | 6.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 1,304 | 3.8 | 480 | 0 | 6.35 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 1,016 | 35.5 | 481 | 1 | 9.71 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 1,088 | 8.5 | 484 | 0 | 9.78 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 1,474 | 11.0 | 723 | 0 | 9.72 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 6,597 | 2.9 | 2,880 | 0 | 9.76 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 6,615 | 345 | 2,893 | 13 | 25.70 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 6,137 | 6.8 | 2,884 | 0 | 26.10 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 9,312 | 29.0 | 4,323 | 0 | 25.72 |


### q6_packet_week: One packet's 30 channels over 1 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 50.4 | 2.5 | 13 | 0 | 1.02 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 59.0 | 14.3 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 65.6 | 16.0 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 82.5 | 8.8 | 18 | 0 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 63.9 | 18.3 | 18 | 0 | 1.06 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 54.2 | 2.4 | 23 | 0 | 1.66 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 83.4 | 14.1 | 27 | 1 | 1.71 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 99.2 | 14.6 | 29 | 1 | 1.79 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 85.1 | 8.7 | 28 | 0 | 1.68 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 74.6 | 16.1 | 28 | 0 | 1.68 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 38.7 | 2.9 | 12 | 0 | 0.59 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 37.3 | 7.2 | 14 | 1 | 0.62 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 58.0 | 8.0 | 22 | 1 | 0.75 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 51.8 | 8.9 | 16 | 0 | 0.61 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 42.1 | 10.8 | 16 | 0 | 0.61 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 68.3 | 3.1 | 24 | 0 | 1.19 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 77.6 | 10.6 | 26 | 1 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 104 | 9.1 | 43 | 1 | 1.50 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 75.4 | 8.2 | 28 | 0 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 81.8 | 13.4 | 29 | 0 | 1.21 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 129 | 2.9 | 60 | 0 | 0.62 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 160 | 29.7 | 62 | 1 | 0.85 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 414 | 26.3 | 194 | 1 | 2.22 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 146 | 8.1 | 64 | 0 | 0.89 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 208 | 12.2 | 93 | 0 | 0.84 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 100 | 2.3 | 48 | 0 | 0.73 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 137 | 36.5 | 50 | 1 | 1.11 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 589 | 35.8 | 265 | 1 | 4.38 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 138 | 7.7 | 52 | 0 | 1.17 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 158 | 11.5 | 75 | 0 | 1.10 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 638 | 3.1 | 288 | 0 | 1.12 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 947 | 352 | 302 | 13 | 3.30 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 4,257 | 353 | 1,597 | 13 | 18.78 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 652 | 6.6 | 292 | 0 | 3.69 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 1,017 | 15.0 | 435 | 0 | 3.31 |


### q7_count_all: Row count of the whole table

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 5.9 |  | 0 | 0 | 0.00 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 12.3 |  | 3 | 1 | 0.09 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 8.1 |  | 3 | 0 | 0.00 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 19.2 | 3.9 | 6 | 0 | 0.09 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 4.6 |  | 0 | 0 | 0.00 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 27.0 | 12.5 | 7 | 1 | 0.16 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 8.9 |  | 3 | 0 | 0.00 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 34.1 | 13.3 | 12 | 0 | 0.16 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 6.3 |  | 0 | 0 | 0.00 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 26.1 | 6.6 | 11 | 1 | 0.16 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 8.5 |  | 3 | 0 | 0.00 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 49.5 | 8.3 | 23 | 0 | 0.17 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 5.9 |  | 0 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 62.8 | 9.8 | 21 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 8.5 |  | 3 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 104 | 10.2 | 43 | 0 | 0.33 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 5.3 |  | 0 | 0 | 0.00 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 377 | 26.4 | 164 | 1 | 1.64 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 8.6 |  | 3 | 0 | 0.00 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 766 | 11.6 | 329 | 0 | 1.64 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 6.2 |  | 0 | 0 | 0.00 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 547 | 34.9 | 241 | 1 | 3.68 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 9.4 |  | 3 | 0 | 0.00 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 997 | 10.6 | 483 | 0 | 3.69 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 7.7 |  | 0 | 0 | 0.00 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 3,591 | 348 | 1,453 | 13 | 17.86 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 6.6 |  | 3 | 0 | 0.00 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 6,572 | 28.1 | 2,883 | 0 | 17.88 |


### Client profile: ops


### q1_point_1h: One channel, one hour (a plot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 48.1 | 30.0 | 3 | 0 | 0.30 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 29.7 | 11.5 | 5 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 22.9 | 7.8 | 7 | 0 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 22.6 | 10.5 | 7 | 0 | 0.32 |


### q2_multi_1h: Five channels in five packets, one hour

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 36.1 | 2.0 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 41.8 | 9.2 | 12 | 1 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 41.6 | 7.0 | 14 | 0 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 51.3 | 10.7 | 18 | 0 | 0.46 |


### q3_rollup: One channel, hourly min/max/mean over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 32.1 | 2.5 | 6 | 0 | 0.37 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 34.6 | 9.3 | 7 | 1 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 39.9 | 7.3 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 40.2 | 10.3 | 11 | 0 | 0.39 |


### q4_asof: Latest value of every channel at an instant (a display snapshot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 251 | 1.9 | 100 | 0 | 5.38 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 285 | 9.5 | 102 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 286 | 7.8 | 104 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 283 | 9.9 | 113 | 0 | 5.49 |


### q5_day_scan: Every channel for one day (scan throughput)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 255 | 2.3 | 105 | 0 | 5.39 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 293 | 10.0 | 107 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 274 | 8.7 | 109 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 315 | 11.8 | 118 | 0 | 5.49 |


### q6_packet_week: One packet's 30 channels over 1 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 59.7 | 2.6 | 24 | 0 | 1.19 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 73.7 | 10.3 | 26 | 1 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 74.8 | 8.2 | 28 | 0 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 89.9 | 13.5 | 29 | 0 | 1.21 |


### q7_count_all: Row count of the whole table

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 5.6 |  | 0 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 54.1 | 8.9 | 21 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 9.2 |  | 3 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 104 | 10.9 | 43 | 0 | 0.33 |


### Cost of connecting, before the first query

| Variant | Layout | Open ms | Requests |
|---|---|---|---|
| 10min_pkt | DuckLake | 161 | 0 |
| 10min_pkt | Hive (no catalog) | 50.5 | 0 |
| 10min_pkt | Hive, no path predicates | 52.8 | 0 |
| 10min_pkt | Iceberg | 137 | 0 |
| 10min_pkt | Hive + index file | 56.0 | 0 |
| base | DuckLake | 222 | 0 |
| base | Hive (no catalog) | 62.5 | 0 |
| base | Hive, no path predicates | 54.5 | 0 |
| base | Iceberg | 171 | 0 |
| base | Hive + index file | 246 | 0 |
| ch_day | DuckLake | 183 | 0 |
| ch_day | Hive (no catalog) | 48.8 | 0 |
| ch_day | Hive, no path predicates | 48.0 | 0 |
| ch_day | Iceberg | 133 | 0 |
| ch_day | Hive + index file | 62.8 | 0 |
| day | DuckLake | 159 | 0 |
| day | Hive (no catalog) | 52.7 | 0 |
| day | Hive, no path predicates | 53.9 | 0 |
| day | Iceberg | 133 | 0 |
| day | Hive + index file | 54.7 | 0 |
| day_pkt | DuckLake | 161 | 0 |
| day_pkt | Hive (no catalog) | 64.2 | 0 |
| day_pkt | Hive, no path predicates | 69.5 | 0 |
| day_pkt | Iceberg | 137 | 0 |
| day_pkt | Hive + index file | 49.7 | 0 |
| hour_pkt | DuckLake | 169 | 0 |
| hour_pkt | Hive (no catalog) | 52.0 | 0 |
| hour_pkt | Hive, no path predicates | 69.0 | 0 |
| hour_pkt | Iceberg | 133 | 0 |
| hour_pkt | Hive + index file | 47.3 | 0 |
| pg4_2d | DuckLake | 162 | 0 |
| pg4_2d | Hive (no catalog) | 50.5 | 0 |
| pg4_2d | Hive, no path predicates | 52.0 | 0 |
| pg4_2d | Iceberg | 132 | 0 |
| pg4_2d | Hive + index file | 68.0 | 0 |


### Cost of building each layout's metadata

| Variant | Layout | Files | Data GB | Metadata bytes | Build s |
|---|---|---|---|---|---|
| day | DuckLake | 1 | 0.017 | 376,832 | 0.4 |
| day | Hive (no catalog) | 1 | 0.017 | 0 | 0.0 |
| day | Iceberg | 1 | 0.017 | 11,661 | 0.2 |
| day | Hive + index file | 1 | 0.017 | 3,131 | 0.0 |
| pg4_2d | DuckLake | 3 | 0.031 | 376,832 | 0.5 |
| pg4_2d | Hive (no catalog) | 3 | 0.031 | 0 | 0.0 |
| pg4_2d | Iceberg | 3 | 0.031 | 10,908 | 0.2 |
| pg4_2d | Hive + index file | 3 | 0.031 | 3,336 | 0.0 |
| day_pkt | DuckLake | 10 | 0.014 | 376,832 | 0.4 |
| day_pkt | Hive (no catalog) | 10 | 0.014 | 0 | 0.0 |
| day_pkt | Iceberg | 10 | 0.014 | 14,368 | 0.2 |
| day_pkt | Hive + index file | 10 | 0.014 | 3,613 | 0.0 |
| base | DuckLake | 20 | 0.027 | 409,600 | 0.5 |
| base | Hive (no catalog) | 20 | 0.027 | 0 | 0.0 |
| base | Iceberg | 20 | 0.027 | 17,406 | 0.8 |
| base | Hive + index file | 20 | 0.027 | 3,809 | 0.0 |
| ch_day | DuckLake | 163 | 0.013 | 565,248 | 1.3 |
| ch_day | Hive (no catalog) | 163 | 0.013 | 0 | 0.0 |
| ch_day | Iceberg | 163 | 0.013 | 53,998 | 1.1 |
| ch_day | Hive + index file | 163 | 0.013 | 5,768 | 0.0 |
| hour_pkt | DuckLake | 240 | 0.019 | 630,784 | 2.3 |
| hour_pkt | Hive (no catalog) | 240 | 0.019 | 0 | 0.0 |
| hour_pkt | Iceberg | 240 | 0.019 | 77,276 | 1.8 |
| hour_pkt | Hive + index file | 240 | 0.019 | 6,591 | 0.0 |
| 10min_pkt | DuckLake | 1,440 | 0.026 | 1,736,704 | 10.9 |
| 10min_pkt | Hive (no catalog) | 1,440 | 0.026 | 0 | 0.0 |
| 10min_pkt | Iceberg | 1,440 | 0.026 | 408,729 | 9.1 |
| 10min_pkt | Hive + index file | 1,440 | 0.026 | 21,687 | 0.0 |


### Cost of re-cutting the data to each strategy (repartitioning)

| Variant | Minutes per file | Files written | GB | Bytes per row | Seconds | M rows/s |
|---|---|---|---|---|---|---|
| day | 1440 | 1 | 0.017 | 1.51 | 0.8 | 14.36 |
| pg4_2d | 1440 | 3 | 0.031 | 1.39 | 1.5 | 14.93 |
| day_pkt | 1440 | 10 | 0.014 | 1.24 | 1.3 | 8.73 |
| ch_day | 1440 | 163 | 0.013 | 1.21 | 1.4 | 7.91 |
| hour_pkt | 60 | 240 | 0.019 | 1.71 | 1.7 | 6.60 |
| 10min_pkt | 10 | 1,440 | 0.026 | 2.36 | 4.7 | 2.34 |


## Maintenance: compaction with a reader running

What does it cost to compact small files back into large ones, and does a reader ever see a wrong or failed result meanwhile?

| Layout | Compaction s | Data files before | after | GB before | at peak | after cleanup | Reads ok | Reads WRONG | Reads FAILED | Reader p50 ms | Reader max ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| DuckLake | 2.0 | 240 | 1 | 0.019 | 0.052 | 0.033 | 6 | 0 | 0 | 300 | 404 |
| Hive (no catalog) | 2.6 | 240 | 10 | 0.019 |  | 0.016 | 16 | 0 | 1 | 127 | 266 |
| Iceberg | 8.1 | 240 | 250 | 0.019 | 0.093 | 0.093 | 52 | 0 | 0 | 72.7 | 458 |
| Hive + index file | 3.6 | 240 | 10 | 0.019 | 0.035 | 0.016 | 11 | 0 | 1 | 300 | 337 |


DuckLake: ducklake_merge_adjacent_files on this table only (files merge up to the target file size).


Hive (no catalog): rewrite with DuckDB, one file per day and packet. First reader error: HTTPException: HTTP Error: HTTP GET error reading 's3://s3-test-lakehouse/s3stress/lake/tmp-smoke-v2-compact-hive/telemetry/date=2026-01-01/pkt=1/part-0013.parquet' (HTTP 404 Not Found) NoSuchKey: The specified key does 


Iceberg: rewrite with PyIceberg overwrite, one commit per day and packet (PyIceberg has no native compaction; production Iceberg would use Spark or Trino rewrite_data_files).


Hive + index file: rewrite with DuckDB, one file per day and packet. First reader error: HTTPException: HTTP Error: ETag on reading file "s3://s3-test-lakehouse/s3stress/lake/tmp-smoke-v2-compact-index/_index.parquet" changed after it was opened: the server rejected "b347e46c4f3fac12b4263b4ea73c0f53" LINE 1:


### Query cost before and after compaction

| Query | Layout | Phase | Wall ms | Requests | MB read |
|---|---|---|---|---|---|
| q1_point_1h | DuckLake | before | 39.0 | 3 | 0.06 |
| q1_point_1h | DuckLake | after | 114 | 13 | 1.23 |
| q1_point_1h | Hive (no catalog) | before | 95.1 | 27 | 0.45 |
| q1_point_1h | Hive (no catalog) | after | 18.7 | 5 | 0.37 |
| q1_point_1h | Iceberg | before | 36.2 | 7 | 0.16 |
| q1_point_1h | Iceberg | after | 47.5 | 16 | 3.35 |
| q1_point_1h | Hive + index file | before | 23.4 | 7 | 0.09 |
| q1_point_1h | Hive + index file | after | 20.9 | 8 | 0.37 |
| q4_asof | DuckLake | before | 73.7 | 20 | 0.26 |
| q4_asof | DuckLake | after | 195 | 35 | 4.16 |
| q4_asof | Hive (no catalog) | before | 551 | 251 | 3.93 |
| q4_asof | Hive (no catalog) | after | 264 | 102 | 7.74 |
| q4_asof | Iceberg | before | 67.6 | 24 | 0.48 |
| q4_asof | Iceberg | after | 186 | 62 | 36.70 |
| q4_asof | Hive + index file | before | 78.0 | 33 | 0.41 |
| q4_asof | Hive + index file | after | 266 | 114 | 7.74 |
| q5_day_scan | DuckLake | before | 1,164 | 480 | 6.35 |
| q5_day_scan | DuckLake | after | 566 | 106 | 15.07 |
| q5_day_scan | Hive (no catalog) | before | 1,035 | 481 | 9.71 |
| q5_day_scan | Hive (no catalog) | after | 283 | 106 | 7.74 |
| q5_day_scan | Iceberg | before | 1,216 | 484 | 9.79 |
| q5_day_scan | Iceberg | after | 200 | 62 | 36.70 |
| q5_day_scan | Hive + index file | before | 1,626 | 723 | 9.72 |
| q5_day_scan | Hive + index file | after | 256 | 118 | 7.75 |


## Maintenance: many small commits

Does adding one small file at a time get slower as commits pile up, and how much metadata is left behind?

| Layout | Commits | First ms | Last ms | Total s | Metadata bytes | Count query ms after | Requests |
|---|---|---|---|---|---|---|---|
| DuckLake | 20 | 24.9 | 20.8 | 0.5 | 409,600 | 39.1 | 0 |
| Hive (no catalog) | 20 | 3.2 | 2.9 | 0.1 | 351 | 53.1 | 22 |
| Iceberg | 20 | 63.8 | 63.5 | 1.3 | 393,753 | 8.3 | 3 |
| Hive + index file | 20 | 6.7 | 6.5 | 0.1 | 4,113 | 98.3 | 45 |


## Ingest policies: never compact, compact on a schedule, or inline

As small flushes keep arriving, what happens to query time, file count, metadata and bytes written under each policy?


One flush every 2 min for 3 packets. 'compact' rewrites and 'inline' flushes to files every 10 flushes. 'inline' keeps new rows in the DuckLake catalog database until then.

| Layout:policy | Flushes | Commit p50 ms | Commit p99 ms | Maintenance s | Data files at end | MB written | MB kept | Written / kept | Metadata MB | Total s |
|---|---|---|---|---|---|---|---|---|---|---|
| hive:none | 30 | 16.2 | 23.1 | 0.0 | 90 | 0.56 | 0.56 | 1.00x | 0.000 | 2.5 |
| hive:compact | 30 | 10.9 | 22.2 | 0.9 | 9 | 1.08 | 0.52 | 2.08x | 0.000 | 2.1 |
| index:compact | 30 | 22.6 | 25.4 | 0.9 | 9 | 1.08 | 0.52 | 2.08x | 0.004 | 2.5 |
| ducklake:none | 30 | 49.2 | 57.9 | 0.0 | 90 | 0.56 | 0.56 | 1.00x | 0.500 | 2.6 |
| ducklake:compact | 30 | 49.0 | 65.1 | 0.6 | 1 | 1.55 | 0.47 | 3.31x | 0.500 | 2.8 |
| ducklake:inline | 30 | 36.8 | 344 | 0.2 | 3 | 0.58 | 0.58 | 1.00x | 11.657 | 2.3 |
| iceberg:none | 30 | 104 | 118 | 0.0 | 90 | 0.56 | 0.56 | 1.00x | 0.709 | 5.2 |
| iceberg:compact | 30 | 87.0 | 108 | 3.2 | 99 | 0.96 | 0.96 | 1.00x | 1.554 | 7.5 |


### Query cost after the last flush

| Query | Layout:policy | Wall ms | Requests |
|---|---|---|---|
| Latest value of every channel | hive:none | 227 | 100 |
| Latest value of every channel | hive:compact | 35.0 | 13 |
| Latest value of every channel | index:compact | 29.2 | 12 |
| Latest value of every channel | ducklake:none | 46.0 | 18 |
| Latest value of every channel | ducklake:compact | 15.2 | 3 |
| Latest value of every channel | ducklake:inline | 11.9 | 2 |
| Latest value of every channel | iceberg:none | 108 | 51 |
| Latest value of every channel | iceberg:compact | 40.9 | 19 |
| One channel, everything ingested so far | hive:none | 146 | 61 |
| One channel, everything ingested so far | hive:compact | 26.1 | 10 |
| One channel, everything ingested so far | index:compact | 35.7 | 15 |
| One channel, everything ingested so far | ducklake:none | 141 | 60 |
| One channel, everything ingested so far | ducklake:compact | 16.7 | 3 |
| One channel, everything ingested so far | ducklake:inline | 29.3 | 9 |
| One channel, everything ingested so far | iceberg:none | 197 | 93 |
| One channel, everything ingested so far | iceberg:compact | 36.8 | 19 |
| One channel, the last 10 minutes | hive:none | 88.4 | 36 |
| One channel, the last 10 minutes | hive:compact | 23.2 | 8 |
| One channel, the last 10 minutes | index:compact | 19.3 | 7 |
| One channel, the last 10 minutes | ducklake:none | 33.3 | 10 |
| One channel, the last 10 minutes | ducklake:compact | 41.0 | 3 |
| One channel, the last 10 minutes | ducklake:inline | 16.9 | 3 |
| One channel, the last 10 minutes | iceberg:none | 92.3 | 43 |
| One channel, the last 10 minutes | iceberg:compact | 34.1 | 15 |


hive:compact: rewrite per packet with DuckDB.


ducklake:inline: ducklake_flush_inlined_data.


index:compact: rewrite per packet with DuckDB.


ducklake:compact: ducklake_merge_adjacent_files, expire snapshots, clean up.


iceberg:compact: PyIceberg overwrite per packet (old data files are not deleted).

