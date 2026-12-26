import hashlib
import hmac
import ipaddress
import json
import re
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


DEFAULT_PATTERNS = [
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", re.I)),
    ("authorization", re.compile(r"(?i)\bAuthorization\s*:\s*(?:Basic|Bearer)\s+[A-Za-z0-9._~+/-]+=*")),
    ("bearer", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")),
    ("credential", re.compile(r"""(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|client[_-]?secret|private[_-]?key|authorization|aws_access_key_id|aws_secret_access_key|refresh_token|connection_string|dsn)(\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;]+)""")),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b")),
    ("email", re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)),
    ("ip_address", re.compile(r"(?<![\w.])(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}(?![\w.])")),
    ("ipv6_candidate", re.compile(r"(?<![\w:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}(?![\w:])", re.I)),
    ("url_credentials", re.compile(r"(?i)(https?://)[^:/@\s]+:[^@/\s]+@")),
]


def _extra_patterns():
    raw = getattr(settings, "AI_MASK_EXTRA_REGEXES", "[]")
    try:
        pairs = json.loads(raw)
        if not isinstance(pairs, list):
            raise ValueError("must be a JSON list")
        return [(str(item[0]), re.compile(str(item[1]), re.I)) for item in pairs]
    except (ValueError, TypeError, IndexError, re.error) as exc:
        raise ImproperlyConfigured("AI_MASK_EXTRA_REGEXES must be a JSON list of [name, regex] pairs") from exc


def mask_sensitive_text(text):
    result = str(text)
    for label, pattern in [*DEFAULT_PATTERNS, *_extra_patterns()]:
        if label == "credential":
            result = pattern.sub(lambda match: f"{match.group(1)}{match.group(2)}[MASKED]", result)
        elif label == "url_credentials":
            result = pattern.sub(r"\1[MASKED]@", result)
        elif label in {"ip_address", "ipv6_candidate"}:
            def pseudonym(match):
                value = match.group(0)
                try:
                    canonical = ipaddress.ip_address(value).compressed
                except ValueError:
                    return value
                digest = hmac.new(settings.SECRET_KEY.encode("utf-8"), canonical.encode("ascii"), hashlib.sha256).hexdigest()[:10]
                return f"[MASKED:IP:{digest}]"
            result = pattern.sub(pseudonym, result)
        else:
            result = pattern.sub(f"[MASKED:{label}]", result)
    return result
