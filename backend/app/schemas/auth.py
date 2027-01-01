from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RegisterRequest(BaseModel):
    # 64: longitud de `user_key`, donde se guarda el email como clave de la cuenta.
    email: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.strip().lower()
        if "@" not in value or value.startswith("@") or value.endswith("@"):
            raise ValueError("Email no válido")
        return value


class LoginRequest(RegisterRequest):
    pass


class GoogleLoginRequest(BaseModel):
    credential: str = Field(min_length=1, max_length=4096)


class GoogleConfig(BaseModel):
    client_id: str | None


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    created_at: datetime


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead
