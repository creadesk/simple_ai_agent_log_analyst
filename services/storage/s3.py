import hashlib
from contextlib import closing

import boto3
from django.conf import settings


class S3ObjectStorage:
    def __init__(self):
        if not settings.OBJECT_STORAGE_S3_BUCKET:
            raise RuntimeError("OBJECT_STORAGE_S3_BUCKET must be set for S3 storage")
        self.bucket = settings.OBJECT_STORAGE_S3_BUCKET
        self.client = boto3.client(
            "s3", endpoint_url=settings.OBJECT_STORAGE_S3_ENDPOINT_URL,
            region_name=settings.OBJECT_STORAGE_S3_REGION,
            aws_access_key_id=settings.OBJECT_STORAGE_S3_ACCESS_KEY or None,
            aws_secret_access_key=settings.OBJECT_STORAGE_S3_SECRET_KEY or None,
        )

    def save(self, key, file_obj):
        digest = hashlib.sha256()
        size = 0
        file_obj.seek(0)
        for chunk in iter(lambda: file_obj.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
        file_obj.seek(0)
        self.client.upload_fileobj(file_obj, self.bucket, key)
        file_obj.seek(0)
        return size, digest.hexdigest()

    def open(self, key):
        return closing(self.client.get_object(Bucket=self.bucket, Key=key)["Body"])

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=key)
