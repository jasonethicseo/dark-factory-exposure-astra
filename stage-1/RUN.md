# Run Exposure

With Docker running, execute this command from the directory containing this file.

```sh
docker build -t exposure-s1 . && docker run --name exposure-s1 -e PORT=8080 -p 127.0.0.1:8080:8080 -v exposure-s1-data:/data exposure-s1
```

Check readiness from a second terminal with `curl http://127.0.0.1:8080/health`.
Use `POST /_test/reset` to provision the initial fleet and callers. The test
endpoints allow anyone who can reach the service to read and replace all data,
including tokens. Keep this server on a trusted, isolated network and protect
exports like credentials.

The service runs a single Python 3.13 process and uses only the standard library.
It reads `PORT` at startup and needs no network access to other services.
SQLite stores current records and completed requests under `/data`, using a
write-ahead log and full synchronization. `docker restart exposure-s1` keeps
that data. Use one service instance per data volume. Reset or import replaces
all saved state atomically. The export checksum detects accidental corruption
and does not authenticate the source.

Run the local tests from this directory with `python3.13 -B -m unittest`.
