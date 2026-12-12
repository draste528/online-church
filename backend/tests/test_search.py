"""Advanced search (report 7/3): words, filters, sorting, paging, empty result and hostile input."""
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.db import get_db, init_db, make_engine
from backend.app.main import app
from backend.app.models import Item

pytestmark = pytest.mark.filterwarnings("ignore:Dialect sqlite")
URL = "/api/v1/search"


def item(title, description, category, price, day, stock=5):
    return Item(
        item_id=uuid.uuid4(), title=title, description=description, category=category, price=price,
        stock_quantity=stock, is_available=stock > 0, created_at=datetime(2026, 11, day, 12, tzinfo=timezone.utc),
    )


@pytest.fixture(autouse=True)
def database():
    engine = make_engine("sqlite://")
    init_db(engine, seed=False)
    with Session(engine) as session:
        session.add_all([
            item("Свеча восковая", "Натуральный воск для домашней молитвы", "candle", 1.5, 1),
            item("Свеча алтарная большая", "Длительное горение, чистый воск", "candle", 6, 10),
            item("Икона Спасителя", "Освящённая икона на дереве, подарок к празднику", "icon", 25, 20),
            item("Лампада", "Масляная лампада; свеча не нужна", "candle", 9, 25, stock=0),
        ])
        session.commit()

    def override_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    yield
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


@pytest.fixture()
def client():
    return TestClient(app)


def titles(res):
    return [hit["title"] for hit in res.json()["items"]]


def test_all_words_must_match_and_case_is_ignored(client):
    res = client.get(URL, params={"q": "СВЕЧА воск"})
    assert res.status_code == 200
    assert set(titles(res)) == {"Свеча восковая", "Свеча алтарная большая"}
    assert res.json()["total"] == 2


def test_word_in_the_description_is_found(client):
    assert titles(client.get(URL, params={"q": "празднику"})) == ["Икона Спасителя"]


def test_title_matches_rank_first_by_relevance(client):
    # "свеча" is in the titles of two items and only in the description of the lamp
    assert titles(client.get(URL, params={"q": "свеча"}))[-1] == "Лампада"


def test_nothing_found_is_200_with_an_empty_list(client):
    body = client.get(URL, params={"q": "несуществующее"}).json()
    assert body == {"total": 0, "page": 1, "size": 12, "items": []}


def test_filters_category_price_stock(client):
    assert titles(client.get(URL, params={"q": "свеча", "category": "icon"})) == []
    assert set(titles(client.get(URL, params={"q": "свеча", "min_price": 2}))) == {"Свеча алтарная большая", "Лампада"}
    assert "Лампада" not in titles(client.get(URL, params={"q": "свеча", "in_stock": True}))


def test_date_filter_is_inclusive_for_both_days(client):
    res = client.get(URL, params={"q": "свеча", "date_from": "2026-11-10", "date_to": "2026-11-10"})
    assert titles(res) == ["Свеча алтарная большая"]


@pytest.mark.parametrize(
    ("sort", "expected_first"),
    [("price_asc", "Свеча восковая"), ("price_desc", "Лампада"), ("title", "Лампада"), ("newest", "Лампада")],
)
def test_sorting(client, sort, expected_first):
    assert titles(client.get(URL, params={"q": "свеча", "sort": sort}))[0] == expected_first


def test_paging(client):
    first = client.get(URL, params={"q": "свеча", "size": 2, "page": 1, "sort": "title"}).json()
    second = client.get(URL, params={"q": "свеча", "size": 2, "page": 2, "sort": "title"}).json()
    assert first["total"] == second["total"] == 3
    assert len(first["items"]) == 2 and len(second["items"]) == 1
    assert not {h["item_id"] for h in first["items"]} & {h["item_id"] for h in second["items"]}


@pytest.mark.parametrize(
    "params",
    [
        {},  # q is required
        {"q": ""},
        {"q": "   "},
        {"q": "x" * 101},
        {"q": "свеча", "size": 51},
        {"q": "свеча", "size": 0},
        {"q": "свеча", "page": 0},
        {"q": "свеча", "min_price": -1},
        {"q": "свеча", "min_price": 5, "max_price": 1},
        {"q": "свеча", "date_from": "2026-12-01", "date_to": "2026-11-01"},
        {"q": "свеча", "sort": "random"},
        {"q": "свеча", "date_from": "not-a-date"},
    ],
)
def test_bad_parameters_are_422(client, params):
    assert client.get(URL, params=params).status_code == 422


HOSTILE = ["'", '"', "--", "<script>alert(1)</script>", "'; DROP TABLE items; --", "%", "_", "\\", "свеча%"]


@pytest.mark.parametrize("hostile", HOSTILE)
def test_special_characters_do_not_break_the_search(client, hostile):
    res = client.get(URL, params={"q": hostile})
    assert res.status_code == 200
    assert client.get(URL, params={"q": "свеча"}).json()["total"] == 3  # the table is intact


def test_percent_is_not_a_wildcard(client):
    assert client.get(URL, params={"q": "%"}).json()["total"] == 0


def test_snippet_is_plain_text_and_short(client):
    hit = client.get(URL, params={"q": "воск"}).json()["items"][0]
    assert "<" not in hit["snippet"] and len(hit["snippet"]) <= 170
