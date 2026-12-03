"""Headless-browser fiscal check on a local page that renders its total with JavaScript."""

from pathlib import Path

import pytest

from core import fiscal_browser
from core.fiscal import parse_total

CHROMIUM = next((p for p in ("/opt/pw-browsers/chromium-1243/chrome-linux64/chrome",) if Path(p).exists()), None)

PAGE = """<!doctype html><html><body><div id="root"></div><script>
setTimeout(() => { document.getElementById('root').innerHTML =
  '<table><tr><td>QQS 12%</td><td>812,14</td></tr><tr><td>Jami to\\'lov:</td><td>7 580,00</td></tr></table>'; }, 300);
</script></body></html>"""


def test_empty_shell_has_no_total():
    assert parse_total('<div id="root"></div>') is None


@pytest.mark.skipif(not fiscal_browser.available(), reason="playwright not installed")
async def test_rendered_page_total(tmp_path, monkeypatch):
    if CHROMIUM:
        monkeypatch.setenv("CHROMIUM_PATH", CHROMIUM)
    page = tmp_path / "check.html"
    page.write_text(PAGE)
    try:
        html, _ = await fiscal_browser.render_page(page.as_uri())
    except Exception as exc:  # browser not installed: `playwright install chromium`
        if "Executable doesn't exist" in str(exc):
            pytest.skip("chromium not installed")
        raise
    finally:
        await fiscal_browser.close()
    assert parse_total(html) == 7580
