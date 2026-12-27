"""Start a local Postgres (with pgvector) for development, no Docker needed.

Uses the bundled `pgserver` binaries, listens on 127.0.0.1:55432, creates the
`outrun` role/database, and applies schema.sql (idempotent).

The server is started with `pg_ctl`, so it keeps running after this script
exits. `pgserver.get_server()` is not used for that reason: it stops the
server when the Python process ends.

Usage:  python -m scripts.dev_db        (from backend/, after pip install pgserver)
"""
from __future__ import annotations

import pathlib
import subprocess

import pgserver

DATA_DIR = pathlib.Path("/tmp/outrun_pg")
PORT = 55432
BIN_DIR = pathlib.Path(pgserver.__file__).parent / "pginstall" / "bin"
ENV = {"PGPASSWORD": "outrun", "PATH": str(BIN_DIR)}


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run([str(BIN_DIR / args[0]), *args[1:]],
                          check=check, capture_output=True, env=ENV)


def psql(db: str, user: str, sql: str) -> None:
    run("psql", "-h", "127.0.0.1", "-p", str(PORT), "-U", user, "-d", db,
        "-v", "ON_ERROR_STOP=1", "-c", sql)


def main() -> None:
    if not (DATA_DIR / "PG_VERSION").exists():
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        run("initdb", "-D", str(DATA_DIR), "-U", "postgres", "--auth=trust")
        print(f"initialised cluster in {DATA_DIR}")

    ready = run("pg_isready", "-h", "127.0.0.1", "-p", str(PORT),
                check=False).returncode == 0
    if not ready:
        run("pg_ctl", "-D", str(DATA_DIR), "-l", "/tmp/pg.log",
            "-o", f"-p {PORT} -k /tmp -c listen_addresses=127.0.0.1", "start")
        print(f"postgres started on 127.0.0.1:{PORT}")

    for sql in (
        "CREATE ROLE outrun LOGIN SUPERUSER PASSWORD 'outrun'",
        "CREATE DATABASE outrun OWNER outrun",
    ):
        try:
            psql("postgres", "postgres", sql)
            print(f"applied: {' '.join(sql.split()[:3])}")
        except subprocess.CalledProcessError as exc:
            err = exc.stderr.decode(errors="ignore")
            if "already exists" not in err:
                raise
            print(f"skip: {err.strip().splitlines()[-1]}")

    schema = pathlib.Path(__file__).resolve().parents[1] / "schema.sql"
    applied = run("psql", "-h", "127.0.0.1", "-p", str(PORT), "-U", "outrun",
                  "-d", "outrun", "-q", "-f", str(schema), check=False)
    # The bundled pgserver build has no pgcrypto, and re-running schema.sql
    # repeats CREATE statements. Everything else must still succeed.
    benign = ("is not available", "already exists")
    errors = [line for line in applied.stderr.decode(errors="ignore").splitlines()
              if "ERROR" in line and not any(b in line for b in benign)]
    if errors:
        raise SystemExit("schema failed:\n" + "\n".join(errors))
    print(f"schema applied from {schema.name}")
    print(f"DATABASE_URL=postgresql+asyncpg://outrun:outrun@127.0.0.1:{PORT}/outrun")


if __name__ == "__main__":
    main()
