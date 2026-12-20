"""Threaded transport. Only state transitions and response snapshots serialize."""

import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from service import dispatch, error
from store import Store, encode


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    timeout = 30

    def log_request(self, *args):
        pass

    def read_body(self):
        lengths = self.headers.get_all("Content-Length", [])
        transfers = self.headers.get_all("Transfer-Encoding", [])
        if transfers:
            if lengths or len(transfers) != 1 or transfers[0].lower() != "chunked":
                raise ValueError
            chunks = bytearray()
            while True:
                line = self.rfile.readline(65537)
                size = line.split(b";", 1)[0].strip()
                if not line.endswith(b"\r\n") or not re.fullmatch(b"[0-9a-fA-F]+", size):
                    raise ValueError
                n = int(size, 16)
                if not n:
                    while True:
                        trailer = self.rfile.readline(65537)
                        if trailer == b"\r\n":
                            return bytes(chunks)
                        if not trailer.endswith(b"\r\n"):
                            raise ValueError
                chunks.extend(self.rfile.read(n))
                if self.rfile.read(2) != b"\r\n":
                    raise ValueError
        if not lengths:
            return b""
        if len(lengths) != 1 or not re.fullmatch("[0-9]+", lengths[0]):
            raise ValueError
        length = int(lengths[0])
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError
        return body

    def handle_request(self):
        try:
            raw = self.read_body()
        except (ValueError, OverflowError):
            self.close_connection = True
            raw = b""
        content_type = "application/json"
        try:
            if self.command == "GET" and self.path.partition("?")[0] == "/dashboard":
                data = Path(__file__).with_name("dashboard.html").read_bytes()
                status, content_type = 200, "text/html; charset=utf-8"
            else:
                with self.server.lock:
                    status, result = dispatch(self.server.store, self.command, self.path, self.headers, raw)
                    data = b"" if status == 204 else encode(result)
        except Exception as exc:
            print("Request failed:", type(exc).__name__, flush=True)
            status, result = error("internal_error", 500)
            data = encode(result)
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if data:
            self.wfile.write(data)

    do_GET = do_POST = handle_request


class Server(ThreadingHTTPServer):
    request_queue_size = 128

    def __init__(self, address, store):
        self.store = store
        self.lock = threading.Lock()
        super().__init__(address, Handler)


if __name__ == "__main__":
    db = Store(os.getenv("EXPOSURE_DB", "exposure.db"))
    with Server(("", int(os.getenv("PORT", "8080"))), db) as server:
        server.serve_forever()
