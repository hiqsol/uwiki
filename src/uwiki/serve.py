"""Serves the built HTML with http.server, rebuilding on change and reloading the page."""

import os
import signal
import sys
import threading
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlsplit

from .watch import Watcher, Watchers

FILES = "/__uwiki/files/"
BUILD = "/__uwiki/build"


class Handler(SimpleHTTPRequestHandler):
    """Output folder files, the id of the last good build and vault attachments the build links."""

    def __init__(self, *args, server_state, **kwargs):
        self.state = server_state
        super().__init__(*args, **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == BUILD:
            return self.text(self.state.build.build_id)
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/" + quote(os.path.basename(self.state.page)))
            self.end_headers()
            return
        return super().do_GET()

    def translate_path(self, path):
        path = urlsplit(path).path
        if path.startswith(FILES):
            return self.state.attachment(unquote(path[len(FILES) :])) or ""
        return super().translate_path(path)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def text(self, text):
        body = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def interrupt(signum, frame):
    """Stops on SIGTERM as on Ctrl+C, so the temporary output goes away."""
    raise KeyboardInterrupt


class Server:
    """Watches as `uwiki watch` does and serves the output folder, by default on localhost only."""

    def __init__(self, build, host="127.0.0.1", port=8000, open=False, quiet=False, out=None, options=None):
        self.build = build
        self.page = build.outputs["html"]
        self.outdir = os.path.dirname(os.path.abspath(self.page))
        self.open = open
        self.out = out or sys.stdout
        self.watchers = Watchers([Watcher(build, quiet=quiet, out=self.out, options=options)])
        handler = partial(Handler, server_state=self, directory=self.outdir)
        self.httpd = ThreadingHTTPServer((host, port), handler)
        self.httpd.daemon_threads = True
        host, self.port = self.httpd.server_address[:2]
        self.url = f"http://{host}:{self.port}/" + quote(os.path.basename(self.page))

    def attachment(self, rel):
        """File served at rel under FILES: one the last build references, None for others."""
        files = self.build.files
        return files.served(rel) if files is not None else None

    def run(self):
        signal.signal(signal.SIGTERM, interrupt)
        self.build.scan()  # wrong paths fail here, before serving
        thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        thread.start()
        print(f"serving {self.url}", file=self.out, flush=True)
        try:
            self.watchers.run(first=self.opened)
        finally:
            self.httpd.shutdown()
            self.httpd.server_close()

    def opened(self):
        if self.open:
            webbrowser.open(self.url)
