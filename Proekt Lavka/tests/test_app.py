import json
from pathlib import Path

import pytest
import pyotp

from app import create_app


@pytest.fixture()
def client(tmp_path: Path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.sqlite3"), "PICKUP_MINUTES": 20, "TOTP_SECRET": "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"})
    with app.test_client() as test_client:
        yield test_client


def create_sample_order(client):
    response = client.post(
        "/api/orders",
        data=json.dumps({"customer_name": "Иван", "items": [{"product_id": 1, "quantity": 2}]}),
        content_type="application/json",
    )
    assert response.status_code == 201
    return response.get_json()


def login_staff_for_test(client):
    with client.session_transaction() as session:
        session["staff_authenticated"] = True


def test_menu_is_available(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Класически сандвич" in response.get_data(as_text=True)
    assert "Сок портокал" in response.get_data(as_text=True)
    assert "€" in response.get_data(as_text=True)


def test_mobile_web_app_assets_are_available(client):
    manifest = client.get("/static/manifest.webmanifest")
    worker = client.get("/service-worker.js")
    assert manifest.status_code == 200
    assert '"short_name": "Лавка"' in manifest.get_data(as_text=True)
    assert worker.status_code == 200
    assert "lavka-static-v1" in worker.get_data(as_text=True)


def test_order_contains_number_code_and_pickup_time(client):
    order = create_sample_order(client)
    assert order["order_number"].startswith("LV-")
    assert len(order["pickup_code"]) == 6
    assert order["items"][0]["quantity"] == 2
    assert order["total"] == 5.62


def test_staff_can_verify_pickup_code_once(client):
    order = create_sample_order(client)
    login_staff_for_test(client)
    wrong = client.post(f"/api/staff/orders/{order['order_number']}/pickup", json={"pickup_code": "000000"})
    assert wrong.status_code == 403
    correct = client.post(f"/api/staff/orders/{order['order_number']}/pickup", json={"pickup_code": order["pickup_code"]})
    assert correct.status_code == 200
    repeated = client.post(f"/api/staff/orders/{order['order_number']}/pickup", json={"pickup_code": order["pickup_code"]})
    assert repeated.status_code == 400


def test_empty_order_is_rejected(client):
    response = client.post("/api/orders", json={"customer_name": "Иван", "items": []})
    assert response.status_code == 400


def test_staff_panel_requires_login(client):
    response = client.get("/staff")
    assert response.status_code == 200
    assert "Вход в панела" in response.get_data(as_text=True)
    protected = client.get("/api/staff/orders")
    assert protected.status_code == 401


def test_google_authenticator_code_logs_staff_in(client):
    page = client.get("/staff")
    assert page.status_code == 200
    assert "Google Authenticator" in page.get_data(as_text=True)
    wrong = client.post("/api/staff/login/verify", json={"code": "000000"})
    assert wrong.status_code == 403
    code = pyotp.TOTP("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP").now()
    correct = client.post("/api/staff/login/verify", json={"code": code})
    assert correct.status_code == 200
    assert client.get("/api/staff/orders").status_code == 200
