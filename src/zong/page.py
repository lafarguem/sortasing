"""The phone's page (phone.html), whole: what it shares with the desktop app's window (shared/) is put in it, so that it
comes in one go."""

import re
from functools import lru_cache
from importlib import resources


@lru_cache
def page(shown: str = "") -> bytes:
    """`shown`: what the page is told of where it's shown, as attributes of its <body>."""
    files = resources.files("zong")
    html = files.joinpath("phone.html").read_text("utf-8")

    def shared(name: str) -> str:
        return files.joinpath("shared", name).read_text("utf-8")

    html = re.sub(r'<link rel="stylesheet" href="shared/([\w.]+)">', lambda m: f"<style>\n{shared(m[1])}</style>", html)
    html = re.sub(r'<script src="shared/([\w.]+)"></script>', lambda m: f"<script>\n{shared(m[1])}</script>", html)
    return html.replace("<body>", f"<body {shown}>" if shown else "<body>", 1).encode()
