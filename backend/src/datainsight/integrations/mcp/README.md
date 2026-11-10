# Demo MCP server

Run from `backend/` with `uv run python -m datainsight.integrations.mcp`. It binds loopback port 8765 by default and exposes official MCP tool `execute_readonly_sql` at `/mcp`.

Set `BUSINESS_MYSQL_HOST`, `BUSINESS_MYSQL_PORT`, `BUSINESS_MYSQL_USER`, `BUSINESS_MYSQL_PASSWORD`, and `BUSINESS_MYSQL_DATABASE` from the demo runner. The tool permits only one SQLGlot-parsed SELECT over `orders` and `refunds`, replaces any requested row limit with a hard 200-row cap, applies MySQL read-only transaction and 3 second execution limit, and bounds serialized results to 256 KiB. Tool errors are generic and do not include connection strings or SQL values.

Expected synthetic demo schema:

```sql
CREATE TABLE orders (
  id BIGINT PRIMARY KEY,
  ordered_at DATETIME NOT NULL,
  status VARCHAR(20) NOT NULL,
  total_amount DECIMAL(12,2) NOT NULL,
  category VARCHAR(80) NOT NULL
);
CREATE TABLE refunds (
  id BIGINT PRIMARY KEY,
  order_id BIGINT NOT NULL,
  amount DECIMAL(12,2) NOT NULL,
  status VARCHAR(20) NOT NULL,
  refunded_at DATETIME NOT NULL,
  INDEX ix_refunds_order (order_id)
);
```

These tables and any fixture rows are synthetic demo data, not production/business records.
