"""MinIO / S3 signed URL utilities (optional dependency)."""

import os
from urllib.parse import quote_plus

# Optional: boto3 is the standard way to generate AWS S3 / MinIO presigned URLs.
# If boto3 is not installed the functions below gracefully degrade so the
# rest of the app does not crash.

_BOOTSTRAP = False

try:
    import boto3  # type: ignore[import]

    _BOOTSTRAP = True
except Exception:  # pragma: no cover
    boto3 = None  # type: ignore[assignment]


def is_cloud_storage() -> bool:
    """Return True when the app is configured for cloud backend."""
    from app.core.file_config import STORAGE_BACKEND

    return STORAGE_BACKEND and STORAGE_BACKEND.lower() in {"s3", "minio", "gcs"}


def _s3_client():
    """Lazy‑load an boto3 S3 client once."""
    if not _BOOTSTRAP:
        return None
    return boto3.client("s3")


def generate_signed_url(
    bucket_name: str,
    object_key: str,
    expires_seconds: int = 3600,
) -> str | None:
    """Generate an S3/MinIO presigned URL.

    MinIO is S3‑compatible; the same boto3 API works against both.
    The returned URL is valid for ``expires_seconds`` seconds.

    If boto3 is not available or the call fails the function returns ``None``.
    """
    if not _BOOTSTRAP:
        return None

    try:
        client = _s3_client()
        if not client:
            return None

        # MinIO / S3 presigned URL API
        url = client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket_name, "Key": object_key},
            ExpiresIn=expires_seconds,
        )
        return url
    except Exception:  # pragma: no cover
        return None  # type: ignore[return-value]


# Helper for non‑presigned URL use‑cases (e.g. constructing a
# minimal HTTP path when the backend is local but signed URLs are
# desired for a future cloud migration).
def object_key_from_path(storage_path: str) -> str:
    """Strip any local‐prefix and return the object key.

    This is a no‑op when ``STORAGE_BACKEND`` is already a pure key.
    """
    return os.path.basename(storage_path)  # simple fallback