import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt

from app.db import get_connection, init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Выполняется один раз при старте сервера: создаём таблицы, если их нет.
    init_db()
    yield


app = FastAPI(title="Warehouse API", lifespan=lifespan)


def explain_error(err: dict) -> str:
    # err — одна ошибка от Pydantic, например:
    # {"type": "greater_than", "loc": ("body", "qty"), ...}
    # loc = ("body", "qty") — ошибка в поле qty;
    # loc = ("body",) — ошибка во всём теле запроса (например, его нет).
    field = err["loc"][-1] if len(err["loc"]) > 1 else None
    kind = err["type"]

    if kind == "json_invalid":
        return "Тело запроса — некорректный JSON"
    if kind == "missing":
        return f"Поле {field} обязательно" if field else "Тело запроса обязательно"
    if field == "qty":
        return "qty должно быть целым числом больше 0"
    if kind == "string_too_short":
        return f"Поле {field} не может быть пустым"
    if kind == "string_too_long":
        return f"Поле {field} слишком длинное (максимум символов: {err['ctx']['max_length']})"
    if kind == "string_type":
        return f"Поле {field} должно быть строкой"
    return f"Некорректное значение поля {field}"


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    # FastAPI вызывает эту функцию вместо стандартного ответа 422.
    # Код остаётся 422, меняем только текст на понятный и в том же
    # формате, что у 404 и 409: {"detail": "строка"}.
    messages = [explain_error(err) for err in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": "; ".join(messages)})


class ProductCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)


class Product(BaseModel):
    sku: str
    name: str
    qty: int


class QtyChange(BaseModel):
    # StrictInt: принимаем только настоящее целое число из JSON.
    # 2.5, "5", true — отклоняются. gt=0 — строго больше нуля.
    qty: StrictInt = Field(gt=0)


class Movement(BaseModel):
    kind: str  # "receive" — приёмка, "ship" — списание
    qty: int
    created_at: str  # время в UTC, например "2026-12-03T08:51:00Z"


def record_movement(conn, sku: str, kind: str, qty: int):
    # Вызывается внутри той же транзакции, что и изменение остатка:
    # либо записалось и то и другое, либо ничего.
    conn.execute(
        "INSERT INTO movements (sku, kind, qty) VALUES (?, ?, ?)",
        (sku, kind, qty),
    )


def fetch_product(conn, sku: str):
    return conn.execute(
        "SELECT sku, name, qty FROM products WHERE sku = ?", (sku,)
    ).fetchone()


def not_found(sku: str):
    return HTTPException(status_code=404, detail=f"Товар с артикулом '{sku}' не найден")


@app.post("/products", status_code=201, response_model=Product)
def create_product(data: ProductCreate):
    conn = get_connection()
    try:
        with conn:
            conn.execute(
                "INSERT INTO products (sku, name, qty) VALUES (?, ?, 0)",
                (data.sku, data.name),
            )
    except sqlite3.IntegrityError:
        # sku — PRIMARY KEY, поэтому повторная вставка падает с IntegrityError
        raise HTTPException(
            status_code=409,
            detail=f"Товар с артикулом '{data.sku}' уже существует",
        )
    finally:
        conn.close()
    return Product(sku=data.sku, name=data.name, qty=0)


@app.get("/products", response_model=list[Product])
def list_products():
    conn = get_connection()
    try:
        rows = conn.execute("SELECT sku, name, qty FROM products ORDER BY sku").fetchall()
    finally:
        conn.close()
    return [Product(**dict(row)) for row in rows]


@app.post("/products/{sku}/receive", response_model=Product)
def receive_product(sku: str, data: QtyChange):
    conn = get_connection()
    try:
        with conn:
            cur = conn.execute(
                "UPDATE products SET qty = qty + ? WHERE sku = ?",
                (data.qty, sku),
            )
            if cur.rowcount == 0:
                # Ни одна строка не обновилась — такого товара нет
                raise not_found(sku)
            record_movement(conn, sku, "receive", data.qty)
            row = fetch_product(conn, sku)
    finally:
        conn.close()
    return Product(**dict(row))


@app.post("/products/{sku}/ship", response_model=Product)
def ship_product(sku: str, data: QtyChange):
    conn = get_connection()
    try:
        with conn:
            # Проверка и списание в ОДНОМ запросе: строка обновится,
            # только если остатка хватает (qty >= запрошенного).
            # Так два одновременных списания не уведут остаток в минус.
            cur = conn.execute(
                "UPDATE products SET qty = qty - ? WHERE sku = ? AND qty >= ?",
                (data.qty, sku, data.qty),
            )
            if cur.rowcount == 0:
                # Не обновилось: либо товара нет, либо не хватает остатка
                row = fetch_product(conn, sku)
                if row is None:
                    raise not_found(sku)
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Недостаточно товара '{sku}': на остатке {row['qty']}, "
                        f"запрошено к списанию {data.qty}"
                    ),
                )
            record_movement(conn, sku, "ship", data.qty)
            row = fetch_product(conn, sku)
    finally:
        conn.close()
    return Product(**dict(row))


@app.get("/products/{sku}/history", response_model=list[Movement])
def product_history(sku: str):
    conn = get_connection()
    try:
        if fetch_product(conn, sku) is None:
            raise not_found(sku)
        rows = conn.execute(
            "SELECT kind, qty, created_at FROM movements WHERE sku = ? ORDER BY id",
            (sku,),
        ).fetchall()
    finally:
        conn.close()
    return [Movement(**dict(row)) for row in rows]
