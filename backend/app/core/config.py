import secrets
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "FindIt AI Backend"
    environment: str = "development"
    log_level: str = "INFO"
    api_prefix: str = "/api"

    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db_name: str = "findit_ai"

    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 720

    gemini_api_key: str = ""
    admin_passcode: str = ""

    cors_origins: str = "http://localhost:3000,http://localhost:5173,http://localhost:8080"

    # Storage: "local" (Docker volume / Render disk) or "s3" (AWS S3 / Cloudflare R2)
    storage_backend: str = "local"
    upload_dir: str = "./uploads"
    max_upload_bytes: int = 5 * 1024 * 1024
    s3_bucket_name: str = ""
    s3_region: str = "us-east-1"
    s3_endpoint_url: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_public_base_url: str = ""

    # Firebase Cloud Messaging (server-side service account credentials)
    firebase_service_account_json: str = ""
    firebase_service_account_path: str = ""

    # Computer Vision / Ultralytics YOLO settings
    yolo_model_path: str = "yolo11n.pt"
    yolo_confidence_threshold: float = 0.35
    yolo_low_confidence_cutoff: float = 0.50
    yolo_iou_threshold: float = 0.45
    max_image_dimension: int = 1280

    # CLIP + PyTorch Image Similarity Matching settings
    clip_model_name: str = "ViT-B-32"
    clip_pretrained: str = "openai"
    clip_device: str = "auto"
    clip_similarity_threshold: float = 0.62

    # Sentence Transformers Text Similarity Matching settings
    text_embedding_model_name: str = "all-MiniLM-L6-v2"
    text_embedding_device: str = "auto"
    text_similarity_threshold: float = 0.55

    def get_jwt_secret(self) -> str:
        if self.jwt_secret_key and len(self.jwt_secret_key.strip()) >= 16:
            return self.jwt_secret_key.strip()
        return _EPHEMERAL_JWT_SECRET

    def get_cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def get_upload_path(self) -> Path:
        path = Path(self.upload_dir).resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path


_EPHEMERAL_JWT_SECRET = secrets.token_urlsafe(48)


@lru_cache
def get_settings() -> Settings:
    return Settings()
