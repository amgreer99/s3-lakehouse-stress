"""What the Postgres catalog server did during a step, read from its own statistics.

Only used when [catalog] ducklake_postgres is set. Works with a Postgres on any host, because it asks the server:

  WAL bytes          pg_current_wal_lsn(): everything the server was made to write (all databases)
  pg_stat_database   commits, rows inserted/updated/deleted, blocks read and hit, temp bytes (this database)
  pg_stat_statements calls, execution time, rows, WAL bytes, by statement (if the extension is installed:
                     shared_preload_libraries = 'pg_stat_statements' and CREATE EXTENSION pg_stat_statements)

snapshot() returns counters; delta() subtracts two snapshots. Missing pieces are left out, never guessed.
"""
import duckdb

from . import duck

_DB = """SELECT xact_commit, tup_inserted, tup_updated, tup_deleted, tup_returned, blks_read, blks_hit, temp_bytes,
                (pg_current_wal_lsn() - '0/0')::BIGINT, pg_database_size(current_database())
         FROM pg_stat_database WHERE datname = current_database()"""
_DB_COLS = ("pg_commits", "pg_rows_inserted", "pg_rows_updated", "pg_rows_deleted", "pg_rows_read", "pg_blocks_read",
            "pg_blocks_hit", "pg_temp_bytes", "pg_wal_bytes", "pg_database_bytes")
_STMT = """SELECT coalesce(sum(calls), 0)::BIGINT, coalesce(sum(total_exec_time), 0)::DOUBLE PRECISION,
                  coalesce(sum(rows), 0)::BIGINT FROM pg_stat_statements
           WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())"""
_STMT_COLS = ("pg_statements", "pg_exec_ms", "pg_statement_rows")
_ABSOLUTE = {"pg_database_bytes"}


class PgStats:
    def __init__(self, cfg):
        self.dsn = cfg.ducklake_postgres
        self.con = None
        self.statements = True

    def _query(self, sql):
        if self.con is None:
            self.con = duckdb.connect()
            duck.load_extension(self.con, "postgres")
            self.con.execute(f"ATTACH 'postgres:{self.dsn}' AS pg (READ_ONLY)")
        return self.con.execute(f"SELECT * FROM postgres_query('pg', $q$ {sql} $q$)").fetchall()

    def snapshot(self):
        """Counters now, or {} when there is no Postgres catalog or it cannot be asked."""
        if not self.dsn:
            return {}
        out = {}
        try:
            out.update(zip(_DB_COLS, self._query(_DB)[0]))
        except Exception:
            return {}
        if self.statements:
            try:
                out.update(zip(_STMT_COLS, self._query(_STMT)[0]))
            except Exception:
                self.statements = False       # extension not installed: say nothing rather than zero
        return {k: (float(v) if k == "pg_exec_ms" else int(v)) for k, v in out.items() if v is not None}

    @staticmethod
    def delta(a, b):
        return {k: (b[k] if k in _ABSOLUTE else b[k] - a[k]) for k in b if k in a}

    def close(self):
        if self.con is not None:
            self.con.close()
            self.con = None
