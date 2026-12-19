import hashlib
import io
import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal

os.environ.setdefault("JWT_SECRET_KEY", "local-test-secret-key-that-is-at-least-32-chars")

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from stockflow.database import Base, get_db
from stockflow.main import app
from stockflow.models import AppSettings, AuthSession, Category, Product, Supplier, User
from stockflow.security import create_access_token, hash_password


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with testing_session() as db:
        admin = User(
            email="admin@example.com",
            full_name="Admin",
            password_hash=hash_password("safe-password"),
            role="ADMIN_TOTAL",
            status="APROBADA",
        )
        regular_user = User(
            email="user@example.com",
            full_name="Usuario",
            password_hash=hash_password("safe-password"),
            role="EMPLEADO",
            status="APROBADA",
        )
        category = Category(name="Accesorios")
        supplier = Supplier(name="Proveedor Uno")
        db.add_all([admin, regular_user, category, supplier])
        db.flush()
        admin_session_id = "admin-test-session"
        regular_session_id = "regular-test-session"
        now = datetime.now(UTC)
        db.add_all(
            [
                AuthSession(
                    id=admin_session_id,
                    user_id=admin.id,
                    last_activity_at=now,
                ),
                AuthSession(
                    id=regular_session_id,
                    user_id=regular_user.id,
                    last_activity_at=now,
                ),
            ]
        )
        product = Product(
            code="P-100",
            name="Mouse",
            category_id=category.id,
            supplier_id=supplier.id,
            quantity=8,
            minimum_stock=2,
            unit_cost=10,
            sale_price=20,
        )
        db.add(product)
        db.commit()
        token = create_access_token(admin, admin_session_id)
        regular_token = create_access_token(regular_user, regular_session_id)
        ids = {
            "product": product.id,
            "supplier": supplier.id,
            "category": category.id,
            "regular_user": regular_user.id,
        }

    def override_get_db():
        with testing_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        test_client.headers.update({"Authorization": f"Bearer {token}"})
        test_client.test_ids = ids
        test_client.test_session = testing_session
        test_client.regular_headers = {"Authorization": f"Bearer {regular_token}"}
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_authenticated_session_expires_after_five_minutes_of_inactivity(client):
    with client.test_session() as db:
        auth_session = db.get(AuthSession, "admin-test-session")
        auth_session.last_activity_at = datetime.now(UTC) - timedelta(minutes=5, seconds=1)
        db.commit()

    expired = client.get("/auth/me")
    assert expired.status_code == 401
    with client.test_session() as db:
        assert db.get(AuthSession, "admin-test-session") is None


def test_heartbeat_renews_token_and_logout_revokes_session(client):
    renewed = client.post("/auth/heartbeat")
    assert renewed.status_code == 200
    token = renewed.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/auth/me", headers=headers).status_code == 200

    logout = client.post("/auth/logout", headers=headers)
    assert logout.status_code == 204
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_authenticated_session_is_valid_before_five_minutes_inactivity(client):
    with client.test_session() as db:
        auth_session = db.get(AuthSession, "admin-test-session")
        auth_session.last_activity_at = datetime.now(UTC) - timedelta(minutes=4, seconds=59)
        db.commit()

    assert client.get("/auth/me").status_code == 200


def test_login_creates_a_tracked_session(client):
    response = client.post(
        "/auth/login",
        json={"email": "admin@example.com", "password": "safe-password"},
    )
    assert response.status_code == 200
    token = response.json()["access_token"]
    user_id = response.json()["user"]["id"]

    assert client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    ).status_code == 200
    with client.test_session() as db:
        sessions = db.scalars(
            select(AuthSession).where(AuthSession.user_id == user_id)
        ).all()
        assert len(sessions) == 2


def test_order_does_not_change_stock(client):
    product_id = client.test_ids["product"]
    response = client.post(
        "/orders",
        json={"items": [{"product_id": product_id, "quantity": 20}]},
    )
    assert response.status_code == 201
    assert response.json()["availability"][0]["sufficient"] is False
    products = client.get("/products").json()
    assert products[0]["quantity"] == 8


def test_sale_is_idempotent_and_decrements_stock_once(client):
    product_id = client.test_ids["product"]
    headers = {"Idempotency-Key": "sale-attempt-1"}
    payload = {"items": [{"product_id": product_id, "quantity": 3}]}
    first = client.post("/sales", json=payload, headers=headers)
    retry = client.post("/sales", json=payload, headers=headers)
    assert first.status_code == retry.status_code == 201
    assert first.json()["id"] == retry.json()["id"]
    assert client.get("/products").json()[0]["quantity"] == 5


def test_sale_rejects_insufficient_stock_without_partial_change(client):
    product_id = client.test_ids["product"]
    response = client.post(
        "/sales",
        json={"items": [{"product_id": product_id, "quantity": 9}]},
        headers={"Idempotency-Key": "insufficient-sale"},
    )
    assert response.status_code == 409
    assert client.get("/products").json()[0]["quantity"] == 8


def test_product_category_and_description_are_returned_in_catalog(client):
    created = client.post(
        "/products",
        json={
            "code": "P-DESC",
            "name": "Audífonos",
            "description": "Audífonos cómodos para escuchar música durante el día.",
            "category_id": client.test_ids["category"],
            "quantity": 3,
            "unit_cost": 12,
            "sale_price": 24,
        },
    )
    assert created.status_code == 201

    product = next(
        item for item in client.get("/products").json() if item["id"] == created.json()["id"]
    )
    assert product["category"] == "Accesorios"
    assert product["description"] == "Audífonos cómodos para escuchar música durante el día."


def test_user_can_update_and_reload_own_profile(client):
    updated = client.patch("/auth/me", json={"full_name": "Nombre actualizado"})
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Nombre actualizado"
    assert updated.json()["profile_image_available"] is False

    reloaded = client.get("/auth/me")
    assert reloaded.status_code == 200
    assert reloaded.json()["full_name"] == "Nombre actualizado"

    other_user = client.get("/auth/me", headers=client.regular_headers)
    assert other_user.status_code == 200
    assert other_user.json()["full_name"] == "Usuario"
    assert client.patch("/auth/me", json={"full_name": "  "}).status_code == 422


def test_profile_image_persists_in_database_and_is_private_to_authenticated_user(client):
    image = io.BytesIO()
    Image.new("RGB", (24, 24), color="blue").save(image, format="PNG")

    uploaded = client.post(
        "/auth/me/image",
        content=image.getvalue(),
        headers={"Content-Type": "image/png"},
    )
    assert uploaded.status_code == 200
    assert uploaded.json()["profile_image_available"] is True

    profile = client.get("/auth/me")
    assert profile.status_code == 200
    assert profile.json()["profile_image_available"] is True
    saved_image = client.get("/auth/me/image")
    assert saved_image.status_code == 200
    assert saved_image.headers["content-type"] == "image/webp"
    assert Image.open(io.BytesIO(saved_image.content)).format == "WEBP"
    with client.test_session() as db:
        user = db.scalar(select(User).where(User.email == "admin@example.com"))
        first_image = user.profile_image_data
        assert first_image == saved_image.content
        assert user.profile_image_filename is None

    replacement = io.BytesIO()
    Image.new("RGB", (32, 32), color="red").save(replacement, format="PNG")
    replaced = client.post(
        "/auth/me/image",
        content=replacement.getvalue(),
        headers={"Content-Type": "image/png"},
    )
    assert replaced.status_code == 200
    with client.test_session() as db:
        user = db.scalar(select(User).where(User.email == "admin@example.com"))
        assert user.profile_image_data != first_image
        assert user.profile_image_filename is None

    other_user_image = client.get("/auth/me/image", headers=client.regular_headers)
    assert other_user_image.status_code == 404
    invalid_image = client.post(
        "/auth/me/image",
        content=b"not an image",
        headers={"Content-Type": "image/png"},
    )
    assert invalid_image.status_code == 422


def test_profile_image_directory_uses_configured_location(tmp_path, monkeypatch):
    from stockflow import main as main_module

    monkeypatch.setattr(main_module.settings, "profile_image_dir", str(tmp_path))

    assert main_module.profile_image_directory() == tmp_path


def test_sale_and_purchase_accept_multiple_distinct_products(client):
    first_product = client.test_ids["product"]
    second_product = client.post(
        "/products",
        json={
            "code": "P-200",
            "name": "Teclado",
            "quantity": 5,
            "unit_cost": 15,
            "sale_price": 30,
        },
    )
    assert second_product.status_code == 201
    second_product_id = second_product.json()["id"]

    sale = client.post(
        "/sales",
        json={
            "items": [
                {"product_id": first_product, "quantity": 2},
                {"product_id": second_product_id, "quantity": 3},
            ]
        },
        headers={"Idempotency-Key": "multi-product-sale"},
    )
    assert sale.status_code == 201
    sale_detail = client.get(f"/sales/{sale.json()['id']}")
    assert sale_detail.status_code == 200
    assert len(sale_detail.json()["items"]) == 2
    sales = client.get("/sales").json()
    assert len(sales) == 1
    assert sales[0]["id"] == sale.json()["id"]
    assert len(sales[0]["items"]) == 2
    quantities = {item["id"]: item["quantity"] for item in client.get("/products").json()}
    assert quantities[first_product] == 6
    assert quantities[second_product_id] == 2

    purchase = client.post(
        "/purchases",
        json={
            "supplier_id": client.test_ids["supplier"],
            "items": [
                {"product_id": first_product, "quantity": 4, "unit_cost": 9},
                {"product_id": second_product_id, "quantity": 2, "unit_cost": 14},
            ],
        },
    )
    assert purchase.status_code == 201
    detail = client.get(f"/purchases/{purchase.json()['id']}")
    assert detail.status_code == 200
    assert len(detail.json()["items"]) == 2


def test_admin_can_retire_products_with_stock_and_preserves_history(client):
    product_id = client.test_ids["product"]
    purchase = client.post(
        "/purchases",
        json={"items": [{"product_id": product_id, "quantity": 3, "unit_cost": 8}]},
    )
    purchase_item_id = client.get(f"/purchases/{purchase.json()['id']}").json()["items"][0]["id"]
    sale = client.post(
        "/sales",
        json={"items": [{"product_id": product_id, "quantity": 2}]},
        headers={"Idempotency-Key": "sale-before-retirement"},
    )
    assert sale.status_code == 201

    retired = client.delete(f"/products/{product_id}")
    assert retired.status_code == 204
    product = next(item for item in client.get("/products").json() if item["id"] == product_id)
    assert product["active"] is False
    assert product["quantity"] == 0
    assert client.get(f"/sales/{sale.json()['id']}").json()["items"][0]["product"] == "Mouse"
    retirement_movement = next(
        movement
        for movement in client.get("/inventory/movements").json()
        if movement["reason"] == "Retiro del inventario por eliminación del producto"
    )
    assert retirement_movement["type"] == "SALIDA"
    assert retirement_movement["quantity"] == -6
    receipt = client.post(
        f"/purchases/{purchase.json()['id']}/receive",
        json={"items": [{"item_id": purchase_item_id, "quantity": 3}]},
        headers={"Idempotency-Key": "receipt-after-retirement"},
    )
    assert receipt.status_code == 409

    response = client.post(
        "/products",
        json={"code": "P-EMPTY", "name": "Producto sin stock"},
    )
    assert response.status_code == 201
    empty_product_id = response.json()["id"]
    archived = client.delete(f"/products/{empty_product_id}")
    assert archived.status_code == 204
    inactive_products = client.get("/products", params={"active": False}).json()
    assert any(
        item["id"] == empty_product_id and item["active"] is False
        for item in inactive_products
    )
    assert client.delete(
        f"/products/{empty_product_id}", headers=client.regular_headers
    ).status_code == 403


def test_admin_can_activate_and_deactivate_employee_accounts(client):
    employee_id = client.test_ids["regular_user"]
    suspended = client.patch(f"/users/{employee_id}/status", params={"active": False})
    assert suspended.status_code == 200
    assert suspended.json()["active"] is False
    assert (
        client.post(
            "/auth/login",
            json={"email": "user@example.com", "password": "safe-password"},
        ).status_code
        == 403
    )
    restored = client.patch(f"/users/{employee_id}/status", params={"active": True})
    assert restored.status_code == 200
    assert restored.json()["active"] is True


def test_invoice_details_include_sale_and_purchase_line_items(client):
    product_id = client.test_ids["product"]
    sale = client.post(
        "/sales",
        json={"items": [{"product_id": product_id, "quantity": 2}]},
        headers={"Idempotency-Key": "invoice-sale"},
    )
    assert sale.status_code == 201
    sale_detail = client.get(f"/sales/{sale.json()['id']}")
    assert sale_detail.status_code == 200
    assert sale_detail.json()["customer"] == "Venta mostrador"
    assert sale_detail.json()["items"] == [
        {
            "product": "Mouse",
            "code": "P-100",
            "quantity": 2,
            "unit_price": "20.00",
            "subtotal": "40.00",
        }
    ]
    sales = client.get("/sales")
    assert sales.status_code == 200
    assert sales.json()[0]["items"] == sale_detail.json()["items"]

    purchase = client.post(
        "/purchases",
        json={
            "supplier_id": client.test_ids["supplier"],
            "invoice_number": "PROV-2026-01",
            "items": [{"product_id": product_id, "quantity": 3, "unit_cost": 8}],
        },
    )
    assert purchase.status_code == 201
    listed_purchase = client.get("/purchases")
    assert listed_purchase.status_code == 200
    assert listed_purchase.json()[0]["supplier"] == "Proveedor Uno"
    purchase_detail = client.get(f"/purchases/{purchase.json()['id']}")
    assert purchase_detail.status_code == 200
    assert purchase_detail.json()["supplier"] == "Proveedor Uno"
    assert purchase_detail.json()["invoice_number"] == "PROV-2026-01"
    assert purchase_detail.json()["total"] == "24.00"
    assert purchase_detail.json()["items"][0]["product"] == "Mouse"
    assert purchase_detail.json()["items"][0]["unit_cost"] == "8.00"


def test_purchase_can_be_created_without_a_supplier(client):
    purchase = client.post(
        "/purchases",
        json={"items": [{"product_id": client.test_ids["product"], "quantity": 2, "unit_cost": 8}]},
    )
    assert purchase.status_code == 201
    assert purchase.json()["supplier_id"] is None

    listed = next(
        item for item in client.get("/purchases").json() if item["id"] == purchase.json()["id"]
    )
    assert listed["supplier"] == "Sin proveedor"

    detail = client.get(f"/purchases/{purchase.json()['id']}")
    assert detail.status_code == 200
    assert detail.json()["supplier"] == "Sin proveedor"


def test_purchase_can_create_multiple_new_products_and_add_stock_on_receipt(client):
    retired = client.delete(f"/products/{client.test_ids['product']}")
    assert retired.status_code == 204
    assert client.get("/products", params={"active": True}).json() == []

    purchase = client.post(
        "/purchases",
        json={
            "supplier_id": client.test_ids["supplier"],
            "invoice_number": "NEW-PRODUCTS-1",
            "items": [
                {
                    "new_product": {
                        "code": "NEW-001",
                        "name": "Audífonos",
                        "category_id": client.test_ids["category"],
                        "sale_price": 25,
                    },
                    "quantity": 3,
                    "unit_cost": 12,
                },
                {
                    "new_product": {
                        "code": "NEW-002",
                        "name": "Base para portátil",
                        "sale_price": 50,
                    },
                    "quantity": 2,
                    "unit_cost": 20,
                },
            ],
        },
    )
    assert purchase.status_code == 201
    detail = client.get(f"/purchases/{purchase.json()['id']}").json()
    assert [item["product"] for item in detail["items"]] == [
        "Audífonos",
        "Base para portátil",
    ]

    products = {
        product["code"]: product
        for product in client.get("/products", params={"active": True}).json()
    }
    assert products["NEW-001"]["quantity"] == 0
    assert products["NEW-002"]["quantity"] == 0
    assert products["NEW-001"]["category"] == "Accesorios"
    assert products["NEW-002"]["category"] is None

    receipt = client.post(
        f"/purchases/{purchase.json()['id']}/receive",
        json={
            "items": [
                {"item_id": item["id"], "quantity": item["pending_quantity"]}
                for item in detail["items"]
            ]
        },
        headers={"Idempotency-Key": "new-products-receipt"},
    )
    assert receipt.status_code == 200
    assert receipt.json()["status"] == "RECIBIDA"

    products = {
        product["code"]: product
        for product in client.get("/products", params={"active": True}).json()
    }
    assert products["NEW-001"]["quantity"] == 3
    assert products["NEW-001"]["unit_cost"] == "12.00"
    assert products["NEW-002"]["quantity"] == 2
    assert products["NEW-002"]["unit_cost"] == "20.00"


def test_weight_product_purchase_in_pounds_and_sale_with_vat(client):
    purchase = client.post(
        "/purchases",
        json={
            "supplier_id": client.test_ids["supplier"],
            "invoice_number": "WEIGHT-001",
            "items": [
                {
                    "new_product": {
                        "code": "WEIGHT-001",
                        "name": "Arroz",
                        "category_name": "Granos",
                        "unit_type": "PESO",
                        "sale_price": 10000,
                        "sale_price_per_kg": 10000,
                        "sale_price_per_lb": 4500,
                        "vat_rate": 19,
                    },
                    "quantity": 10,
                    "unit": "LB",
                    "unit_cost": 3000,
                }
            ],
        },
    )
    assert purchase.status_code == 201
    assert purchase.json()["total"] == "30000.00"
    purchase_detail = client.get(f"/purchases/{purchase.json()['id']}").json()
    item = purchase_detail["items"][0]
    assert item["unit"] == "LB"
    assert item["quantity"] == 10

    receipt = client.post(
        f"/purchases/{purchase.json()['id']}/receive",
        json={"items": [{"item_id": item["id"], "quantity": 10}]},
        headers={"Idempotency-Key": "weight-receipt"},
    )
    assert receipt.status_code == 200
    product = next(
        product
        for product in client.get("/products").json()
        if product["code"] == "WEIGHT-001"
    )
    assert product["unit_type"] == "PESO"
    assert product["category"] == "Granos"
    assert Decimal(str(product["quantity"])) == Decimal("4.535924")
    weight_product_id = product["id"]

    sale = client.post(
        "/sales",
        json={"items": [{"product_id": product["id"], "quantity": 1, "unit": "LB"}]},
        headers={"Idempotency-Key": "weight-sale"},
    )
    assert sale.status_code == 201
    assert sale.json()["subtotal"] == "4500.00"
    assert sale.json()["tax_total"] == "855.00"
    assert sale.json()["total"] == "5355.00"
    sale_detail = client.get(f"/sales/{sale.json()['id']}").json()
    assert sale_detail["items"][0]["unit"] == "LB"
    assert sale_detail["items"][0]["tax_rate"] == "19.00"
    assert sale_detail["items"][0]["tax_amount"] == "855.00"

    remaining = next(
        product
        for product in client.get("/products").json()
        if product["id"] == weight_product_id
    )
    assert Decimal(str(remaining["quantity"])) == Decimal("4.082332")
    cancelled = client.post(f"/sales/{sale.json()['id']}/cancel")
    assert cancelled.status_code == 200
    restored = next(
        product
        for product in client.get("/products").json()
        if product["id"] == weight_product_id
    )
    assert Decimal(str(restored["quantity"])) == Decimal("4.535924")


def test_weight_sale_in_kilos_and_unit_products_reject_fractional_quantities(client):
    created = client.post(
        "/products",
        json={
            "code": "WEIGHT-002",
            "name": "Frijol",
            "quantity": 2,
            "unit_type": "PESO",
            "sale_price": 8000,
            "sale_price_per_kg": 8000,
            "sale_price_per_lb": 3600,
        },
    )
    assert created.status_code == 201
    sale = client.post(
        "/sales",
        json={"items": [{"product_id": created.json()["id"], "quantity": 0.5, "unit": "KG"}]},
        headers={"Idempotency-Key": "weight-kg-sale"},
    )
    assert sale.status_code == 201
    assert sale.json()["subtotal"] == "4000.00"
    weighted_product = next(
        product
        for product in client.get("/products").json()
        if product["id"] == created.json()["id"]
    )
    assert weighted_product["quantity"] == 1.5
    fractional_unit_sale = client.post(
        "/sales",
        json={
            "items": [
                {"product_id": client.test_ids["product"], "quantity": 1.5, "unit": "UNIDAD"}
            ]
        },
        headers={"Idempotency-Key": "fractional-unit-sale"},
    )
    assert fractional_unit_sale.status_code == 422


def test_employee_cannot_create_products_from_a_purchase(client):
    response = client.post(
        "/purchases",
        json={
            "items": [
                {
                    "new_product": {
                        "code": "EMPLOYEE-NEW",
                        "name": "Producto no autorizado",
                        "sale_price": 10,
                    },
                    "quantity": 1,
                    "unit_cost": 5,
                }
            ]
        },
        headers=client.regular_headers,
    )
    assert response.status_code == 403
    assert not any(
        product["code"] == "EMPLOYEE-NEW"
        for product in client.get("/products").json()
    )


def test_sale_invoice_detail_returns_not_found_for_unknown_sale(client):
    assert client.get("/sales/999").status_code == 404


def test_purchase_receipt_retry_does_not_duplicate_inventory(client):
    product_id = client.test_ids["product"]
    purchase = client.post(
        "/purchases",
        json={
            "supplier_id": client.test_ids["supplier"],
            "items": [{"product_id": product_id, "quantity": 4, "unit_cost": 8}],
        },
    )
    assert purchase.status_code == 201
    purchase_id = purchase.json()["id"]
    detail = client.get(f"/purchases/{purchase_id}").json()
    body = {"items": [{"item_id": detail["items"][0]["id"], "quantity": 4}]}
    headers = {"Idempotency-Key": "receipt-attempt-1"}
    first = client.post(f"/purchases/{purchase_id}/receive", json=body, headers=headers)
    retry = client.post(f"/purchases/{purchase_id}/receive", json=body, headers=headers)
    assert first.status_code == retry.status_code == 200
    assert client.get("/products").json()[0]["quantity"] == 12
    movement_response = client.get("/inventory/movements").json()
    purchase_movements = [
        m for m in movement_response if m["reason"] == f"Recepción de compra #{purchase_id}"
    ]
    assert len(purchase_movements) == 1


def test_purchase_receipt_idempotency_key_cannot_be_reused_for_another_purchase(client):
    product_id = client.test_ids["product"]
    purchases = []
    for invoice in ("RECEIPT-ONE", "RECEIPT-TWO"):
        response = client.post(
            "/purchases",
            json={
                "supplier_id": client.test_ids["supplier"],
                "invoice_number": invoice,
                "items": [{"product_id": product_id, "quantity": 1, "unit_cost": 8}],
            },
        )
        assert response.status_code == 201
        purchases.append(response.json()["id"])

    first_detail = client.get(f"/purchases/{purchases[0]}").json()
    receipt_key = "shared-receipt-attempt"
    first_receipt = client.post(
        f"/purchases/{purchases[0]}/receive",
        json={"items": [{"item_id": first_detail["items"][0]["id"], "quantity": 1}]},
        headers={"Idempotency-Key": receipt_key},
    )
    assert first_receipt.status_code == 200

    second_detail = client.get(f"/purchases/{purchases[1]}").json()
    second_receipt = client.post(
        f"/purchases/{purchases[1]}/receive",
        json={"items": [{"item_id": second_detail["items"][0]["id"], "quantity": 1}]},
        headers={"Idempotency-Key": receipt_key},
    )
    assert second_receipt.status_code == 409
    assert client.get("/products").json()[0]["quantity"] == 9


def test_cancel_sale_creates_compensating_movement(client):
    product_id = client.test_ids["product"]
    sale = client.post(
        "/sales",
        json={"items": [{"product_id": product_id, "quantity": 2}]},
        headers={"Idempotency-Key": "sale-to-cancel"},
    )
    sale_id = sale.json()["id"]
    canceled = client.post(f"/sales/{sale_id}/cancel")
    assert canceled.status_code == 200
    assert canceled.json()["status"] == "CANCELADA"
    assert client.get("/products").json()[0]["quantity"] == 8
    movements = client.get("/inventory/movements").json()
    assert any(m["reason"] == f"Reversión de venta #{sale_id}" for m in movements)
    assert client.post(f"/sales/{sale_id}/cancel").status_code == 409


def test_registration_cannot_grant_admin_access(client):
    registration = client.post(
        "/auth/register",
        json={
            "email": "new-user@example.com",
            "full_name": "Nuevo Usuario",
            "password": "valid-password-123",
            "role": "ADMIN_TOTAL",
        },
    )
    assert registration.status_code == 201
    assert registration.json()["role"] == "EMPLEADO"
    assert registration.json()["status"] == "PENDIENTE"
    login = client.post(
        "/auth/login",
        json={"email": "new-user@example.com", "password": "valid-password-123"},
    )
    assert login.status_code == 403


def test_admin_can_approve_only_supported_roles(client):
    registration = client.post(
        "/auth/register",
        json={
            "email": "employee@example.com",
            "full_name": "Nuevo Empleado",
            "password": "valid-password-123",
        },
    )
    user_id = registration.json()["id"]

    invalid_role = client.post(
        f"/auth/requests/{user_id}/approve", json={"role": "USUARIO"}
    )
    assert invalid_role.status_code == 422

    approved = client.post(
        f"/auth/requests/{user_id}/approve", json={"role": "EMPLEADO"}
    )
    assert approved.status_code == 200
    assert approved.json()["role"] == "EMPLEADO"


def test_product_images_are_validated_stored_in_database_and_admin_only(client):
    image = io.BytesIO()
    Image.new("RGB", (32, 24), color="blue").save(image, format="PNG")

    upload = client.post(
        f"/products/{client.test_ids['product']}/image",
        content=image.getvalue(),
        headers={"Content-Type": "image/png"},
    )
    assert upload.status_code == 201
    assert upload.json()["image_available"] is True
    assert client.get("/products").json()[0]["image_available"] is True
    with client.test_session() as db:
        product = db.get(Product, client.test_ids["product"])
        assert product.image_data is not None
        assert product.image_filename is None

    downloaded = client.get(f"/products/{client.test_ids['product']}/image")
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"] == "image/webp"
    assert downloaded.content[:4] == b"RIFF"

    invalid = client.post(
        f"/products/{client.test_ids['product']}/image",
        content=b"not an image",
        headers={"Content-Type": "image/png"},
    )
    assert invalid.status_code == 422

    denied = client.post(
        f"/products/{client.test_ids['product']}/image",
        content=image.getvalue(),
        headers={"Content-Type": "image/png", **client.regular_headers},
    )
    assert denied.status_code == 403


def test_product_image_upload_enforces_size_limit(client):
    response = client.post(
        f"/products/{client.test_ids['product']}/image",
        content=b"x" * (5 * 1024 * 1024 + 1),
        headers={"Content-Type": "image/png"},
    )
    assert response.status_code == 413


def test_registration_returns_conflict_only_when_email_exists(client):
    payload = {
        "email": "new-user@example.com",
        "full_name": "Nuevo Usuario",
        "password": "valid-password-123",
    }

    registration = client.post("/auth/register", json=payload)
    duplicate = client.post("/auth/register", json=payload)

    assert registration.status_code == 201
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "El correo ya está registrado"


def test_registration_does_not_misreport_other_integrity_errors_as_duplicate(client):
    with client.test_session() as db:
        db.execute(
            text(
                "CREATE TRIGGER reject_registration BEFORE INSERT ON users "
                "BEGIN SELECT RAISE(ABORT, 'simulated database constraint failure'); END"
            )
        )
        db.commit()

    response = client.post(
        "/auth/register",
        json={
            "email": "new-user@example.com",
            "full_name": "Nuevo Usuario",
            "password": "valid-password-123",
        },
    )

    assert response.status_code == 500
    assert response.json()["detail"] != "El correo ya está registrado"


def test_admin_can_save_and_read_company_profile_and_preferences(client):
    profile = {
        "company_name": "Tienda Central",
        "tax_id": "900123456-7",
        "phone": "+57 300 555 0101",
        "email": "contacto@example.com",
        "address": "Calle 10 # 20-30",
        "low_stock_threshold": 6,
        "notification_email": None,
        "notify_low_stock": False,
        "notify_pending_users": False,
    }
    saved = client.put("/settings", json=profile)
    assert saved.status_code == 200
    assert saved.json()["company_name"] == "Tienda Central"
    assert saved.json()["low_stock_threshold"] == 6
    assert "smtp_password" not in saved.json()
    assert "jwt_secret_key" not in saved.json()
    assert client.get("/settings").json()["tax_id"] == "900123456-7"


def test_settings_are_admin_only(client):
    response = client.get("/settings", headers={"Authorization": ""})
    assert response.status_code == 401


def test_regular_user_cannot_manage_catalog_or_inventory(client):
    headers = client.regular_headers
    product = {
        "code": "P-200",
        "name": "Teclado",
        "category_id": client.test_ids["category"],
        "supplier_id": client.test_ids["supplier"],
        "quantity": 3,
        "minimum_stock": 1,
        "unit_cost": 10,
        "sale_price": 20,
    }

    assert client.get("/products", headers=headers).status_code == 200
    assert client.post("/products", json=product, headers=headers).status_code == 403
    assert (
        client.put(
            f"/products/{client.test_ids['product']}", json=product, headers=headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/inventory/movements",
            json={
                "product_id": client.test_ids["product"],
                "movement_type": "ENTRADA",
                "quantity": 5,
                "reason": "Ajuste autorizado",
            },
            headers=headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/categories",
            json={"name": "Nueva categoría", "active": True},
            headers=headers,
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/categories/{client.test_ids['category']}",
            json={"name": "Renombrada", "active": True},
            headers=headers,
        ).status_code
        == 403
    )


def test_regular_user_cannot_manage_suppliers_or_edit_customers(client):
    headers = client.regular_headers

    assert client.get("/suppliers", headers=headers).status_code == 200
    assert (
        client.post(
            "/suppliers",
            json={"name": "Proveedor Dos"},
            headers=headers,
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/suppliers/{client.test_ids['supplier']}",
            json={"name": "Proveedor modificado"},
            headers=headers,
        ).status_code
        == 403
    )

    customer = client.post(
        "/customers",
        json={"name": "Cliente nuevo"},
        headers=headers,
    )
    assert customer.status_code == 201
    assert (
        client.put(
            f"/customers/{customer.json()['id']}",
            json={"name": "Cliente modificado"},
            headers=headers,
        ).status_code
        == 403
    )


def test_inactive_customers_and_suppliers_can_be_filtered(client):
    supplier_id = client.test_ids["supplier"]
    customer = client.post("/customers", json={"name": "Cliente para retirar"})
    assert customer.status_code == 201
    customer_id = customer.json()["id"]

    inactive_supplier = client.put(
        f"/suppliers/{supplier_id}",
        json={"name": "Proveedor Uno", "active": False},
    )
    inactive_customer = client.put(
        f"/customers/{customer_id}",
        json={"name": "Cliente para retirar", "active": False},
    )
    assert inactive_supplier.status_code == inactive_customer.status_code == 200

    assert client.get("/suppliers", params={"active": True}).json() == []
    assert [item["id"] for item in client.get("/suppliers", params={"active": False}).json()] == [
        supplier_id
    ]
    assert [item["id"] for item in client.get("/customers", params={"active": True}).json()] == []
    assert [item["id"] for item in client.get("/customers", params={"active": False}).json()] == [
        customer_id
    ]
    assert [item["id"] for item in client.get("/customers").json()] == [customer_id]


def test_regular_user_cannot_receive_purchases_cancel_sales_or_view_reports(client):
    headers = client.regular_headers
    purchase = client.post(
        "/purchases",
        json={
            "supplier_id": client.test_ids["supplier"],
            "items": [
                {"product_id": client.test_ids["product"], "quantity": 2, "unit_cost": 8}
            ],
        },
        headers=headers,
    )
    assert purchase.status_code == 201
    purchase_detail = client.get(
        f"/purchases/{purchase.json()['id']}", headers=headers
    ).json()
    receipt = client.post(
        f"/purchases/{purchase.json()['id']}/receive",
        json={"items": [{"item_id": purchase_detail["items"][0]["id"], "quantity": 2}]},
        headers={"Idempotency-Key": "regular-user-receipt", **headers},
    )
    assert receipt.status_code == 403
    assert client.get("/products", headers=headers).json()[0]["quantity"] == 8

    sale = client.post(
        "/sales",
        json={"items": [{"product_id": client.test_ids["product"], "quantity": 1}]},
        headers={"Idempotency-Key": "regular-user-sale", **headers},
    )
    assert sale.status_code == 201
    assert (
        client.post(f"/sales/{sale.json()['id']}/cancel", headers=headers).status_code == 403
    )
    assert client.get("/reports/summary", headers=headers).status_code == 403


def test_regular_user_cannot_access_user_management_or_system_settings(client):
    headers = client.regular_headers
    assert client.get("/users", headers=headers).status_code == 403
    assert client.get("/auth/requests", headers=headers).status_code == 403
    assert client.get("/settings", headers=headers).status_code == 403
    assert client.get("/settings/backup", headers=headers).status_code == 403
    assert (
        client.patch(
            f"/users/{client.test_ids['regular_user']}/status",
            params={"active": False},
            headers=headers,
        ).status_code
        == 403
    )


def test_notification_cannot_be_enabled_without_smtp(client, monkeypatch):
    monkeypatch.setattr("stockflow.main.smtp_is_configured", lambda: False)
    response = client.put(
        "/settings",
        json={
            "company_name": "StockFlow",
            "low_stock_threshold": 5,
            "notification_email": "alerts@example.com",
            "notify_low_stock": True,
            "notify_pending_users": False,
        },
    )
    assert response.status_code == 503


def test_stock_threshold_notification_is_sent_when_inventory_crosses_limit(
    client, monkeypatch
):
    sent = []
    monkeypatch.setattr(
        "stockflow.main.send_notification_email",
        lambda recipient, subject, body: sent.append((recipient, subject, body)),
    )
    with client.test_session() as db:
        db.add(
            AppSettings(
                id=1,
                company_name="StockFlow",
                low_stock_threshold=5,
                notification_email="alerts@example.com",
                notify_low_stock=True,
                notify_pending_users=False,
            )
        )
        db.commit()
    response = client.post(
        "/inventory/movements",
        json={
            "product_id": client.test_ids["product"],
            "movement_type": "SALIDA",
            "quantity": 3,
            "reason": "Prueba de aviso",
        },
    )
    assert response.status_code == 201
    assert len(sent) == 1
    assert sent[0][0] == "alerts@example.com"
    assert "Mouse" in sent[0][1]


def test_admin_can_download_complete_json_backup(client):
    response = client.get("/settings/backup")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert "stockflow-backup-" in response.headers["content-disposition"]
    backup = response.json()
    assert backup["format"] == "stockflow-json-backup-v1"
    assert "products" in backup["tables"]
    assert "users" in backup["tables"]
    assert backup["tables"]["products"][0]["code"] == "P-100"


def test_password_reset_uses_one_time_token_and_updates_password(client, monkeypatch):
    from stockflow.main import settings

    sent = []
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_from_email", "no-reply@example.com")
    monkeypatch.setattr(
        "stockflow.main.send_password_reset_email",
        lambda email, token: sent.append((email, token)),
    )

    unknown = client.post(
        "/auth/password-reset/request", json={"email": "unknown@example.com"}
    )
    requested = client.post(
        "/auth/password-reset/request", json={"email": "admin@example.com"}
    )
    repeated = client.post(
        "/auth/password-reset/request", json={"email": "admin@example.com"}
    )
    assert unknown.status_code == requested.status_code == repeated.status_code == 200
    assert unknown.json() == requested.json() == repeated.json()
    assert len(sent) == 1
    email, token = sent[0]
    assert email == "admin@example.com"
    with client.test_session() as db:
        user = db.scalar(select(User).where(User.email == email))
        assert user.password_reset_token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert user.password_reset_token_hash != token

    reset = client.post(
        "/auth/password-reset/confirm",
        json={"token": token, "password": "new-secure-password"},
    )
    assert reset.status_code == 200
    assert client.post(
        "/auth/password-reset/confirm",
        json={"token": token, "password": "another-secure-password"},
    ).status_code == 400
    assert client.post(
        "/auth/login", json={"email": email, "password": "safe-password"}
    ).status_code == 401
    assert client.post(
        "/auth/login", json={"email": email, "password": "new-secure-password"}
    ).status_code == 200


def test_password_reset_requires_smtp_configuration(client, monkeypatch):
    from stockflow.main import settings

    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "smtp_from_email", "")
    response = client.post(
        "/auth/password-reset/request", json={"email": "admin@example.com"}
    )
    assert response.status_code == 503


def test_password_reset_rejects_expired_token(client):
    token = "expired-reset-token-that-is-long-enough"
    with client.test_session() as db:
        user = db.scalar(select(User).where(User.email == "admin@example.com"))
        user.password_reset_token_hash = hashlib.sha256(token.encode()).hexdigest()
        user.password_reset_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    response = client.post(
        "/auth/password-reset/confirm",
        json={"token": token, "password": "new-secure-password"},
    )
    assert response.status_code == 400
    assert client.post(
        "/auth/login", json={"email": "admin@example.com", "password": "safe-password"}
    ).status_code == 200


def test_dashboard_and_reports_serialize_empty_and_persisted_data(client):
    empty_dashboard = client.get("/dashboard")
    assert empty_dashboard.status_code == 200
    assert empty_dashboard.json()["total_products"] == 1
    assert Decimal(str(empty_dashboard.json()["inventory_value"])) == 80
    assert empty_dashboard.json()["low_stock"] == 0
    assert empty_dashboard.json()["out_of_stock"] == 0
    assert Decimal(str(empty_dashboard.json()["sales_today"])) == 0
    assert Decimal(str(empty_dashboard.json()["estimated_profit_7_days"])) == 0

    sale = client.post(
        "/sales",
        json={"items": [{"product_id": client.test_ids["product"], "quantity": 1}]},
        headers={"Idempotency-Key": "report-sale"},
    )
    assert sale.status_code == 201
    report = client.get("/reports/summary")
    assert report.status_code == 200
    assert Decimal(str(report.json()["gross_revenue"])) == 20
    assert len(report.json()["sales"]) == 1
    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert Decimal(str(dashboard.json()["estimated_profit_7_days"])) == 10
