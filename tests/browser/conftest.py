"""Browser fixtures: the generated site, served locally, opened in Chromium.

TTP_SITE_SOURCE   source tree to test (default: this one). Point it at a clean
                  checkout of main to reproduce the behaviour before a fix.
TTP_BROWSER       playwright channel, e.g. `msedge` (default: bundled Chromium)
TTP_DEVICE        playwright device name, e.g. `Pixel 7`, `iPhone 13`
"""
import os
from pathlib import Path

import pytest

from . import site_harness as H


@pytest.fixture(scope="session")
def pw():
    api = pytest.importorskip("playwright.sync_api")
    with api.sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(pw):
    try:
        b = pw.chromium.launch(channel=os.environ.get("TTP_BROWSER") or None,
                               executable_path=os.environ.get("TTP_CHROMIUM") or None,
                               args=["--autoplay-policy=no-user-gesture-required"])
    except Exception as exc:  # pragma: no cover - browser not installed
        pytest.skip(f"chromium unavailable: {exc}")
    yield b
    b.close()


@pytest.fixture(scope="session")
def base(tmp_path_factory):
    source = Path(os.environ.get("TTP_SITE_SOURCE") or H.ROOT)
    site = H.build_site(tmp_path_factory.mktemp("site"), source)
    with H.serve(site) as url:
        yield url


@pytest.fixture
def ctx(browser, base, pw):
    device = os.environ.get("TTP_DEVICE")
    opts = dict(pw.devices[device]) if device else {}
    opts.pop("default_browser_type", None)
    c = H.new_context(browser, base, **opts)
    yield c
    c.close()


@pytest.fixture
def page(ctx):
    p = ctx.new_page()
    p.set_default_timeout(8000)
    p.js_errors = []
    p.on("pageerror", lambda e: p.js_errors.append(str(e)))
    return p
