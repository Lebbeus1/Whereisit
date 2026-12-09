"""
Favorites and search history for Whereisit.

Both are small JSON lists kept in the SQLite `settings` table, so they travel with
the index and need no extra files. Favorites are paths (files or folders); history
is a bounded list of recent queries with a timestamp and result count.
"""
from __future__ import annotations

import json
import time

import database
from applog import get_logger

log = get_logger("store")

FAVORITES_KEY = "favorites"
HISTORY_KEY = "search_history"
HISTORY_LIMIT = 50


def _load_list(key: str) -> list:
    raw = database.get_setting(key)
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        log.warning("settings['%s'] is not valid JSON — resetting it", key)
        return []
    return data if isinstance(data, list) else []


def _save_list(key: str, items: list) -> None:
    database.set_setting(key, json.dumps(items, ensure_ascii=False))


# ── Favorites ─────────────────────────────────────────────────────────────────

def load_favorites() -> list[dict]:
    """[{'path': ..., 'added': ts}, ...] — newest first."""
    out = []
    for item in _load_list(FAVORITES_KEY):
        if isinstance(item, str):                     # tolerate the bare-path form
            out.append({"path": item, "added": 0})
        elif isinstance(item, dict) and item.get("path"):
            out.append({"path": str(item["path"]), "added": item.get("added", 0)})
    out.sort(key=lambda i: i["added"], reverse=True)
    return out


def favorite_paths() -> set[str]:
    return {i["path"].lower() for i in load_favorites()}


def is_favorite(path: str) -> bool:
    return (path or "").lower() in favorite_paths()


def add_favorite(path: str) -> bool:
    path = (path or "").strip()
    if not path:
        return False
    items = _load_list(FAVORITES_KEY)
    if any((i if isinstance(i, str) else i.get("path", "")).lower() == path.lower()
           for i in items):
        return False
    items.append({"path": path, "added": time.time()})
    _save_list(FAVORITES_KEY, items)
    log.info("favorite added: %s", path)
    return True


def remove_favorite(path: str) -> bool:
    items = _load_list(FAVORITES_KEY)
    keep = [i for i in items
            if (i if isinstance(i, str) else i.get("path", "")).lower() != (path or "").lower()]
    if len(keep) == len(items):
        return False
    _save_list(FAVORITES_KEY, keep)
    log.info("favorite removed: %s", path)
    return True


# ── Search history ────────────────────────────────────────────────────────────

def load_history() -> list[dict]:
    """[{'query': ..., 'at': ts, 'results': n}, ...] — newest first."""
    out = []
    for item in _load_list(HISTORY_KEY):
        if isinstance(item, str):
            out.append({"query": item, "at": 0, "results": 0})
        elif isinstance(item, dict) and item.get("query"):
            out.append({"query": str(item["query"]), "at": item.get("at", 0),
                        "results": item.get("results", 0),
                        "total_exact": item.get("total_exact", True)})
    out.sort(key=lambda i: i["at"], reverse=True)
    return out


def push_history(query: str, results: int, *, exact: bool = True) -> None:
    query = (query or "").strip()
    if not query:
        return
    items = [i for i in _load_list(HISTORY_KEY)
             if (i if isinstance(i, str) else i.get("query", "")).lower() != query.lower()]
    items.append({"query": query, "at": time.time(), "results": int(results),
                  "total_exact": exact})
    if len(items) > HISTORY_LIMIT:
        items = sorted(
            items, key=lambda i: (i if isinstance(i, str) else i.get("at", 0)))[-HISTORY_LIMIT:]
    _save_list(HISTORY_KEY, items)


def clear_history() -> None:
    _save_list(HISTORY_KEY, [])
    log.info("search history cleared")
