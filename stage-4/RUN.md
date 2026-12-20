# Run Exposure Stage 4

With Docker running, execute this command from the directory containing this file.

```sh
docker build -t exposure-s4 . && docker run --name exposure-s4 -e PORT=8080 -p 127.0.0.1:8080:8080 -v exposure-s4-data:/data exposure-s4
```

Check readiness from a second terminal with `curl http://127.0.0.1:8080/health`.
Use `POST /_test/reset` to provision the fleet and callers or send an export
from Stage 1, 2, 3 or 4 to `POST /_test/import`. Open [the dashboard](http://127.0.0.1:8080/dashboard)
and enter the ops token to see the fleet and filter exposures. The test
endpoints allow anyone who can reach the service to read and replace all data,
including tokens. Keep this server on a trusted, isolated network and protect
exports like credentials.

The service runs a single Python 3.13 process and uses only the standard library.
It reads `PORT` at startup and needs no network access to other services.
SQLite stores current records and completed requests under `/data`, using a
write-ahead log and full synchronization. `docker restart exposure-s4` keeps
that data. Use one service instance per data volume. Reset or import replaces
all saved state atomically. The export checksum detects accidental corruption
and does not authenticate the source.

For an end-of-day view, add `?as_of=7` (for day 7) to `/summary`,
`/exposures` or a deployment URL. An import from Stage 1 or 2 starts history
on the source fleet's last accepted day. Stage 3 imports also retain their
earlier history. In all three cases the import day is the lower bound for
scan dates and `known`. Stage 4 transfers preserve those limits and all
previously completed responses.

For `/exposures` and `/summary`, add `&known=9` to the example above to see
day 7 using only reports received by day 9. Without `known`, the service
includes all corrections received to date.

Run the local tests from this directory with `python3.13 -B -m unittest`.
