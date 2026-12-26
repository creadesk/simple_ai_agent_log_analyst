from django.conf import settings
from .local import LocalObjectStorage


def get_storage():
    if settings.OBJECT_STORAGE_BACKEND == "local":
        return LocalObjectStorage()
    if settings.OBJECT_STORAGE_BACKEND == "s3":
        from .s3 import S3ObjectStorage
        return S3ObjectStorage()
    raise ValueError(f"Unsupported OBJECT_STORAGE_BACKEND: {settings.OBJECT_STORAGE_BACKEND}")
