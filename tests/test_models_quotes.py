"""Small contracts the rest of the desk relies on: enums behave like strings, quotes are verified."""
import json

from nyaya.court.quotes import quote_in_source, sentence_with, sentences
from nyaya.models import Action, Admission, Agent, FeedItem, Ruling


def test_enums_compare_and_hash_like_plain_strings():
    assert Admission.ADMITTED == "admitted"
    assert {"admitted": 1}[Admission.ADMITTED] == 1
    assert Action.BUY in {"BUY", "HOLD"}  # set membership uses the hash
    assert json.dumps({"a": Ruling.STRUCK}) == '{"a": "struck"}'
    assert f"{Agent.BULL}" == "Bull Counsel"


def test_new_item_starts_pending_with_zero_weight():
    item = FeedItem(id="X", title="t", body="b", source="s")
    assert item.verdict == Admission.PENDING
    assert item.weight == 0.0


def test_sentences_split_and_drop_fragments():
    assert sentences("Profit rose 10%. Ok. Shares up!\nNew line here") == [
        "Profit rose 10%.", "Shares up!", "New line here"]


def test_sentence_with_falls_back_to_first_sentence():
    sents = ["Alpha one.", "Beta two."]
    assert sentence_with(sents, "Beta") == "Beta two."
    assert sentence_with(sents, "missing") == "Alpha one."


def test_quote_check_ignores_case_and_unicode_tricks():
    assert quote_in_source("PROFIT ROSE", "Net profit rose 12% this quarter.")
    assert quote_in_source("profit\u200b rose", "Net profit rose 12%.")  # zero-width space is normalised away
    assert not quote_in_source("profit fell", "Net profit rose 12%.")
