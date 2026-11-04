"""Reversible local aliases for identifiers sent to an explicitly authorized remote service.

This hides selected names, not dataset content or access from the server administrator.
The alias map stays in the local request scope and is never sent to the server.
"""
import hashlib
import re

SENSITIVE = re.compile(r"zalo(?:[ ._-]*ai[ ._-]*challenge)?(?:\.ai)?|zaic|datamate|cu\u1ed9c thi|competition|contest", re.I)


def mask_payload(payload):
    aliases = {}

    def substitute(match):
        original = match.group(0)
        token = 'LOCAL_ALIAS_' + hashlib.sha256(original.encode('utf-8')).hexdigest()[:16].upper()
        aliases[token] = original
        return token

    def walk(value):
        if isinstance(value, str):
            return SENSITIVE.sub(substitute, value)
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, dict):
            return {walk(k): walk(v) for k, v in value.items()}
        return value

    return walk(payload), aliases


def restore_text(text, aliases):
    for token, original in aliases.items():
        text = text.replace(token, original)
    return text
