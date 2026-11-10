"""Deterministic synthetic commerce dataset covering roughly half a year.

Only touches the isolated demo business database. Every order keeps its line
items, so product-level and sales/refund joint analysis has a real dimension.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import random

CATEGORIES = ["数码家电", "服饰鞋包", "食品饮料", "家居生活"]
PRODUCTS = [
    # (sku, name, category, brand, unit_price, unit_cost, days_before_today_launched)
    ("SKU-1001", "星耀 Pro 14 笔记本", "数码家电", "星耀", 5899.00, 4320.00, 420),
    ("SKU-1002", "星耀 Air 13 轻薄本", "数码家电", "星耀", 4299.00, 3150.00, 300),
    ("SKU-1003", "声动 X1 无线耳机", "数码家电", "声动", 699.00, 320.00, 260),
    ("SKU-1004", "声动 mini 蓝牙音箱", "数码家电", "声动", 249.00, 118.00, 200),
    ("SKU-1005", "极光 27 英寸显示器", "数码家电", "极光", 1599.00, 1180.00, 150),
    ("SKU-1006", "极光 65W 快充套装", "数码家电", "极光", 199.00, 86.00, 120),
    ("SKU-2001", "云庭 亚麻衬衫", "服饰鞋包", "云庭", 299.00, 105.00, 400),
    ("SKU-2002", "云庭 直筒牛仔裤", "服饰鞋包", "云庭", 359.00, 128.00, 380),
    ("SKU-2003", "云庭 轻羽绒外套", "服饰鞋包", "云庭", 899.00, 420.00, 280),
    ("SKU-2004", "行走 城市休闲鞋", "服饰鞋包", "行走", 499.00, 210.00, 240),
    ("SKU-2005", "行走 户外徒步鞋", "服饰鞋包", "行走", 769.00, 360.00, 170),
    ("SKU-2006", "云庭 通勤托特包", "服饰鞋包", "云庭", 459.00, 180.00, 130),
    ("SKU-3001", "山野 冷萃咖啡液", "食品饮料", "山野", 89.00, 38.00, 360),
    ("SKU-3002", "山野 坚果每日装", "食品饮料", "山野", 129.00, 62.00, 340),
    ("SKU-3003", "清谷 有机燕麦片", "食品饮料", "清谷", 59.90, 24.00, 320),
    ("SKU-3004", "清谷 低糖气泡水", "食品饮料", "清谷", 45.00, 17.00, 210),
    ("SKU-3005", "山野 手冲咖啡豆", "食品饮料", "山野", 168.00, 74.00, 110),
    ("SKU-3006", "清谷 高蛋白能量棒", "食品饮料", "清谷", 79.00, 31.00, 60),
    ("SKU-4001", "木言 实木书桌", "家居生活", "木言", 1299.00, 820.00, 400),
    ("SKU-4002", "木言 悬浮置物架", "家居生活", "木言", 329.00, 140.00, 330),
    ("SKU-4003", "栖居 记忆棉枕", "家居生活", "栖居", 259.00, 96.00, 300),
    ("SKU-4004", "栖居 全棉四件套", "家居生活", "栖居", 599.00, 240.00, 220),
    ("SKU-4005", "栖居 香薰加湿器", "家居生活", "栖居", 199.00, 78.00, 140),
    ("SKU-4006", "木言 折叠收纳柜", "家居生活", "木言", 449.00, 195.00, 45),
]
CHANNELS = ["官网商城", "天猫旗舰店", "抖音小店", "线下门店"]
CHANNEL_WEIGHTS = [0.32, 0.34, 0.22, 0.12]
REFUND_REASONS = ["七天无理由", "质量问题", "发错货", "尺寸不符", "物流破损"]
DAYS = 182


def _season_factor(day: dt.date) -> float:
    """Holiday peaks and month-end pushes; deterministic, not random."""
    factor = 1.0
    if day.month == 11 and 1 <= day.day <= 12:
        factor *= 1.9  # 双十一
    if day.month == 6 and 1 <= day.day <= 18:
        factor *= 1.6  # 618
    if day.month == 12:
        factor *= 1.25
    if day.day >= 28:
        factor *= 1.15
    if day.weekday() >= 5:
        factor *= 1.2
    return factor


def _month_growth(day: dt.date, start: dt.date) -> float:
    months = (day.year - start.year) * 12 + day.month - start.month
    return 1.0 + 0.035 * max(months, 0)


def build_rows(today: dt.date | None = None) -> dict[str, list[tuple]]:
    today = today or dt.datetime.now(dt.UTC).date()
    start = today - dt.timedelta(days=DAYS - 1)
    rng = random.Random(20260101)

    products: list[tuple] = []
    catalog: list[dict] = []
    for index, (sku, name, category, brand, price, cost, launched) in enumerate(PRODUCTS, 1):
        launched_on = today - dt.timedelta(days=launched)
        products.append((index, sku, name, category, brand, price, cost, launched_on))
        # Cheaper goods move in larger volumes; new launches get a small lift.
        weight = max(0.05, 40 / (price**0.75))
        catalog.append(
            {
                "id": index,
                "category": category,
                "price": price,
                "launched_on": launched_on,
                "weight": weight * (1.15 if launched < DAYS else 1.0),
            }
        )

    orders: list[tuple] = []
    items: list[tuple] = []
    refunds: list[tuple] = []
    order_id = 0
    item_id = 0
    for offset in range(DAYS):
        day = start + dt.timedelta(days=offset)
        active = [p for p in catalog if p["launched_on"] <= day]
        base = 22 * _season_factor(day) * _month_growth(day, start)
        daily_orders = max(6, int(base * rng.uniform(0.85, 1.15)))
        for _ in range(daily_orders):
            order_id += 1
            hour = rng.randint(8, 22)
            ordered_at = dt.datetime.combine(day, dt.time(hour, rng.randint(0, 59), rng.randint(0, 59)))
            basket = rng.choices(active, weights=[p["weight"] for p in active], k=1)
            if rng.random() < 0.34:
                basket += rng.choices(
                    [p for p in active if p not in basket],
                    weights=[p["weight"] for p in active if p not in basket],
                    k=1,
                )
            lines = []
            total = 0.0
            for product in basket:
                quantity = rng.choices([1, 2, 3], weights=[0.82, 0.14, 0.04])[0]
                discount = rng.choice([1.0, 1.0, 1.0, 0.95, 0.9])
                unit_amount = round(product["price"] * discount, 2)
                amount = round(unit_amount * quantity, 2)
                item_id += 1
                lines.append((item_id, order_id, product["id"], quantity, unit_amount, amount))
                total += amount
            total = round(total, 2)
            status = rng.choices(
                ["paid", "completed", "refunded", "cancelled"], weights=[0.42, 0.5, 0.06, 0.02]
            )[0]
            channel = rng.choices(CHANNELS, weights=CHANNEL_WEIGHTS)[0]
            orders.append((order_id, ordered_at, status, total, basket[0]["category"], channel))
            items.extend(lines)
            if status == "refunded":
                reason = rng.choices(REFUND_REASONS, weights=[0.46, 0.18, 0.1, 0.16, 0.1])[0]
                refund_amount = round(total * rng.choice([1.0, 1.0, 0.6, 0.35]), 2)
                refunded_at = ordered_at + dt.timedelta(days=rng.randint(0, 6), hours=rng.randint(1, 12))
                if refunded_at > dt.datetime.combine(today, dt.time(23, 59)):
                    refunded_at = dt.datetime.combine(today, dt.time(20, 0))
                refunds.append((len(refunds) + 1, order_id, refund_amount, "approved", refunded_at, reason))
    return {"products": products, "orders": orders, "order_items": items, "refunds": refunds}


def seed(connection, *, reset: bool = False) -> dict[str, int]:
    with connection.cursor() as cursor:
        if reset:
            cursor.execute("SET FOREIGN_KEY_CHECKS=0")
            for table in ("order_items", "refunds", "orders", "products"):
                cursor.execute(f"TRUNCATE TABLE `{table}`")
            cursor.execute("SET FOREIGN_KEY_CHECKS=1")
        cursor.execute("SELECT COUNT(*) FROM products")
        if cursor.fetchone()[0] and not reset:
            connection.commit()
            return {"skipped": 1}
        rows = build_rows()
        cursor.executemany(
            "INSERT INTO products (id, sku, name, category, brand, unit_price, unit_cost, launched_on)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            rows["products"],
        )
        cursor.executemany(
            "INSERT INTO orders (id, ordered_at, status, total_amount, category, channel)"
            " VALUES (%s,%s,%s,%s,%s,%s)",
            rows["orders"],
        )
        cursor.executemany(
            "INSERT INTO order_items (id, order_id, product_id, quantity, unit_amount, amount)"
            " VALUES (%s,%s,%s,%s,%s,%s)",
            rows["order_items"],
        )
        cursor.executemany(
            "INSERT INTO refunds (id, order_id, amount, status, refunded_at, reason)"
            " VALUES (%s,%s,%s,%s,%s,%s)",
            rows["refunds"],
        )
    connection.commit()
    return {name: len(values) for name, values in rows.items()}


def main() -> None:
    import pymysql

    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="Truncate demo business tables first")
    parser.add_argument("--password", default=os.environ.get("BUSINESS_MYSQL_PASSWORD", ""))
    parser.add_argument("--port", type=int, default=int(os.environ.get("BUSINESS_MYSQL_PORT", "23306")))
    parser.add_argument("--user", default=os.environ.get("BUSINESS_MYSQL_USER", "root"))
    parser.add_argument(
        "--database", default=os.environ.get("BUSINESS_MYSQL_DATABASE", "datainsight_demo_business")
    )
    args = parser.parse_args()
    connection = pymysql.connect(
        host="127.0.0.1",
        port=args.port,
        user=args.user,
        password=args.password,
        database=args.database,
        charset="utf8mb4",
    )
    try:
        counts = seed(connection, reset=args.reset)
    finally:
        connection.close()
    print("business seed:", ", ".join(f"{key}={value}" for key, value in counts.items()))


if __name__ == "__main__":
    main()
