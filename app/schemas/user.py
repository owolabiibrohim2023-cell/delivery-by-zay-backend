from datetime import datetime

from pydantic import AliasChoices, BaseModel, EmailStr, Field


class UserCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    email: EmailStr
    phone: str | None = None
    password: str = Field(min_length=8, max_length=128)


class UserUpdate(BaseModel):
    """Profile update (PATCH /api/auth/me). `name` is accepted as an alias
    of full_name — the dashboard sends { name, phone, city }."""

    model_config = {"populate_by_name": True}

    full_name: str | None = Field(
        default=None,
        min_length=2,
        max_length=255,
        validation_alias=AliasChoices("full_name", "name"),
    )
    phone: str | None = None
    city: str | None = None  # stored on the customer profile when present


class ChangePassword(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8, max_length=128)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserRead(BaseModel):
    id: int
    email: EmailStr
    full_name: str
    phone: str | None = None
    role: str = "customer"
    is_active: bool = True

    model_config = {"from_attributes": True}


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead
