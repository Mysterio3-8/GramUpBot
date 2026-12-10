from app.services import faq


def test_match_earn():
    item = faq.match("как заработать тут?")
    assert item and item.id == "earn"


def test_match_not_credited():
    item = faq.match("мне не пришла награда за подписку")
    assert item and item.id == "not_credited"


def test_match_seven_days():
    item = faq.match("можно отписаться раньше 7 дней?")
    assert item and item.id in {"seven_days", "check_fails"}


def test_match_unknown():
    assert faq.match("привет, как дела") is None


def test_by_id():
    assert faq.by_id("topup") is not None
    assert faq.by_id("nope") is None
