"""Single-use R60j artifact service, reachable through local Tailscale Serve."""

import argparse
from functools import partial
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile
from time import monotonic


INPUTS = frozenset(("R60j-OriginalExport.zip", "OriginalFixtureGameAssembly.a"))
RESULTS = "R60j-private-results.tar.gz"
MAX_RESULT_BYTES = 200 * 1024 * 1024


class Transfer(BaseHTTPRequestHandler):
    def __init__(self, *args, inputs, inbox, token, deadline, **kwargs):
        self.inputs = inputs
        self.inbox = inbox
        self.token = token
        self.deadline = deadline
        super().__init__(*args, **kwargs)

    def setup(self):
        self.request.settimeout(20)
        super().setup()

    def log_message(self, *args):
        pass

    def allowed(self):
        return (monotonic() < self.deadline
                and hmac.compare_digest(self.headers.get("Authorization", "").encode("utf-8"), self.token))

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        name = self.path.removeprefix("/")
        if name not in INPUTS:
            return self.send_error(404)
        with (self.inputs / name).open("rb") as source:
            size = os.fstat(source.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            shutil.copyfileobj(source, self.wfile, length=1024 * 1024)

    def do_PUT(self):
        if not self.allowed():
            return self.send_error(403)
        if self.path != "/" + RESULTS:
            return self.send_error(404)
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0]):
            return self.send_error(411)
        remaining = int(lengths[0])
        if not 0 < remaining <= MAX_RESULT_BYTES:
            return self.send_error(413)

        result = self.inbox / RESULTS
        if result.exists():
            return self.send_error(409)
        with NamedTemporaryFile(dir=self.inbox) as upload:
            while remaining:
                data = self.rfile.read(min(remaining, 1024 * 1024))
                if not data:
                    return self.send_error(400)
                upload.write(data)
                remaining -= len(data)
            upload.flush()
            try:
                result.hardlink_to(upload.name)
            except FileExistsError:
                return self.send_error(409)
        self.send_response(201)
        self.send_header("Content-Length", "0")
        self.end_headers()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inputs", "inbox", "token"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--ttl", type=int, default=2700, help="Seconds before credentials expire")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    os.umask(0o077)
    token = args.token.read_bytes().strip()
    if not re.fullmatch(rb"[a-f0-9]{64}", token) or not 1 <= args.ttl <= 2700:
        raise SystemExit("Invalid relay token or expiry")
    if not all((args.inputs / name).is_file() for name in INPUTS) or not args.inbox.is_dir():
        raise SystemExit("Relay input files or result directory missing")
    service = partial(Transfer, inputs=args.inputs, inbox=args.inbox, token=b"Bearer " + token,
                      deadline=monotonic() + args.ttl)
    with ThreadingHTTPServer(("127.0.0.1", args.port), service) as server:
        server.serve_forever()
