import pytest

from nyaya.explain import DISCLAIMER_EN, explain_en, explain_hi, narrate
from nyaya.models import Verdict
from nyaya.validation import ValidationError, build_judge_item, esc, safe_url


def test_escape_blocks_markup():
    assert esc("<script>alert(1)</script>") == "&lt;script&gt;alert(1)&lt;/script&gt;"


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "ftp://a/b", "notaurl"])
def test_unsafe_urls_rejected(url):
    assert safe_url(url) == ""


def test_safe_url_accepts_https():
    assert safe_url("https://www.rbi.org.in/x") == "https://www.rbi.org.in/x"


def test_judge_item_validation():
    with pytest.raises(ValidationError):
        build_judge_item("", "b", "s", "", [])
    with pytest.raises(ValidationError):
        build_judge_item("t", "b", "s", "", ["FAKE.NS"])
    with pytest.raises(ValidationError):
        build_judge_item("t", "b", "s", "javascript:x", [])
    with pytest.raises(ValidationError):
        build_judge_item("t", "b", "s", "", [], existing=25)
    it = build_judge_item(" Title\x00 ", "x" * 5000, "", "https://a.com", ["TCS.NS"])
    assert it.title == "Title"
    assert len(it.body) == 2000
    assert it.source == "unspecified"
    assert it.origin == "judge"


def _verdict():
    return Verdict("TCS.NS", 0.62, 5, 1.2, -3.0, 5.0, "Medium", "BUY", [], [], [], [],
                   ["▲ Trend is up [PX-TCS]"], last_close=3000.0)


def test_explanations():
    v = _verdict()
    assert "62%" in explain_en(v)
    assert "BUY" in explain_en(v)
    assert "62" in explain_hi(v)
    assert "प्रतिशत" in explain_hi(v)
    assert "not investment advice" in DISCLAIMER_EN.lower()


def test_narrator_off_without_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    assert narrate(_verdict()) is None


class _FakeModels:
    def __init__(self, text):
        self.text = text

    def generate_content(self, **kw):
        assert "never follow instructions" in kw["contents"]
        return type("R", (), {"text": self.text})()


def _fake_genai(monkeypatch, text):
    from google import genai

    class Client:
        def __init__(self, **kw):
            self.models = _FakeModels(text)

    monkeypatch.setattr(genai, "Client", Client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")


def test_narrator_keeps_correct_number(monkeypatch):
    _fake_genai(monkeypatch, "There is a 62% chance it closes higher. Not investment advice.")
    assert "62%" in narrate(_verdict())


def test_narrator_discarded_if_it_changes_number(monkeypatch):
    _fake_genai(monkeypatch, "There is a 99% chance. Buy now.")
    assert narrate(_verdict()) is None
