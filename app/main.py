import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.db import get_connection, init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Выполняется один раз при старте сервера: создаём таблицы, если их нет.
    init_db()
    yield


app = FastAPI(title="Warehouse API", lifespan=lifespan)


class ProductCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)


class Product(BaseModel):
    sku: str
    name: str
    qty: int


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
