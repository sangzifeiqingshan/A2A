# 本地基础设施

## 架构

根目录 `docker-compose.yml` 提供 MySQL 和 Redis，通过 `datainsight-network` 隔离，使用独立 named volume 持久化。服务仅发布到 loopback，避开本机已占用的默认端口：宿主机 MySQL `127.0.0.1:13306` → 容器 `3306`，Redis `127.0.0.1:16379` → 容器 `6379`。容器互访使用 Compose 服务名 `mysql`、`redis`。

## 服务和数据

| 服务 | 镜像标签 | 容器名 | 数据卷 | 健康检查 |
| --- | --- | --- | --- | --- |
| MySQL | `mysql:8.4`（本次解析为 8.4.13） | `datainsight-mysql` | `datainsight_mysql_data` | 应用账号执行 `mysqladmin ping` |
| Redis | `redis:7.4-alpine` | `datainsight-redis` | `datainsight_redis_data` | 密码认证后执行 `redis-cli ping` |

MySQL 使用 `utf8mb4` / `utf8mb4_0900_ai_ci`，初始化空库 `datainsight_platform` 和受限应用账号 `datainsight_app`；Backend 不使用 root。Redis 使用密码认证和 AOF 持久化。健康检查使用镜像内客户端，实际容器均已验证为 healthy。

Compose 初始化变量只在数据目录首次初始化时创建用户和数据库。修改 `.env` 中的密码不会自动修改已初始化数据库的账号密码。数据卷含数据库数据，日常停止使用 `docker compose stop`；不要执行 `docker compose down -v`。

## 环境变量

根目录 `.env.example` 是 Compose 插值模板。复制为根目录 `.env`，将占位密码替换为仅本地使用的凭据。根 `.env` 和 `backend/.env` 均被忽略；根 `.env` 用于 Compose 初始化，`backend/.env` 用于宿主机运行后端连接服务。Backend 连接变量名称为 `MYSQL_HOST/PORT/DATABASE/USER/PASSWORD` 和 `REDIS_HOST/PORT/PASSWORD/DB/TIMEOUT`。不要把真实凭据放进文档、命令参数或日志。

```powershell
Copy-Item .env.example .env
# 编辑 .env 中的占位密码
Copy-Item backend/.env.example backend/.env
# 将 backend/.env 中的 MYSQL_PASSWORD、REDIS_PASSWORD 设置为与根 .env 相同的值
```

## 启动和检查

```powershell
docker compose config --quiet
docker compose up -d
docker compose ps
docker inspect datainsight-mysql --format '{{.State.Health.Status}}'
docker inspect datainsight-redis --format '{{.State.Health.Status}}'
docker volume ls
```

停止但保留容器和数据：`docker compose stop`。启动已有容器：`docker compose start`。正常移除容器但保留 named volume：`docker compose down`。

## 连接测试

在 `backend/` 目录执行：

```powershell
uv run pytest -m integration
```

该命令真实连接 MySQL 并执行 `SELECT 1`、`SELECT DATABASE()`，以及连接 Redis 并执行 `PING`、临时键 `SET/GET/DELETE`。普通 `uv run pytest` 排除集成标记，不依赖 Docker。

## 持久化、备份和恢复

本次验证使用专属 Redis 临时键开启 AOF，重启两个服务后确认 Redis 键和 MySQL 空库仍存在；测试结束删除了临时键。named volume 分别为 `datainsight_mysql_data` 和 `datainsight_redis_data`。备份前先使用 MySQL dump 或 Redis 官方备份流程生成独立备份文件；恢复前核对目标 volume 和数据归属。不要通过删除 volume 进行重置。

## 已知限制

- 由于宿主机 `3306/6379` 已被其他项目占用，默认使用 `13306/16379`；可通过 `MYSQL_HOST_PORT`、`REDIS_HOST_PORT` 调整。
- 当前不创建业务表、不创建 Alembic 迁移，也不配置 Docker 中的后端应用容器。
- 当前配置用于本地开发，不是生产环境部署方案。
