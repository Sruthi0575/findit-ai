import secrets
from typing import Any

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.core.config import get_settings
from app.core.rate_limit import auth_rate_limiter
from app.core.security import (
    clear_auth_cookie,
    create_access_token,
    get_current_token_payload,
    get_current_user,
    hash_password,
    needs_password_rehash,
    revoke_token,
    set_auth_cookie,
    validate_password_strength,
    verify_constant_time,
    verify_password,
)
from app.db.mongodb import get_database
from app.models.documents import serialize_user, utc_now_iso
from app.schemas.schemas import (
    AdminSetupRequest,
    ChangePasswordRequest,
    LoginRequest,
    ProfileUpdateRequest,
    RegisterRequest,
)

router = APIRouter(tags=["Authentication & Profile"])


@router.get("/auth/admin-status")
async def get_admin_status() -> dict[str, bool]:
    settings = get_settings()
    db = get_database()
    admin_exists = (await db.users.count_documents({"role": "admin"}, limit=1)) > 0
    passcode_required = bool(settings.admin_passcode and settings.admin_passcode.strip())
    return {
        "adminExists": admin_exists,
        "passcodeRequired": passcode_required,
        "canClaimInitialAdmin": not passcode_required and not admin_exists,
    }


@router.post(
    "/auth/register",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limiter)],
)
async def register_student(payload: RegisterRequest, response: Response) -> dict[str, Any]:
    validate_password_strength(payload.password)
    db = get_database()
    email = payload.email.strip().lower()
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    # Always assign "student" role server-side; ignore any client-supplied role
    doc = {
        "fullName": payload.fullName.strip(),
        "email": email,
        "passwordHash": hash_password(payload.password),
        "role": "student",
        "campusId": payload.campusId.strip() or f"STU-{secrets.randbelow(899999) + 100000}",
        "department": payload.department.strip() or "General Studies",
        "phone": payload.phone.strip(),
        "createdAt": utc_now_iso(),
    }
    result = await db.users.insert_one(doc)
    doc["_id"] = result.inserted_id
    user = serialize_user(doc)
    token = create_access_token(user["id"], user["email"], user["role"])
    set_auth_cookie(response, token)
    return {"access_token": token, "token_type": "bearer", "user": user}


@router.post(
    "/auth/admin-setup",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limiter)],
)
async def setup_admin(payload: AdminSetupRequest, response: Response) -> dict[str, Any]:
    validate_password_strength(payload.password)
    settings = get_settings()
    db = get_database()
    admin_exists = (await db.users.count_documents({"role": "admin"}, limit=1)) > 0
    env_passcode = settings.admin_passcode.strip()

    if env_passcode:
        if not payload.adminPasscode or not verify_constant_time(payload.adminPasscode.strip(), env_passcode):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid campus administrator passcode.",
            )
    elif admin_exists:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Initial administrator account is already claimed. Sign in or configure ADMIN_PASSCODE.",
        )

    email = payload.email.strip().lower()
    if await db.users.find_one({"email": email}):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    doc = {
        "fullName": payload.fullName.strip(),
        "email": email,
        "passwordHash": hash_password(payload.password),
        "role": "admin",
        "campusId": f"ADM-{secrets.randbelow(8999) + 1000}",
        "department": payload.department.strip() or "Campus Security & Operations",
        "phone": payload.phone.strip(),
        "createdAt": utc_now_iso(),
    }
    result = await db.users.insert_one(doc)
    doc["_id"] = result.inserted_id
    user = serialize_user(doc)
    token = create_access_token(user["id"], user["email"], user["role"])
    set_auth_cookie(response, token)
    return {"access_token": token, "token_type": "bearer", "user": user}


async def _authenticate_user(
    payload: LoginRequest,
    response: Response,
    required_role: str | None = None,
) -> dict[str, Any]:
    db = get_database()
    email = payload.email.strip().lower()
    user_doc = await db.users.find_one({"email": email})
    if not user_doc or not verify_password(payload.password, user_doc["passwordHash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if required_role and user_doc.get("role") != required_role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "This account does not have administrator privileges."
                if required_role == "admin"
                else "Please use the Administrator Login portal for admin accounts."
            ),
        )
    # Transparently upgrade legacy scrypt or older Argon2id hashes upon successful login
    if needs_password_rehash(user_doc["passwordHash"]):
        await db.users.update_one(
            {"_id": user_doc["_id"]},
            {"$set": {"passwordHash": hash_password(payload.password)}},
        )
    user = serialize_user(user_doc)
    token = create_access_token(user["id"], user["email"], user["role"])
    set_auth_cookie(response, token)
    return {"access_token": token, "token_type": "bearer", "user": user}


@router.post("/auth/login", dependencies=[Depends(auth_rate_limiter)])
async def login(payload: LoginRequest, response: Response) -> dict[str, Any]:
    return await _authenticate_user(payload, response, required_role=None)


@router.post("/auth/student/login", dependencies=[Depends(auth_rate_limiter)])
async def student_login(payload: LoginRequest, response: Response) -> dict[str, Any]:
    return await _authenticate_user(payload, response, required_role="student")


@router.post("/auth/admin/login", dependencies=[Depends(auth_rate_limiter)])
async def admin_login(payload: LoginRequest, response: Response) -> dict[str, Any]:
    return await _authenticate_user(payload, response, required_role="admin")


@router.post("/auth/logout")
async def logout(
    response: Response,
    token_payload: dict[str, Any] = Depends(get_current_token_payload),
) -> dict[str, str]:
    await revoke_token(token_payload["jti"], int(token_payload["exp"]))
    clear_auth_cookie(response)
    return {"message": "Signed out successfully. Access token revoked."}


@router.post("/auth/change-password", dependencies=[Depends(auth_rate_limiter)])
async def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    current_user: dict[str, Any] = Depends(get_current_user),
    token_payload: dict[str, Any] = Depends(get_current_token_payload),
) -> dict[str, Any]:
    validate_password_strength(payload.newPassword)
    db = get_database()
    user_doc = await db.users.find_one({"_id": ObjectId(current_user["id"])})
    if not user_doc or not verify_password(payload.currentPassword, user_doc["passwordHash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )

    await db.users.update_one(
        {"_id": user_doc["_id"]},
        {"$set": {"passwordHash": hash_password(payload.newPassword)}},
    )
    # Revoke the previous JWT and issue a rotated session token
    await revoke_token(token_payload["jti"], int(token_payload["exp"]))
    fresh_token = create_access_token(current_user["id"], current_user["email"], current_user["role"])
    set_auth_cookie(response, fresh_token)
    return {
        "message": "Password updated successfully.",
        "access_token": fresh_token,
        "token_type": "bearer",
    }


@router.get("/auth/me")
async def get_me(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": current_user}


@router.get("/profile")
async def get_profile(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    db = get_database()
    user_id = current_user["id"]
    user_oid = ObjectId(user_id)
    my_items = await db.items.find({"$or": [{"userId": user_oid}, {"reportedBy": user_id}]}).to_list(length=500)
    my_claims = await db.claims.find({"$or": [{"userId": user_oid}, {"claimantId": user_id}]}).to_list(length=500)
    return {
        "user": current_user,
        "stats": {
            "reportsFiled": len(my_items),
            "lostReports": sum(1 for i in my_items if i["type"] == "lost"),
            "foundReports": sum(1 for i in my_items if i["type"] == "found"),
            "claimsSubmitted": len(my_claims),
            "itemsRecovered": sum(1 for i in my_items if i["status"] == "recovered")
            + sum(1 for c in my_claims if c["status"] == "approved"),
        },
    }


@router.put("/profile")
async def update_profile(
    payload: ProfileUpdateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_database()
    await db.users.update_one(
        {"_id": ObjectId(current_user["id"])},
        {
            "$set": {
                "fullName": payload.fullName.strip(),
                "campusId": payload.campusId.strip(),
                "department": payload.department.strip(),
                "phone": payload.phone.strip(),
            }
        },
    )
    updated = await db.users.find_one({"_id": ObjectId(current_user["id"])})
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return {"user": serialize_user(updated)}
