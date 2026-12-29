from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from typing import Optional, Dict, List, Any
from datetime import datetime


class UserCreate(BaseModel):
    """Schema for user registration."""
    name: str = Field(..., min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)


class ProfileUpdate(BaseModel):
    """Profile fields people can change themselves."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(..., min_length=2, max_length=100)

    @field_validator("name")
    @classmethod
    def printable(cls, value: str) -> str:
        if not value.isprintable():
            raise ValueError("Name contains characters that cannot be shown")
        return value


class UserLogin(BaseModel):
    """Schema for user login."""
    email: EmailStr
    password: str


class DesktopCodeRequest(BaseModel):
    challenge: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class DesktopTokenRequest(BaseModel):
    code: str = Field(min_length=1, max_length=128)
    verifier: str = Field(min_length=43, max_length=128)


class TokenResponse(BaseModel):
    """Schema for JWT token response."""
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class VerifyEmailRequest(BaseModel):
    """The emailed token, plus the password chosen at sign-up."""
    token: str = Field(min_length=1, max_length=500)
    password: str = Field(min_length=1, max_length=72)


class RefreshTokenRequest(BaseModel):
    """Schema for token refresh."""
    refresh_token: str


class UserResponse(BaseModel):
    """Schema for user data returned to frontend."""
    id: str
    name: str
    email: str
    created_at: str
    hit_counts: Dict[str, int] = {}
    agent_hits: Dict[str, int] = {}
    storage_used_bytes: int = 0
    storage_limit_bytes: int = 500 * 1024 * 1024
    is_admin: bool = False
    roles: List[str] = []
    daily_queries: Optional[Dict[str, Any]] = None
    avatar: Optional[Dict[str, Any]] = None


class MessageResponse(BaseModel):
    """Generic message response."""
    message: str
    status: str = "success"
