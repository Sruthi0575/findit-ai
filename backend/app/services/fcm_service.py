"""Secure server-side Firebase Cloud Messaging (FCM) service with error handling and stale token detection."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger("findit.fcm")

_fcm_lock = threading.Lock()
_fcm_initialized = False
_fcm_available = False

# FCM error codes indicating a token is permanently invalid and should be pruned
PERMANENT_INVALID_ERROR_CODES = {
    "UNREGISTERED",
    "INVALID_ARGUMENT",
    "SENDER_ID_MISMATCH",
    "registration-token-not-registered",
    "invalid-registration-token",
    "mismatched-credential",
}


def initialize_fcm() -> bool:
    """Lazily initialize firebase-admin from server-only env vars (never exposed to frontend)."""
    global _fcm_initialized, _fcm_available
    if _fcm_initialized:
        return _fcm_available

    with _fcm_lock:
        if _fcm_initialized:
            return _fcm_available

        settings = get_settings()
        raw_json = settings.firebase_service_account_json.strip()
        cred_path = settings.firebase_service_account_path.strip()

        if not raw_json and not cred_path:
            _fcm_initialized = True
            _fcm_available = False
            logger.info("FCM credentials not configured; push delivery disabled (in-app & WebSocket remain active).")
            return False

        try:
            import firebase_admin
            from firebase_admin import credentials

            if not firebase_admin._apps:
                if raw_json:
                    service_info = json.loads(raw_json)
                    cred = credentials.Certificate(service_info)
                else:
                    resolved = Path(cred_path).resolve()
                    if not resolved.is_file():
                        raise FileNotFoundError("Configured FIREBASE_SERVICE_ACCOUNT_PATH does not exist.")
                    cred = credentials.Certificate(str(resolved))
                firebase_admin.initialize_app(cred)

            _fcm_available = True
            logger.info("Firebase Cloud Messaging initialized successfully.")
        except Exception as exc:
            _fcm_available = False
            logger.warning("Failed to initialize Firebase Cloud Messaging: %s", exc)
        finally:
            _fcm_initialized = True

        return _fcm_available


def is_fcm_configured() -> bool:
    settings = get_settings()
    return bool(
        settings.firebase_service_account_json.strip()
        or settings.firebase_service_account_path.strip()
    )


def _is_permanent_token_error(exc: Exception | None) -> bool:
    if exc is None:
        return False
    code = str(getattr(exc, "code", "") or "").upper()
    name = exc.__class__.__name__
    msg = str(exc).lower()
    if code in PERMANENT_INVALID_ERROR_CODES or name in ("UnregisteredError", "SenderIdMismatchError"):
        return True
    return "not a valid fcm registration token" in msg or "requested entity was not found" in msg


def send_push_notification(
    device_tokens: list[str],
    title: str,
    body: str,
    data: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Send multicast FCM push notifications and return delivery counts plus invalid tokens to prune."""
    tokens = list(dict.fromkeys([t.strip() for t in device_tokens if isinstance(t, str) and len(t.strip()) >= 20]))
    if not tokens:
        return {"sent": 0, "failed": 0, "invalidTokens": [], "skipped": True}
    if not initialize_fcm():
        return {"sent": 0, "failed": 0, "invalidTokens": [], "skipped": True}

    safe_data = {str(k): str(v)[:200] for k, v in (data or {}).items()}
    total_sent = 0
    total_failed = 0
    invalid_tokens: list[str] = []
    errors: list[str] = []

    try:
        from firebase_admin import messaging

        # FCM multicast accepts up to 500 tokens per batch
        for start in range(0, len(tokens), 500):
            batch = tokens[start : start + 500]
            message = messaging.MulticastMessage(
                notification=messaging.Notification(title=title[:140], body=body[:240]),
                data=safe_data,
                tokens=batch,
                webpush=messaging.WebpushConfig(
                    notification=messaging.WebpushNotification(
                        title=title[:140],
                        body=body[:240],
                        tag=safe_data.get("notificationId") or safe_data.get("type", "findit-alert"),
                    ),
                    fcm_options=messaging.WebpushFCMOptions(link=safe_data.get("link", "/notifications")),
                ),
            )
            response = messaging.send_each_for_multicast(message)
            total_sent += response.success_count
            total_failed += response.failure_count

            for idx, send_resp in enumerate(response.responses):
                if not send_resp.success:
                    exc = send_resp.exception
                    if _is_permanent_token_error(exc):
                        invalid_tokens.append(batch[idx])
                    elif exc is not None:
                        errors.append(f"{exc.__class__.__name__}: {exc}")

        if invalid_tokens:
            logger.info("FCM reported %d stale/unregistered device token(s) for cleanup.", len(invalid_tokens))
        return {
            "sent": total_sent,
            "failed": total_failed,
            "invalidTokens": invalid_tokens,
            "errors": errors,
            "skipped": False,
        }
    except Exception as exc:
        logger.error("FCM multicast push failure: %s", exc)
        return {
            "sent": total_sent,
            "failed": len(tokens) - total_sent,
            "invalidTokens": invalid_tokens,
            "errors": [str(exc)],
            "skipped": False,
        }
