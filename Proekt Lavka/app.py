from __future__ import annotations

import base64
import io
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for
import pyotp
import qrcode


BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "lavka.sqlite3"
AUTHORIZED_STAFF_EMAIL = "georgi.dankov30@gmail.com"
BGN_TO_EUR = 1.95583

DEFAULT_PRODUCTS = [
    ("Класически сандвич", "Шунка, кашкавал, домат и свежа салата.", 2.81, "🥪", "Сандвичи", "sandwich.jpg"),
    ("Тост с кашкавал", "Топъл тост с кашкавал и масло.", 2.15, "🧀", "Топли", "toast.jpg"),
    ("Вегетариански сандвич", "Хумус, краставица, домат и зелена салата.", 2.66, "🥬", "Сандвичи", "veggie.jpg"),
    ("Кроасан", "Маслен кроасан за бърза закуска.", 1.43, "🥐", "Закуски", "croissant.jpg"),
    ("Тортила с пиле", "Пилешко, салата и домат в мека тортила.", 3.17, "🌯", "Сандвичи", "wrap.jpg"),
    ("Мъфин с боровинки", "Мек мъфин с истински боровинки.", 1.64, "🧁", "Сладки", "muffin.jpg"),
    ("Плодова салата", "Ябълка, грозде, портокал и горски плодове.", 2.04, "🍓", "Сладки", "fruit-salad.jpg"),
    ("Домашна лимонада", "Свежа лимонада с лимон и мента.", 1.33, "🍋", "Напитки", "lemonade.jpg"),
    ("Вода", "Минерална вода 500 мл.", 0.77, "💧", "Напитки", "water.jpg"),
    ("Сок портокал", "Портокалов сок 250 мл.", 1.28, "🧃", "Напитки", "orange-juice.png"),
    ("Пица с кашкавал", "Топла пица с доматен сос и разтопен кашкавал.", 2.56, "🍕", "Пици", "pizza.png"),
    ("Кисело мляко с плодове", "Кремообразно мляко с боровинки и ягоди.", 1.84, "🫐", "Здравословни", "yogurt.png"),
    ("Банан", "Сладък и удобен плод за голямото междучасие.", 0.92, "🍌", "Здравословни", "banana.png"),
    ("Овесена бисквита", "Хрупкава овесена бисквита с парченца шоколад.", 1.02, "🍪", "Сладки", "cookie.png"),
    ("Студен чай праскова", "Освежаващ студен чай с вкус на праскова.", 1.43, "🍑", "Напитки", "iced-tea.png"),
]


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=str(DATABASE_PATH),
        PICKUP_MINUTES=20,
        SECRET_KEY=os.environ.get("LAVKA_SECRET_KEY", "lavka-development-secret-change-me"),
        STAFF_EMAIL=AUTHORIZED_STAFF_EMAIL,
        TOTP_SECRET=os.environ.get("LAVKA_TOTP_SECRET", ""),
        TOTP_ISSUER="Лавка",
        STAFF_AUTH_BYPASS=False,
    )
    if test_config:
        app.config.update(test_config)

    def get_db() -> sqlite3.Connection:
        if "db" not in getattr(request, "_lavka", {}):
            if not hasattr(request, "_lavka"):
                request._lavka = {}
            db = sqlite3.connect(app.config["DATABASE"])
            db.row_factory = sqlite3.Row
            request._lavka["db"] = db
        return request._lavka["db"]

    @app.teardown_request
    def close_db(_error: BaseException | None) -> None:
        context = getattr(request, "_lavka", {})
        db = context.pop("db", None)
        if db is not None:
            db.close()

    def init_db() -> None:
        db = sqlite3.connect(app.config["DATABASE"])
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                price REAL NOT NULL CHECK(price >= 0),
                emoji TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Друго',
                image TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_number TEXT NOT NULL UNIQUE,
                customer_name TEXT NOT NULL,
                pickup_code TEXT NOT NULL,
                pickup_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL REFERENCES products(id),
                product_name TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity > 0),
                unit_price REAL NOT NULL CHECK(unit_price >= 0)
            );
            CREATE TABLE IF NOT EXISTS staff_login_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        columns = {row[1] for row in db.execute("PRAGMA table_info(products)").fetchall()}
        if "category" not in columns:
            db.execute("ALTER TABLE products ADD COLUMN category TEXT NOT NULL DEFAULT 'Друго'")
        if "image" not in columns:
            db.execute("ALTER TABLE products ADD COLUMN image TEXT NOT NULL DEFAULT ''")
        for name, description, price, emoji, category, image in DEFAULT_PRODUCTS:
            existing = db.execute("SELECT id FROM products WHERE name = ?", (name,)).fetchone()
            if existing:
                db.execute(
                    "UPDATE products SET description = ?, price = ?, emoji = ?, category = ?, image = ?, active = 1 WHERE id = ?",
                    (description, price, emoji, category, image, existing[0]),
                )
            else:
                db.execute(
                    "INSERT INTO products (name, description, price, emoji, category, image) VALUES (?, ?, ?, ?, ?, ?)",
                    (name, description, price, emoji, category, image),
                )
        currency_migration = db.execute("SELECT value FROM app_settings WHERE key = 'prices_migrated_to_eur'").fetchone()
        if currency_migration is None:
            db.execute("UPDATE order_items SET unit_price = ROUND(unit_price / ?, 2)", (BGN_TO_EUR,))
            db.execute("INSERT INTO app_settings (key, value) VALUES ('prices_migrated_to_eur', '1')")
        if not app.config["TOTP_SECRET"]:
            setting = db.execute("SELECT value FROM app_settings WHERE key = 'totp_secret'").fetchone()
            if setting is None:
                db.execute(
                    "INSERT INTO app_settings (key, value) VALUES ('totp_secret', ?)",
                    (pyotp.random_base32(),),
                )
        configured = db.execute("SELECT value FROM app_settings WHERE key = 'totp_configured'").fetchone()
        if configured is None:
            db.execute("INSERT INTO app_settings (key, value) VALUES ('totp_configured', '0')")
        db.commit()
        db.close()

    def get_totp_secret() -> str:
        if app.config["TOTP_SECRET"]:
            return app.config["TOTP_SECRET"]
        row = get_db().execute("SELECT value FROM app_settings WHERE key = 'totp_secret'").fetchone()
        return row["value"]

    def is_totp_configured() -> bool:
        row = get_db().execute("SELECT value FROM app_settings WHERE key = 'totp_configured'").fetchone()
        return bool(row and row["value"] == "1")

    def get_totp_qr_data() -> tuple[str, str]:
        secret = get_totp_secret()
        uri = pyotp.TOTP(secret).provisioning_uri(
            name=app.config["STAFF_EMAIL"],
            issuer_name=app.config["TOTP_ISSUER"],
        )
        image = qrcode.make(uri)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        data = base64.b64encode(buffer.getvalue()).decode("ascii")
        return secret, f"data:image/png;base64,{data}"

    def format_order(row: sqlite3.Row, items: list[sqlite3.Row] | None = None) -> dict:
        order = dict(row)
        order["pickup_at_display"] = datetime.fromisoformat(order["pickup_at"]).astimezone().strftime("%d.%m.%Y %H:%M")
        order["created_at_display"] = datetime.fromisoformat(order["created_at"]).astimezone().strftime("%d.%m.%Y %H:%M")
        order["items"] = [dict(item) for item in (items or [])]
        order["total"] = round(sum(item["quantity"] * item["unit_price"] for item in (items or [])), 2)
        return order

    def make_order_number(db: sqlite3.Connection) -> str:
        while True:
            candidate = f"LV-{datetime.now().strftime('%y%m%d')}-{secrets.randbelow(9000) + 1000}"
            if db.execute("SELECT 1 FROM orders WHERE order_number = ?", (candidate,)).fetchone() is None:
                return candidate

    def make_pickup_code(db: sqlite3.Connection) -> str:
        while True:
            candidate = f"{secrets.randbelow(900000) + 100000}"
            if db.execute("SELECT 1 FROM orders WHERE pickup_code = ? AND status = 'pending'", (candidate,)).fetchone() is None:
                return candidate

    def staff_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if app.config["STAFF_AUTH_BYPASS"] or session.get("staff_authenticated"):
                return view(*args, **kwargs)
            return jsonify(error="Необходимо е влизане като служител."), 401

        return wrapped

    @app.cli.command("init-db")
    def init_db_command() -> None:
        init_db()
        print("Базата на Лавка е готова.")

    @app.get("/")
    def index():
        products = get_db().execute("SELECT * FROM products WHERE active = 1 ORDER BY id").fetchall()
        categories = sorted({product["category"] for product in products})
        return render_template("index.html", products=products, categories=categories)

    @app.get("/staff")
    def staff():
        if not app.config["STAFF_AUTH_BYPASS"] and not session.get("staff_authenticated"):
            setup_required = not is_totp_configured()
            secret, qr_data = get_totp_qr_data() if setup_required else ("", "")
            return render_template(
                "staff_login.html",
                staff_email=app.config["STAFF_EMAIL"],
                totp_secret=secret,
                totp_qr_data=qr_data,
                setup_required=setup_required,
            )
        return render_template("staff.html")

    @app.get("/staff/logout")
    def staff_logout():
        session.clear()
        return redirect(url_for("staff"))

    @app.get("/service-worker.js")
    def service_worker():
        return send_from_directory(BASE_DIR / "static", "service-worker.js")

    @app.post("/api/staff/login/verify")
    def verify_staff_totp():
        payload = request.get_json(silent=True) or request.form
        code = str(payload.get("code", "")).strip()
        if not (code.isdigit() and len(code) == 6):
            return jsonify(error="Невалиден код."), 403
        if not pyotp.TOTP(get_totp_secret()).verify(code, valid_window=1):
            return jsonify(error="Невалиден код от Google Authenticator."), 403
        get_db().execute("UPDATE app_settings SET value = '1' WHERE key = 'totp_configured'")
        get_db().commit()
        session.clear()
        session["staff_authenticated"] = True
        session["staff_email"] = app.config["STAFF_EMAIL"]
        return jsonify(message="Успешен вход.")

    @app.get("/api/products")
    def products_api():
        rows = get_db().execute("SELECT * FROM products WHERE active = 1 ORDER BY id").fetchall()
        return jsonify([dict(row) for row in rows])

    @app.post("/api/orders")
    def create_order():
        payload = request.get_json(silent=True) or {}
        customer_name = str(payload.get("customer_name", "")).strip()
        raw_items = payload.get("items")
        if not customer_name or len(customer_name) > 80:
            return jsonify(error="Моля, въведете име до 80 символа."), 400
        if not isinstance(raw_items, list) or not raw_items:
            return jsonify(error="Количката е празна."), 400

        quantities: dict[int, int] = {}
        try:
            for item in raw_items:
                product_id = int(item["product_id"])
                quantity = int(item["quantity"])
                if quantity < 1 or quantity > 20:
                    raise ValueError
                quantities[product_id] = quantities.get(product_id, 0) + quantity
        except (KeyError, TypeError, ValueError):
            return jsonify(error="Невалидни продукти в количката."), 400

        db = get_db()
        placeholders = ",".join("?" for _ in quantities)
        product_rows = db.execute(
            f"SELECT * FROM products WHERE active = 1 AND id IN ({placeholders})", tuple(quantities)
        ).fetchall()
        products_by_id = {row["id"]: row for row in product_rows}
        if len(products_by_id) != len(quantities):
            return jsonify(error="Един от избраните продукти вече не е наличен."), 400

        now = datetime.now(timezone.utc)
        pickup_at = now + timedelta(minutes=app.config["PICKUP_MINUTES"])
        order_number = make_order_number(db)
        pickup_code = make_pickup_code(db)
        db.execute(
            "INSERT INTO orders (order_number, customer_name, pickup_code, pickup_at, created_at) VALUES (?, ?, ?, ?, ?)",
            (order_number, customer_name, pickup_code, pickup_at.isoformat(), now.isoformat()),
        )
        order_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        for product_id, quantity in quantities.items():
            product = products_by_id[product_id]
            db.execute(
                "INSERT INTO order_items (order_id, product_id, product_name, quantity, unit_price) VALUES (?, ?, ?, ?, ?)",
                (order_id, product_id, product["name"], quantity, product["price"]),
            )
        db.commit()
        order = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        items = db.execute("SELECT * FROM order_items WHERE order_id = ? ORDER BY id", (order_id,)).fetchall()
        return jsonify(format_order(order, items)), 201

    @app.get("/api/staff/orders")
    @staff_required
    def staff_orders():
        query = request.args.get("query", "").strip()
        db = get_db()
        if query:
            rows = db.execute(
                "SELECT * FROM orders WHERE order_number LIKE ? OR pickup_code = ? OR customer_name LIKE ? ORDER BY id DESC LIMIT 20",
                (f"%{query}%", query, f"%{query}%"),
            ).fetchall()
        else:
            rows = db.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 30").fetchall()
        return jsonify([format_order(row) for row in rows])

    @app.get("/api/staff/orders/<order_number>")
    @staff_required
    def staff_order_detail(order_number: str):
        db = get_db()
        row = db.execute("SELECT * FROM orders WHERE order_number = ?", (order_number,)).fetchone()
        if row is None:
            return jsonify(error="Поръчката не е намерена."), 404
        items = db.execute("SELECT * FROM order_items WHERE order_id = ? ORDER BY id", (row["id"],)).fetchall()
        return jsonify(format_order(row, items))

    @app.post("/api/staff/orders/<order_number>/pickup")
    @staff_required
    def pickup_order(order_number: str):
        payload = request.get_json(silent=True) or {}
        code = str(payload.get("pickup_code", "")).strip()
        db = get_db()
        row = db.execute("SELECT * FROM orders WHERE order_number = ?", (order_number,)).fetchone()
        if row is None:
            return jsonify(error="Поръчката не е намерена."), 404
        if row["status"] != "pending":
            return jsonify(error="Тази поръчка вече е предадена."), 400
        if not secrets.compare_digest(code, row["pickup_code"]):
            return jsonify(error="Кодът за получаване е грешен."), 403
        db.execute("UPDATE orders SET status = 'picked_up' WHERE id = ?", (row["id"],))
        db.commit()
        return jsonify(message="Поръчката е отбелязана като получена.")

    with app.app_context():
        init_db()
    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host=os.environ.get("LAVKA_HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=os.environ.get("LAVKA_DEBUG", "0") == "1",
    )
