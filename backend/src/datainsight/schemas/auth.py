from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class LoginResponse(BaseModel):
    contract_version: str = "v1"
    correlation_id: str
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class RoleInfo(BaseModel):
    name: str
    permissions: list[str]


class CurrentUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    contract_version: str = "v1"
    correlation_id: str
    id: int
    username: str
    status: int
    roles: list[RoleInfo]
