import asyncio
import os
import json
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional
import database
import github_client
import org_parser

_user_sync_locks: Dict[str, asyncio.Lock] = {}


def _get_user_lock(username: str) -> asyncio.Lock:
    lock = _user_sync_locks.get(username)
    if lock is None:
        lock = asyncio.Lock()
        _user_sync_locks[username] = lock
    return lock


async def sync_user_notes(username: str) -> Dict[str, Any]:
    """
    Synchronizes the user's GitHub repository notes with the local SQLite cache.
    Uses SHA comparison to only download modified or new files.
    """
    async with _get_user_lock(username):
        return await _sync_user_notes_locked(username)


async def _sync_user_notes_locked(username: str) -> Dict[str, Any]:
    config = database.get_user_config(username)
    if not config or not config.get("repo_owner") or not config.get("repo_name"):
        return {"success": False, "error": "Repositorio no configurado para este usuario"}

    owner = config["repo_owner"]
    repo = config["repo_name"]
    branch = config.get("branch") or "main"
    token = config.get("github_token") or ""
    notes_path = (config.get("notes_path") or "").strip().strip("/")

    # 1. Fetch git tree recursively
    try:
        tree = await github_client.fetch_repo_tree(token, owner, repo, branch)
    except Exception as e:
        return {"success": False, "error": f"Error al conectar con GitHub: {str(e)}"}

    # 2. Filter tree for .org files inside notes_path
    org_files: List[Dict[str, Any]] = []
    for item in tree:
        path = item.get("path", "")
        if item.get("type") != "blob" or not path.endswith(".org"):
            continue
        if notes_path:
            if not (path == notes_path or path.startswith(notes_path + "/")):
                continue
        org_files.append(item)

    # 3. Get existing cached files to compare SHAs
    existing_notes = {n["file_path"]: n for n in database.get_all_notes_meta(username)}

    downloaded = 0
    cached = 0
    valid_paths: List[str] = []
    failed_paths: List[str] = []

    # Map ID -> Title to resolve links properly
    id_to_title: Dict[str, str] = {n["note_id"]: n["title"] for n in existing_notes.values() if n.get("note_id")}

    # Process files (concurrency limited to 5 to avoid GitHub rate limits or connection spam)
    semaphore = asyncio.Semaphore(5)

    async def process_file(item: Dict[str, Any]):
        nonlocal downloaded, cached
        fpath = item["path"]
        fsha = item["sha"]
        valid_paths.append(fpath)

        # Check if already cached with exact same SHA
        existing = existing_notes.get(fpath)
        if existing and existing.get("sha") == fsha:
            cached += 1
            return

        async with semaphore:
            try:
                content, sha = await github_client.fetch_file(token, owner, repo, fpath, branch)
                meta = org_parser.extract_org_metadata(content, filename=os.path.basename(fpath))
                links = org_parser.extract_outgoing_links(content)
                html = org_parser.render_org_to_html(content, id_to_title)

                if meta.get("note_id"):
                    id_to_title[meta["note_id"]] = meta["title"]

                database.upsert_cached_note(
                    username=username,
                    file_path=fpath,
                    sha=sha,
                    note_id=meta.get("note_id"),
                    title=meta["title"],
                    date=meta.get("date"),
                    filetags=meta.get("filetags") or [],
                    content=content,
                    rendered_html=html,
                    outgoing_links=links
                )
                downloaded += 1
            except Exception as ex:
                failed_paths.append(fpath)
                print(f"[SYNC ERROR] Could not fetch {fpath}: {ex}")

    # Run tasks
    tasks = [process_file(item) for item in org_files]
    if tasks:
        await asyncio.gather(*tasks)

    # 4. Clean up deleted notes
    database.delete_cached_notes_not_in_list(username, valid_paths)
    deleted = len(existing_notes) - cached

    database.update_user_sync_time(username)

    return {
        "success": True,
        "total": len(org_files),
        "downloaded": downloaded,
        "cached": cached,
        "deleted": max(0, deleted),
        "failed": failed_paths
    }


def is_sync_due(config: Dict[str, Any], now_utc: Optional[datetime] = None) -> bool:
    """Returns True if automatic sync is enabled (> 0h) and elapsed time >= interval."""
    if not config or not config.get("repo_owner") or not config.get("repo_name"):
        return False

    raw_interval = config.get("sync_interval_hours")
    try:
        interval_hours = int(raw_interval) if raw_interval is not None else 4
    except (TypeError, ValueError):
        interval_hours = 4

    if interval_hours <= 0:
        return False

    last_synced = config.get("last_synced_at")
    if not last_synced:
        return True

    if now_utc is None:
        now_utc = datetime.now(timezone.utc)

    try:
        last_dt = datetime.strptime(str(last_synced), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        try:
            last_dt = datetime.fromisoformat(str(last_synced))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return True

    return (now_utc - last_dt) >= timedelta(hours=interval_hours)


async def run_due_syncs() -> None:
    """Checks all configured users and synchronizes those whose interval has elapsed."""
    configs = database.get_all_user_configs()
    now_utc = datetime.now(timezone.utc)
    for cfg in configs:
        if is_sync_due(cfg, now_utc=now_utc):
            username = cfg["username"]
            try:
                res = await sync_user_notes(username)
                if res.get("success"):
                    print(
                        f"[AUTO-SYNC] {username}: {res.get('total', 0)} notas "
                        f"({res.get('downloaded', 0)} actualizadas, {res.get('cached', 0)} en caché)"
                    )
                else:
                    print(f"[AUTO-SYNC WARN] {username}: {res.get('error')}")
            except Exception as ex:
                print(f"[AUTO-SYNC ERROR] {username}: {ex}")


def get_graph_data(username: str) -> Dict[str, Any]:
    """
    Builds nodes and edges for vis-network graph visualization of org-roam notes.
    """
    notes = database.get_all_notes_meta(username)
    all_notes_full = [database.get_note_by_path(username, n["file_path"]) for n in notes]

    # Map ID -> Note
    id_map = {}
    path_map = {}
    for n in all_notes_full:
        if not n:
            continue
        path_map[n["file_path"]] = n
        if n.get("note_id"):
            id_map[n["note_id"]] = n

    nodes = []
    edges = []
    edge_set = set()

    # Calculate connection degrees
    connections: Dict[str, int] = {n["file_path"]: 0 for n in all_notes_full if n}

    for n in all_notes_full:
        if not n:
            continue
        src_id = n.get("note_id")
        links = n.get("outgoing_links_list") or []

        for target_id in links:
            if target_id in id_map:
                target_note = id_map[target_id]
                edge_key = (n["file_path"], target_note["file_path"])
                if edge_key not in edge_set:
                    edge_set.add(edge_key)
                    edges.append({
                        "from": n["file_path"],
                        "to": target_note["file_path"],
                        "arrows": "to"
                    })
                    connections[n["file_path"]] = connections.get(n["file_path"], 0) + 1
                    connections[target_note["file_path"]] = connections.get(target_note["file_path"], 0) + 1

    for n in all_notes_full:
        if not n:
            continue
        deg = connections.get(n["file_path"], 0)
        tags = n.get("tags_list") or []
        first_tag = tags[0] if tags else "nota"

        nodes.append({
            "id": n["file_path"],
            "label": n["title"],
            "title": f"<div style='font-weight:700;font-size:0.95rem;color:#38bdf8;margin-bottom:4px;'>{n['title']}</div><div style='color:#94a3b8;font-size:0.8rem;margin-bottom:2px;'>🏷️ {', '.join(tags) if tags else 'sin etiquetas'}</div><div style='color:#cbd5e1;font-size:0.8rem;'>🔗 {deg} conexiones</div>",
            "value": max(1, deg),
            "group": first_tag,
            "note_id": n.get("note_id"),
            "file_path": n["file_path"]
        })

    return {
        "nodes": nodes,
        "edges": edges
    }
