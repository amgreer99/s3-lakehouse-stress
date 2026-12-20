#!/usr/bin/env bash
# Record whole-machine and per-process metrics with Performance Co-Pilot while the plans run (RHEL 9).
# An independent record next to the harness's own sampling: the harness knows which step was running, PCP sees
# everything on the machine, including processes the harness did not start.
#
# NOT TESTED by the author of this repository (no RHEL host was available). Check each command on the VM first.
#
#   sudo dnf install -y pcp pcp-system-tools          # pcp-pmda-postgresql adds Postgres metrics (optional)
#   sudo systemctl enable --now pmcd
#   scripts/pcp_record.sh start results/pcp           # 1-second archive of the metrics below
#   ... run the plans ...
#   scripts/pcp_record.sh stop
#   pmrep -a results/pcp/s3stress -t 10 kernel.all.cpu.user kernel.all.cpu.sys mem.util.used    # replay
#   pcp -a results/pcp/s3stress pidstat                                                          # per process
#
# Line the archive up with a run through the timestamps in results/<run id>/run.log and records.parquet (all UTC).
set -euo pipefail
cmd="${1:-}"; dir="${2:-results/pcp}"
case "$cmd" in
  start)
    mkdir -p "$dir"
    cat > "$dir/pmlogger.conf" <<'CONF'
log mandatory on 1 sec {
    kernel.all.cpu
    kernel.all.load
    kernel.percpu.cpu.user
    kernel.percpu.cpu.sys
    mem.util
    swap.pagesin
    swap.pagesout
    disk.dev.read_bytes
    disk.dev.write_bytes
    disk.dev.avactive
    network.interface.in.bytes
    network.interface.out.bytes
    network.tcp.retranssegs
}
log mandatory on 5 sec {
    proc.psinfo.cmd
    proc.psinfo.utime
    proc.psinfo.stime
    proc.psinfo.rss
    proc.io.read_bytes
    proc.io.write_bytes
}
CONF
    nohup pmlogger -c "$dir/pmlogger.conf" "$dir/s3stress" > "$dir/pmlogger.out" 2>&1 &
    echo $! > "$dir/pmlogger.pid"
    echo "pmlogger started (pid $(cat "$dir/pmlogger.pid")), archive $dir/s3stress"
    ;;
  stop)
    kill "$(cat "$dir/pmlogger.pid")" && rm -f "$dir/pmlogger.pid" && echo "pmlogger stopped; archive in $dir"
    ;;
  *) echo "usage: $0 start|stop [archive dir]" >&2; exit 2 ;;
esac
