"""Static files only: no input is processed, and nothing outside public/ is reachable."""
import functools, logging
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class Handler(SimpleHTTPRequestHandler):
    timeout = 20
    server_version, sys_version = "paperhands", ""

    def end_headers(self):
        live = self.path.split("?")[0].startswith(("/records/", "/proofs/", "/settlements/"))
        self.send_header("Cache-Control", "public, max-age=86400" if live else "public, max-age=60")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                         "font-src https://fonts.gstatic.com; frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)

    def log_message(self, *a):
        pass


def serve(public, port, host="0.0.0.0"):
    srv = ThreadingHTTPServer((host, port), functools.partial(Handler, directory=str(public)))
    srv.daemon_threads = True
    logging.getLogger("paperhands").info("site on http://%s:%d", host, port)
    return srv
