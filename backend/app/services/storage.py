"""Validated image upload storage supporting both S3-compatible cloud buckets (AWS S3 / R2) and local persistent disks."""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException, UploadFile, status

from app.core.config import get_settings

ALLOWED_MIME_TO_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

SAFE_FILENAME_RE = re.compile(r"^[a-f0-9-]+\.(jpg|png|webp)$", re.IGNORECASE)


def _has_valid_magic_bytes(data: bytes, mime_type: str) -> bool:
    if len(data) < 12:
        return False
    if mime_type == "image/jpeg":
        return data[:3] == b"\xff\xd8\xff"
    if mime_type == "image/png":
        return data[:4] == b"\x89PNG"
    if mime_type == "image/webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def _upload_to_s3_sync(object_key: str, content: bytes, mime_type: str) -> str:
    import boto3

    settings = get_settings()
    bucket = settings.s3_bucket_name.strip()
    if not bucket:
        raise RuntimeError("S3_BUCKET_NAME is required when STORAGE_BACKEND=s3.")

    endpoint = settings.s3_endpoint_url.strip()
    public_base = settings.s3_public_base_url.strip().rstrip("/")
    if endpoint and not public_base:
        raise RuntimeError("S3_PUBLIC_BASE_URL is required when using a custom S3_ENDPOINT_URL (e.g., Cloudflare R2).")

    client_kwargs: dict[str, Any] = {"region_name": settings.s3_region or "us-east-1"}
    if settings.s3_access_key_id.strip() and settings.s3_secret_access_key.strip():
        client_kwargs["aws_access_key_id"] = settings.s3_access_key_id.strip()
        client_kwargs["aws_secret_access_key"] = settings.s3_secret_access_key.strip()
    if endpoint:
        client_kwargs["endpoint_url"] = endpoint

    s3 = boto3.client("s3", **client_kwargs)
    s3.put_object(
        Bucket=bucket,
        Key=object_key,
        Body=content,
        ContentType=mime_type,
        CacheControl="public, max-age=86400",
    )

    if public_base:
        return f"{public_base}/{object_key}"
    return f"https://{bucket}.s3.{settings.s3_region}.amazonaws.com/{object_key}"


async def save_validated_image(upload: UploadFile) -> tuple[str, str, bytes]:
    settings = get_settings()
    mime_type = (upload.content_type or "").lower()
    ext = ALLOWED_MIME_TO_EXT.get(mime_type)
    if not ext:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported image format. Please upload JPEG, PNG, or WebP.",
        )

    content = await upload.read()
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image exceeds the 5 MB maximum upload size.",
        )
    if not _has_valid_magic_bytes(content, mime_type):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content does not match a valid JPEG, PNG, or WebP image.",
        )

    filename = f"{uuid.uuid4()}{ext}"

    # Cloud Object Storage (AWS S3 / Cloudflare R2 / MinIO)
    if settings.storage_backend.lower() == "s3":
        object_key = f"items/{filename}"
        try:
            public_url = await asyncio.to_thread(_upload_to_s3_sync, object_key, content, mime_type)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Cloud image storage upload failed: {exc}",
            ) from exc
        return public_url, mime_type, content

    # Local persistent volume fallback (Docker volume or Render Persistent Disk)
    upload_dir = settings.get_upload_path()
    destination = (upload_dir / filename).resolve()
    if not str(destination).startswith(str(upload_dir) + os.sep):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid upload path.",
        )

    destination.write_bytes(content)
    return f"/api/uploads/{filename}", mime_type, content


def resolve_uploaded_image(filename: str) -> Path:
    safe_name = Path(filename).name
    if not SAFE_FILENAME_RE.match(safe_name):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid image filename.")
    upload_dir = get_settings().get_upload_path()
    resolved = (upload_dir / safe_name).resolve()
    if not str(resolved).startswith(str(upload_dir) + os.sep) or not resolved.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.")
    return resolved
