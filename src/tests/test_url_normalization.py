"""Tests for URL normalization and canonicalization."""
import pytest

from src.core.fetch import canonicalize_url, url_hash


class TestCanonicalizeUrl:
    def test_strips_utm_params(self):
        url = "https://example.com/article?utm_source=google&utm_medium=cpc&id=123"
        canonical = canonicalize_url(url)
        assert "utm_source" not in canonical
        assert "utm_medium" not in canonical
        assert "id=123" in canonical

    def test_strips_fragment(self):
        url = "https://example.com/page#section1"
        canonical = canonicalize_url(url)
        assert "#" not in canonical

    def test_strips_trailing_slash(self):
        url = "https://example.com/page/"
        canonical = canonicalize_url(url)
        assert canonical.endswith("/page")

    def test_root_path_preserved(self):
        url = "https://example.com/"
        canonical = canonicalize_url(url)
        assert canonical.endswith("/")

    def test_lowercase_scheme_host(self):
        url = "HTTPS://Example.COM/Page"
        canonical = canonicalize_url(url)
        assert canonical.startswith("https://example.com")

    def test_strips_fbclid(self):
        url = "https://example.com/article?fbclid=abc123&title=test"
        canonical = canonicalize_url(url)
        assert "fbclid" not in canonical
        assert "title=test" in canonical

    def test_strips_gclid(self):
        url = "https://example.com/page?gclid=xyz&page=1"
        canonical = canonicalize_url(url)
        assert "gclid" not in canonical
        assert "page=1" in canonical

    def test_preserves_meaningful_params(self):
        url = "https://example.com/search?q=decreto+123&page=2"
        canonical = canonicalize_url(url)
        assert "q=" in canonical
        assert "page=2" in canonical

    def test_empty_query_after_stripping(self):
        url = "https://example.com/page?utm_source=google"
        canonical = canonicalize_url(url)
        # Should not have trailing ?
        assert canonical == "https://example.com/page"

    def test_identical_urls_same_hash(self):
        url1 = "https://example.com/article?utm_source=x&id=1"
        url2 = "https://Example.COM/article?id=1&utm_medium=y"
        h1 = url_hash(canonicalize_url(url1))
        h2 = url_hash(canonicalize_url(url2))
        assert h1 == h2

    def test_different_urls_different_hash(self):
        h1 = url_hash(canonicalize_url("https://example.com/article1"))
        h2 = url_hash(canonicalize_url("https://example.com/article2"))
        assert h1 != h2
