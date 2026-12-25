"""The page's own script (phone.html), run by Node with a stand-in for the browser: that it starts, wherever it's
shown. (What it does with the server is tested from the server's side: test_phone.py.)"""

import json
import re
import shutil
import subprocess

import pytest

from zong.page import page

BROWSER = """
const anything = () => new Proxy(function () {}, {
  get: (_, name) => name === Symbol.toPrimitive ? () => "" : name === Symbol.iterator ? function* () {}
    : name === "then" ? undefined : name === "length" ? 0 : anything(),
  apply: () => anything(), construct: () => anything(), set: () => true, has: () => true });
const dataset = %s;
globalThis.document = new Proxy({}, { get: (_, name) => name === "body" ? { dataset, classList: anything() } : anything(), set: () => true });
globalThis.window = globalThis;
globalThis.location = { search: "%s", hash: "" };
Object.defineProperty(globalThis, "navigator", { value: anything() });
for (const name of ["localStorage", "indexedDB", "matchMedia", "devicePixelRatio", "getComputedStyle", "ResizeObserver",
                    "AudioContext", "MediaRecorder", "requestAnimationFrame", "cancelAnimationFrame"]) globalThis[name] = anything();
globalThis.addEventListener = () => {};
globalThis.setTimeout = globalThis.setInterval = () => 0;
globalThis.fetch = () => new Promise(() => {});
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
@pytest.mark.parametrize("shown, search", [("", "?key=k"), ("", ""), ('data-from="app"', "?key=k"), ('data-only="replay"', "?key=k")])
def test_the_pages_script_starts(shown, search, tmp_path):
    html = page(shown).decode()
    assert "shared/" not in "".join(re.findall(r"<(?:script|link)[^>]*>", html))  # it's all in it
    assert not shown or f"<body {shown}>" in html
    dataset = json.dumps(dict(re.findall(r'data-(\w+)="(\w+)"', shown)))
    (tmp_path / "page.js").write_text(BROWSER % (dataset, search) + "(() => {" + "".join(re.findall(r"<script>(.*?)</script>", html, re.S)) + "})();")
    ran = subprocess.run(["node", str(tmp_path / "page.js")], capture_output=True, text=True, timeout=20)
    assert ran.returncode == 0, ran.stderr
