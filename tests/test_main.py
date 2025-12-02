
import pytest
from screenshot_suite_v2 import capture_and_store, crawl_and_screenshot

def test_capture_localpage(monkeypatch):
    # monkeypatch the playwright and selenium functions to avoid real network calls
    monkeypatch.setattr('screenshot_suite_v2.screenshot_playwright', lambda url, full_page=True, wait=1.0: b'fakepng')
    img = capture_and_store('http://example.com', method='playwright')
    assert img == b'fakepng'

def test_crawl(monkeypatch):
    monkeypatch.setattr('screenshot_suite_v2.screenshot_autoscroll', lambda url, wait=1.0: b'fakepng')
    # monkeypatch requests.get to return a small html with one internal link
    class DummyResp:
        text = '<a href="/page2">p2</a>'
    import requests
    monkeypatch.setattr(requests, 'get', lambda u, timeout=8: DummyResp())
    m = crawl_and_screenshot('http://example.com', max_pages=2, method='autoscroll')
    assert 'start_url' in m and 'map' in m
