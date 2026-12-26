import hashlib
from pathlib import Path
from typing import BinaryIO

from django.conf import settings


class LocalObjectStorage:
    def __init__(self, root=None):
        self.root = Path(root or settings.OBJECT_STORAGE_LOCAL_ROOT).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key):
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("Invalid storage key")
        return path

    def save(self, key: str, file_obj: BinaryIO) -> tuple[int, str]:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        file_obj.seek(0)
        with path.open("xb") as target:
            for chunk in iter(lambda: file_obj.read(1024 * 1024), b""):
                target.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        file_obj.seek(0)
        return size, digest.hexdigest()

    def open(self, key: str):
        return self._path(key).open("rb")

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)
