from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = Field(default="Enterprise DataInsight API", validation_alias="APP_NAME")
    app_env: str = Field(default="development", validation_alias="APP_ENV")
    app_debug: bool = Field(default=False, validation_alias="APP_DEBUG")
    app_host: str = Field(default="127.0.0.1", validation_alias="APP_HOST")
    app_port: int = Field(default=8000, validation_alias="APP_PORT")
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    openai_api_key: str = Field(default="", validation_alias="OPENAI_API_KEY")
    openai_base_url: str = Field(
        default="https://api.openai.com/v1", validation_alias="OPENAI_BASE_URL"
    )
    openai_model: str = Field(default="", validation_alias="OPENAI_MODEL")
    planner_model: str = Field(default="", validation_alias="PLANNER_MODEL")
    llm_provider: str = Field(default="openai-compatible", validation_alias="LLM_PROVIDER")
    llm_timeout: float = Field(default=30, validation_alias="LLM_TIMEOUT", gt=0, le=90)
    mysql_host: str = Field(default="127.0.0.1", validation_alias="MYSQL_HOST")
    mysql_port: int = Field(default=13306, validation_alias="MYSQL_PORT")
    mysql_database: str = Field(default="datainsight_platform", validation_alias="MYSQL_DATABASE")
    mysql_user: str = Field(default="datainsight_app", validation_alias="MYSQL_USER")
    mysql_password: str = Field(default="", validation_alias="MYSQL_PASSWORD")
    redis_host: str = Field(default="127.0.0.1", validation_alias="REDIS_HOST")
    redis_port: int = Field(default=16379, validation_alias="REDIS_PORT")
    redis_password: str = Field(default="", validation_alias="REDIS_PASSWORD")
    redis_db: int = Field(default=0, validation_alias="REDIS_DB")
    redis_timeout: float = Field(default=2.0, validation_alias="REDIS_TIMEOUT", gt=0)
    jwt_secret_key: str = Field(default="", validation_alias="JWT_SECRET_KEY")
    jwt_algorithm: str = Field(default="HS256", validation_alias="JWT_ALGORITHM")
    jwt_issuer: str = Field(default="enterprise-datainsight", validation_alias="JWT_ISSUER")
    jwt_audience: str = Field(default="enterprise-datainsight-api", validation_alias="JWT_AUDIENCE")
    jwt_access_token_minutes: int = Field(
        default=30, validation_alias="JWT_ACCESS_TOKEN_MINUTES", gt=0
    )
    initial_admin_username: str = Field(default="", validation_alias="INITIAL_ADMIN_USERNAME")
    initial_admin_password: str = Field(default="", validation_alias="INITIAL_ADMIN_PASSWORD")

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    def async_database_url(self) -> str:
        from sqlalchemy import URL

        return URL.create(
            "mysql+asyncmy",
            username=self.mysql_user,
            password=self.mysql_password,
            host=self.mysql_host,
            port=self.mysql_port,
            database=self.mysql_database,
            query={"charset": "utf8mb4"},
        ).render_as_string(hide_password=False)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
