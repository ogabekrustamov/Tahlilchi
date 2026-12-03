"""Headless-browser fiscal check on a local page that loads the receipt like soliq.uz does."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from core import fiscal_browser
from core.fiscal import parse_total
from core.fiscal_compare import parse_portal_json

CHROMIUM = next((p for p in ("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome",) if Path(p).exists()), None)
DATA = (Path(__file__).parent / "fixtures/004_korzinka_banan/soliq_page_data.json").read_text()

# Empty shell + script that POSTs for the receipt, then renders it (like ofd.soliq.uz).
PAGE = """<!doctype html><html><body><div id="root"></div><img src="/slow.png"><script>
fetch('/api/payment', {method: 'POST', body: '{}'}).then(r => r.json()).then(j => {
  document.getElementById('root').innerHTML =
    '<div>QQS qiymati</div><div>948.96</div><div>Jami to\\'lov</div><div>' + j.data.cardTotal.toFixed(2) + '</div>';
});
</script></body></html>"""


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body: str, ctype: str) -> None:
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(PAGE, "text/html")

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._send(json.dumps(json.loads(DATA)[0]), "application/json")


@pytest.mark.skipif(not fiscal_browser.available(), reason="playwright not installed")
async def test_page_receipt_is_read(monkeypatch):
    if CHROMIUM:
        monkeypatch.setenv("CHROMIUM_PATH", CHROMIUM)
    monkeypatch.setattr(fiscal_browser, "API_MARKER", "/api/payment")
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        html, loaded = await fiscal_browser.render_page(f"http://127.0.0.1:{server.server_port}/check")
    except Exception as exc:  # browser not installed: `python -m playwright install chromium`
        if "Executable doesn't exist" in str(exc):
            pytest.skip("chromium not installed")
        raise
    finally:
        await fiscal_browser.close()
        server.shutdown()
    portal = parse_portal_json(loaded)
    assert portal is not None and portal.total == 8857 and portal.items[0].qty == 0.424
    assert parse_total(html) == 8857


def test_empty_shell_has_no_total():
    assert parse_total('<div id="root"></div>') is None
