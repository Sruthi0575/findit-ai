from typing import Literal
from pydantic import BaseModel, EmailStr, Field

VALID_CATEGORIES = (
    "Electronics",
    "ID Cards & Keys",
    "Bags & Backpacks",
    "Books & Notes",
    "Clothing & Accessories",
    "Water Bottles & Gear",
    "Other",
)


class RegisterRequest(BaseModel):
    fullName: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    campusId: str = Field(default="", max_length=60)
    department: str = Field(default="General Studies", max_length=100)
    phone: str = Field(default="", max_length=40)


class AdminSetupRequest(BaseModel):
    fullName: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    adminPasscode: str = Field(default="", max_length=128)
    department: str = Field(default="Campus Security & Operations", max_length=100)
    phone: str = Field(default="", max_length=40)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class ProfileUpdateRequest(BaseModel):
    fullName: str = Field(..., min_length=2, max_length=120)
    campusId: str = Field(default="", max_length=60)
    department: str = Field(default="", max_length=100)
    phone: str = Field(default="", max_length=40)


class ChangePasswordRequest(BaseModel):
    currentPassword: str = Field(..., min_length=1, max_length=128)
    newPassword: str = Field(..., min_length=8, max_length=128)


class RunMatchRequest(BaseModel):
    itemId: str | None = Field(default=None, max_length=80)


class InitiateClaimRequest(BaseModel):
    matchId: str = Field(..., min_length=1, max_length=80)


class VerificationAnswerItem(BaseModel):
    id: str = Field(..., min_length=1, max_length=80)
    answer: str = Field(..., min_length=2, max_length=600)


class SubmitVerificationRequest(BaseModel):
    answers: list[VerificationAnswerItem] = Field(..., min_length=1, max_length=5)


class AdminClaimDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    adminNote: str = Field(default="", max_length=500)
