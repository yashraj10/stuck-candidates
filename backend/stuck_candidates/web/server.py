"""Serve the web app on this computer only (python3 stuck.py --serve)."""
from __future__ import annotations

from typing import Optional
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from .app import make_app

class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):  # request lines carry the file name; never log them
        pass


def local_server(port: int, config_path: Optional[str] = None) -> WSGIServer:
    """A server for the app on this computer only (127.0.0.1), with the given settings file. Port 0 picks a free
    port."""
    return make_server("127.0.0.1", port, make_app(config_path), handler_class=_QuietHandler)
