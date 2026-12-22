import os
import sqlite3
from typing import Optional, Dict, Any, List
import json

DATA_DIR = os.getenv("DATA_DIR", "/app/data")
DB_PATH = os.path.join(DATA_DIR, "notas.db")


def get_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = get_db()
    cursor = conn.cursor()

    # User configurations table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_configs (
        username TEXT PRIMARY KEY,
        repo_url TEXT NOT NULL,
        repo_owner TEXT NOT NULL,
        repo_name TEXT NOT NULL,
        branch TEXT NOT NULL DEFAULT 'main',
        notes_path TEXT NOT NULL DEFAULT '',
        github_token TEXT NOT NULL DEFAULT '',
        author_name TEXT DEFAULT '',
        author_email TEXT DEFAULT '',
        initial_note TEXT DEFAULT '',
        sync_interval_hours INTEGER NOT NULL DEFAULT 4,
        last_synced_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # Migrations for existing db
    cursor.execute("PRAGMA table_info(user_configs)")
    columns = [dict(col)["name"] for col in cursor.fetchall()]
    if "initial_note" not in columns:
        cursor.execute("ALTER TABLE user_configs ADD COLUMN initial_note TEXT DEFAULT ''")
    if "sync_interval_hours" not in columns:
        cursor.execute("ALTER TABLE user_configs ADD COLUMN sync_interval_hours INTEGER NOT NULL DEFAULT 4")

    # Notes cache table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS notes_cache (
        username TEXT NOT NULL,
        file_path TEXT NOT NULL,
        sha TEXT NOT NULL,
        note_id TEXT,
        title TEXT NOT NULL,
        date TEXT,
        filetags TEXT,
        content TEXT NOT NULL,
        rendered_html TEXT,
        outgoing_links TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (username, file_path)
    )
    """)

    # Indexes for fast lookup and backlinks
    cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_notes_user_id ON notes_cache(username, note_id)
    """)
    cursor.execute("""
    CREATE INDEX IF NOT EXISTS idx_notes_user_title ON notes_cache(username, title)
    """)

    conn.commit()
    conn.close()


def get_user_config(username: str) -> Optional[Dict[str, Any]]:
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM user_configs WHERE username = ?", (username,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return dict(row)
    return None


def get_all_user_configs() -> List[Dict[str, Any]]:
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM user_configs")
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def save_user_config(
    username: str,
    repo_url: str,
    repo_owner: str,
    repo_name: str,
    branch: str,
    notes_path: str,
    github_token: str,
    author_name: str = "",
    author_email: str = "",
    initial_note: str = "",
    sync_interval_hours: int = 4
):
    interval_val = max(0, int(sync_interval_hours)) if sync_interval_hours is not None else 4
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO user_configs (
        username, repo_url, repo_owner, repo_name, branch, notes_path,
        github_token, author_name, author_email, initial_note, sync_interval_hours, updated_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
    ON CONFLICT(username) DO UPDATE SET
        repo_url = excluded.repo_url,
        repo_owner = excluded.repo_owner,
        repo_name = excluded.repo_name,
        branch = excluded.branch,
        notes_path = excluded.notes_path,
        github_token = excluded.github_token,
        author_name = excluded.author_name,
        author_email = excluded.author_email,
        initial_note = excluded.initial_note,
        sync_interval_hours = excluded.sync_interval_hours,
        updated_at = CURRENT_TIMESTAMP
    """, (
        username, repo_url, repo_owner, repo_name, branch, notes_path,
        github_token, author_name, author_email, initial_note, interval_val
    ))
    conn.commit()
    conn.close()


def update_user_sync_time(username: str):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE user_configs SET last_synced_at = CURRENT_TIMESTAMP WHERE username = ?
    """, (username,))
    conn.commit()
    conn.close()


def get_all_notes_meta(username: str) -> List[Dict[str, Any]]:
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT file_path, sha, note_id, title, date, filetags, updated_at
    FROM notes_cache
    WHERE username = ?
    ORDER BY title COLLATE NOCASE ASC
    """, (username,))
    rows = cursor.fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        try:
            d["tags_list"] = json.loads(d.get("filetags") or "[]")
        except Exception:
            d["tags_list"] = []
        result.append(d)
    return result


def get_note_by_path(username: str, file_path: str) -> Optional[Dict[str, Any]]:
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT * FROM notes_cache WHERE username = ? AND file_path = ?
    """, (username, file_path))
    row = cursor.fetchone()
    conn.close()
    if row:
        d = dict(row)
        try:
            d["tags_list"] = json.loads(d.get("filetags") or "[]")
        except Exception:
            d["tags_list"] = []
        try:
            d["outgoing_links_list"] = json.loads(d.get("outgoing_links") or "[]")
        except Exception:
            d["outgoing_links_list"] = []
        return d
    return None


def get_note_by_id(username: str, note_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT * FROM notes_cache WHERE username = ? AND note_id = ?
    """, (username, note_id))
    row = cursor.fetchone()
    conn.close()
    if row:
        d = dict(row)
        try:
            d["tags_list"] = json.loads(d.get("filetags") or "[]")
        except Exception:
            d["tags_list"] = []
        try:
            d["outgoing_links_list"] = json.loads(d.get("outgoing_links") or "[]")
        except Exception:
            d["outgoing_links_list"] = []
        return d
    return None


def get_backlinks_for_note(username: str, note_id: str) -> List[Dict[str, Any]]:
    """Returns all notes that contain a link to this note_id"""
    if not note_id:
        return []
    conn = get_db()
    cursor = conn.cursor()
    # Query notes where outgoing_links JSON contains the note_id
    search_pattern = f'%"{note_id}"%'
    cursor.execute("""
    SELECT file_path, note_id, title, date, filetags
    FROM notes_cache
    WHERE username = ? AND outgoing_links LIKE ?
    ORDER BY title COLLATE NOCASE ASC
    """, (username, search_pattern))
    rows = cursor.fetchall()
    conn.close()
    result = []
    for r in rows:
        d = dict(r)
        try:
            d["tags_list"] = json.loads(d.get("filetags") or "[]")
        except Exception:
            d["tags_list"] = []
        result.append(d)
    return result


def get_orphan_notes(username: str, exclude_file_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Returns notes that have no incoming links from any other note (excluding exclude_file_path)."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT file_path, note_id, title, date, filetags, outgoing_links
    FROM notes_cache
    WHERE username = ?
    ORDER BY title COLLATE NOCASE ASC
    """, (username,))
    rows = cursor.fetchall()
    conn.close()

    all_notes = []
    all_target_ids = set()
    id_map = {}
    for r in rows:
        d = dict(r)
        try:
            d["tags_list"] = json.loads(d.get("filetags") or "[]")
        except Exception:
            d["tags_list"] = []
        try:
            d["outgoing_links_list"] = json.loads(d.get("outgoing_links") or "[]")
        except Exception:
            d["outgoing_links_list"] = []
        all_notes.append(d)
        if d.get("note_id"):
            id_map[d["note_id"]] = {
                "file_path": d["file_path"],
                "note_id": d["note_id"],
                "title": d["title"]
            }
        for tid in d["outgoing_links_list"]:
            all_target_ids.add(tid)

    orphans = []
    for n in all_notes:
        if exclude_file_path and n["file_path"] == exclude_file_path:
            continue
        if n.get("note_id") and n["note_id"] in all_target_ids:
            continue

        outgoing_resolved = []
        for tid in n["outgoing_links_list"]:
            if tid in id_map:
                outgoing_resolved.append(id_map[tid])

        orphans.append({
            "file_path": n["file_path"],
            "note_id": n.get("note_id"),
            "title": n["title"],
            "date": n.get("date"),
            "tags_list": n.get("tags_list", []),
            "outgoing": outgoing_resolved,
            "outgoing_count": len(outgoing_resolved)
        })
    return orphans


def upsert_cached_note(
    username: str,
    file_path: str,
    sha: str,
    note_id: Optional[str],
    title: str,
    date: Optional[str],
    filetags: List[str],
    content: str,
    rendered_html: str,
    outgoing_links: List[str]
):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO notes_cache (
        username, file_path, sha, note_id, title, date, filetags,
        content, rendered_html, outgoing_links, updated_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
    ON CONFLICT(username, file_path) DO UPDATE SET
        sha = excluded.sha,
        note_id = excluded.note_id,
        title = excluded.title,
        date = excluded.date,
        filetags = excluded.filetags,
        content = excluded.content,
        rendered_html = excluded.rendered_html,
        outgoing_links = excluded.outgoing_links,
        updated_at = CURRENT_TIMESTAMP
    """, (
        username,
        file_path,
        sha,
        note_id,
        title,
        date,
        json.dumps(filetags),
        content,
        rendered_html,
        json.dumps(outgoing_links)
    ))
    conn.commit()
    conn.close()


def delete_cached_note(username: str, file_path: str):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    DELETE FROM notes_cache WHERE username = ? AND file_path = ?
    """, (username, file_path))
    conn.commit()
    conn.close()


def delete_cached_notes_not_in_list(username: str, valid_file_paths: List[str]):
    conn = get_db()
    cursor = conn.cursor()
    if not valid_file_paths:
        cursor.execute("DELETE FROM notes_cache WHERE username = ?", (username,))
    else:
        placeholders = ",".join("?" for _ in valid_file_paths)
        cursor.execute(f"""
        DELETE FROM notes_cache
        WHERE username = ? AND file_path NOT IN ({placeholders})
        """, [username] + valid_file_paths)
    conn.commit()
    conn.close()
