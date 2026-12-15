from __future__ import annotations

import pytest

from support import launch_chrome

from webhands.browser import BrowserDriver, list_open_tabs
from webhands.errors import PolicyBlockedError, TabAmbiguousError, TabNotFoundError


def test_tab_selection_is_explicit_and_does_not_close_browser(tmp_path, site):
    editor_url = f"{site.app_url}/editor.html"
    with launch_chrome(tmp_path) as chrome:
        tab_a = chrome.open_tab(editor_url)
        tab_b = chrome.open_tab(editor_url)
        chrome.open_tab(f"{site.app_url}/admin.html")

        driver = BrowserDriver(chrome.cdp_url, [editor_url])
        driver.connect()
        try:
            tabs = driver.list_tabs()
            assert len(tabs) >= 3
            with pytest.raises(TabAmbiguousError):
                driver.attach(target_url=editor_url)
            driver.attach(tab_id=tab_a)
            assert driver.tab_id == tab_a
            with pytest.raises(TabNotFoundError):
                driver.attach(target_url=f"{site.app_url}/missing.html")
        finally:
            driver.disconnect()

        # disconnect() stops Playwright but must leave the user's browser running.
        assert len(list_open_tabs(chrome.cdp_url)) >= 3
        assert chrome.process.poll() is None
        assert tab_a != tab_b


def test_attach_rejects_tab_outside_allowed_prefixes(tmp_path, site):
    editor_url = f"{site.app_url}/editor.html"
    admin_url = f"{site.app_url}/admin.html"
    with launch_chrome(tmp_path) as chrome:
        chrome.open_tab(editor_url)
        driver = BrowserDriver(chrome.cdp_url, [admin_url])
        driver.connect()
        try:
            with pytest.raises(PolicyBlockedError):
                driver.attach(target_url=editor_url)
        finally:
            driver.disconnect()
