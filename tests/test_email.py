from pathlib import Path

from quote_desk.catalog import Catalog
from quote_desk.sources.email import item_lines, parse_email

RFQS = Path(__file__).resolve().parent.parent / "rfqs"


def test_bulleted_email():
    email = parse_email((RFQS / "rfq_01_email.txt").read_text())
    assert len(email.messages) == 1
    assert email.newest.headers["subject"] == "RFQ - bearings, belts, bolts"
    assert item_lines(email.newest.body) == [
        "20 ea 6204-2RS bearings",
        "10 A42 v-belts",
        "RL159429 x 3",
        '1/2-13 x 2" grade 8 hex bolts, 2 boxes',
        "Same grease cartridges as last order, 2 cases",
    ]


def test_unbulleted_list_after_colon_stops_at_sign_off():
    email = parse_email((RFQS / "rfq_06_messy.txt").read_text())
    lines = item_lines(email.newest.body)
    assert lines[0].startswith("bolts 3/8")
    assert lines[-1] == "o-rings 214 buna"
    assert len(lines) == 6


def test_forwarded_chain_is_split_newest_first():
    email = parse_email((RFQS / "rfq_05_forwarded_chain.txt").read_text())
    senders = [m.sender for m in email.messages]
    assert senders == [
        "Nina Patel <npatel@lakeshorefoods.example>",
        "Rick Dawson <rdawson@lakeshorefoods.example>",
        "Nina Patel <npatel@lakeshorefoods.example>",
    ]
    assert item_lines(email.newest.body) == []
    assert len(item_lines(email.oldest.body)) == 3


def test_customer_from_signature_or_domain():
    catalog = Catalog()
    assert catalog.find_customer("Luis <lortega@mesafab.example>", "").customer_id == "C1003"
    assert catalog.find_customer("dispatch@granitepeakmining.example", "").customer_id == "C1008"
    assert catalog.find_customer("x@unknown.example", "Purchasing, Lakeshore Foods").customer_id == "C1009"
    assert catalog.find_customer("x@unknown.example", "hello") is None
