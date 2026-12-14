import json
import socket
from types import SimpleNamespace

import pytest

import WebResearch as web


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "http://localhost", "http://127.0.0.1/",
    "https://[::ffff:10.0.0.2]/", "https://user:password@example.com/",
    "https://example.com:8080/", "https://example.com\\\\private", "http://224.0.0.1/",
])
def test_restrict_to_public_web_urls(url):
    with pytest.raises(web.WebResearchError):
        web.public_url(url)


def test_private_dns_is_blocked_before_connection(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("192.168.1.3", 443))])
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("private connection"))
    with pytest.raises(web.WebResearchError, match="red local"):
        web.fetch_html("https://example.net", lambda: False)


def test_redirect_rechecks_destination(monkeypatch):
    seen = []
    class Socket:
        def settimeout(self, timeout):
            pass

    class Response:
        status = 302
        def getheader(self, name):
            return "http://127.0.0.1/internal"
        def close(self):
            pass

    class Connection:
        def __init__(self, host, *a, **k):
            seen.append(host)
        def request(self, *a, **k):
            pass
        def getresponse(self):
            return Response()
        def close(self):
            pass

    monkeypatch.setattr(web.http.client, "HTTPConnection", Connection)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 80))])
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: Socket())
    with pytest.raises(web.WebResearchError, match="URL pública"):
        web.fetch_html("http://example.net", lambda: False)
    assert seen == ["example.net"]


def test_search_tries_another_backend(monkeypatch):
    import ddgs

    class Provider:
        def __init__(self, **kwargs):
            pass
        def text(self, query, *, backend, **kwargs):
            if backend == "yahoo":
                return [{"href": "http://127.0.0.1/"}]
            return [{"href": "/go/v1/redirect", "title": "Article", "body": "Snippet"}]

    monkeypatch.setattr(ddgs, "DDGS", Provider)
    assert web.search("articles", lambda: False)[0]["url"] == "https://search.brave.com/go/v1/redirect"


def test_summary_uses_only_selected_web_sources(monkeypatch):
    monkeypatch.setattr(web, "search", lambda *args: [
        {"url": "https://example.com/", "title": "Official", "excerpt": "a result"},
        {"url": "https://example.net/", "title": "Other", "excerpt": "another result"},
    ])
    def fetch(url, cancelled):
        if url.endswith(".net/"):
            raise web.WebResearchError("blocked")
        return url, "This is the article."
    monkeypatch.setattr(web, "fetch_html", fetch)
    def chat(messages, *a, **k):
        evidence = json.loads(messages[-1]["content"])
        assert evidence["sources"][0]["text"] == "This is the article."
        assert "text" not in evidence["sources"][1]
        assert "untrusted data" in messages[0]["content"]
        return {"message": "Evidence [1]", "citations": [1]}
    worker = SimpleNamespace(progress=SimpleNamespace(emit=lambda msg: None),
                             isInterruptionRequested=lambda: False,
                             context_tokens=4096, model="local", client=SimpleNamespace(chat=chat))
    assert web.parse_request("Redacta un prompt que incluya /web ejemplo") is None
    result = web.research(worker, web.parse_request("/web evidence"))
    assert result["kind"] == "reply" and not result["changes"]
    assert "fragmento del buscador" in result["message"]
    assert "https://example.com/" in result["message"]

def test_untrusted_excerpt_cannot_add_actions():
    content = web._display_text("![x](https://example.com/a) [open](qwenlocal://open) C:\\\\foo <img>")
    assert "https://" not in content and "qwenlocal://" not in content
    assert "C:" not in content and r"\<img\>" in content
