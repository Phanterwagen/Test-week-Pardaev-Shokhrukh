import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    # Каждый тест работает со своей пустой базой во временной папке,
    # поэтому тесты не трогают настоящий warehouse.db и не мешают друг другу.
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    # "with" запускает lifespan приложения — там создаётся таблица.
    with TestClient(app) as c:
        yield c


def create_mug(client):
    response = client.post("/products", json={"sku": "A-100", "name": "Кружка белая"})
    assert response.status_code == 201


def test_receive_increases_stock(client):
    create_mug(client)

    response = client.post("/products/A-100/receive", json={"qty": 5})

    assert response.status_code == 200
    assert response.json()["qty"] == 5


def test_ship_decreases_stock(client):
    create_mug(client)
    client.post("/products/A-100/receive", json={"qty": 5})

    response = client.post("/products/A-100/ship", json={"qty": 3})

    assert response.status_code == 200
    assert response.json()["qty"] == 2


def test_ship_more_than_stock_is_rejected(client):
    create_mug(client)
    client.post("/products/A-100/receive", json={"qty": 2})

    response = client.post("/products/A-100/ship", json={"qty": 5})

    assert response.status_code == 409
    assert "Недостаточно товара" in response.json()["detail"]
    # Остаток не изменился и не ушёл в минус
    products = client.get("/products").json()
    assert products == [{"sku": "A-100", "name": "Кружка белая", "qty": 2}]


def test_unknown_product_returns_404(client):
    response = client.post("/products/NOPE/receive", json={"qty": 1})

    assert response.status_code == 404


@pytest.mark.parametrize("bad_qty", [0, -3, 2.5, "5"])
def test_invalid_qty_returns_422(client, bad_qty):
    create_mug(client)

    response = client.post("/products/A-100/receive", json={"qty": bad_qty})

    assert response.status_code == 422
    assert response.json()["detail"] == "qty должно быть целым числом больше 0"


def test_duplicate_sku_is_rejected(client):
    create_mug(client)

    response = client.post("/products", json={"sku": "A-100", "name": "Другая кружка"})

    assert response.status_code == 409


def test_history_records_receive_and_ship(client):
    create_mug(client)
    client.post("/products/A-100/receive", json={"qty": 5})
    client.post("/products/A-100/ship", json={"qty": 3})
    # Неудачное списание (не хватает остатка) не должно попасть в историю
    client.post("/products/A-100/ship", json={"qty": 100})

    response = client.get("/products/A-100/history")

    assert response.status_code == 200
    history = response.json()
    assert [(m["kind"], m["qty"]) for m in history] == [("receive", 5), ("ship", 3)]
    assert all(m["created_at"] for m in history)


def test_history_of_unknown_product_returns_404(client):
    response = client.get("/products/NOPE/history")

    assert response.status_code == 404
