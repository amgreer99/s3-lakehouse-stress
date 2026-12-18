# S3 stress and lakehouse layout report


All data is synthetic. Every number comes from the runs listed below; nothing is estimated.

| Run | Client | Host | Cores | RAM GiB | Endpoint | Steps done | Steps failed |
|---|---|---|---|---|---|---|---|
| smoke-final | sandbox | vm | 4 | 15.7 | http://127.0.0.1:5555 | 16 | 0 |


No failed steps, no client-limited load steps, and every layout returned identical answers.


**1,223 MiB/s** Peak download (large objects) · **332 MiB/s** Peak upload (large objects) · **462/s** Peak GET rate · **5,883/s** Keys listed per second · **none** Lowest parallelism with errors


## Raw S3: throughput and latency

How fast can this client move data, and how does latency respond to parallelism?


### Link ceiling (large objects)

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| get | 4 MiB | 1 | 183 | 731 | 5.5 | 7.4 | 13.2 | 0 | 23 |
| get | 4 MiB | 4 | 306 | 1,223 | 12.9 | 18.7 | 21.6 | 0 | 39 |
| put | 4 MiB | 1 | 64.0 | 256 | 15.8 | 19.0 | 21.4 | 0 | 23 |
| put | 4 MiB | 4 | 83.0 | 332 | 48.7 | 63.6 | 66.9 | 0 | 33 |


### Object size sweep

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| get | 1 KiB | 1 | 347 | 0.3 | 2.8 | 4.0 | 14.8 | 0 | 21 |
| get | 1 KiB | 8 | 462 | 0.5 | 17.2 | 21.2 | 27.1 | 0 | 30 |
| put | 1 KiB | 1 | 346 | 0.3 | 2.8 | 4.5 | 14.6 | 0 | 21 |
| put | 1 KiB | 8 | 383 | 0.4 | 19.1 | 33.7 | 37.0 | 0 | 29 |
| get | 256 KiB | 1 | 341 | 85.2 | 2.8 | 4.9 | 14.3 | 0 | 21 |
| get | 256 KiB | 8 | 438 | 110 | 18.1 | 22.1 | 24.1 | 0 | 31 |
| put | 256 KiB | 1 | 264 | 66.0 | 3.5 | 4.7 | 165 | 0 | 21 |
| put | 256 KiB | 8 | 312 | 78.1 | 25.4 | 32.1 | 40.9 | 0 | 31 |


### Ranged reads inside one large object

| Op | Size | Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Max ms | Errors % | Client CPU % |
|---|---|---|---|---|---|---|---|---|---|
| range | 64 KiB | 1 | 192 | 12.0 | 5.0 | 9.1 | 18.1 | 0 | 20 |
| range | 64 KiB | 8 | 274 | 17.1 | 29.2 | 34.3 | 39.0 | 0 | 34 |
| range | 1 MiB | 1 | 170 | 170 | 5.7 | 8.2 | 14.4 | 0 | 21 |
| range | 1 MiB | 8 | 276 | 276 | 29.1 | 35.3 | 39.0 | 0 | 36 |


## Raw S3: listing and deleting

What does it cost to find out what is in the bucket as the key count grows?

| Key shape | Keys | List all, s | Keys listed/s | ms per page of 1,000 | Tiny PUTs/s (64 parallel) | Batch deletes/s |
|---|---|---|---|---|---|---|
| flat | 500 | 0.096 | 5,230 | 95.7 | 384 | 21,314 |
| flat | 2,000 | 0.344 | 5,811 | 172 | 371 | 27,666 |
| nested | 500 | 0.094 | 5,297 | 94.4 | 369 | 22,981 |
| nested | 2,000 | 0.379 | 5,293 | 189 | 370 | 26,782 |


## Raw S3: ramp to saturation

At what parallelism does mixed read/write throughput stop growing, or errors begin?

| Parallel | Ops/s | MiB/s | p50 ms | p99 ms | Errors % | Throttled | Client CPU % |
|---|---|---|---|---|---|---|---|
| 1 | 341 | 21.3 | 2.8 | 5.8 | 0 | 0 | 21 |
| 2 | 396 | 24.8 | 4.1 | 16.2 | 0 | 0 | 26 |
| 4 | 424 | 26.5 | 8.4 | 22.7 | 0 | 0 | 30 |
| 8 | 425 | 26.6 | 17.8 | 31.6 | 0 | 0 | 30 |


## Raw S3: soak

Is performance steady over time, or does it drift and spike?


3 intervals. Throughput mean 26.8 MiB/s, lowest 26.1, highest 27.9, variation 3.0 % of the mean. Worst single request 26.7 ms.


## Layouts: the same files found four ways

With identical data files, what does each way of finding them cost, and how does that change as files get smaller and more numerous?


Cold runs (DuckDB caches off), median of the repeats. Hive queries include the date and packet path predicates a careful client would add; 'Hive, no path predicates' shows what happens without them. The DuckLake catalog here is a local DuckDB file, so its lookups do not cross the network.


### Client profile: full


### q1_point_1h: One channel, one hour (a plot)

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| day | 1 | 1 | DuckLake | 52.9 | 14.3 | 4 | 0 | 0.41 |
| day | 1 | 1 | Hive (no catalog) | 36.2 | 17.4 | 6 | 1 | 0.44 |
| day | 1 | 1 | Hive, no path predicates | 40.9 | 18.4 | 6 | 1 | 0.44 |
| day | 1 | 1 | Iceberg | 43.9 | 8.8 | 9 | 0 | 0.45 |
| day | 1 | 1 | Hive + index file | 50.3 | 23.2 | 9 | 0 | 0.44 |
| day_pkt | 1 | 10 | DuckLake | 33.9 | 14.0 | 3 | 0 | 0.30 |
| day_pkt | 1 | 10 | Hive (no catalog) | 26.0 | 9.6 | 4 | 1 | 0.31 |
| day_pkt | 1 | 10 | Hive, no path predicates | 40.4 | 9.1 | 13 | 1 | 0.46 |
| day_pkt | 1 | 10 | Iceberg | 24.8 | 8.1 | 7 | 0 | 0.32 |
| day_pkt | 1 | 10 | Hive + index file | 23.9 | 11.6 | 7 | 0 | 0.32 |
| base | 2 | 20 | DuckLake | 36.8 | 14.7 | 3 | 0 | 0.30 |
| base | 2 | 20 | Hive (no catalog) | 22.9 | 10.7 | 5 | 1 | 0.33 |
| base | 2 | 20 | Hive, no path predicates | 68.3 | 10.5 | 23 | 1 | 0.63 |
| base | 2 | 20 | Iceberg | 28.9 | 8.7 | 7 | 0 | 0.33 |
| base | 2 | 20 | Hive + index file | 26.1 | 12.9 | 7 | 0 | 0.32 |
| hour_pkt | 1 | 240 | DuckLake | 32.1 | 15.1 | 3 | 0 | 0.06 |
| hour_pkt | 1 | 240 | Hive (no catalog) | 113 | 47.1 | 27 | 1 | 0.45 |
| hour_pkt | 1 | 240 | Hive, no path predicates | 594 | 41.8 | 243 | 1 | 3.74 |
| hour_pkt | 1 | 240 | Iceberg | 34.6 | 8.4 | 7 | 0 | 0.15 |
| hour_pkt | 1 | 240 | Hive + index file | 20.6 | 9.6 | 7 | 0 | 0.09 |
| 10min_pkt | 1 | 1,440 | DuckLake | 77.3 | 14.3 | 18 | 0 | 0.08 |
| 10min_pkt | 1 | 1,440 | Hive (no catalog) | 741 | 377 | 169 | 13 | 2.20 |
| 10min_pkt | 1 | 1,440 | Hive, no path predicates | 4,064 | 416 | 1,465 | 13 | 17.94 |
| 10min_pkt | 1 | 1,440 | Iceberg | 124 | 7.6 | 22 | 0 | 0.57 |
| 10min_pkt | 1 | 1,440 | Hive + index file | 61.3 | 10.1 | 27 | 0 | 0.20 |


### q2_multi_1h: Five channels in five packets, one hour

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| day | 1 | 1 | DuckLake | 80.3 | 3.2 | 15 | 0 | 0.70 |
| day | 1 | 1 | Hive (no catalog) | 79.1 | 16.8 | 17 | 1 | 0.74 |
| day | 1 | 1 | Hive, no path predicates | 82.3 | 18.8 | 17 | 1 | 0.74 |
| day | 1 | 1 | Iceberg | 86.1 | 8.9 | 20 | 0 | 0.75 |
| day | 1 | 1 | Hive + index file | 93.0 | 22.1 | 20 | 0 | 0.74 |
| day_pkt | 1 | 10 | DuckLake | 41.9 | 3.2 | 10 | 0 | 0.40 |
| day_pkt | 1 | 10 | Hive (no catalog) | 37.0 | 8.6 | 11 | 1 | 0.46 |
| day_pkt | 1 | 10 | Hive, no path predicates | 49.5 | 8.7 | 16 | 1 | 0.54 |
| day_pkt | 1 | 10 | Iceberg | 42.9 | 9.2 | 14 | 0 | 0.47 |
| day_pkt | 1 | 10 | Hive + index file | 50.3 | 10.7 | 18 | 0 | 0.46 |
| base | 2 | 20 | DuckLake | 44.4 | 3.1 | 10 | 0 | 0.40 |
| base | 2 | 20 | Hive (no catalog) | 42.2 | 10.7 | 12 | 1 | 0.47 |
| base | 2 | 20 | Hive, no path predicates | 77.6 | 10.9 | 26 | 1 | 0.70 |
| base | 2 | 20 | Iceberg | 46.7 | 9.8 | 14 | 0 | 0.47 |
| base | 2 | 20 | Hive + index file | 56.2 | 12.0 | 18 | 0 | 0.46 |
| hour_pkt | 1 | 240 | DuckLake | 37.7 | 2.9 | 10 | 0 | 0.13 |
| hour_pkt | 1 | 240 | Hive (no catalog) | 329 | 41.9 | 126 | 1 | 1.97 |
| hour_pkt | 1 | 240 | Hive, no path predicates | 598 | 38.4 | 246 | 1 | 3.80 |
| hour_pkt | 1 | 240 | Iceberg | 51.2 | 7.9 | 14 | 0 | 0.27 |
| hour_pkt | 1 | 240 | Hive + index file | 45.7 | 9.6 | 18 | 0 | 0.21 |
| 10min_pkt | 1 | 1,440 | DuckLake | 149 | 3.2 | 60 | 0 | 0.20 |
| 10min_pkt | 1 | 1,440 | Hive (no catalog) | 2,123 | 382 | 763 | 13 | 9.39 |
| 10min_pkt | 1 | 1,440 | Hive, no path predicates | 3,884 | 386 | 1,483 | 13 | 18.02 |
| 10min_pkt | 1 | 1,440 | Iceberg | 213 | 9.0 | 64 | 0 | 0.95 |
| 10min_pkt | 1 | 1,440 | Hive + index file | 205 | 9.9 | 93 | 0 | 0.58 |


### q3_rollup: One channel, hourly min/max/mean over 2 days

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| day | 1 | 1 | DuckLake | 43.6 | 3.3 | 4 | 0 | 0.23 |
| day | 1 | 1 | Hive (no catalog) | 45.9 | 18.8 | 6 | 1 | 0.27 |
| day | 1 | 1 | Iceberg | 55.8 | 9.7 | 9 | 0 | 0.28 |
| day | 1 | 1 | Hive + index file | 51.7 | 20.8 | 9 | 0 | 0.27 |
| day_pkt | 1 | 10 | DuckLake | 26.9 | 3.0 | 3 | 0 | 0.18 |
| day_pkt | 1 | 10 | Hive (no catalog) | 27.2 | 10.1 | 4 | 1 | 0.19 |
| day_pkt | 1 | 10 | Iceberg | 32.0 | 8.8 | 7 | 0 | 0.21 |
| day_pkt | 1 | 10 | Hive + index file | 33.6 | 13.0 | 7 | 0 | 0.20 |
| base | 2 | 20 | DuckLake | 34.8 | 3.1 | 6 | 0 | 0.37 |
| base | 2 | 20 | Hive (no catalog) | 35.7 | 10.9 | 7 | 1 | 0.39 |
| base | 2 | 20 | Iceberg | 41.1 | 9.3 | 10 | 0 | 0.40 |
| base | 2 | 20 | Hive + index file | 44.9 | 11.5 | 11 | 0 | 0.39 |
| hour_pkt | 1 | 240 | DuckLake | 168 | 2.8 | 72 | 0 | 1.05 |
| hour_pkt | 1 | 240 | Hive (no catalog) | 200 | 39.2 | 73 | 1 | 1.42 |
| hour_pkt | 1 | 240 | Iceberg | 184 | 8.3 | 76 | 0 | 1.49 |
| hour_pkt | 1 | 240 | Hive + index file | 219 | 9.9 | 99 | 0 | 1.42 |
| 10min_pkt | 1 | 1,440 | DuckLake | 672 | 3.4 | 288 | 0 | 2.12 |
| 10min_pkt | 1 | 1,440 | Hive (no catalog) | 1,011 | 375 | 301 | 13 | 4.05 |
| 10min_pkt | 1 | 1,440 | Iceberg | 746 | 9.3 | 292 | 0 | 4.46 |
| 10min_pkt | 1 | 1,440 | Hive + index file | 946 | 11.0 | 435 | 0 | 4.08 |


### q4_asof: Latest value of every channel at an instant (a display snapshot)

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| day | 1 | 1 | DuckLake | 340 | 3.2 | 91 | 0 | 7.71 |
| day | 1 | 1 | Hive (no catalog) | 351 | 18.6 | 93 | 1 | 7.74 |
| day | 1 | 1 | Hive, no path predicates | 343 | 18.9 | 93 | 1 | 7.74 |
| day | 1 | 1 | Iceberg | 339 | 8.7 | 96 | 0 | 7.75 |
| day | 1 | 1 | Hive + index file | 346 | 22.2 | 96 | 0 | 7.74 |
| day_pkt | 1 | 10 | DuckLake | 262 | 2.8 | 101 | 0 | 5.39 |
| day_pkt | 1 | 10 | Hive (no catalog) | 261 | 8.7 | 102 | 1 | 5.49 |
| day_pkt | 1 | 10 | Hive, no path predicates | 275 | 9.6 | 102 | 1 | 5.49 |
| day_pkt | 1 | 10 | Iceberg | 264 | 8.1 | 105 | 0 | 5.50 |
| day_pkt | 1 | 10 | Hive + index file | 277 | 10.2 | 114 | 0 | 5.49 |
| base | 2 | 20 | DuckLake | 262 | 3.0 | 100 | 0 | 5.38 |
| base | 2 | 20 | Hive (no catalog) | 248 | 9.7 | 102 | 1 | 5.50 |
| base | 2 | 20 | Hive, no path predicates | 282 | 10.0 | 111 | 1 | 5.65 |
| base | 2 | 20 | Iceberg | 272 | 8.6 | 104 | 0 | 5.50 |
| base | 2 | 20 | Hive + index file | 296 | 11.6 | 113 | 0 | 5.49 |
| hour_pkt | 1 | 240 | DuckLake | 54.6 | 3.1 | 20 | 0 | 0.26 |
| hour_pkt | 1 | 240 | Hive (no catalog) | 610 | 40.2 | 251 | 1 | 3.93 |
| hour_pkt | 1 | 240 | Hive, no path predicates | 621 | 40.0 | 251 | 1 | 3.93 |
| hour_pkt | 1 | 240 | Iceberg | 66.3 | 7.4 | 24 | 0 | 0.47 |
| hour_pkt | 1 | 240 | Hive + index file | 79.0 | 10.2 | 33 | 0 | 0.41 |
| 10min_pkt | 1 | 1,440 | DuckLake | 52.1 | 2.8 | 20 | 0 | 0.07 |
| 10min_pkt | 1 | 1,440 | Hive (no catalog) | 3,683 | 369 | 1,463 | 13 | 17.92 |
| 10min_pkt | 1 | 1,440 | Hive, no path predicates | 3,707 | 381 | 1,463 | 13 | 17.92 |
| 10min_pkt | 1 | 1,440 | Iceberg | 127 | 8.5 | 24 | 0 | 0.58 |
| 10min_pkt | 1 | 1,440 | Hive + index file | 75.4 | 10.4 | 33 | 0 | 0.21 |


### q5_day_scan: Every channel for one day (scan throughput)

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| day | 1 | 1 | DuckLake | 306 | 3.1 | 91 | 0 | 7.71 |
| day | 1 | 1 | Hive (no catalog) | 320 | 16.9 | 93 | 1 | 7.74 |
| day | 1 | 1 | Iceberg | 463 | 9.2 | 96 | 0 | 7.75 |
| day | 1 | 1 | Hive + index file | 340 | 19.7 | 96 | 0 | 7.74 |
| day_pkt | 1 | 10 | DuckLake | 264 | 3.0 | 105 | 0 | 5.39 |
| day_pkt | 1 | 10 | Hive (no catalog) | 277 | 8.8 | 106 | 1 | 5.49 |
| day_pkt | 1 | 10 | Iceberg | 299 | 8.7 | 109 | 0 | 5.50 |
| day_pkt | 1 | 10 | Hive + index file | 315 | 10.4 | 118 | 0 | 5.50 |
| base | 2 | 20 | DuckLake | 283 | 3.0 | 105 | 0 | 5.39 |
| base | 2 | 20 | Hive (no catalog) | 249 | 9.4 | 107 | 1 | 5.50 |
| base | 2 | 20 | Iceberg | 279 | 8.4 | 109 | 0 | 5.50 |
| base | 2 | 20 | Hive + index file | 310 | 11.3 | 118 | 0 | 5.49 |
| hour_pkt | 1 | 240 | DuckLake | 1,089 | 3.2 | 480 | 0 | 6.35 |
| hour_pkt | 1 | 240 | Hive (no catalog) | 1,170 | 40.7 | 481 | 1 | 9.71 |
| hour_pkt | 1 | 240 | Iceberg | 1,102 | 8.2 | 484 | 0 | 9.78 |
| hour_pkt | 1 | 240 | Hive + index file | 1,657 | 13.0 | 723 | 0 | 9.72 |
| 10min_pkt | 1 | 1,440 | DuckLake | 6,528 | 2.8 | 2,880 | 0 | 9.76 |
| 10min_pkt | 1 | 1,440 | Hive (no catalog) | 6,881 | 370 | 2,893 | 13 | 25.70 |
| 10min_pkt | 1 | 1,440 | Iceberg | 6,618 | 9.3 | 2,884 | 0 | 26.10 |
| 10min_pkt | 1 | 1,440 | Hive + index file | 9,671 | 30.2 | 4,323 | 0 | 25.72 |


### q6_packet_week: One packet's 30 channels over 2 days

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| day | 1 | 1 | DuckLake | 58.3 | 2.8 | 13 | 0 | 1.02 |
| day | 1 | 1 | Hive (no catalog) | 63.9 | 16.4 | 15 | 1 | 1.06 |
| day | 1 | 1 | Hive, no path predicates | 71.4 | 17.3 | 15 | 1 | 1.06 |
| day | 1 | 1 | Iceberg | 82.3 | 9.6 | 18 | 0 | 1.06 |
| day | 1 | 1 | Hive + index file | 78.8 | 22.5 | 18 | 0 | 1.06 |
| day_pkt | 1 | 10 | DuckLake | 41.5 | 3.4 | 12 | 0 | 0.59 |
| day_pkt | 1 | 10 | Hive (no catalog) | 41.4 | 9.0 | 14 | 1 | 0.62 |
| day_pkt | 1 | 10 | Hive, no path predicates | 63.8 | 9.0 | 22 | 1 | 0.75 |
| day_pkt | 1 | 10 | Iceberg | 46.4 | 9.5 | 16 | 0 | 0.61 |
| day_pkt | 1 | 10 | Hive + index file | 48.7 | 13.4 | 16 | 0 | 0.61 |
| base | 2 | 20 | DuckLake | 72.8 | 3.3 | 24 | 0 | 1.19 |
| base | 2 | 20 | Hive (no catalog) | 71.8 | 10.3 | 26 | 1 | 1.22 |
| base | 2 | 20 | Hive, no path predicates | 114 | 10.1 | 43 | 1 | 1.50 |
| base | 2 | 20 | Iceberg | 74.5 | 8.9 | 28 | 0 | 1.22 |
| base | 2 | 20 | Hive + index file | 79.7 | 13.1 | 29 | 0 | 1.21 |
| hour_pkt | 1 | 240 | DuckLake | 120 | 3.2 | 48 | 0 | 0.73 |
| hour_pkt | 1 | 240 | Hive (no catalog) | 155 | 40.9 | 50 | 1 | 1.11 |
| hour_pkt | 1 | 240 | Hive, no path predicates | 651 | 39.5 | 265 | 1 | 4.38 |
| hour_pkt | 1 | 240 | Iceberg | 139 | 8.8 | 52 | 0 | 1.17 |
| hour_pkt | 1 | 240 | Hive + index file | 177 | 13.5 | 75 | 0 | 1.10 |
| 10min_pkt | 1 | 1,440 | DuckLake | 676 | 3.1 | 288 | 0 | 1.12 |
| 10min_pkt | 1 | 1,440 | Hive (no catalog) | 993 | 366 | 302 | 13 | 3.30 |
| 10min_pkt | 1 | 1,440 | Hive, no path predicates | 3,930 | 371 | 1,597 | 13 | 18.78 |
| 10min_pkt | 1 | 1,440 | Iceberg | 731 | 9.9 | 292 | 0 | 3.69 |
| 10min_pkt | 1 | 1,440 | Hive + index file | 996 | 16.9 | 435 | 0 | 3.31 |


### q7_count_all: Row count of the whole table

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| day | 1 | 1 | DuckLake | 4.4 |  | 0 | 0 | 0.00 |
| day | 1 | 1 | Hive (no catalog) | 16.1 |  | 3 | 1 | 0.09 |
| day | 1 | 1 | Iceberg | 8.8 |  | 3 | 0 | 0.00 |
| day | 1 | 1 | Hive + index file | 23.1 | 4.9 | 6 | 0 | 0.09 |
| day_pkt | 1 | 10 | DuckLake | 4.9 |  | 0 | 0 | 0.00 |
| day_pkt | 1 | 10 | Hive (no catalog) | 32.3 | 8.2 | 11 | 1 | 0.16 |
| day_pkt | 1 | 10 | Iceberg | 8.4 |  | 3 | 0 | 0.00 |
| day_pkt | 1 | 10 | Hive + index file | 56.3 | 10.2 | 23 | 0 | 0.17 |
| base | 2 | 20 | DuckLake | 4.9 |  | 0 | 0 | 0.00 |
| base | 2 | 20 | Hive (no catalog) | 55.1 | 9.3 | 21 | 1 | 0.33 |
| base | 2 | 20 | Iceberg | 7.8 |  | 3 | 0 | 0.00 |
| base | 2 | 20 | Hive + index file | 101 | 9.8 | 43 | 0 | 0.33 |
| hour_pkt | 1 | 240 | DuckLake | 4.9 |  | 0 | 0 | 0.00 |
| hour_pkt | 1 | 240 | Hive (no catalog) | 596 | 38.6 | 241 | 1 | 3.68 |
| hour_pkt | 1 | 240 | Iceberg | 8.3 |  | 3 | 0 | 0.00 |
| hour_pkt | 1 | 240 | Hive + index file | 1,090 | 13.5 | 483 | 0 | 3.69 |
| 10min_pkt | 1 | 1,440 | DuckLake | 5.2 |  | 0 | 0 | 0.00 |
| 10min_pkt | 1 | 1,440 | Hive (no catalog) | 3,616 | 387 | 1,453 | 13 | 17.86 |
| 10min_pkt | 1 | 1,440 | Iceberg | 9.0 |  | 3 | 0 | 0.00 |
| 10min_pkt | 1 | 1,440 | Hive + index file | 6,460 | 27.6 | 2,883 | 0 | 17.88 |


### Client profile: ops


### q1_point_1h: One channel, one hour (a plot)

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| base | 2 | 20 | DuckLake | 45.3 | 23.5 | 3 | 0 | 0.30 |
| base | 2 | 20 | Hive (no catalog) | 23.9 | 11.6 | 5 | 1 | 0.33 |
| base | 2 | 20 | Iceberg | 23.6 | 8.3 | 7 | 0 | 0.33 |
| base | 2 | 20 | Hive + index file | 24.8 | 12.1 | 7 | 0 | 0.32 |


### q2_multi_1h: Five channels in five packets, one hour

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| base | 2 | 20 | DuckLake | 40.2 | 2.8 | 10 | 0 | 0.40 |
| base | 2 | 20 | Hive (no catalog) | 42.0 | 10.0 | 12 | 1 | 0.47 |
| base | 2 | 20 | Iceberg | 40.0 | 7.1 | 14 | 0 | 0.47 |
| base | 2 | 20 | Hive + index file | 50.0 | 10.1 | 18 | 0 | 0.46 |


### q3_rollup: One channel, hourly min/max/mean over 2 days

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| base | 2 | 20 | DuckLake | 33.3 | 2.9 | 6 | 0 | 0.37 |
| base | 2 | 20 | Hive (no catalog) | 36.9 | 10.8 | 7 | 1 | 0.39 |
| base | 2 | 20 | Iceberg | 35.5 | 6.8 | 10 | 0 | 0.40 |
| base | 2 | 20 | Hive + index file | 39.3 | 9.9 | 11 | 0 | 0.39 |


### q4_asof: Latest value of every channel at an instant (a display snapshot)

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| base | 2 | 20 | DuckLake | 260 | 2.5 | 100 | 0 | 5.38 |
| base | 2 | 20 | Hive (no catalog) | 271 | 9.7 | 102 | 1 | 5.50 |
| base | 2 | 20 | Iceberg | 256 | 6.7 | 104 | 0 | 5.50 |
| base | 2 | 20 | Hive + index file | 275 | 10.3 | 113 | 0 | 5.49 |


### q5_day_scan: Every channel for one day (scan throughput)

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| base | 2 | 20 | DuckLake | 275 | 2.9 | 105 | 0 | 5.39 |
| base | 2 | 20 | Hive (no catalog) | 283 | 10.4 | 107 | 1 | 5.50 |
| base | 2 | 20 | Iceberg | 278 | 7.6 | 109 | 0 | 5.50 |
| base | 2 | 20 | Hive + index file | 293 | 9.6 | 118 | 0 | 5.49 |


### q6_packet_week: One packet's 30 channels over 2 days

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| base | 2 | 20 | DuckLake | 65.8 | 2.9 | 24 | 0 | 1.19 |
| base | 2 | 20 | Hive (no catalog) | 78.4 | 10.0 | 26 | 1 | 1.22 |
| base | 2 | 20 | Iceberg | 73.6 | 7.8 | 28 | 0 | 1.22 |
| base | 2 | 20 | Hive + index file | 79.1 | 12.5 | 29 | 0 | 1.21 |


### q7_count_all: Row count of the whole table

| Variant | Days | Files | Layout | Wall ms | Planning ms | Requests | of which LIST | MB read |
|---|---|---|---|---|---|---|---|---|
| base | 2 | 20 | DuckLake | 4.4 |  | 0 | 0 | 0.00 |
| base | 2 | 20 | Hive (no catalog) | 56.2 | 9.0 | 21 | 1 | 0.33 |
| base | 2 | 20 | Iceberg | 7.8 |  | 3 | 0 | 0.00 |
| base | 2 | 20 | Hive + index file | 96.1 | 9.4 | 43 | 0 | 0.33 |


### Cost of connecting, before the first query

| Variant | Layout | Open ms | Requests |
|---|---|---|---|
| 10min_pkt | DuckLake | 107 | 0 |
| 10min_pkt | Hive (no catalog) | 56.2 | 0 |
| 10min_pkt | Hive, no path predicates | 54.4 | 0 |
| 10min_pkt | Iceberg | 124 | 0 |
| 10min_pkt | Hive + index file | 54.9 | 0 |
| base | DuckLake | 128 | 0 |
| base | Hive (no catalog) | 70.1 | 0 |
| base | Hive, no path predicates | 51.8 | 0 |
| base | Iceberg | 184 | 0 |
| base | Hive + index file | 69.3 | 0 |
| day | DuckLake | 110 | 0 |
| day | Hive (no catalog) | 67.8 | 0 |
| day | Hive, no path predicates | 51.3 | 0 |
| day | Iceberg | 134 | 0 |
| day | Hive + index file | 51.6 | 0 |
| day_pkt | DuckLake | 104 | 0 |
| day_pkt | Hive (no catalog) | 48.8 | 0 |
| day_pkt | Hive, no path predicates | 70.3 | 0 |
| day_pkt | Iceberg | 131 | 0 |
| day_pkt | Hive + index file | 51.9 | 0 |
| hour_pkt | DuckLake | 105 | 0 |
| hour_pkt | Hive (no catalog) | 52.4 | 0 |
| hour_pkt | Hive, no path predicates | 66.6 | 0 |
| hour_pkt | Iceberg | 134 | 0 |
| hour_pkt | Hive + index file | 51.1 | 0 |


### Cost of building each layout's metadata

| Variant | Layout | Files | Data GB | Metadata bytes | Build s |
|---|---|---|---|---|---|
| day | DuckLake | 1 | 0.017 | 4,206,592 | 0.3 |
| day | Hive (no catalog) | 1 | 0.017 | 0 | 0.0 |
| day | Iceberg | 1 | 0.017 | 11,663 | 0.2 |
| day | Hive + index file | 1 | 0.017 | 3,131 | 0.0 |
| day_pkt | DuckLake | 10 | 0.014 | 4,206,592 | 0.4 |
| day_pkt | Hive (no catalog) | 10 | 0.014 | 0 | 0.0 |
| day_pkt | Iceberg | 10 | 0.014 | 14,366 | 0.2 |
| day_pkt | Hive + index file | 10 | 0.014 | 3,613 | 0.0 |
| base | DuckLake | 20 | 0.027 | 4,206,592 | 0.5 |
| base | Hive (no catalog) | 20 | 0.027 | 0 | 0.0 |
| base | Iceberg | 20 | 0.027 | 17,416 | 1.0 |
| base | Hive + index file | 20 | 0.027 | 3,809 | 0.0 |
| hour_pkt | DuckLake | 240 | 0.019 | 4,206,592 | 1.9 |
| hour_pkt | Hive (no catalog) | 240 | 0.019 | 0 | 0.0 |
| hour_pkt | Iceberg | 240 | 0.019 | 77,463 | 1.8 |
| hour_pkt | Hive + index file | 240 | 0.019 | 6,591 | 0.0 |
| 10min_pkt | DuckLake | 1,440 | 0.026 | 4,468,736 | 11.0 |
| 10min_pkt | Hive (no catalog) | 1,440 | 0.026 | 0 | 0.0 |
| 10min_pkt | Iceberg | 1,440 | 0.026 | 406,696 | 9.6 |
| 10min_pkt | Hive + index file | 1,440 | 0.026 | 21,687 | 0.0 |


### Cost of re-cutting the data (repartitioning)

| Variant | Minutes per file | Files written | GB | Bytes per row | Seconds | M rows/s |
|---|---|---|---|---|---|---|
| day_pkt | 1440 | 10 | 0.014 | 1.24 | 1.2 | 9.40 |


## Maintenance: compaction with a reader running

What does it cost to compact small files back into large ones, and does a reader ever see a wrong or failed result meanwhile?

| Layout | Compaction s | Data files before | after | GB before | at peak | after cleanup | Reads ok | Reads WRONG | Reads FAILED | Reader p50 ms | Reader max ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| DuckLake | 2.1 | 240 | 1 | 0.023 | 0.056 | 0.037 | 7 | 0 | 0 | 258 | 385 |
| Hive (no catalog) | 2.8 | 240 | 10 | 0.019 |  | 0.016 | 16 | 0 | 1 | 120 | 295 |
| Iceberg | 7.5 | 240 | 250 | 0.019 | 0.093 | 0.093 | 48 | 0 | 0 | 79.7 | 257 |
| Hive + index file | 3.7 | 240 | 10 | 0.019 | 0.035 | 0.016 | 11 | 0 | 1 | 308 | 351 |


DuckLake: ducklake_merge_adjacent_files on this table only (files merge up to the target file size).


Hive (no catalog): rewrite with DuckDB, one file per day and packet. First reader error: HTTPException: HTTP Error: HTTP GET error reading 's3://s3-test-lakehouse/s3stress/lake/tmp-smoke-final-compact-hive/telemetry/date=2026-01-01/pkt=1/part-0006.parquet' (HTTP 404 Not Found) NoSuchKey: The specified key do


Iceberg: rewrite with PyIceberg overwrite, one commit per day and packet (PyIceberg has no native compaction; production Iceberg would use Spark or Trino rewrite_data_files).


Hive + index file: rewrite with DuckDB, one file per day and packet. First reader error: HTTPException: HTTP Error: ETag on reading file "s3://s3-test-lakehouse/s3stress/lake/tmp-smoke-final-compact-index/_index.parquet" changed after it was opened: the server rejected "831941f102bd46b9773ae95a6f18f8d8"


### Query cost before and after compaction

| Query | Layout | Phase | Wall ms | Requests | MB read |
|---|---|---|---|---|---|
| q1_point_1h | DuckLake | before | 26.2 | 3 | 0.06 |
| q1_point_1h | DuckLake | after | 167 | 13 | 1.25 |
| q1_point_1h | Hive (no catalog) | before | 112 | 27 | 0.45 |
| q1_point_1h | Hive (no catalog) | after | 21.2 | 5 | 0.37 |
| q1_point_1h | Iceberg | before | 35.4 | 7 | 0.16 |
| q1_point_1h | Iceberg | after | 52.1 | 16 | 3.35 |
| q1_point_1h | Hive + index file | before | 21.7 | 7 | 0.09 |
| q1_point_1h | Hive + index file | after | 27.8 | 8 | 0.37 |
| q4_asof | DuckLake | before | 56.0 | 20 | 0.26 |
| q4_asof | DuckLake | after | 280 | 36 | 4.29 |
| q4_asof | Hive (no catalog) | before | 607 | 251 | 3.93 |
| q4_asof | Hive (no catalog) | after | 264 | 102 | 7.74 |
| q4_asof | Iceberg | before | 68.3 | 24 | 0.48 |
| q4_asof | Iceberg | after | 213 | 62 | 36.70 |
| q4_asof | Hive + index file | before | 77.3 | 33 | 0.41 |
| q4_asof | Hive + index file | after | 296 | 114 | 7.74 |
| q5_day_scan | DuckLake | before | 1,084 | 480 | 6.35 |
| q5_day_scan | DuckLake | after | 647 | 106 | 15.10 |
| q5_day_scan | Hive (no catalog) | before | 1,101 | 481 | 9.71 |
| q5_day_scan | Hive (no catalog) | after | 273 | 106 | 7.74 |
| q5_day_scan | Iceberg | before | 1,101 | 484 | 9.79 |
| q5_day_scan | Iceberg | after | 225 | 62 | 36.70 |
| q5_day_scan | Hive + index file | before | 1,583 | 723 | 9.72 |
| q5_day_scan | Hive + index file | after | 316 | 118 | 7.75 |


## Maintenance: many small commits

Does adding one small file at a time get slower as commits pile up, and how much metadata is left behind?

| Layout | Commits | First ms | Last ms | Total s | Metadata bytes | Count query ms after | Requests |
|---|---|---|---|---|---|---|---|
| DuckLake | 20 | 31.9 | 28.1 | 0.6 | 6,303,744 | 29.8 | 0 |
| Hive (no catalog) | 20 | 3.8 | 3.1 | 0.1 | 357 | 57.9 | 22 |
| Iceberg | 20 | 69.5 | 77.0 | 1.5 | 395,322 | 10.2 | 3 |
| Hive + index file | 20 | 8.0 | 6.8 | 0.1 | 4,147 | 106 | 45 |

