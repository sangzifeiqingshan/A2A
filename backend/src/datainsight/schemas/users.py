from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class UserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    status: int
    created_at: datetime
    updated_at: datetime
    roles: list[str]


class UserListResponse(BaseModel):
    items: list[UserSummary]
    page: int
    page_size: int
    total: int


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=12, max_length=256)


class UserUpdateRequest(BaseModel):
    username: str | None = Field(default=None, min_length=1, max_length=64)


class RoleResponse(BaseModel):
    id: int
    code: str
    name: str


class UserDetail(UserSummary):
    pass


class RoleAssignmentRequest(BaseModel):
    role_codes: list[str] = Field(min_length=0, max_length=32)


class RoleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=r"^[a-z][a-z0-9:_-]{0,63}$")
    name: str = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def name_must_not_be_whitespace(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must contain a non-whitespace character")
        return value


class RoleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64)

    @field_validator("name")
    @classmethod
    def name_must_not_be_whitespace(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must contain a non-whitespace character")
        return value


class RoleListResponse(BaseModel):
    items: list[RoleResponse]
    page: int
    page_size: int
    total: int


class RoleUserSummary(BaseModel):
    id: int
    username: str
    status: int


class RoleUserListResponse(BaseModel):
    items: list[RoleUserSummary]
    page: int
    page_size: int
    total: int
