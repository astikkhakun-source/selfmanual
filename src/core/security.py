import hmac
import hashlib
import json
import logging
import re
from typing import Dict, Any, List
from urllib.parse import parse_qsl

logger = logging.getLogger(__name__)


def _stringify_deep(obj: Any) -> Any:
    """Recursively cast leaf values to strings (matching PHP Prodamus Hmac::create)."""
    if isinstance(obj, dict):
        return {str(k): _stringify_deep(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_stringify_deep(v) for v in obj]
    if obj is None:
        return ""
    if isinstance(obj, bool):
        return "1" if obj else ""
    return str(obj)


def _collapse_numeric_dicts(obj: Any) -> Any:
    """Convert contiguous 0..N-1 numeric-key dicts into lists (matching PHP arrays)."""
    if not isinstance(obj, dict):
        return obj

    converted = {k: _collapse_numeric_dicts(v) for k, v in obj.items()}
    if converted and all(isinstance(k, str) and k.isdigit() for k in converted.keys()):
        indices = sorted(int(k) for k in converted.keys())
        if indices == list(range(len(indices))):
            return [converted[str(i)] for i in indices]
    return converted


def parse_prodamus_form_body(body: str) -> Dict[str, Any]:
    """
    Parse PHP-style application/x-www-form-urlencoded payload (e.g. products[0][name]=...)
    into nested dicts/lists without failing on empty values or overlapping keys.
    """
    pairs = parse_qsl(body, keep_blank_values=True, strict_parsing=False)
    root: Dict[str, Any] = {}

    for raw_key, value in pairs:
        match = re.fullmatch(r"([^\[]+)((?:\[[^\]]*\])+)", raw_key)
        if not match:
            root[raw_key] = value
            continue

        top_key = match.group(1)
        bracket_parts: List[str] = re.findall(r"\[([^\]]*)\]", match.group(2))
        keys = [top_key] + bracket_parts

        curr: Any = root
        for idx, part in enumerate(keys[:-1]):
            if part == "":
                # Auto-increment numeric key for [] notation
                next_idx = 0
                while str(next_idx) in curr:
                    next_idx += 1
                part = str(next_idx)

            existing = curr.get(part)
            if not isinstance(existing, dict):
                curr[part] = {}
            curr = curr[part]

        last_key = keys[-1]
        if last_key == "":
            next_idx = 0
            while str(next_idx) in curr:
                next_idx += 1
            last_key = str(next_idx)
        curr[last_key] = value

    result = _collapse_numeric_dicts(root)
    return result if isinstance(result, dict) else {}


def compute_prodamus_signature(data: Dict[str, Any], secret_key: str, escape_slashes: bool = True) -> str:
    """
    Compute HMAC-SHA256 signature for Prodamus payload.
    PHP json_encode escapes '/' as '\\/' by default (escape_slashes=True).
    """
    clean_data = {k: v for k, v in data.items() if k not in ("sign", "signature")}
    stringified = _stringify_deep(clean_data)
    obj_json = json.dumps(
        stringified,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    if escape_slashes:
        obj_json = obj_json.replace("/", "\\/")

    return hmac.new(
        secret_key.encode("utf-8"),
        msg=obj_json.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).hexdigest()


def verify_prodamus_signature(data: Dict[str, Any], secret_key: str) -> bool:
    """
    Verify HMAC-SHA256 signature from Prodamus webhook data.
    Supports both PHP json_encode slash-escaped signatures ('\\/') and unescaped ('/'),
    recursively stringifies leaf values, and strips injected sign/signature keys.
    """
    if not secret_key:
        # In dev mode without secret key, allow testing
        return True

    received_sign = data.get("sign") or data.get("signature")
    if not received_sign or not isinstance(received_sign, str):
        return False

    normalized_sign = received_sign.strip()
    if normalized_sign.lower().startswith("sign:"):
        normalized_sign = normalized_sign[5:].strip()
    normalized_sign = normalized_sign.lower()

    if not normalized_sign:
        return False

    try:
        # 1. Standard Prodamus PHP Hmac::create (escapes '/' -> '\/')
        sig_escaped = compute_prodamus_signature(data, secret_key, escape_slashes=True)
        if hmac.compare_digest(sig_escaped, normalized_sign):
            return True

        # 2. Compatibility with unescaped '/' (e.g. prodamuspy / JSON_UNESCAPED_SLASHES)
        sig_unescaped = compute_prodamus_signature(data, secret_key, escape_slashes=False)
        if hmac.compare_digest(sig_unescaped, normalized_sign):
            return True

        return False
    except Exception as e:
        logger.error(f"Failed to verify Prodamus signature: {e}")
        return False
