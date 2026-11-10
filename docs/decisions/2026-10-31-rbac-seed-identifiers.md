# 角色种子标识与管理员身份决策

## 背景

P1-STEP-06 需要稳定的角色 code、可维护的显示名称及安全的管理员初始化。现有 `roles` 只有唯一 `name`，无法同时表达稳定标识和显示名称；现有 `users` 只有唯一 `username`，没有 email 字段。

## 决策

- 为 `roles` 增加唯一、非空 `code VARCHAR(64)`，继续使用 `name` 作为显示名称。预置角色 code 为 `admin`、`analyst`、`manager`。
- 增量迁移为已有角色按主键回填 `legacy-<id>`，保留原名称和关联，不假设既有角色语义。
- 管理员初始化以 username 唯一定位。当前不新增 email 字段、不做邮箱登录或邮箱冲突检查。
- 默认角色、权限及其映射作为版本化种子定义；遇到定义冲突停止并回滚，不覆盖人工数据。

## 备选方案

- 直接把 `roles.name` 当稳定 code：无法保留中文显示名称，也会让名称变更影响授权标识。
- 为管理员新增 email：现有需求和登录契约未定义 email，扩大本阶段数据库变更。

## 影响

Alembic revision `7a4c2f1d9e10` 增加角色 code。管理员凭据使用 `INITIAL_ADMIN_USERNAME` 和 `INITIAL_ADMIN_PASSWORD`；初始密码至少 12 字符。未来若需要邮箱登录或角色说明，应另行设计迁移及 API 契约。

## 状态

STEP-06 主 Agent 决策；已在 MySQL 8.4 持久化开发库执行 seed 并重复验证幂等，真实登录和 `/me` 验证通过。管理员凭据不记录于文档。
