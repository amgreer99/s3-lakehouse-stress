# S3 stress and lakehouse layout report


All data is synthetic. Every number comes from the runs listed below; nothing is estimated.

| Run | Client | Host | Cores | RAM GiB | Endpoint | Steps done | Steps failed |
|---|---|---|---|---|---|---|---|
| smoke-v6 | sandbox | vm | 4 | 15.7 | http://127.0.0.1:5555 | 23 | 0 |


No failed steps, no client-limited load steps, and every layout returned identical answers.


**1,084 MiB/s** Peak download (large objects) · **265 MiB/s** Peak upload (large objects) · **455/s** Peak GET rate · **5,583/s** Keys listed per second · **none** Lowest parallelism with errors


## Raw S3: throughput and latency

How fast can this client move data, and how does latency respond to parallelism?


### Link ceiling (large objects)

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| get | 4 MiB | 1 | 148 | 592 | 6.7 | 8.7 | 15.5 | 0 | 33 |
| get | 4 MiB | 4 | 271 | 1,084 | 14.4 | 21.6 | 26.4 | 0 | 59 |
| put | 4 MiB | 1 | 51.3 | 205 | 19.6 | 23.4 | 29.7 | 0 | 31 |
| put | 4 MiB | 4 | 66.3 | 265 | 61.1 | 83.3 | 89.4 | 0 | 46 |


### Object size sweep

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| get | 1 KiB | 1 | 351 | 0.3 | 2.7 | 4.0 | 15.7 | 0 | 28 |
| get | 1 KiB | 8 | 455 | 0.4 | 17.4 | 22.6 | 28.0 | 0 | 43 |
| put | 1 KiB | 1 | 276 | 0.3 | 3.3 | 9.9 | 57.3 | 0 | 28 |
| put | 1 KiB | 8 | 386 | 0.4 | 19.1 | 36.3 | 61.7 | 0 | 41 |
| get | 256 KiB | 1 | 357 | 89.2 | 2.6 | 4.2 | 11.8 | 0 | 29 |
| get | 256 KiB | 8 | 412 | 103 | 19.5 | 25.7 | 31.4 | 0 | 44 |
| put | 256 KiB | 1 | 284 | 70.9 | 3.3 | 5.2 | 14.9 | 0 | 29 |
| put | 256 KiB | 8 | 302 | 75.4 | 26.1 | 34.7 | 74.3 | 0 | 42 |


### Ranged reads inside one large object

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| range | 64 KiB | 1 | 152 | 9.5 | 6.6 | 10.3 | 12.5 | 0 | 27 |
| range | 64 KiB | 8 | 264 | 16.5 | 29.9 | 48.2 | 60.9 | 0 | 48 |
| range | 1 MiB | 1 | 131 | 131 | 7.6 | 10.6 | 14.6 | 0 | 28 |
| range | 1 MiB | 8 | 251 | 251 | 31.3 | 43.2 | 47.0 | 0 | 53 |


## Raw S3: listing and deleting

What does it cost to find out what is in the bucket as the key count grows?

| Key shape | Keys | List all, s | Keys listed/s | ms per page of 1,000 | Tiny PUTs/s (64 parallel) | Batch deletes/s |
|---|---|---|---|---|---|---|
| flat | 500 | 0.096 | 5,242 | 95.8 | 332 | 20,638 |
| flat | 2,000 | 0.363 | 5,517 | 181 | 357 | 25,975 |
| nested | 500 | 0.095 | 5,248 | 95.3 | 388 | 21,154 |
| nested | 2,000 | 0.388 | 5,183 | 194 | 349 | 26,683 |


## Raw S3: ramp to saturation

At what parallelism does mixed read/write throughput stop growing, or errors begin?

| Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Errors % | Throttled | Client CPU % |
|---|---|---|---|---|---|---|---|
| 1 | 327 | 20.4 | 2.9 | 4.2 | 0 | 0 | 27 |
| 2 | 405 | 25.3 | 4.2 | 16.3 | 0 | 0 | 37 |
| 4 | 431 | 26.9 | 8.3 | 22.5 | 0 | 0 | 43 |
| 8 | 420 | 26.2 | 18.0 | 33.1 | 0 | 0 | 43 |


## Raw S3: soak

Is performance steady over time, or does it drift and spike?


3 intervals. Throughput mean 25.4 MiB/s, lowest 25.1, highest 25.7, variation 1.0 % of the mean. Worst single request 111 ms.


## Layouts: the same files found four ways

With identical data files, what does each way of finding them cost, and how does that change as files get smaller and more numerous?


Cold runs (DuckDB caches off), median of the repeats. Hive queries include the date and packet path predicates a careful client would add; 'Hive, no path predicates' shows what happens without them. 'Hive, computed paths' is a client that builds the directory names itself from the channel or packet and the dates, and lists only those directories. The DuckLake catalog here is a local DuckDB file, so its lookups do not cross the network.


### Client profile: full


### q1_point_1h: One channel, one hour (a plot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 69.2 | 22.2 | 4 | 0 | 0.41 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 54.1 | 23.4 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 46.4 | 20.5 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 46.2 | 20.8 | 6 | 1 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 52.6 | 10.4 | 9 | 0 | 0.45 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 56.8 | 25.7 | 9 | 0 | 0.44 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 44.1 | 18.5 | 6 | 0 | 0.44 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 53.3 | 20.6 | 5 | 0 | 0.36 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 35.0 | 16.8 | 7 | 1 | 0.38 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 37.2 | 19.1 | 7 | 1 | 0.38 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 47.1 | 16.7 | 11 | 1 | 0.50 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 42.8 | 10.1 | 10 | 0 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 34.3 | 16.2 | 10 | 0 | 0.38 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 24.8 | 10.6 | 7 | 0 | 0.38 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 36.4 | 16.6 | 3 | 0 | 0.30 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 21.8 | 11.1 | 4 | 1 | 0.31 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 23.0 | 10.7 | 4 | 1 | 0.31 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 50.7 | 12.2 | 13 | 1 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 30.4 | 10.8 | 7 | 0 | 0.32 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 26.9 | 12.3 | 7 | 0 | 0.32 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 18.6 | 8.0 | 4 | 0 | 0.31 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 45.5 | 21.0 | 3 | 0 | 0.30 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 24.2 | 11.7 | 5 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 25.0 | 12.0 | 4 | 1 | 0.31 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 89.2 | 15.4 | 23 | 1 | 0.63 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 35.7 | 11.7 | 7 | 0 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 30.1 | 15.0 | 7 | 0 | 0.32 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 17.3 | 7.3 | 4 | 0 | 0.31 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 33.6 | 16.1 | 3 | 0 | 0.21 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 38.0 | 29.2 | 4 | 1 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 18.8 | 9.0 | 4 | 1 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 436 | 33.4 | 166 | 1 | 1.84 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 31.5 | 8.8 | 7 | 0 | 0.27 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 25.0 | 11.9 | 7 | 0 | 0.23 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 13.1 | 5.4 | 4 | 0 | 0.22 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 45.8 | 22.7 | 3 | 0 | 0.06 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 102 | 42.8 | 27 | 1 | 0.45 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 78.6 | 13.3 | 27 | 1 | 0.45 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 643 | 46.9 | 243 | 1 | 3.74 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 45.4 | 10.0 | 7 | 0 | 0.15 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 26.6 | 13.2 | 7 | 0 | 0.09 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 18.3 | 7.2 | 4 | 0 | 0.08 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 71.7 | 16.5 | 18 | 0 | 0.08 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 714 | 374 | 169 | 13 | 2.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 409 | 28.1 | 157 | 1 | 2.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,527 | 378 | 1,465 | 13 | 17.94 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 123 | 8.4 | 22 | 0 | 0.57 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 66.4 | 11.5 | 26 | 0 | 0.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 58.2 | 6.3 | 24 | 0 | 0.16 |


### q2_multi_1h: Five channels in five packets, one hour

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 111 | 4.4 | 15 | 0 | 0.70 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 103 | 23.1 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 108 | 24.9 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 94.3 | 21.3 | 17 | 1 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 112 | 10.8 | 20 | 0 | 0.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 102 | 25.5 | 20 | 0 | 0.74 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 99.2 | 19.9 | 17 | 0 | 0.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 77.4 | 3.6 | 18 | 0 | 0.76 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 87.2 | 15.5 | 22 | 1 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 87.1 | 22.9 | 24 | 3 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 86.1 | 18.0 | 22 | 1 | 0.81 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 88.7 | 10.0 | 25 | 0 | 0.82 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 80.7 | 15.4 | 27 | 0 | 0.82 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 69.4 | 10.8 | 24 | 0 | 0.81 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 40.4 | 2.9 | 10 | 0 | 0.40 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 45.2 | 12.2 | 11 | 1 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 67.9 | 31.0 | 15 | 5 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 65.7 | 12.6 | 16 | 1 | 0.54 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 51.3 | 10.8 | 14 | 0 | 0.47 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 50.6 | 11.5 | 18 | 0 | 0.46 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 50.4 | 7.8 | 15 | 0 | 0.46 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 47.7 | 3.6 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 43.6 | 11.3 | 12 | 1 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 71.1 | 32.5 | 15 | 5 | 0.46 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 104 | 15.0 | 26 | 1 | 0.70 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 58.5 | 12.2 | 14 | 0 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 61.3 | 13.8 | 18 | 0 | 0.46 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 53.1 | 8.8 | 15 | 0 | 0.46 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 33.5 | 2.7 | 10 | 0 | 0.13 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 56.7 | 30.4 | 11 | 1 | 0.17 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 53.8 | 24.8 | 15 | 5 | 0.17 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 435 | 30.2 | 169 | 1 | 1.76 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 48.4 | 8.2 | 14 | 0 | 0.22 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 56.0 | 13.3 | 18 | 0 | 0.18 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 37.4 | 5.2 | 15 | 0 | 0.17 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 46.2 | 4.5 | 10 | 0 | 0.13 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 343 | 43.8 | 126 | 1 | 1.97 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 347 | 44.8 | 130 | 5 | 1.97 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 660 | 42.4 | 246 | 1 | 3.80 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 56.5 | 9.2 | 14 | 0 | 0.27 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 59.0 | 13.8 | 18 | 0 | 0.21 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 49.9 | 7.8 | 15 | 0 | 0.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 150 | 3.1 | 60 | 0 | 0.20 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 2,069 | 374 | 763 | 13 | 9.39 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 1,801 | 125 | 755 | 5 | 9.39 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,963 | 387 | 1,483 | 13 | 18.02 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 211 | 8.6 | 64 | 0 | 0.95 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 220 | 13.6 | 93 | 0 | 0.58 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 208 | 6.8 | 90 | 0 | 0.54 |


### q3_rollup: One channel, hourly min/max/mean over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 50.9 | 4.0 | 4 | 0 | 0.23 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 56.0 | 24.3 | 6 | 1 | 0.27 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 58.5 | 23.8 | 6 | 1 | 0.27 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 65.1 | 11.1 | 9 | 0 | 0.28 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 57.8 | 24.2 | 9 | 0 | 0.27 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 57.7 | 23.2 | 6 | 0 | 0.27 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 42.5 | 3.8 | 6 | 0 | 0.37 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 46.6 | 17.0 | 8 | 1 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 42.2 | 15.7 | 8 | 1 | 0.39 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 52.9 | 10.2 | 11 | 0 | 0.40 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 44.1 | 15.7 | 11 | 0 | 0.40 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 35.1 | 11.0 | 8 | 0 | 0.39 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 27.1 | 3.1 | 3 | 0 | 0.18 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 30.4 | 12.6 | 4 | 1 | 0.19 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 31.5 | 11.8 | 4 | 1 | 0.19 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 37.1 | 10.5 | 7 | 0 | 0.21 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 31.2 | 10.9 | 7 | 0 | 0.20 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 26.1 | 8.2 | 4 | 0 | 0.19 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 40.7 | 3.7 | 6 | 0 | 0.37 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 38.3 | 11.4 | 7 | 1 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 47.4 | 17.3 | 8 | 2 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 53.3 | 12.9 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 46.7 | 12.9 | 11 | 0 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 41.5 | 7.9 | 8 | 0 | 0.39 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 23.3 | 2.7 | 3 | 0 | 0.12 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 47.4 | 30.4 | 4 | 1 | 0.14 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 25.0 | 8.5 | 4 | 1 | 0.14 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 40.4 | 8.4 | 7 | 0 | 0.19 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 34.2 | 12.8 | 7 | 0 | 0.15 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 21.7 | 6.0 | 4 | 0 | 0.14 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 210 | 4.3 | 72 | 0 | 1.05 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 210 | 43.9 | 73 | 1 | 1.42 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 174 | 12.6 | 73 | 1 | 1.42 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 192 | 10.0 | 76 | 0 | 1.49 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 242 | 15.8 | 99 | 0 | 1.42 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 245 | 8.6 | 96 | 0 | 1.42 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 633 | 3.1 | 288 | 0 | 2.12 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 1,188 | 394 | 301 | 13 | 4.05 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 641 | 26.8 | 289 | 1 | 4.05 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 713 | 9.3 | 292 | 0 | 4.46 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 972 | 14.5 | 435 | 0 | 4.08 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 941 | 8.7 | 432 | 0 | 4.05 |


### q4_asof: Latest value of every channel at an instant (a display snapshot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 395 | 3.5 | 91 | 0 | 7.71 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 421 | 21.6 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 436 | 22.4 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 441 | 22.3 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 422 | 11.6 | 96 | 0 | 7.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 359 | 23.4 | 96 | 0 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 425 | 23.6 | 93 | 0 | 7.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 833 | 3.4 | 278 | 0 | 13.58 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 936 | 17.0 | 284 | 1 | 13.50 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 753 | 14.4 | 278 | 1 | 13.56 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 805 | 16.1 | 279 | 1 | 13.54 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 787 | 9.1 | 288 | 0 | 13.65 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 812 | 16.0 | 281 | 0 | 13.59 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 738 | 11.5 | 285 | 0 | 13.46 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 254 | 3.1 | 101 | 0 | 5.39 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 273 | 10.7 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 316 | 11.5 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 329 | 12.4 | 102 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 288 | 10.4 | 105 | 0 | 5.50 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 280 | 10.3 | 114 | 0 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 307 | 7.6 | 111 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 271 | 3.7 | 100 | 0 | 5.38 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 245 | 10.7 | 102 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 337 | 13.0 | 101 | 1 | 5.48 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 379 | 14.5 | 111 | 1 | 5.65 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 278 | 11.2 | 104 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 323 | 16.0 | 113 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 275 | 7.2 | 110 | 0 | 5.48 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 694 | 3.6 | 326 | 0 | 5.50 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 789 | 31.6 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 839 | 30.8 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 895 | 31.0 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 758 | 7.8 | 330 | 0 | 6.98 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 1,108 | 14.3 | 492 | 0 | 6.93 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 1,072 | 9.2 | 489 | 0 | 6.92 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 66.3 | 4.3 | 20 | 0 | 0.26 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 627 | 42.0 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 630 | 41.3 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 629 | 41.7 | 251 | 1 | 3.93 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 74.9 | 10.5 | 24 | 0 | 0.47 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 84.9 | 12.3 | 33 | 0 | 0.41 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 85.9 | 8.5 | 30 | 0 | 0.40 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 65.2 | 3.0 | 20 | 0 | 0.07 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 3,862 | 387 | 1,463 | 13 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 3,672 | 368 | 1,462 | 12 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,746 | 373 | 1,463 | 13 | 17.92 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 130 | 9.2 | 24 | 0 | 0.58 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 77.2 | 11.7 | 33 | 0 | 0.21 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 71.0 | 6.1 | 30 | 0 | 0.18 |


### q5_day_scan: Every channel for one day (scan throughput)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 415 | 4.7 | 91 | 0 | 7.71 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 459 | 24.2 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 361 | 19.8 | 93 | 1 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 416 | 11.5 | 96 | 0 | 7.75 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 361 | 23.6 | 96 | 0 | 7.74 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 383 | 18.5 | 93 | 0 | 7.74 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 594 | 3.6 | 184 | 0 | 14.51 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 553 | 16.0 | 188 | 1 | 14.56 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 553 | 15.5 | 188 | 1 | 14.56 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 516 | 8.1 | 191 | 0 | 14.57 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 620 | 18.1 | 193 | 0 | 14.57 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 538 | 12.1 | 190 | 0 | 14.56 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 273 | 2.9 | 105 | 0 | 5.39 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 276 | 9.4 | 106 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 344 | 12.3 | 106 | 1 | 5.49 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 291 | 8.6 | 109 | 0 | 5.50 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 295 | 11.3 | 118 | 0 | 5.50 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 308 | 6.9 | 115 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 280 | 3.4 | 105 | 0 | 5.39 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 261 | 10.4 | 107 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 368 | 15.2 | 106 | 1 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 309 | 12.0 | 109 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 303 | 11.9 | 118 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 285 | 6.3 | 115 | 0 | 5.49 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 722 | 2.8 | 326 | 0 | 5.50 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 842 | 31.1 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 849 | 29.5 | 327 | 1 | 6.92 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 704 | 8.4 | 330 | 0 | 6.98 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 1,211 | 13.3 | 492 | 0 | 6.93 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 1,142 | 8.0 | 489 | 0 | 6.92 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 1,076 | 3.5 | 480 | 0 | 6.35 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 1,156 | 43.9 | 481 | 1 | 9.71 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 1,220 | 41.2 | 481 | 1 | 9.71 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 1,223 | 11.6 | 484 | 0 | 9.78 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 1,790 | 17.7 | 723 | 0 | 9.72 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 1,920 | 13.4 | 720 | 0 | 9.71 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 6,151 | 3.2 | 2,880 | 0 | 9.76 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 6,716 | 382 | 2,893 | 13 | 25.70 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 7,284 | 375 | 2,892 | 12 | 25.70 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 6,612 | 9.6 | 2,884 | 0 | 26.10 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 10,765 | 35.7 | 4,323 | 0 | 25.72 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 9,990 | 28.8 | 4,320 | 0 | 25.70 |


### q6_packet_week: One packet's 30 channels over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 98.7 | 4.6 | 13 | 0 | 1.02 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 99.2 | 26.1 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive, computed paths | 68.4 | 18.4 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive, no path predicates | 110 | 27.9 | 15 | 1 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 85.0 | 9.6 | 18 | 0 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 87.6 | 24.9 | 18 | 0 | 1.06 |
| day | every channel | 1 day | 1 | 1 | Fixed scheme (exact keys) | 76.9 | 16.9 | 15 | 0 | 1.06 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 80.0 | 3.8 | 23 | 0 | 1.66 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 74.4 | 12.3 | 27 | 1 | 1.71 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, computed paths | 69.4 | 12.4 | 25 | 1 | 1.67 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive, no path predicates | 95.0 | 15.7 | 29 | 1 | 1.79 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 73.2 | 7.5 | 28 | 0 | 1.68 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 90.3 | 19.9 | 28 | 0 | 1.68 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Fixed scheme (exact keys) | 87.4 | 14.6 | 25 | 0 | 1.67 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 47.4 | 3.9 | 12 | 0 | 0.59 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 44.7 | 9.5 | 14 | 1 | 0.62 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, computed paths | 41.5 | 9.2 | 13 | 1 | 0.60 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive, no path predicates | 89.4 | 12.6 | 22 | 1 | 0.75 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 54.9 | 11.4 | 16 | 0 | 0.61 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 52.8 | 14.2 | 16 | 0 | 0.61 |
| day_pkt | one packet | 1 day | 1 | 10 | Fixed scheme (exact keys) | 42.0 | 7.8 | 13 | 0 | 0.60 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 72.8 | 3.4 | 24 | 0 | 1.19 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 70.8 | 10.8 | 26 | 1 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 104 | 18.9 | 26 | 2 | 1.20 |
| base | one packet | 1 day | 2 | 20 | Hive, no path predicates | 161 | 18.0 | 43 | 1 | 1.50 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 83.2 | 10.5 | 28 | 0 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 100 | 18.1 | 29 | 0 | 1.21 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 70.2 | 6.2 | 26 | 0 | 1.20 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 139 | 3.2 | 60 | 0 | 0.62 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 192 | 35.0 | 62 | 1 | 0.85 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, computed paths | 257 | 115 | 90 | 30 | 0.83 |
| ch_day | one channel | 1 day | 1 | 163 | Hive, no path predicates | 507 | 31.7 | 194 | 1 | 2.22 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 149 | 7.6 | 64 | 0 | 0.89 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 232 | 15.5 | 93 | 0 | 0.84 |
| ch_day | one channel | 1 day | 1 | 163 | Fixed scheme (exact keys) | 207 | 6.5 | 90 | 0 | 0.83 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 115 | 3.1 | 48 | 0 | 0.73 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 161 | 43.5 | 50 | 1 | 1.11 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, computed paths | 135 | 14.1 | 49 | 1 | 1.09 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive, no path predicates | 652 | 42.6 | 265 | 1 | 4.38 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 153 | 11.0 | 52 | 0 | 1.17 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 221 | 20.3 | 75 | 0 | 1.10 |
| hour_pkt | one packet | 60 min | 1 | 240 | Fixed scheme (exact keys) | 172 | 7.2 | 72 | 0 | 1.09 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 646 | 3.4 | 288 | 0 | 1.12 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 1,052 | 389 | 302 | 13 | 3.30 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, computed paths | 665 | 27.6 | 289 | 1 | 3.28 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive, no path predicates | 3,841 | 374 | 1,597 | 13 | 18.78 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 701 | 9.3 | 292 | 0 | 3.69 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 1,106 | 21.3 | 435 | 0 | 3.31 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Fixed scheme (exact keys) | 933 | 9.1 | 432 | 0 | 3.28 |


### q7_count_all: Row count of the whole table

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| day | every channel | 1 day | 1 | 1 | DuckLake | 8.3 |  | 0 | 0 | 0.00 |
| day | every channel | 1 day | 1 | 1 | Hive (no catalog) | 23.9 |  | 3 | 1 | 0.09 |
| day | every channel | 1 day | 1 | 1 | Iceberg | 9.3 |  | 3 | 0 | 0.00 |
| day | every channel | 1 day | 1 | 1 | Hive + index file | 25.1 | 5.5 | 6 | 0 | 0.09 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | DuckLake | 7.0 |  | 0 | 0 | 0.00 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive (no catalog) | 25.8 | 11.4 | 7 | 1 | 0.16 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Iceberg | 7.0 |  | 3 | 0 | 0.00 |
| pg4_2d | packets:4 | 2 days | 2 | 3 | Hive + index file | 44.0 | 17.5 | 12 | 0 | 0.16 |
| day_pkt | one packet | 1 day | 1 | 10 | DuckLake | 6.6 |  | 0 | 0 | 0.00 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive (no catalog) | 33.4 | 9.1 | 11 | 1 | 0.16 |
| day_pkt | one packet | 1 day | 1 | 10 | Iceberg | 11.2 |  | 3 | 0 | 0.00 |
| day_pkt | one packet | 1 day | 1 | 10 | Hive + index file | 62.2 | 10.8 | 23 | 0 | 0.17 |
| base | one packet | 1 day | 2 | 20 | DuckLake | 6.6 |  | 0 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 57.5 | 9.4 | 21 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 9.8 |  | 3 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 122 | 14.5 | 43 | 0 | 0.33 |
| ch_day | one channel | 1 day | 1 | 163 | DuckLake | 6.0 |  | 0 | 0 | 0.00 |
| ch_day | one channel | 1 day | 1 | 163 | Hive (no catalog) | 444 | 30.4 | 164 | 1 | 1.64 |
| ch_day | one channel | 1 day | 1 | 163 | Iceberg | 7.0 |  | 3 | 0 | 0.00 |
| ch_day | one channel | 1 day | 1 | 163 | Hive + index file | 751 | 13.6 | 329 | 0 | 1.64 |
| hour_pkt | one packet | 60 min | 1 | 240 | DuckLake | 5.7 |  | 0 | 0 | 0.00 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive (no catalog) | 641 | 42.7 | 241 | 1 | 3.68 |
| hour_pkt | one packet | 60 min | 1 | 240 | Iceberg | 9.8 |  | 3 | 0 | 0.00 |
| hour_pkt | one packet | 60 min | 1 | 240 | Hive + index file | 1,114 | 18.4 | 483 | 0 | 3.69 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | DuckLake | 7.9 |  | 0 | 0 | 0.00 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive (no catalog) | 3,751 | 398 | 1,453 | 13 | 17.86 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Iceberg | 9.9 |  | 3 | 0 | 0.00 |
| 10min_pkt | one packet | 10 min | 1 | 1,440 | Hive + index file | 6,172 | 29.9 | 2,883 | 0 | 17.88 |


### Client profile: ops


### q1_point_1h: One channel, one hour (a plot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 56.0 | 34.1 | 3 | 0 | 0.30 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 28.3 | 13.2 | 5 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 21.7 | 10.2 | 4 | 1 | 0.31 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 31.0 | 12.8 | 7 | 0 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 27.5 | 13.0 | 7 | 0 | 0.32 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 19.1 | 8.3 | 4 | 0 | 0.31 |


### q2_multi_1h: Five channels in five packets, one hour

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 44.5 | 3.5 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 51.2 | 12.3 | 12 | 1 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 57.0 | 25.7 | 15 | 5 | 0.46 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 49.0 | 9.5 | 14 | 0 | 0.47 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 52.8 | 11.9 | 18 | 0 | 0.46 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 53.1 | 8.3 | 15 | 0 | 0.46 |


### q3_rollup: One channel, hourly min/max/mean over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 40.1 | 4.0 | 6 | 0 | 0.37 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 42.9 | 12.8 | 7 | 1 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 44.4 | 14.3 | 8 | 2 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 44.8 | 11.1 | 10 | 0 | 0.40 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 44.4 | 12.2 | 11 | 0 | 0.39 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 39.4 | 8.2 | 8 | 0 | 0.39 |


### q4_asof: Latest value of every channel at an instant (a display snapshot)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 267 | 3.2 | 100 | 0 | 5.38 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 274 | 13.5 | 102 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 283 | 11.9 | 101 | 1 | 5.48 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 289 | 11.8 | 104 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 318 | 11.5 | 113 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 290 | 7.6 | 110 | 0 | 5.48 |


### q5_day_scan: Every channel for one day (scan throughput)

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 276 | 3.1 | 105 | 0 | 5.39 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 271 | 10.5 | 107 | 1 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 311 | 10.8 | 106 | 1 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 295 | 8.7 | 109 | 0 | 5.50 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 297 | 11.6 | 118 | 0 | 5.49 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 292 | 6.1 | 115 | 0 | 5.49 |


### q6_packet_week: One packet's 30 channels over 2 days

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 71.9 | 3.3 | 24 | 0 | 1.19 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 71.7 | 10.9 | 26 | 1 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive, computed paths | 77.5 | 13.9 | 26 | 2 | 1.20 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 70.8 | 8.9 | 28 | 0 | 1.22 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 79.1 | 13.5 | 29 | 0 | 1.21 |
| base | one packet | 1 day | 2 | 20 | Fixed scheme (exact keys) | 67.9 | 6.4 | 26 | 0 | 1.20 |


### q7_count_all: Row count of the whole table

| Variant | Channels per file | File spans | Days of data | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|---|---|
| base | one packet | 1 day | 2 | 20 | DuckLake | 6.3 |  | 0 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive (no catalog) | 57.3 | 10.1 | 21 | 1 | 0.33 |
| base | one packet | 1 day | 2 | 20 | Iceberg | 8.7 |  | 3 | 0 | 0.00 |
| base | one packet | 1 day | 2 | 20 | Hive + index file | 97.2 | 11.2 | 43 | 0 | 0.33 |


### Cost of connecting, before the first query


Fixed scheme, best case: its per-query numbers assume the reader already holds the layout's fixed facts (which days exist and which packet each channel is in). Loading those facts is timed here, once per connection, not in each query: 'Open ms' includes it, and 'of which setup' shows it alone with the requests it made (they are made by boto3, so they are not in 'Requests'). A reader that has the facts compiled in or cached pays none of it; one that fetches them per query pays it every time.

| Variant | Layout | Open ms | Requests | of which setup ms | Setup requests |
|---|---|---|---|---|---|
| 10min_pkt | DuckLake | 168 | 0 |  |  |
| 10min_pkt | Hive (no catalog) | 50.9 | 0 |  |  |
| 10min_pkt | Hive, computed paths | 64.3 | 0 |  |  |
| 10min_pkt | Hive, no path predicates | 58.3 | 0 |  |  |
| 10min_pkt | Iceberg | 141 | 0 |  |  |
| 10min_pkt | Hive + index file | 52.5 | 0 |  |  |
| 10min_pkt | Fixed scheme (exact keys) | 628 | 0 | 24.9 | 2 |
| base | DuckLake | 225 | 0 |  |  |
| base | Hive (no catalog) | 71.1 | 0 |  |  |
| base | Hive, computed paths | 79.7 | 0 |  |  |
| base | Hive, no path predicates | 61.6 | 0 |  |  |
| base | Iceberg | 192 | 0 |  |  |
| base | Hive + index file | 74.5 | 0 |  |  |
| base | Fixed scheme (exact keys) | 364 | 0 | 289 | 3 |
| ch_day | DuckLake | 173 | 0 |  |  |
| ch_day | Hive (no catalog) | 49.8 | 0 |  |  |
| ch_day | Hive, computed paths | 55.8 | 0 |  |  |
| ch_day | Hive, no path predicates | 53.3 | 0 |  |  |
| ch_day | Iceberg | 139 | 0 |  |  |
| ch_day | Hive + index file | 69.5 | 0 |  |  |
| ch_day | Fixed scheme (exact keys) | 67.9 | 0 | 15.9 | 2 |
| day | DuckLake | 193 | 0 |  |  |
| day | Hive (no catalog) | 85.2 | 0 |  |  |
| day | Hive, computed paths | 55.8 | 0 |  |  |
| day | Hive, no path predicates | 60.6 | 0 |  |  |
| day | Iceberg | 141 | 0 |  |  |
| day | Hive + index file | 57.2 | 0 |  |  |
| day | Fixed scheme (exact keys) | 71.5 | 0 | 17.6 | 2 |
| day_pkt | DuckLake | 170 | 0 |  |  |
| day_pkt | Hive (no catalog) | 57.9 | 0 |  |  |
| day_pkt | Hive, computed paths | 57.8 | 0 |  |  |
| day_pkt | Hive, no path predicates | 57.3 | 0 |  |  |
| day_pkt | Iceberg | 140 | 0 |  |  |
| day_pkt | Hive + index file | 55.3 | 0 |  |  |
| day_pkt | Fixed scheme (exact keys) | 88.2 | 0 | 16.6 | 2 |
| hour_pkt | DuckLake | 200 | 0 |  |  |
| hour_pkt | Hive (no catalog) | 55.4 | 0 |  |  |
| hour_pkt | Hive, computed paths | 58.3 | 0 |  |  |
| hour_pkt | Hive, no path predicates | 64.6 | 0 |  |  |
| hour_pkt | Iceberg | 138 | 0 |  |  |
| hour_pkt | Hive + index file | 55.6 | 0 |  |  |
| hour_pkt | Fixed scheme (exact keys) | 79.6 | 0 | 19.8 | 2 |
| pg4_2d | DuckLake | 176 | 0 |  |  |
| pg4_2d | Hive (no catalog) | 70.0 | 0 |  |  |
| pg4_2d | Hive, computed paths | 61.9 | 0 |  |  |
| pg4_2d | Hive, no path predicates | 59.8 | 0 |  |  |
| pg4_2d | Iceberg | 137 | 0 |  |  |
| pg4_2d | Hive + index file | 63.8 | 0 |  |  |
| pg4_2d | Fixed scheme (exact keys) | 63.9 | 0 | 14.8 | 2 |


### Cost of building each layout's metadata

| Variant | Layout | Files | Data GB | Metadata bytes | Build s |
|---|---|---|---|---|---|
| day | DuckLake | 1 | 0.017 | 376,832 | 0.4 |
| day | Hive (no catalog) | 1 | 0.017 | 0 | 0.0 |
| day | Iceberg | 1 | 0.017 | 11,663 | 0.2 |
| day | Hive + index file | 1 | 0.017 | 3,131 | 0.0 |
| pg4_2d | DuckLake | 3 | 0.031 | 376,832 | 0.5 |
| pg4_2d | Hive (no catalog) | 3 | 0.031 | 0 | 0.0 |
| pg4_2d | Iceberg | 3 | 0.031 | 10,908 | 0.3 |
| pg4_2d | Hive + index file | 3 | 0.031 | 3,336 | 0.0 |
| day_pkt | DuckLake | 10 | 0.014 | 376,832 | 0.4 |
| day_pkt | Hive (no catalog) | 10 | 0.014 | 0 | 0.0 |
| day_pkt | Iceberg | 10 | 0.014 | 14,355 | 0.2 |
| day_pkt | Hive + index file | 10 | 0.014 | 3,613 | 0.0 |
| base | DuckLake | 20 | 0.027 | 409,600 | 0.6 |
| base | Hive (no catalog) | 20 | 0.027 | 0 | 0.0 |
| base | Iceberg | 20 | 0.027 | 17,419 | 1.1 |
| base | Hive + index file | 20 | 0.027 | 3,809 | 0.1 |
| ch_day | DuckLake | 163 | 0.013 | 565,248 | 1.5 |
| ch_day | Hive (no catalog) | 163 | 0.013 | 0 | 0.0 |
| ch_day | Iceberg | 163 | 0.013 | 53,982 | 1.1 |
| ch_day | Hive + index file | 163 | 0.013 | 5,768 | 0.0 |
| hour_pkt | DuckLake | 240 | 0.019 | 630,784 | 2.0 |
| hour_pkt | Hive (no catalog) | 240 | 0.019 | 0 | 0.0 |
| hour_pkt | Iceberg | 240 | 0.019 | 77,493 | 2.1 |
| hour_pkt | Hive + index file | 240 | 0.019 | 6,591 | 0.0 |
| 10min_pkt | DuckLake | 1,440 | 0.026 | 1,736,704 | 11.0 |
| 10min_pkt | Hive (no catalog) | 1,440 | 0.026 | 0 | 0.0 |
| 10min_pkt | Iceberg | 1,440 | 0.026 | 408,362 | 10.0 |
| 10min_pkt | Hive + index file | 1,440 | 0.026 | 21,687 | 0.0 |


### Cost of re-cutting the data to each strategy (repartitioning)

| Variant | Minutes per file | Files written | GB | Bytes per row | Seconds | M rows/s |
|---|---|---|---|---|---|---|
| day | 1440 | 1 | 0.017 | 1.51 | 0.9 | 11.98 |
| pg4_2d | 1440 | 3 | 0.031 | 1.39 | 1.9 | 11.53 |
| day_pkt | 1440 | 10 | 0.014 | 1.24 | 1.4 | 7.74 |
| ch_day | 1440 | 163 | 0.013 | 1.21 | 1.6 | 6.87 |
| hour_pkt | 60 | 240 | 0.019 | 1.71 | 2.0 | 5.52 |
| 10min_pkt | 10 | 1,440 | 0.026 | 2.36 | 5.4 | 2.05 |


## Maintenance: compaction with a reader running

What does it cost to compact small files back into large ones, and does a reader ever see a wrong or failed result meanwhile?

| Layout | Compaction s | Data files before | after | GB before | at peak | after cleanup | Reads ok | Reads WRONG | Reads FAILED | Reader p50 ms | Reader max ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| DuckLake | 2.5 | 240 | 1 | 0.019 | 0.051 | 0.032 | 7 | 0 | 0 | 303 | 569 |
| Hive (no catalog) | 2.9 | 240 | 10 | 0.019 |  | 0.016 | 17 | 0 | 0 | 140 | 294 |
| Iceberg | 8.2 | 240 | 250 | 0.019 | 0.093 | 0.093 | 53 | 0 | 0 | 75.5 | 330 |
| Hive + index file | 3.7 | 240 | 10 | 0.019 | 0.035 | 0.016 | 10 | 0 | 1 | 292 | 358 |


DuckLake: ducklake_merge_adjacent_files on this table only (files merge up to the target file size).


Hive (no catalog): rewrite with DuckDB, one file per day and packet.


Iceberg: rewrite with PyIceberg overwrite, one commit per day and packet (PyIceberg has no native compaction; production Iceberg would use Spark or Trino rewrite_data_files).


Hive + index file: rewrite with DuckDB, one file per day and packet. First reader error: HTTPException: HTTP Error: HTTP GET error reading 's3://s3-test-lakehouse/s3stress/lake/tmp-smoke-v6-compact-index/telemetry/date=2026-01-01/pkt=1/part-0021.parquet' (HTTP 404 Not Found) NoSuchKey: The specified key does


### Query cost before and after compaction

| Query | Layout | Phase | Wall ms | Requests | MB read |
|---|---|---|---|---|---|
| q1_point_1h | DuckLake | before | 47.6 | 3 | 0.06 |
| q1_point_1h | DuckLake | after | 159 | 13 | 1.25 |
| q1_point_1h | Hive (no catalog) | before | 107 | 27 | 0.45 |
| q1_point_1h | Hive (no catalog) | after | 27.4 | 5 | 0.37 |
| q1_point_1h | Iceberg | before | 34.3 | 7 | 0.16 |
| q1_point_1h | Iceberg | after | 50.2 | 16 | 3.35 |
| q1_point_1h | Hive + index file | before | 25.5 | 7 | 0.09 |
| q1_point_1h | Hive + index file | after | 30.5 | 8 | 0.37 |
| q4_asof | DuckLake | before | 74.0 | 20 | 0.26 |
| q4_asof | DuckLake | after | 238 | 31 | 3.63 |
| q4_asof | Hive (no catalog) | before | 594 | 251 | 3.93 |
| q4_asof | Hive (no catalog) | after | 290 | 102 | 7.74 |
| q4_asof | Iceberg | before | 71.3 | 24 | 0.48 |
| q4_asof | Iceberg | after | 200 | 62 | 36.70 |
| q4_asof | Hive + index file | before | 74.4 | 33 | 0.41 |
| q4_asof | Hive + index file | after | 386 | 114 | 7.74 |
| q5_day_scan | DuckLake | before | 1,177 | 480 | 6.35 |
| q5_day_scan | DuckLake | after | 601 | 106 | 14.90 |
| q5_day_scan | Hive (no catalog) | before | 1,098 | 481 | 9.71 |
| q5_day_scan | Hive (no catalog) | after | 271 | 106 | 7.74 |
| q5_day_scan | Iceberg | before | 1,028 | 484 | 9.79 |
| q5_day_scan | Iceberg | after | 229 | 62 | 36.70 |
| q5_day_scan | Hive + index file | before | 1,608 | 723 | 9.72 |
| q5_day_scan | Hive + index file | after | 387 | 118 | 7.75 |


## Maintenance: many small commits

Does adding one small file at a time get slower as commits pile up, and how much metadata is left behind?

| Layout | Commits | First ms | Last ms | Total s | Metadata bytes | Count query ms after | Requests |
|---|---|---|---|---|---|---|---|
| DuckLake | 20 | 26.3 | 24.7 | 0.5 | 409,600 | 44.8 | 0 |
| Hive (no catalog) | 20 | 3.8 | 3.2 | 0.1 | 408 | 55.8 | 22 |
| Iceberg | 20 | 79.9 | 89.9 | 1.7 | 393,626 | 12.0 | 3 |
| Hive + index file | 20 | 8.3 | 7.8 | 0.2 | 4,170 | 99.4 | 45 |


## Ingest policies: never compact, compact on a schedule, or inline (step maint.ingest)

As small flushes keep arriving, what happens to query time, file count, metadata and bytes written under each policy?


One flush every 2 min for 3 packets. 'compact' rewrites and 'inline' flushes to files every 10 flushes. 'inline' keeps new rows in the DuckLake catalog database until then.


Live = files the table's current state names. Left over = objects still in the bucket that no reader needs (for the fixed scheme, one cycle of replaced files kept on purpose so a reader mid-query still finds them). Written / live counts data-file bytes only; 'with metadata' adds what each layout had to write besides data: every index rewrite, every marker, every Iceberg metadata object, and for DuckLake what its catalog database wrote, which is where inlining pays.


DuckLake's figure is Postgres write-ahead log, and it is not like-for-like with the object bytes of the other layouts. WAL is counted for the whole server, so anything else writing to that Postgres during the policy is included, and it includes full-page images (after each checkpoint the first change to a page writes the whole 8 kB page), so it overstates the logical bytes, most of all on short runs. Read it as what the catalog host's disk had to absorb.

| Layout:policy | Flushes | Commit p50 ms | Commit p99 ms | Maintenance s | Live files | Left-over files | MB written | MB live | MB left over | Written / live | Metadata MB written | Written / live with metadata | Metadata MB at end | Metadata MB peak | Total s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| hive:none | 30 | 16.4 | 27.9 | 0.0 | 90 | 0 | 0.56 | 0.56 | 0.00 | 1.00x | 0.00 | 1.00x | 0.000 | 0.000 | 2.5 |
| hive:compact | 30 | 15.5 | 24.8 | 0.7 | 9 | 0 | 1.08 | 0.52 | 0.00 | 2.08x | 0.00 | 2.08x | 0.000 | 0.000 | 2.1 |
| index:compact | 30 | 24.3 | 32.5 | 0.8 | 9 | 0 | 1.08 | 0.52 | 0.00 | 2.08x | 0.12 | 2.32x | 0.004 | 0.004 | 2.5 |
| ducklake:none | 30 | 50.4 | 79.7 | 0.0 | 90 | 0 | 0.56 | 0.56 | 0.00 | 1.00x | 0.13 | 1.24x | 0.500 | 0.500 | 3.0 |
| ducklake:compact | 30 | 58.3 | 68.8 | 0.7 | 1 | 0 | 1.55 | 0.47 | 0.00 | 3.31x | 0.20 | 3.75x | 0.500 | 0.500 | 3.3 |
| ducklake:inline | 30 | 42.6 | 68.6 | 0.4 | 3 | 0 | 0.58 | 0.58 | 0.00 | 1.00x | 14.53 | 26.05x | 11.657 | 11.657 | 2.6 |
| iceberg:none | 30 | 96.8 | 195 | 0.0 | 90 | 0 | 0.56 | 0.56 | 0.00 | 1.00x | 0.71 | 2.27x | 0.709 | 0.709 | 5.9 |
| iceberg:compact | 30 | 111 | 129 | 5.0 | 9 | 0 | 0.96 | 0.40 | 0.00 | 2.38x | 1.17 | 5.28x | 1.172 | 1.172 | 10.3 |
| scheme:compact | 30 | 14.4 | 122 | 0.8 | 9 | 30 | 1.08 | 0.52 | 0.19 | 2.08x | 0.00 | 2.08x | 0.000 | 0.000 | 2.4 |

| Layout:policy | What 'Metadata MB written' counts |
|---|---|
| hive:none | none: the layout keeps no metadata |
| hive:compact | none: the layout keeps no metadata |
| index:compact | every rewrite of _index.parquet |
| ducklake:none | Postgres WAL bytes: the whole server's, and they include full-page images after each checkpoint |
| ducklake:compact | Postgres WAL bytes: the whole server's, and they include full-page images after each checkpoint |
| ducklake:inline | Postgres WAL bytes: the whole server's, and they include full-page images after each checkpoint |
| iceberg:none | every metadata, manifest and pointer object PUT (the local SQLite catalog is not counted) |
| iceberg:compact | every metadata, manifest and pointer object PUT (the local SQLite catalog is not counted) |
| scheme:compact | every PUT of the compaction marker |


### Where the time and compute went: commits, maintenance, queries

| Layout:policy | Phase | Times | Wall s | Client CPU s | Postgres CPU s | Network in | Network out | Loopback |
|---|---|---|---|---|---|---|---|---|
| hive:none | commit | 30 | 0.49 | 0.25 | 0.00 | 0 B | 0 B | 1.40 MiB |
| hive:none | probe | 6 | 1.97 | 0.79 | 0.00 | 489 B | 6.04 KiB | 9.51 MiB |
| hive:compact | commit | 30 | 0.49 | 0.28 | 0.00 | 432 B | 66 B | 1.40 MiB |
| hive:compact | maintenance | 3 | 0.74 | 0.28 | 0.00 | 0 B | 0 B | 3.99 MiB |
| hive:compact | probe | 6 | 0.79 | 0.42 | 0.00 | 0 B | 0 B | 3.86 MiB |
| index:compact | commit | 30 | 0.63 | 0.35 | 0.00 | 0 B | 0 B | 1.73 MiB |
| index:compact | maintenance | 3 | 0.76 | 0.28 | 0.00 | 0 B | 0 B | 4.03 MiB |
| index:compact | probe | 6 | 1.01 | 0.57 | 0.00 | 0 B | 0 B | 3.13 MiB |
| ducklake:none | commit | 30 | 1.62 | 1.46 | 0.07 | 0 B | 0 B | 3.61 MiB |
| ducklake:none | probe | 6 | 1.33 | 0.69 | 0.07 | 0 B | 0 B | 2.65 MiB |
| ducklake:compact | commit | 30 | 1.65 | 1.52 | 0.07 | 0 B | 0 B | 3.61 MiB |
| ducklake:compact | maintenance | 3 | 0.73 | 0.44 | 0.04 | 0 B | 0 B | 5.19 MiB |
| ducklake:compact | probe | 6 | 0.80 | 0.58 | 0.06 | 0 B | 0 B | 2.16 MiB |
| ducklake:inline | commit | 30 | 1.29 | 1.28 | 0.16 | 0 B | 0 B | 21.01 MiB |
| ducklake:inline | maintenance | 3 | 0.55 | 0.44 | 0.16 | 0 B | 0 B | 22.54 MiB |
| ducklake:inline | probe | 6 | 0.71 | 0.62 | 0.10 | 0 B | 0 B | 19.35 MiB |
| iceberg:none | commit | 30 | 3.01 | 1.64 | 0.00 | 156 B | 160 B | 7.88 MiB |
| iceberg:none | probe | 6 | 2.62 | 1.69 | 0.00 | 0 B | 0 B | 11.48 MiB |
| iceberg:compact | commit | 30 | 3.27 | 1.59 | 0.00 | 66 B | 289 B | 7.23 MiB |
| iceberg:compact | maintenance | 3 | 5.00 | 2.66 | 0.00 | 163 B | 167 B | 12.37 MiB |
| iceberg:compact | probe | 6 | 1.68 | 1.09 | 0.00 | 0 B | 0 B | 6.43 MiB |
| scheme:compact | commit | 30 | 0.62 | 0.27 | 0.00 | 0 B | 0 B | 1.40 MiB |
| scheme:compact | maintenance | 3 | 0.77 | 0.29 | 0.00 | 0 B | 0 B | 4.02 MiB |
| scheme:compact | probe | 6 | 0.87 | 0.44 | 0.00 | 319 B | 261 B | 2.94 MiB |


### Inlined rows inside Postgres: what flushing leaves behind


After a flush the rows are in Parquet, yet the catalog does not shrink (limitation 20). This table says where the space is. Rows = count(*) of DuckLake's inlined-data tables ('current' = not yet ended by a flush). Live and dead tuples and the autovacuum time are Postgres's own statistics: estimates that lag by about a second. Where a size after VACUUM is shown, a manual plain VACUUM was run at that point: always at the end of the policy (after every other number was recorded), and at each stage only in steps with vacuum_probe = true, whose other numbers are then not comparable with an un-vacuumed step. Plain VACUUM frees space for reuse and returns it to the disk only from the end of a table; a smaller file needs VACUUM FULL, which locks the table.

| Layout:policy | After flush | Stage | Rows | Rows current | Live tuples | Dead tuples | Last autovacuum | Autovacuums | Inlined tables | after VACUUM | Whole catalog | after VACUUM | VACUUM s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ducklake:inline | 10 | before flush | 28,200 | 28,200 | 0 | 0 | never | 0 | 3.59 MiB |  | 3.95 MiB |  |  |
| ducklake:inline | 10 | after flush | 0 | 0 | 0 | 0 | never | 0 | 3.59 MiB |  | 3.98 MiB |  |  |
| ducklake:inline | 10 | after expire and cleanup | 0 | 0 | 0 | 0 | never | 0 | 3.59 MiB |  | 3.98 MiB |  |  |
| ducklake:inline | 20 | before flush | 28,200 | 28,200 | 0 | 28,200 | never | 0 | 7.16 MiB |  | 7.54 MiB |  |  |
| ducklake:inline | 20 | after flush | 0 | 0 | 0 | 28,200 | never | 0 | 7.16 MiB |  | 7.54 MiB |  |  |
| ducklake:inline | 20 | after expire and cleanup | 0 | 0 | 0 | 28,200 | never | 0 | 7.16 MiB |  | 7.54 MiB |  |  |
| ducklake:inline | 30 | before flush | 28,200 | 28,200 | 2,820 | 56,400 | never | 0 | 10.73 MiB |  | 11.12 MiB |  |  |
| ducklake:inline | 30 | after flush | 0 | 0 | 2,820 | 56,400 | never | 0 | 10.73 MiB |  | 11.12 MiB |  |  |
| ducklake:inline | 30 | after expire and cleanup | 0 | 0 | 2,820 | 56,400 | never | 0 | 10.73 MiB |  | 11.12 MiB |  |  |
| ducklake:inline | 30 | end of policy | 0 | 0 | 2,820 | 56,400 | never | 0 | 10.73 MiB | 0 B | 11.12 MiB | 384.00 KiB | 0.01 |


### Query cost after the last flush

| Query | Layout:policy | Wall ms | Requests |
|---|---|---|---|
| Latest value of every channel | hive:none | 226 | 100 |
| Latest value of every channel | hive:compact | 32.7 | 13 |
| Latest value of every channel | index:compact | 30.1 | 12 |
| Latest value of every channel | ducklake:none | 51.8 | 18 |
| Latest value of every channel | ducklake:compact | 18.2 | 3 |
| Latest value of every channel | ducklake:inline | 13.7 | 2 |
| Latest value of every channel | iceberg:none | 122 | 51 |
| Latest value of every channel | iceberg:compact | 47.2 | 18 |
| Latest value of every channel | scheme:compact | 24.2 | 10 |
| One channel, everything ingested so far | hive:none | 141 | 61 |
| One channel, everything ingested so far | hive:compact | 24.7 | 10 |
| One channel, everything ingested so far | index:compact | 34.7 | 15 |
| One channel, everything ingested so far | ducklake:none | 143 | 60 |
| One channel, everything ingested so far | ducklake:compact | 20.2 | 3 |
| One channel, everything ingested so far | ducklake:inline | 32.4 | 9 |
| One channel, everything ingested so far | iceberg:none | 208 | 93 |
| One channel, everything ingested so far | iceberg:compact | 42.7 | 18 |
| One channel, everything ingested so far | scheme:compact | 32.2 | 13 |
| One channel, the last 10 minutes | hive:none | 92.7 | 36 |
| One channel, the last 10 minutes | hive:compact | 24.9 | 8 |
| One channel, the last 10 minutes | index:compact | 19.0 | 7 |
| One channel, the last 10 minutes | ducklake:none | 37.5 | 10 |
| One channel, the last 10 minutes | ducklake:compact | 45.4 | 3 |
| One channel, the last 10 minutes | ducklake:inline | 44.7 | 3 |
| One channel, the last 10 minutes | iceberg:none | 97.6 | 43 |
| One channel, the last 10 minutes | iceberg:compact | 36.7 | 14 |
| One channel, the last 10 minutes | scheme:compact | 15.2 | 5 |


index:compact: rewrite per packet with DuckDB; replaced files deleted at once.


hive:compact: rewrite per packet with DuckDB; replaced files deleted at once.


scheme:compact: rewrite per packet with DuckDB; marker PUT commits; replaced files deleted one cycle later.


ducklake:compact: ducklake_merge_adjacent_files, expire snapshots, clean up old files.


ducklake:inline: ducklake_flush_inlined_data, expire snapshots, clean up old files.


iceberg:compact: PyIceberg overwrite per packet, expire snapshots, 30 orphaned data files deleted by the harness.


## Ingest policies: never compact, compact on a schedule, or inline (step ingest.part)

As small flushes keep arriving, what happens to query time, file count, metadata and bytes written under each policy?


One flush every 2 min for 3 packets. 'compact' rewrites and 'inline' flushes to files every 10 flushes. 'inline' keeps new rows in the DuckLake catalog database until then.


Live = files the table's current state names. Left over = objects still in the bucket that no reader needs (for the fixed scheme, one cycle of replaced files kept on purpose so a reader mid-query still finds them). Written / live counts data-file bytes only; 'with metadata' adds what each layout had to write besides data: every index rewrite, every marker, every Iceberg metadata object, and for DuckLake what its catalog database wrote, which is where inlining pays.


DuckLake's figure is Postgres write-ahead log, and it is not like-for-like with the object bytes of the other layouts. WAL is counted for the whole server, so anything else writing to that Postgres during the policy is included, and it includes full-page images (after each checkpoint the first change to a page writes the whole 8 kB page), so it overstates the logical bytes, most of all on short runs. Read it as what the catalog host's disk had to absorb.

| Layout:policy | Flushes | Commit p50 ms | Commit p99 ms | Maintenance s | Live files | Left-over files | MB written | MB live | MB left over | Written / live | Metadata MB written | Written / live with metadata | Metadata MB at end | Metadata MB peak | Total s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ducklake:inline_part | 30 | 41.3 | 70.4 | 0.4 | 9 | 0 | 0.54 | 0.54 | 0.00 | 1.00x | 14.54 | 27.74x | 11.698 | 11.698 | 2.7 |

| Layout:policy | What 'Metadata MB written' counts |
|---|---|
| ducklake:inline_part | Postgres WAL bytes: the whole server's, and they include full-page images after each checkpoint |


### Where the time and compute went: commits, maintenance, queries

| Layout:policy | Phase | Times | Wall s | Client CPU s | Postgres CPU s | Network in | Network out | Loopback |
|---|---|---|---|---|---|---|---|---|
| ducklake:inline_part | commit | 30 | 1.27 | 1.21 | 0.16 | 0 B | 0 B | 21.03 MiB |
| ducklake:inline_part | maintenance | 3 | 0.58 | 0.48 | 0.15 | 0 B | 0 B | 22.56 MiB |
| ducklake:inline_part | probe | 6 | 0.73 | 0.67 | 0.12 | 0 B | 0 B | 19.39 MiB |


### Inlined rows inside Postgres: what flushing leaves behind


After a flush the rows are in Parquet, yet the catalog does not shrink (limitation 20). This table says where the space is. Rows = count(*) of DuckLake's inlined-data tables ('current' = not yet ended by a flush). Live and dead tuples and the autovacuum time are Postgres's own statistics: estimates that lag by about a second. Where a size after VACUUM is shown, a manual plain VACUUM was run at that point: always at the end of the policy (after every other number was recorded), and at each stage only in steps with vacuum_probe = true, whose other numbers are then not comparable with an un-vacuumed step. Plain VACUUM frees space for reuse and returns it to the disk only from the end of a table; a smaller file needs VACUUM FULL, which locks the table.

| Layout:policy | After flush | Stage | Rows | Rows current | Live tuples | Dead tuples | Last autovacuum | Autovacuums | Inlined tables | after VACUUM | Whole catalog | after VACUUM | VACUUM s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ducklake:inline_part | 10 | before flush | 28,200 | 28,200 | 0 | 0 | never | 0 | 3.59 MiB |  | 3.98 MiB |  |  |
| ducklake:inline_part | 10 | after flush | 0 | 0 | 0 | 0 | never | 0 | 3.59 MiB |  | 4.00 MiB |  |  |
| ducklake:inline_part | 10 | after expire and cleanup | 0 | 0 | 0 | 28,200 | never | 0 | 3.59 MiB |  | 4.00 MiB |  |  |
| ducklake:inline_part | 20 | before flush | 28,200 | 28,200 | 0 | 28,200 | never | 0 | 7.17 MiB |  | 7.58 MiB |  |  |
| ducklake:inline_part | 20 | after flush | 0 | 0 | 0 | 28,200 | never | 0 | 7.17 MiB |  | 7.58 MiB |  |  |
| ducklake:inline_part | 20 | after expire and cleanup | 0 | 0 | 0 | 28,200 | never | 0 | 7.17 MiB |  | 7.58 MiB |  |  |
| ducklake:inline_part | 30 | before flush | 28,200 | 28,200 | 0 | 56,400 | never | 0 | 10.75 MiB |  | 11.16 MiB |  |  |
| ducklake:inline_part | 30 | after flush | 0 | 0 | 0 | 56,400 | never | 0 | 10.75 MiB |  | 11.16 MiB |  |  |
| ducklake:inline_part | 30 | after expire and cleanup | 0 | 0 | 0 | 56,400 | never | 0 | 10.75 MiB |  | 11.16 MiB |  |  |
| ducklake:inline_part | 30 | end of policy | 0 | 0 | 0 | 56,400 | never | 0 | 10.75 MiB | 0 B | 11.16 MiB | 408.00 KiB | 0.01 |


### Query cost after the last flush

| Query | Layout:policy | Wall ms | Requests |
|---|---|---|---|
| Latest value of every channel | ducklake:inline_part | 27.0 | 6 |
| One channel, everything ingested so far | ducklake:inline_part | 35.0 | 9 |
| One channel, the last 10 minutes | ducklake:inline_part | 48.0 | 3 |


ducklake:inline_part: ducklake_flush_inlined_data, expire snapshots, clean up old files.


## Ingest policies: never compact, compact on a schedule, or inline (step ingest.vacuum)

As small flushes keep arriving, what happens to query time, file count, metadata and bytes written under each policy?


One flush every 2 min for 3 packets. 'compact' rewrites and 'inline' flushes to files every 10 flushes. 'inline' keeps new rows in the DuckLake catalog database until then.


Live = files the table's current state names. Left over = objects still in the bucket that no reader needs (for the fixed scheme, one cycle of replaced files kept on purpose so a reader mid-query still finds them). Written / live counts data-file bytes only; 'with metadata' adds what each layout had to write besides data: every index rewrite, every marker, every Iceberg metadata object, and for DuckLake what its catalog database wrote, which is where inlining pays.


DuckLake's figure is Postgres write-ahead log, and it is not like-for-like with the object bytes of the other layouts. WAL is counted for the whole server, so anything else writing to that Postgres during the policy is included, and it includes full-page images (after each checkpoint the first change to a page writes the whole 8 kB page), so it overstates the logical bytes, most of all on short runs. Read it as what the catalog host's disk had to absorb.

| Layout:policy | Flushes | Commit p50 ms | Commit p99 ms | Maintenance s | Live files | Left-over files | MB written | MB live | MB left over | Written / live | Metadata MB written | Written / live with metadata | Metadata MB at end | Metadata MB peak | Total s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ducklake:inline | 30 | 38.9 | 61.9 | 0.4 | 3 | 0 | 0.58 | 0.58 | 0.00 | 1.00x | 14.89 | 26.65x | 0.393 | 2.433 | 2.4 |

| Layout:policy | What 'Metadata MB written' counts |
|---|---|
| ducklake:inline | Postgres WAL bytes: the whole server's, and they include full-page images after each checkpoint |


### Where the time and compute went: commits, maintenance, queries

| Layout:policy | Phase | Times | Wall s | Client CPU s | Postgres CPU s | Network in | Network out | Loopback |
|---|---|---|---|---|---|---|---|---|
| ducklake:inline | commit | 30 | 1.17 | 1.13 | 0.14 | 0 B | 0 B | 21.01 MiB |
| ducklake:inline | maintenance | 3 | 0.55 | 0.41 | 0.16 | 0 B | 0 B | 22.60 MiB |
| ducklake:inline | probe | 6 | 0.61 | 0.57 | 0.12 | 0 B | 0 B | 19.35 MiB |


### Inlined rows inside Postgres: what flushing leaves behind


This step ran with vacuum_probe = true: the inlined tables were vacuumed after every flush and every cleanup. Its catalog sizes and timings are therefore not comparable with a step that leaves vacuuming to Postgres; it exists to show what vacuuming gives back.


After a flush the rows are in Parquet, yet the catalog does not shrink (limitation 20). This table says where the space is. Rows = count(*) of DuckLake's inlined-data tables ('current' = not yet ended by a flush). Live and dead tuples and the autovacuum time are Postgres's own statistics: estimates that lag by about a second. Where a size after VACUUM is shown, a manual plain VACUUM was run at that point: always at the end of the policy (after every other number was recorded), and at each stage only in steps with vacuum_probe = true, whose other numbers are then not comparable with an un-vacuumed step. Plain VACUUM frees space for reuse and returns it to the disk only from the end of a table; a smaller file needs VACUUM FULL, which locks the table.

| Layout:policy | After flush | Stage | Rows | Rows current | Live tuples | Dead tuples | Last autovacuum | Autovacuums | Inlined tables | after VACUUM | Whole catalog | after VACUUM | VACUUM s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ducklake:inline | 10 | before flush | 28,200 | 28,200 | 0 | 0 | never | 0 | 3.59 MiB |  | 3.95 MiB |  |  |
| ducklake:inline | 10 | after flush | 0 | 0 | 0 | 0 | never | 0 | 3.59 MiB | 0 B | 3.97 MiB | 384.00 KiB | 0.01 |
| ducklake:inline | 10 | after expire and cleanup | 0 | 0 | 0 | 0 | never | 0 | 0 B | 0 B | 384.00 KiB | 384.00 KiB | 0.00 |
| ducklake:inline | 20 | before flush | 28,200 | 28,200 | 0 | 28,200 | never | 0 | 3.59 MiB |  | 3.98 MiB |  |  |
| ducklake:inline | 20 | after flush | 0 | 0 | 0 | 28,200 | never | 0 | 3.59 MiB | 0 B | 3.98 MiB | 384.00 KiB | 0.01 |
| ducklake:inline | 20 | after expire and cleanup | 0 | 0 | 0 | 0 | never | 0 | 0 B | 0 B | 384.00 KiB | 384.00 KiB | 0.00 |
| ducklake:inline | 30 | before flush | 28,200 | 28,200 | 14,100 | 28,200 | never | 0 | 3.59 MiB |  | 3.98 MiB |  |  |
| ducklake:inline | 30 | after flush | 0 | 0 | 14,100 | 28,200 | never | 0 | 3.59 MiB | 0 B | 3.98 MiB | 384.00 KiB | 0.01 |
| ducklake:inline | 30 | after expire and cleanup | 0 | 0 | 0 | 0 | never | 0 | 0 B | 0 B | 384.00 KiB | 384.00 KiB | 0.00 |
| ducklake:inline | 30 | end of policy | 0 | 0 | 0 | 0 | never | 0 | 0 B | 0 B | 384.00 KiB | 384.00 KiB | 0.00 |


### Query cost after the last flush

| Query | Layout:policy | Wall ms | Requests |
|---|---|---|---|
| Latest value of every channel | ducklake:inline | 13.7 | 2 |
| One channel, everything ingested so far | ducklake:inline | 32.1 | 9 |
| One channel, the last 10 minutes | ducklake:inline | 42.3 | 3 |


ducklake:inline: ducklake_flush_inlined_data, expire snapshots, clean up old files.


## Catalog growth: size against days of data, by partitioning strategy

How large does each layout's metadata become per day of data, and how does the partitioning strategy change that?


Each layout's metadata was built one day at a time over the same data files (one commit a day). Index = the sidecar file; DuckLake = the catalog (Postgres schema, tables and indexes); Iceberg = every metadata object in the bucket (snapshots are kept, none expired). Hive has no metadata. Sizes at each day are [measured]; the per-year column is [arithmetic]: growth per day between the first and last day measured, times 365.

| Variant | A file holds | A file spans | Layout | Days | Files | Files a day | Metadata | Bytes per file | Metadata % of data | Growth a day | A year at this rate [arithmetic] | Commit s per day of data |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pg4_2d | packets:4 | 2 days | Hive (no catalog) | 2 | 3 | 1.5 | 0 B | 0 | 0.000 | 0 B | 0 B | 0.00 |
| pg4_2d | packets:4 | 2 days | Hive + index file | 2 | 3 | 1.5 | 3.26 KiB | 1,112 | 0.011 | 1.63 KiB | 594.55 KiB | 0.00 |
| pg4_2d | packets:4 | 2 days | DuckLake | 2 | 3 | 1.5 | 368.00 KiB | 125,611 | 1.234 | 184.00 KiB | 65.59 MiB | 0.05 |
| pg4_2d | packets:4 | 2 days | Iceberg | 2 | 3 | 1.5 | 10.62 KiB | 3,627 | 0.036 | 5.31 KiB | 1.89 MiB | 0.05 |
| base | one packet | 1 day | Hive (no catalog) | 2 | 20 | 10.0 | 0 B | 0 | 0.000 | 0 B | 0 B | 0.00 |
| base | one packet | 1 day | Hive + index file | 2 | 20 | 10.0 | 3.72 KiB | 190 | 0.014 | 210 B | 74.85 KiB | 0.00 |
| base | one packet | 1 day | DuckLake | 2 | 20 | 10.0 | 400.00 KiB | 20,480 | 1.501 | 32.00 KiB | 11.41 MiB | 0.12 |
| base | one packet | 1 day | Iceberg | 2 | 20 | 10.0 | 26.82 KiB | 1,373 | 0.101 | 12.78 KiB | 4.55 MiB | 0.13 |
| ch_day | one channel | 1 day | Hive (no catalog) | 1 | 163 | 163 | 0 B | 0 | 0.000 | 0 B | 0 B | 0.00 |
| ch_day | one channel | 1 day | Hive + index file | 1 | 163 | 163 | 5.63 KiB | 35 | 0.043 | 5.63 KiB | 2.01 MiB | 0.00 |
| ch_day | one channel | 1 day | DuckLake | 1 | 163 | 163 | 552.00 KiB | 3,468 | 4.255 | 552.00 KiB | 196.76 MiB | 1.25 |
| ch_day | one channel | 1 day | Iceberg | 1 | 163 | 163 | 52.94 KiB | 333 | 0.408 | 52.94 KiB | 18.87 MiB | 1.14 |


## Compute per query: CPU seconds and memory

How much processor time and memory does each kind of query cost the client under each layout and strategy?


Cold runs, median of the repeats. CPU s = processor seconds (user + system) the query used across every DuckDB thread; divide by the wall time for cores kept busy. A query with a long wall time and few CPU seconds was waiting on storage, not computing. Buffer = DuckDB's peak buffer memory for the query; spill = the most it wrote to its temp directory.

| Query | Variant | Profile | Hive (no catalog) CPU s | Fixed scheme (exact keys) CPU s | Hive + index file CPU s | DuckLake CPU s | Iceberg CPU s | Hive (no catalog) cores busy | Fixed scheme (exact keys) cores busy | Hive + index file cores busy | DuckLake cores busy | Iceberg cores busy | Peak buffer (worst layout) | Spill (worst layout) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| q1_point_1h | day | full | 0.020 | 0.020 | 0.020 | 0.045 | 0.020 | 0.37 | 0.45 | 0.35 | 0.65 | 0.38 | 1.58 MiB | 0 B |
| q1_point_1h | pg4_2d | full | 0.015 | 0.015 | 0.010 | 0.035 | 0.025 | 0.43 | 0.61 | 0.29 | 0.66 | 0.58 | 1.63 MiB | 0 B |
| q1_point_1h | day_pkt | full | 0.010 | 0.005 | 0.010 | 0.035 | 0.020 | 0.46 | 0.27 | 0.37 | 0.96 | 0.66 | 1.09 MiB | 0 B |
| q1_point_1h | base | full | 0.010 | 0.010 | 0.010 | 0.040 | 0.025 | 0.41 | 0.58 | 0.33 | 0.88 | 0.70 | 1.09 MiB | 0 B |
| q1_point_1h | base | ops | 0.010 | 0.020 | 0.020 | 0.040 | 0.020 | 0.35 | 1.04 | 0.73 | 0.71 | 0.65 | 1.06 MiB | 0 B |
| q1_point_1h | ch_day | full | 0.015 | 0.010 | 0.015 | 0.030 | 0.025 | 0.39 | 0.76 | 0.60 | 0.89 | 0.79 | 1.01 MiB | 0 B |
| q1_point_1h | hour_pkt | full | 0.035 | 0.005 | 0.010 | 0.035 | 0.035 | 0.34 | 0.27 | 0.38 | 0.76 | 0.77 | 905.07 KiB | 0 B |
| q1_point_1h | 10min_pkt | full | 0.160 | 0.015 | 0.025 | 0.040 | 0.090 | 0.22 | 0.26 | 0.38 | 0.56 | 0.73 | 3.30 MiB | 0 B |
| q2_multi_1h | day | full | 0.040 | 0.055 | 0.040 | 0.055 | 0.050 | 0.39 | 0.55 | 0.39 | 0.50 | 0.45 | 4.78 MiB | 0 B |
| q2_multi_1h | pg4_2d | full | 0.045 | 0.040 | 0.035 | 0.050 | 0.055 | 0.52 | 0.58 | 0.43 | 0.65 | 0.62 | 4.75 MiB | 0 B |
| q2_multi_1h | day_pkt | full | 0.030 | 0.030 | 0.035 | 0.030 | 0.030 | 0.66 | 0.59 | 0.69 | 0.74 | 0.59 | 4.00 MiB | 0 B |
| q2_multi_1h | base | full | 0.025 | 0.025 | 0.025 | 0.035 | 0.040 | 0.57 | 0.47 | 0.41 | 0.73 | 0.68 | 4.10 MiB | 0 B |
| q2_multi_1h | base | ops | 0.030 | 0.020 | 0.030 | 0.030 | 0.030 | 0.59 | 0.38 | 0.57 | 0.67 | 0.61 | 3.18 MiB | 0 B |
| q2_multi_1h | ch_day | full | 0.020 | 0.015 | 0.025 | 0.020 | 0.035 | 0.35 | 0.40 | 0.45 | 0.60 | 0.72 | 3.70 MiB | 0 B |
| q2_multi_1h | hour_pkt | full | 0.135 | 0.035 | 0.030 | 0.035 | 0.040 | 0.39 | 0.70 | 0.51 | 0.76 | 0.71 | 4.06 MiB | 0 B |
| q2_multi_1h | 10min_pkt | full | 0.695 | 0.075 | 0.090 | 0.060 | 0.130 | 0.34 | 0.36 | 0.41 | 0.40 | 0.62 | 5.49 MiB | 0 B |
| q3_rollup | day | full | 0.025 | 0.030 | 0.025 | 0.030 | 0.035 | 0.45 | 0.52 | 0.43 | 0.59 | 0.54 | 3.01 MiB | 0 B |
| q3_rollup | pg4_2d | full | 0.035 | 0.025 | 0.040 | 0.045 | 0.045 | 0.75 | 0.71 | 0.91 | 1.06 | 0.85 | 3.69 MiB | 0 B |
| q3_rollup | day_pkt | full | 0.020 | 0.020 | 0.020 | 0.025 | 0.035 | 0.66 | 0.77 | 0.64 | 0.92 | 0.94 | 3.71 MiB | 0 B |
| q3_rollup | base | full | 0.030 | 0.040 | 0.040 | 0.040 | 0.040 | 0.78 | 0.96 | 0.86 | 0.98 | 0.75 | 3.52 MiB | 0 B |
| q3_rollup | base | ops | 0.040 | 0.040 | 0.030 | 0.040 | 0.040 | 0.93 | 1.01 | 0.68 | 1.00 | 0.89 | 5.77 MiB | 0 B |
| q3_rollup | ch_day | full | 0.020 | 0.020 | 0.015 | 0.020 | 0.030 | 0.42 | 0.92 | 0.44 | 0.86 | 0.74 | 3.43 MiB | 0 B |
| q3_rollup | hour_pkt | full | 0.080 | 0.100 | 0.100 | 0.100 | 0.095 | 0.38 | 0.41 | 0.41 | 0.48 | 0.49 | 5.82 MiB | 0 B |
| q3_rollup | 10min_pkt | full | 0.365 | 0.330 | 0.340 | 0.220 | 0.320 | 0.31 | 0.35 | 0.35 | 0.35 | 0.45 | 6.61 MiB | 0 B |
| q4_asof | day | full | 0.125 | 0.155 | 0.125 | 0.135 | 0.150 | 0.30 | 0.36 | 0.35 | 0.34 | 0.36 | 8.31 MiB | 0 B |
| q4_asof | pg4_2d | full | 0.310 | 0.230 | 0.275 | 0.280 | 0.265 | 0.33 | 0.31 | 0.34 | 0.34 | 0.34 | 8.54 MiB | 0 B |
| q4_asof | day_pkt | full | 0.125 | 0.140 | 0.130 | 0.120 | 0.135 | 0.46 | 0.46 | 0.46 | 0.47 | 0.47 | 6.56 MiB | 0 B |
| q4_asof | base | full | 0.115 | 0.120 | 0.145 | 0.125 | 0.135 | 0.47 | 0.44 | 0.45 | 0.46 | 0.49 | 6.59 MiB | 0 B |
| q4_asof | base | ops | 0.130 | 0.130 | 0.130 | 0.120 | 0.140 | 0.48 | 0.45 | 0.41 | 0.45 | 0.48 | 6.14 MiB | 0 B |
| q4_asof | ch_day | full | 0.320 | 0.350 | 0.395 | 0.250 | 0.295 | 0.41 | 0.33 | 0.36 | 0.36 | 0.39 | 6.60 MiB | 0 B |
| q4_asof | hour_pkt | full | 0.225 | 0.045 | 0.030 | 0.040 | 0.045 | 0.36 | 0.52 | 0.35 | 0.60 | 0.60 | 5.74 MiB | 0 B |
| q4_asof | 10min_pkt | full | 1.380 | 0.030 | 0.045 | 0.035 | 0.105 | 0.36 | 0.42 | 0.58 | 0.54 | 0.80 | 5.30 MiB | 0 B |
| q5_day_scan | day | full | 0.180 | 0.140 | 0.145 | 0.175 | 0.185 | 0.39 | 0.37 | 0.40 | 0.42 | 0.44 | 8.24 MiB | 0 B |
| q5_day_scan | pg4_2d | full | 0.280 | 0.265 | 0.300 | 0.290 | 0.270 | 0.51 | 0.49 | 0.48 | 0.49 | 0.52 | 8.36 MiB | 0 B |
| q5_day_scan | day_pkt | full | 0.175 | 0.190 | 0.180 | 0.125 | 0.190 | 0.63 | 0.62 | 0.61 | 0.46 | 0.65 | 6.64 MiB | 0 B |
| q5_day_scan | base | full | 0.165 | 0.180 | 0.195 | 0.175 | 0.200 | 0.63 | 0.63 | 0.64 | 0.63 | 0.65 | 6.64 MiB | 0 B |
| q5_day_scan | base | ops | 0.160 | 0.180 | 0.170 | 0.160 | 0.180 | 0.59 | 0.62 | 0.57 | 0.58 | 0.61 | 6.08 MiB | 0 B |
| q5_day_scan | ch_day | full | 0.400 | 0.440 | 0.455 | 0.270 | 0.325 | 0.47 | 0.39 | 0.38 | 0.37 | 0.46 | 6.55 MiB | 0 B |
| q5_day_scan | hour_pkt | full | 0.505 | 0.695 | 0.690 | 0.400 | 0.570 | 0.44 | 0.36 | 0.39 | 0.37 | 0.47 | 6.66 MiB | 0 B |
| q5_day_scan | 10min_pkt | full | 2.315 | 3.235 | 3.795 | 1.970 | 2.475 | 0.34 | 0.32 | 0.35 | 0.32 | 0.37 | 6.80 MiB | 0 B |
| q6_packet_week | day | full | 0.035 | 0.035 | 0.025 | 0.050 | 0.045 | 0.35 | 0.46 | 0.29 | 0.51 | 0.53 | 4.49 MiB | 0 B |
| q6_packet_week | pg4_2d | full | 0.050 | 0.035 | 0.050 | 0.045 | 0.045 | 0.67 | 0.40 | 0.55 | 0.56 | 0.61 | 5.77 MiB | 0 B |
| q6_packet_week | day_pkt | full | 0.025 | 0.020 | 0.025 | 0.030 | 0.040 | 0.56 | 0.48 | 0.47 | 0.63 | 0.73 | 5.49 MiB | 0 B |
| q6_packet_week | base | full | 0.050 | 0.045 | 0.065 | 0.035 | 0.060 | 0.71 | 0.64 | 0.65 | 0.48 | 0.72 | 6.19 MiB | 0 B |
| q6_packet_week | base | ops | 0.060 | 0.050 | 0.060 | 0.040 | 0.050 | 0.84 | 0.74 | 0.76 | 0.56 | 0.71 | 5.80 MiB | 0 B |
| q6_packet_week | ch_day | full | 0.085 | 0.080 | 0.095 | 0.055 | 0.070 | 0.44 | 0.39 | 0.41 | 0.40 | 0.47 | 5.26 MiB | 0 B |
| q6_packet_week | hour_pkt | full | 0.070 | 0.070 | 0.100 | 0.050 | 0.090 | 0.43 | 0.41 | 0.45 | 0.43 | 0.59 | 6.25 MiB | 0 B |
| q6_packet_week | 10min_pkt | full | 0.320 | 0.320 | 0.415 | 0.255 | 0.305 | 0.30 | 0.34 | 0.38 | 0.39 | 0.44 | 6.80 MiB | 0 B |
| q7_count_all | day | full | 0.005 |  | 0.005 | 0.010 | 0.010 | 0.21 |  | 0.20 | 1.21 | 1.07 | 101.95 KiB | 0 B |
| q7_count_all | pg4_2d | full | 0.015 |  | 0.030 | 0.010 | 0.005 | 0.58 |  | 0.68 | 1.44 | 0.72 | 97.59 KiB | 0 B |
| q7_count_all | day_pkt | full | 0.010 |  | 0.030 | 0.005 | 0.005 | 0.30 |  | 0.48 | 0.76 | 0.44 | 174.04 KiB | 0 B |
| q7_count_all | base | full | 0.020 |  | 0.050 | 0.000 | 0.000 | 0.35 |  | 0.41 | 0.00 | 0.00 | 240.08 KiB | 0 B |
| q7_count_all | base | ops | 0.020 |  | 0.050 | 0.000 | 0.000 | 0.35 |  | 0.51 | 0.00 | 0.00 | 348.12 KiB | 0 B |
| q7_count_all | ch_day | full | 0.155 |  | 0.240 | 0.000 | 0.005 | 0.35 |  | 0.32 | 0.00 | 0.72 | 350.14 KiB | 0 B |
| q7_count_all | hour_pkt | full | 0.220 |  | 0.320 | 0.010 | 0.010 | 0.34 |  | 0.29 | 1.75 | 1.02 | 454.16 KiB | 0 B |
| q7_count_all | 10min_pkt | full | 1.160 |  | 1.785 | 0.010 | 0.000 | 0.31 |  | 0.29 | 1.26 | 0.00 | 472.16 KiB | 0 B |


## Scaling with query workers

When several query clients run at once on this machine, how do throughput, latency, CPU and memory respond?


Each worker is its own process with its own DuckDB, running the query set cold in a loop; all workers start together. The DuckDB thread budget is shared out between the workers of a level, so a level with more workers has the same threads in more processes. Memory is the peak resident memory of all workers together. Catalog CPU is what Postgres processes on this machine spent per query (blank or zero when the catalog is a file or on another machine).


### base, profile full, 4 DuckDB threads in total

| Layout | Workers | Threads each | Queries/s | p50 ms | p99 ms | CPU s per query | Cores busy | Cores busy (peak) | Peak memory | Host CPU % | Network in MiB/s | Catalog CPU s per query | Same answers |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| DuckLake | 1 | 4 | 8.71 | 70.7 | 264 | 0.076 | 0.66 | 0.72 | 260.44 MiB | 36 | 0.00 | 0.0000 | yes |
| DuckLake | 2 | 2 | 10.65 | 85.3 | 535 | 0.070 | 0.75 | 0.83 | 504.06 MiB | 45 | 0.00 | 0.0000 | yes |
| Hive (no catalog) | 1 | 4 | 9.92 | 45.7 | 254 | 0.062 | 0.61 | 0.61 | 200.31 MiB | 38 | 0.00 | 0.0000 | yes |
| Hive (no catalog) | 2 | 2 | 10.68 | 71.3 | 562 | 0.067 | 0.72 | 0.73 | 420.50 MiB | 43 | 0.00 | 0.0000 | yes |
| Iceberg | 1 | 4 | 7.98 | 56.9 | 316 | 0.080 | 0.64 | 0.74 | 243.87 MiB | 37 | 0.00 | 0.0000 | yes |
| Iceberg | 2 | 2 | 9.53 | 85.9 | 609 | 0.076 | 0.72 | 1.55 | 479.18 MiB | 44 | 0.00 | 0.0000 | yes |
| Hive + index file | 1 | 4 | 7.99 | 58.0 | 305 | 0.074 | 0.59 | 0.75 | 217.11 MiB | 36 | 0.00 | 0.0000 | yes |
| Hive + index file | 2 | 2 | 9.42 | 83.1 | 615 | 0.080 | 0.75 | 1.35 | 426.67 MiB | 44 | 0.00 | 0.0000 | yes |
| Fixed scheme (exact keys) | 1 | 4 | 8.56 | 50.9 | 318 | 0.068 | 0.58 | 0.77 | 217.91 MiB | 36 | 0.00 | 0.0000 | yes |
| Fixed scheme (exact keys) | 2 | 2 | 10.88 | 53.0 | 571 | 0.066 | 0.72 | 0.73 | 418.15 MiB | 45 | 0.00 | 0.0000 | yes |


### Per query: median latency and CPU seconds at each level

| Variant | Query | Layout | p50 ms, 1 workers | p50 ms, 2 workers | CPU s, 1 workers | CPU s, 2 workers | Peak buffer |
|---|---|---|---|---|---|---|---|
| base | q1_point_1h | Hive (no catalog) | 25.9 | 65.9 | 0.020 | 0.010 | 1.03 MiB |
| base | q1_point_1h | Hive + index file | 27.1 | 73.4 | 0.010 | 0.010 | 1.06 MiB |
| base | q1_point_1h | DuckLake | 70.7 | 76.6 | 0.060 | 0.030 | 1.07 MiB |
| base | q1_point_1h | Iceberg | 36.7 | 79.9 | 0.030 | 0.020 | 1.05 MiB |
| base | q1_point_1h | Fixed scheme (exact keys) | 21.5 | 37.6 | 0.000 | 0.005 | 1.08 MiB |
| base | q2_multi_1h | Hive (no catalog) | 45.7 | 62.1 | 0.030 | 0.035 | 3.81 MiB |
| base | q2_multi_1h | Hive + index file | 58.0 | 75.8 | 0.020 | 0.040 | 3.74 MiB |
| base | q2_multi_1h | DuckLake | 46.0 | 73.7 | 0.030 | 0.045 | 3.80 MiB |
| base | q2_multi_1h | Iceberg | 56.9 | 68.9 | 0.040 | 0.035 | 4.08 MiB |
| base | q2_multi_1h | Fixed scheme (exact keys) | 50.9 | 53.0 | 0.040 | 0.030 | 4.07 MiB |
| base | q3_rollup | Hive (no catalog) | 40.9 | 52.8 | 0.030 | 0.030 | 5.70 MiB |
| base | q3_rollup | Hive + index file | 47.5 | 64.6 | 0.050 | 0.030 | 5.26 MiB |
| base | q3_rollup | DuckLake | 36.5 | 72.4 | 0.040 | 0.030 | 5.74 MiB |
| base | q3_rollup | Iceberg | 42.7 | 68.1 | 0.040 | 0.040 | 5.73 MiB |
| base | q3_rollup | Fixed scheme (exact keys) | 39.6 | 41.7 | 0.040 | 0.030 | 5.76 MiB |
| base | q4_asof | Hive (no catalog) | 262 | 549 | 0.130 | 0.135 | 6.43 MiB |
| base | q4_asof | Hive + index file | 314 | 576 | 0.130 | 0.145 | 6.48 MiB |
| base | q4_asof | DuckLake | 271 | 516 | 0.120 | 0.135 | 1.79 MiB |
| base | q4_asof | Iceberg | 325 | 578 | 0.150 | 0.155 | 6.48 MiB |
| base | q4_asof | Fixed scheme (exact keys) | 328 | 566 | 0.140 | 0.140 | 6.44 MiB |
| base | q6_packet_week | Hive (no catalog) | 70.8 | 140 | 0.050 | 0.055 | 6.15 MiB |
| base | q6_packet_week | Hive + index file | 86.7 | 169 | 0.050 | 0.060 | 6.17 MiB |
| base | q6_packet_week | DuckLake | 81.4 | 124 | 0.040 | 0.045 | 1.22 MiB |
| base | q6_packet_week | Iceberg | 93.6 | 177 | 0.050 | 0.060 | 6.11 MiB |
| base | q6_packet_week | Fixed scheme (exact keys) | 76.5 | 144 | 0.040 | 0.060 | 5.80 MiB |


## Resource use on this client, step by step

What did each step cost the machine that ran it: processor, memory, network, disk, and the catalog server?


Sampled every second on vm (4 cores, 15.7 GiB). 'Tool' is this harness and every process it started; 'host' is the whole machine, so other tenants show up there. Cores busy = CPU seconds divided by duration. Postgres columns cover Postgres processes on this machine only. The full time series is in records.parquet as op = 'resource_sample'.

| Step | Profile | Duration s | Tool CPU s | Cores busy | Cores busy (peak) | Host CPU % avg | Host CPU % peak | Tool memory peak | Host memory peak | Network in (no loopback) | Network out (no loopback) | Disk read | Disk written | Postgres CPU s | Postgres memory peak | Work dir peak |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| raw.net | full | 20.3 | 10.5 | 0.52 | 1.70 | 31 | 60 | 426.70 MiB | 1.70 GiB | 25.29 KiB | 36.03 KiB | 192.00 KiB | 580.00 KiB | 0.0 | 87.31 MiB | 560.85 KiB |
| raw.sizes | full | 40.4 | 21.2 | 0.53 | 1.66 | 27 | 55 | 431.04 MiB | 1.52 GiB | 58.58 KiB | 58.68 KiB | 27.27 MiB | 1.66 MiB | 0.0 | 87.31 MiB | 560.85 KiB |
| raw.range | full | 20.3 | 9.3 | 0.46 | 0.97 | 29 | 53 | 457.10 MiB | 1.47 GiB | 874 B | 5.25 KiB | 56.00 KiB | 136.00 KiB | 0.0 | 87.31 MiB | 560.85 KiB |
| raw.list | full | 16.5 | 10.1 | 0.61 | 0.89 | 39 | 47 | 217.59 MiB | 1.33 GiB | 312 B | 334 B | 0 B | 948.00 KiB | 0.0 | 87.31 MiB | 560.85 KiB |
| raw.ramp | full | 24.8 | 14.3 | 0.58 | 1.71 | 28 | 50 | 467.72 MiB | 1.59 GiB | 385 B | 616 B | 0 B | 1.04 MiB | 0.0 | 87.31 MiB | 560.85 KiB |
| raw.soak | full | 20.5 | 13.5 | 0.66 | 1.71 | 30 | 61 | 469.08 MiB | 1.59 GiB | 451 B | 616 B | 0 B | 132.00 KiB | 0.0 | 87.31 MiB | 560.85 KiB |
| layout.stage | full | 0.3 | 0.2 | 0.76 | 0.76 | 35 | 35 | 226.54 MiB | 1.47 GiB | 0 B | 0 B | 0 B | 0 B | 0.0 | 87.31 MiB | 560.85 KiB |
| variant.day_pkt | full | 1.5 | 4.9 | 3.18 | 3.35 | 82 | 89 | 1.60 GiB | 2.63 GiB | 0 B | 0 B | 0 B | 40.00 KiB | 0.0 | 87.31 MiB | 560.85 KiB |
| variant.hour | full | 2.1 | 6.2 | 2.95 | 3.06 | 84 | 88 | 1.75 GiB | 3.15 GiB | 0 B | 0 B | 0 B | 0 B | 0.0 | 87.31 MiB | 560.85 KiB |
| variant.10min | full | 5.9 | 10.2 | 1.72 | 2.30 | 61 | 70 | 1.77 GiB | 3.06 GiB | 0 B | 0 B | 0 B | 48.00 KiB | 0.0 | 87.31 MiB | 560.85 KiB |
| variant.day | full | 1.0 | 2.4 | 2.31 | 2.34 | 69 | 70 | 1.04 GiB | 2.48 GiB | 0 B | 0 B | 0 B | 824.00 KiB | 0.0 | 87.31 MiB | 560.85 KiB |
| variant.ch_day | full | 1.7 | 5.3 | 3.10 | 3.26 | 85 | 88 | 1.71 GiB | 2.78 GiB | 0 B | 0 B | 0 B | 64.00 KiB | 0.0 | 87.31 MiB | 560.85 KiB |
| variant.pg4_2d | full | 2.0 | 4.6 | 2.29 | 2.71 | 70 | 76 | 893.72 MiB | 2.36 GiB | 156 B | 160 B | 0 B | 0 B | 0.0 | 87.31 MiB | 560.85 KiB |
| layout.build | full | 34.2 | 28.7 | 0.84 | 1.33 | 37 | 43 | 462.47 MiB | 1.89 GiB | 385 B | 618 B | 4.93 MiB | 58.80 MiB | 0.0 | 126.59 MiB | 560.85 KiB |
| layout.query | full | 457 | 236 | 0.52 | 1.77 | 37 | 52 | 586.21 MiB | 1.93 GiB | 29.74 KiB | 28.21 KiB | 124.00 KiB | 54.70 MiB | 0.0 | 109.92 MiB | 708.58 KiB |
| layout.query.ops | ops | 7.3 | 5.6 | 0.77 | 0.95 | 36 | 38 | 530.45 MiB | 1.89 GiB | 66 B | 291 B | 0 B | 588.00 KiB | 0.0 | 117.07 MiB | 567.88 KiB |
| maint.compact | full | 41.6 | 36.0 | 0.86 | 1.63 | 42 | 64 | 1.36 GiB | 3.15 GiB | 805 B | 980 B | 216.00 KiB | 5.50 MiB | 0.0 | 154.87 MiB | 580.85 KiB |
| maint.commits | full | 5.4 | 5.3 | 0.98 | 1.48 | 35 | 44 | 1,018.35 MiB | 2.94 GiB | 0 B | 0 B | 68.00 KiB | 2.75 MiB | 0.0 | 132.58 MiB | 565.11 KiB |
| layout.growth | full | 5.2 | 5.7 | 1.09 | 1.41 | 41 | 44 | 1,014.22 MiB | 2.89 GiB | 488 B | 4.48 KiB | 16.00 KiB | 4.98 MiB | 0.0 | 141.81 MiB | 585.97 KiB |
| layout.workers | full | 16.1 | 22.3 | 1.38 | 4.07 | 47 | 64 | 1.46 GiB | 3.16 GiB | 378 B | 623 B | 0 B | 1.54 MiB | 0.0 | 141.43 MiB | 681.13 KiB |
| maint.ingest | full | 39.9 | 27.5 | 0.69 | 1.28 | 33 | 41 | 544.77 MiB | 2.34 GiB | 1.80 KiB | 9.29 KiB | 24.00 KiB | 27.79 MiB | 0.0 | 164.53 MiB | 710.84 KiB |
| ingest.part | full | 3.5 | 3.6 | 1.02 | 1.23 | 35 | 40 | 552.68 MiB | 2.36 GiB | 0 B | 0 B | 0 B | 32.24 MiB | 0.0 | 166.09 MiB | 690.46 KiB |
| ingest.vacuum | full | 3.2 | 3.2 | 1.02 | 1.79 | 33 | 51 | 615.75 MiB | 2.42 GiB | 0 B | 0 B | 0 B | 32.60 MiB | 0.0 | 156.77 MiB | 690.41 KiB |


### What the catalog database did, from Postgres's own statistics


Asked of the server, so it holds wherever Postgres runs. WAL is everything the server wrote in the step (all databases). Statement time needs pg_stat_statements; blank means it is not installed.

| Step | WAL written | Commits | Rows inserted | Rows deleted | Blocks read from disk | Statement time s | Database size at end |
|---|---|---|---|---|---|---|---|
| raw.net | 5.34 KiB | 16 | 0 | 0 | 14 |  | 16.62 MiB |
| raw.sizes | 56 B | 6 | 0 | 0 | 0 |  | 16.62 MiB |
| raw.range | 0 B | 8 | 0 | 0 | 0 |  | 16.62 MiB |
| raw.list | 0 B | 6 | 0 | 0 | 0 |  | 16.62 MiB |
| raw.ramp | 0 B | 6 | 0 | 0 | 0 |  | 16.62 MiB |
| raw.soak | 0 B | 8 | 0 | 0 | 0 |  | 16.62 MiB |
| layout.stage | 0 B | 0 | 0 | 0 | 0 |  | 16.62 MiB |
| variant.day_pkt | 0 B | 15 | 0 | 0 | 0 |  | 16.62 MiB |
| variant.hour | 0 B | 8 | 0 | 0 | 0 |  | 16.62 MiB |
| variant.10min | 0 B | 8 | 0 | 0 | 0 |  | 16.62 MiB |
| variant.day | 0 B | 8 | 0 | 0 | 0 |  | 16.62 MiB |
| variant.ch_day | 0 B | 8 | 0 | 0 | 0 |  | 16.62 MiB |
| variant.pg4_2d | 0 B | 8 | 0 | 0 | 0 |  | 16.62 MiB |
| layout.build | 5.10 MiB | 411 | 20,369 | 1 | 702 |  | 20.99 MiB |
| layout.query | 58.85 KiB | 981 | 30 | 1 | 141 |  | 21.00 MiB |
| layout.query.ops | 0 B | 48 | 0 | 0 | 0 |  | 21.00 MiB |
| maint.compact | 1.19 MiB | 203 | 3,075 | 3,032 | 19 |  | 21.12 MiB |
| maint.commits | 569.44 KiB | 219 | 1,333 | 1,109 | 13 |  | 21.25 MiB |
| layout.growth | 1.51 MiB | 296 | 4,370 | 2,955 | 25 |  | 21.70 MiB |
| layout.workers | 2.09 KiB | 103 | 0 | 0 | 0 |  | 21.70 MiB |
| maint.ingest | 15.84 MiB | 1,294 | 89,278 | 88,397 | 18 |  | 22.02 MiB |
| ingest.part | 14.65 MiB | 579 | 85,834 | 85,697 | 6 |  | 22.05 MiB |
| ingest.vacuum | 14.66 MiB | 662 | 85,739 | 85,657 | 6 |  | 22.08 MiB |

