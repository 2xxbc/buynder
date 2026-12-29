"""One safe way to read what a browser sent as JSON. A body that is not an object (a list, a number, text) counts as empty, and a field that is
not text counts as empty text, so a strange request gets the route's normal 400 or 401 and never a crash."""
from flask import request


def body():
    """The JSON body as a dict; {} when there is none, it is broken, or it is not an object."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def text(data, key, strip=False):
    """data[key] when it is text, else "" (numbers, lists and objects never count as text)."""
    value = data.get(key) if isinstance(data, dict) else None
    if not isinstance(value, str):
        return ""
    return value.strip() if strip else value
