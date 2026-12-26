import hashlib
import json
import math
import re
import urllib.request
from collections import Counter
from urllib.parse import urlsplit
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from apps.analysis.masking import mask_sensitive_text

TOKEN_RE = re.compile(r"[\w.-]+", re.UNICODE)


class HashingEmbeddingProvider:
    name = "hashing"
    model = "token-hash-v1-384"
    dimensions = 384

    def embed(self, texts):
        result = []
        for text in texts:
            tokens = [token.lower() for token in TOKEN_RE.findall(text)][:2000]
            features = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
            vector = [0.0] * self.dimensions
            for feature, count in Counter(features).items():
                digest = hashlib.sha256(feature.encode("utf-8")).digest()
                index = int.from_bytes(digest[:4], "big") % self.dimensions
                sign = 1.0 if digest[4] & 1 else -1.0
                vector[index] += sign * (1.0 + math.log(count))
            norm = math.sqrt(sum(value * value for value in vector))
            if norm:
                vector = [value / norm for value in vector]
            result.append(vector)
        return result


class OpenAICompatibleEmbeddingProvider:
    name = "openai_compatible"

    def __init__(self):
        self.base_url = settings.AI_OPENAI_BASE_URL.rstrip("/")
        if urlsplit(self.base_url).scheme != "https":
            raise ImproperlyConfigured("Externe Embeddings erfordern eine HTTPS-Basis-URL")
        self.api_key = settings.AI_OPENAI_API_KEY
        self.model = settings.AI_EMBEDDING_MODEL
        self.timeout = settings.AI_REQUEST_TIMEOUT_SECONDS
        if not self.api_key or not self.model:
            raise ImproperlyConfigured("AI_OPENAI_API_KEY und AI_EMBEDDING_MODEL müssen gesetzt sein")

    def embed(self, texts):
        if not settings.AI_EXTERNAL_ENABLED or not settings.AI_MASK_SENSITIVE_DATA:
            raise ImproperlyConfigured("Externe Embeddings erfordern AI_EXTERNAL_ENABLED und AI_MASK_SENSITIVE_DATA")
        masked = [mask_sensitive_text(text) for text in texts]
        payload = {"model": self.model, "input": masked}
        request = urllib.request.Request(
            f"{self.base_url}/embeddings", data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            data = json.loads(response.read())["data"]
        return [item["embedding"] for item in sorted(data, key=lambda item: item["index"])]


def get_embedding_provider():
    name = settings.AI_EMBEDDING_PROVIDER
    if name == "hashing":
        return HashingEmbeddingProvider()
    if name == "openai_compatible":
        return OpenAICompatibleEmbeddingProvider()
    raise ImproperlyConfigured(f"Unbekannter AI_EMBEDDING_PROVIDER: {name}")


def cosine_similarity(left, right):
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)
