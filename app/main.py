import re
import os
import asyncio
import uuid
import base64
import json
from contextlib import asynccontextmanager
from datetime import date
from typing import Optional, Dict, Any, List
from urllib.parse import quote

from fastapi import FastAPI, Request, Form, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import database
import github_client
import org_parser
import sync_manager

AUTO_SYNC_CHECK_INTERVAL_SECONDS = 60


async def _auto_sync_loop():
    await asyncio.sleep(5)
    while True:
        try:
            await sync_manager.run_due_syncs()
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            print(f"[AUTO-SYNC LOOP ERROR] {ex}")
        await asyncio.sleep(AUTO_SYNC_CHECK_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init_db()
    auto_sync_task = asyncio.create_task(_auto_sync_loop())
    try:
        yield
    finally:
        auto_sync_task.cancel()
        try:
            await auto_sync_task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Notas Org-Roam", version="1.0.0", lifespan=lifespan)

# Mount static and templates
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))

DEFAULT_USER = os.getenv("DEFAULT_USER", "sherlockes")


# PWA Static Endpoints
@app.api_route("/manifest.json", methods=["GET", "HEAD"], include_in_schema=False)
def manifest():
    return FileResponse(
        os.path.join(BASE_DIR, "static", "manifest.json"),
        media_type="application/manifest+json",
        headers={"Cache-Control": "public, max-age=3600"}
    )


@app.api_route("/sw.js", methods=["GET", "HEAD"], include_in_schema=False)
def service_worker():
    return FileResponse(
        os.path.join(BASE_DIR, "static", "sw.js"),
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"}
    )


@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
def favicon():
    return FileResponse(
        os.path.join(BASE_DIR, "static", "icons", "icon-192x192.png"),
        media_type="image/png"
    )


# Android app download + self-update feed.
# The signed APK and its version.json live in DATA_DIR/android/ (not in git),
# so publishing an update is just replacing those two files on the server.
ANDROID_DIR = os.path.join(os.getenv("DATA_DIR", "/app/data"), "android")


@app.api_route("/android/version.json", methods=["GET", "HEAD"], include_in_schema=False)
def android_version():
    path = os.path.join(ANDROID_DIR, "version.json")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Sin versión Android publicada")
    return FileResponse(
        path,
        media_type="application/json",
        headers={"Cache-Control": "no-cache"}
    )


@app.api_route("/android/notas.apk", methods=["GET", "HEAD"], include_in_schema=False)
def android_apk():
    path = os.path.join(ANDROID_DIR, "notas.apk")
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Sin APK publicado")
    return FileResponse(
        path,
        media_type="application/vnd.android.package-archive",
        filename="notas.apk",
        headers={"Cache-Control": "no-cache"}
    )


# Lifespan handles DB initialization and periodic background sync


def get_current_user(request: Request) -> str:
    """
    Identifies the user authenticated through NPM Access List or dev headers.
    Checks:
    1. X-Remote-User (standard for reverse proxy)
    2. Remote-User
    3. X-Forwarded-User
    4. Basic Auth Authorization header
    5. Query param or cookie for dev testing
    6. DEFAULT_USER fallback
    """
    # 1. Reverse proxy headers
    for h in ["x-remote-user", "remote-user", "x-forwarded-user"]:
        val = request.headers.get(h)
        if val and val.strip():
            return val.strip().lower()

    # 2. Basic Auth Authorization header
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.startswith("Basic "):
        try:
            b64_val = auth_header.split(" ", 1)[1]
            decoded = base64.b64decode(b64_val).decode("utf-8")
            if ":" in decoded:
                user = decoded.split(":", 1)[0].strip()
                if user:
                    return user.lower()
        except Exception:
            pass

    # 3. Dev / local switcher via query param (?as_user=sara) or cookie
    as_user = request.query_params.get("as_user")
    if as_user and as_user.strip():
        return as_user.strip().lower()

    cookie_user = request.cookies.get("dev_user")
    if cookie_user and cookie_user.strip():
        return cookie_user.strip().lower()

    # 4. Fallback default
    return DEFAULT_USER.lower()


# -----------------------------------------------------------------------------
# Tree View (Default View)
# -----------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
async def root_page(
    request: Request,
    tag: Optional[str] = None,
    q: Optional[str] = None,
    sort: Optional[str] = None
):
    # Si viene con parámetros de búsqueda o filtro por etiqueta, redirigir a /notes
    if tag or q:
        query_str = str(request.query_params)
        return RedirectResponse(url=f"/notes?{query_str}", status_code=status.HTTP_303_SEE_OTHER)
    return await tree_page(request)


@app.get("/tree", response_class=HTMLResponse)
async def tree_page(request: Request):
    user = get_current_user(request)
    config = database.get_user_config(user)
    if not config or not config.get("repo_owner") or not config.get("repo_name"):
        return RedirectResponse(url="/settings?notice=initial", status_code=status.HTTP_303_SEE_OTHER)

    initial_note = (config.get("initial_note") or "").strip()
    if not initial_note:
        notes = database.get_all_notes_meta(user)
        for n in notes:
            fp = n["file_path"].lower()
            if "_index.org" in fp:
                initial_note = n["file_path"]
                break
            elif "index" in fp and not initial_note:
                initial_note = n["file_path"]
        if not initial_note and notes:
            initial_note = notes[0]["file_path"]

    orphan_notes = database.get_orphan_notes(user, exclude_file_path=initial_note)

    return templates.TemplateResponse(
        request=request,
        name="tree.html",
        context={
            "current_user": user,
            "config": config,
            "initial_note": initial_note,
            "orphan_notes": orphan_notes,
            "orphan_notes_json": json.dumps(orphan_notes)
        }
    )


# -----------------------------------------------------------------------------
# Notes List & Search
# -----------------------------------------------------------------------------
@app.get("/notes", response_class=HTMLResponse)
@app.get("/list", response_class=HTMLResponse)
async def notes_list(
    request: Request,
    tag: Optional[str] = None,
    q: Optional[str] = None,
    sort: Optional[str] = "title_asc"
):
    user = get_current_user(request)
    config = database.get_user_config(user)

    if not config or not config.get("repo_owner") or not config.get("repo_name"):
        return RedirectResponse(url="/settings?notice=initial", status_code=status.HTTP_303_SEE_OTHER)

    notes = database.get_all_notes_meta(user)

    # Collect all unique tags and tag counts
    all_tags: Dict[str, int] = {}
    for n in notes:
        for t in n.get("tags_list", []):
            all_tags[t] = all_tags.get(t, 0) + 1

    # Filter by tag if selected
    if tag:
        notes = [n for n in notes if tag in n.get("tags_list", [])]

    # Filter by search query if provided
    if q:
        query_lower = q.lower().strip()
        filtered = []
        for n in notes:
            if query_lower in n.get("title", "").lower():
                filtered.append(n)
            elif query_lower in n.get("file_path", "").lower():
                filtered.append(n)
            elif any(query_lower in t.lower() for t in n.get("tags_list", [])):
                filtered.append(n)
            else:
                # Search in note content
                full_note = database.get_note_by_path(user, n["file_path"])
                if full_note and query_lower in full_note.get("content", "").lower():
                    filtered.append(n)
        notes = filtered

    # Sorting
    if sort == "title_desc":
        notes.sort(key=lambda x: x.get("title", "").lower(), reverse=True)
    elif sort == "date_desc":
        notes.sort(key=lambda x: x.get("date") or "", reverse=True)
    elif sort == "date_asc":
        notes.sort(key=lambda x: x.get("date") or "")
    else:  # title_asc
        notes.sort(key=lambda x: x.get("title", "").lower())

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "current_user": user,
            "config": config,
            "notes": notes,
            "all_tags": sorted(all_tags.items(), key=lambda x: x[0].lower()),
            "selected_tag": tag,
            "search_query": q,
            "sort": sort,
            "total_count": len(notes)
        }
    )


# -----------------------------------------------------------------------------
# View Note by Path or Org-Roam UUID
# -----------------------------------------------------------------------------
@app.get("/notes/id/{note_id}")
async def view_note_by_id(note_id: str, request: Request):
    user = get_current_user(request)
    note = database.get_note_by_id(user, note_id)
    if not note:
        raise HTTPException(status_code=404, detail=f"Nota con ID {note_id} no encontrada.")
    return RedirectResponse(url=f"/notes/{note['file_path']}", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/notes/{file_path:path}", response_class=HTMLResponse)
async def view_note(file_path: str, request: Request):
    user = get_current_user(request)
    config = database.get_user_config(user)
    if not config:
        return RedirectResponse(url="/settings", status_code=status.HTTP_303_SEE_OTHER)

    note = database.get_note_by_path(user, file_path)
    if not note:
        raise HTTPException(status_code=404, detail=f"Nota '{file_path}' no encontrada.")

    # Get backlinks (notes referencing this note's ID)
    backlinks = []
    if note.get("note_id"):
        backlinks = database.get_backlinks_for_note(user, note["note_id"])

    # Build GitHub view URL
    github_url = f"https://github.com/{config['repo_owner']}/{config['repo_name']}/blob/{config.get('branch', 'main')}/{file_path}"

    return templates.TemplateResponse(
        request=request,
        name="note_view.html",
        context={
            "current_user": user,
            "config": config,
            "note": note,
            "backlinks": backlinks,
            "github_url": github_url
        }
    )


# -----------------------------------------------------------------------------
# Edit Note
# -----------------------------------------------------------------------------
@app.get("/edit/{file_path:path}", response_class=HTMLResponse)
async def edit_note_page(file_path: str, request: Request):
    user = get_current_user(request)
    config = database.get_user_config(user)
    if not config:
        return RedirectResponse(url="/settings", status_code=status.HTTP_303_SEE_OTHER)

    # Mandatory sync before opening editor so we always edit the latest remote version
    sync_res = await sync_manager.sync_user_notes(user)
    if not sync_res.get("success") or file_path in sync_res.get("failed", []):
        err_detail = sync_res.get("error") or f"No se pudo descargar la última versión de '{file_path}'."
        encoded_err = quote(f"Sincronización obligatoria fallida antes de editar: {err_detail}", safe="")
        return RedirectResponse(url=f"/notes/{file_path}?error={encoded_err}", status_code=status.HTTP_303_SEE_OTHER)

    note = database.get_note_by_path(user, file_path)
    if not note:
        raise HTTPException(status_code=404, detail=f"Nota '{file_path}' no encontrada.")

    return templates.TemplateResponse(
        request=request,
        name="note_edit.html",
        context={
            "current_user": user,
            "config": config,
            "note": note
        }
    )


@app.post("/edit/{file_path:path}")
async def save_note(
    file_path: str,
    request: Request,
    content: str = Form(...),
    commit_message: Optional[str] = Form(None),
    base_sha: Optional[str] = Form(None)
):
    user = get_current_user(request)
    config = database.get_user_config(user)
    if not config:
        return JSONResponse({"success": False, "error": "No configurado"}, status_code=400)

    token = config.get("github_token") or ""
    if not token:
        return JSONResponse({"success": False, "error": "Es necesario configurar un Token de GitHub con permisos de escritura para editar notas."}, status_code=400)

    note = database.get_note_by_path(user, file_path)
    existing_sha = note.get("sha") if note else None
    target_sha = (base_sha or "").strip() or existing_sha

    # Parse new metadata
    meta = org_parser.extract_org_metadata(content, filename=os.path.basename(file_path))
    outgoing_links = org_parser.extract_outgoing_links(content)

    # Build id -> title map for rendering
    all_notes = database.get_all_notes_meta(user)
    id_to_title = {n["note_id"]: n["title"] for n in all_notes if n.get("note_id")}
    if meta.get("note_id"):
        id_to_title[meta["note_id"]] = meta["title"]

    rendered_html = org_parser.render_org_to_html(content, id_to_title)

    msg = commit_message.strip() if commit_message and commit_message.strip() else f"Update note: {meta['title']}"

    try:
        res = await github_client.save_file(
            token=token,
            owner=config["repo_owner"],
            repo=config["repo_name"],
            path=file_path,
            content=content,
            message=msg,
            branch=config.get("branch", "main"),
            sha=target_sha,
            author_name=user,
            author_email=""
        )
        new_sha = res.get("content", {}).get("sha", target_sha)

        # Update cache immediately
        database.upsert_cached_note(
            username=user,
            file_path=file_path,
            sha=new_sha,
            note_id=meta.get("note_id"),
            title=meta["title"],
            date=meta.get("date"),
            filetags=meta.get("filetags") or [],
            content=content,
            rendered_html=rendered_html,
            outgoing_links=outgoing_links
        )

        return JSONResponse({
            "success": True,
            "message": "Nota guardada y sincronizada con GitHub con éxito.",
            "file_path": file_path
        })
    except Exception as e:
        err_str = str(e)
        if "409" in err_str or "does not match" in err_str.lower():
            return JSONResponse(
                {
                    "success": False,
                    "error": "Conflicto al guardar: la nota fue modificada en GitHub mientras la editabas. Recarga la edición para obtener los últimos cambios."
                },
                status_code=409
            )
        return JSONResponse({"success": False, "error": err_str}, status_code=500)


# -----------------------------------------------------------------------------
# Create New Note (Deshabilitado: creación exclusiva desde Emacs)
# -----------------------------------------------------------------------------
@app.get("/new")
async def new_note_page(request: Request):
    return RedirectResponse(url="/tree", status_code=status.HTTP_303_SEE_OTHER)


@app.post("/new")
async def create_new_note(request: Request):
    return JSONResponse(
        {
            "success": False,
            "error": "La creación de notas desde la web está deshabilitada. Por favor, crea las notas desde Emacs en tu PC para garantizar la estructura adecuada."
        },
        status_code=403
    )


# -----------------------------------------------------------------------------
# Quick Capture / Share Target (PWA Web Share Target & API)
# -----------------------------------------------------------------------------
@app.api_route("/share-target", methods=["GET", "POST"])
@app.api_route("/api/quick-capture", methods=["GET", "POST"])
async def share_target(request: Request):
    user = get_current_user(request)
    config = database.get_user_config(user)

    is_json = (
        request.headers.get("accept") == "application/json"
        or "application/json" in (request.headers.get("content-type") or "")
    )

    if not config or not config.get("repo_owner") or not config.get("repo_name"):
        if is_json:
            return JSONResponse({"success": False, "error": "Repositorio no configurado"}, status_code=400)
        return RedirectResponse(url="/settings?notice=initial", status_code=status.HTTP_303_SEE_OTHER)

    token = config.get("github_token") or ""
    if not token:
        if is_json:
            return JSONResponse({"success": False, "error": "Token de GitHub no configurado con permisos de escritura"}, status_code=400)
        return RedirectResponse(url="/settings?error=no_token", status_code=status.HTTP_303_SEE_OTHER)

    title = ""
    text = ""
    url = ""

    if request.method == "POST":
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            try:
                body = await request.json()
                title = str(body.get("title") or "").strip()
                text = str(body.get("text") or "").strip()
                url = str(body.get("url") or "").strip()
            except Exception:
                pass
        else:
            try:
                form = await request.form()
                title = str(form.get("title") or "").strip()
                text = str(form.get("text") or "").strip()
                url = str(form.get("url") or "").strip()
            except Exception:
                pass

    # Fallback to query params (for GET requests or if form fields were empty)
    if not title and not text and not url:
        title = str(request.query_params.get("title") or "").strip()
        text = str(request.query_params.get("text") or "").strip()
        url = str(request.query_params.get("url") or "").strip()

    # Extract URL from text if url is empty (many Android apps share URL inside text)
    if not url and text:
        url_match = re.search(r"https?://[^\s]+", text)
        if url_match:
            url = url_match.group(0).strip()
            text = text.replace(url, "").strip()

    # If title looks like a URL and url is empty, swap
    if not url and title and (title.startswith("http://") or title.startswith("https://")):
        url = title
        title = ""

    if url:
        url = url.rstrip(".,;:)")

    # Drop the URL from the text when it is already captured as url
    # (the Android app sends text=<url> plus url=<url>, which duplicated it)
    if url and text and url in text:
        text = text.replace(url, "").strip(" \t\r\n-–—:·|")

    # Build entry formatted for Org-mode
    entry_lines = []
    if url:
        clean_label = title.replace("[", "(").replace("]", ")").strip() if title else ""
        if clean_label and clean_label != url:
            entry_lines.append(f"[[{url}][{clean_label}]]")
        else:
            entry_lines.append(f"[[{url}]]")
        if text and text != title:
            entry_lines.append(text)
    elif title and text:
        entry_lines.append(f"*{title.strip()}*")
        entry_lines.append(text.strip())
    elif title:
        entry_lines.append(title.strip())
    elif text:
        entry_lines.append(text.strip())

    if not entry_lines:
        if is_json:
            return JSONResponse({"success": False, "error": "No se recibió contenido para guardar"}, status_code=400)
        return RedirectResponse(url="/tree", status_code=status.HTTP_303_SEE_OTHER)

    new_entry = "\n".join(entry_lines).strip()

    # Find existing note "borrador" or determine default path
    all_notes = database.get_all_notes_meta(user)
    target_note = None
    for n in all_notes:
        fp = n.get("file_path", "").lower()
        t = (n.get("title") or "").lower().strip()
        if fp.endswith("/borrador.org") or fp == "borrador.org" or t == "borrador":
            target_note = database.get_note_by_path(user, n["file_path"])
            break

    if target_note:
        file_path = target_note["file_path"]
    else:
        notes_path = (config.get("notes_path") or "").strip().strip("/")
        file_path = f"{notes_path}/borrador.org" if notes_path else "borrador.org"

    # Always attempt to fetch latest content and SHA directly from GitHub
    # to avoid 409 Conflict if notes were edited outside (e.g. from Emacs on PC)
    existing_content = None
    existing_sha = None
    try:
        existing_content, existing_sha = await github_client.fetch_file(
            token=token,
            owner=config["repo_owner"],
            repo=config["repo_name"],
            path=file_path,
            branch=config.get("branch", "main")
        )
    except Exception:
        # File doesn't exist on GitHub yet or network error
        pass

    if existing_content is not None:
        if existing_content.strip():
            updated_content = existing_content.rstrip() + "\n\n" + new_entry + "\n"
        else:
            updated_content = new_entry + "\n"
    elif target_note and target_note.get("content"):
        existing_content = target_note["content"]
        existing_sha = target_note.get("sha")
        updated_content = existing_content.rstrip() + "\n\n" + new_entry + "\n"
    else:
        note_uuid = str(uuid.uuid4())
        today_str = date.today().isoformat()
        updated_content = (
            f":PROPERTIES:\n"
            f":ID:       {note_uuid}\n"
            f":END:\n"
            f"#+title: borrador\n"
            f"#+date: <{today_str}>\n"
            f"#+filetags: :borrador:\n\n"
            f"{new_entry}\n"
        )

    summary_text = (title or url or text[:30]).strip()
    commit_msg = f"Añadir a borrador: {summary_text}"[:72]

    try:
        try:
            res = await github_client.save_file(
                token=token,
                owner=config["repo_owner"],
                repo=config["repo_name"],
                path=file_path,
                content=updated_content,
                message=commit_msg,
                branch=config.get("branch", "main"),
                sha=existing_sha,
                author_name=config.get("author_name") or user,
                author_email=config.get("author_email") or ""
            )
        except Exception as save_err:
            if "409" in str(save_err) or "does not match" in str(save_err).lower():
                # Re-fetch latest SHA and retry once
                latest_content, latest_sha = await github_client.fetch_file(
                    token=token,
                    owner=config["repo_owner"],
                    repo=config["repo_name"],
                    path=file_path,
                    branch=config.get("branch", "main")
                )
                updated_content = latest_content.rstrip() + "\n\n" + new_entry + "\n"
                res = await github_client.save_file(
                    token=token,
                    owner=config["repo_owner"],
                    repo=config["repo_name"],
                    path=file_path,
                    content=updated_content,
                    message=commit_msg,
                    branch=config.get("branch", "main"),
                    sha=latest_sha,
                    author_name=config.get("author_name") or user,
                    author_email=config.get("author_email") or ""
                )
            else:
                raise save_err
        new_sha = res.get("content", {}).get("sha", existing_sha)

        meta = org_parser.extract_org_metadata(updated_content, filename=os.path.basename(file_path))
        outgoing_links = org_parser.extract_outgoing_links(updated_content)

        id_to_title = {n["note_id"]: n["title"] for n in all_notes if n.get("note_id")}
        if meta.get("note_id"):
            id_to_title[meta["note_id"]] = meta["title"]

        rendered_html = org_parser.render_org_to_html(updated_content, id_to_title)

        database.upsert_cached_note(
            username=user,
            file_path=file_path,
            sha=new_sha,
            note_id=meta.get("note_id"),
            title=meta["title"],
            date=meta.get("date"),
            filetags=meta.get("filetags") or [],
            content=updated_content,
            rendered_html=rendered_html,
            outgoing_links=outgoing_links
        )

        if is_json:
            return JSONResponse({
                "success": True,
                "message": "Contenido añadido a borrador y sincronizado con GitHub con éxito.",
                "file_path": file_path
            })

        return RedirectResponse(url=f"/notes/{file_path}?shared=1", status_code=status.HTTP_303_SEE_OTHER)

    except Exception as e:
        if is_json:
            return JSONResponse({"success": False, "error": str(e)}, status_code=500)
        dest = f"/notes/{file_path}" if target_note else "/tree"
        return RedirectResponse(url=f"{dest}?error={str(e)[:100]}", status_code=status.HTTP_303_SEE_OTHER)


# -----------------------------------------------------------------------------
# Delete Note
# -----------------------------------------------------------------------------
@app.post("/delete/{file_path:path}")
async def delete_note(file_path: str, request: Request):
    user = get_current_user(request)
    config = database.get_user_config(user)
    if not config:
        return JSONResponse({"success": False, "error": "No configurado"}, status_code=400)

    token = config.get("github_token") or ""
    if not token:
        return JSONResponse({"success": False, "error": "Se necesita un Token de GitHub con permisos de escritura para eliminar notas."}, status_code=400)

    note = database.get_note_by_path(user, file_path)
    if not note:
        return JSONResponse({"success": False, "error": "Nota no encontrada."}, status_code=404)

    commit_msg = f"Delete note: {note.get('title', file_path)}"

    try:
        await github_client.delete_file(
            token=token,
            owner=config["repo_owner"],
            repo=config["repo_name"],
            path=file_path,
            message=commit_msg,
            sha=note["sha"],
            branch=config.get("branch", "main"),
            author_name=user,
            author_email=""
        )
        database.delete_cached_note(user, file_path)
        return JSONResponse({"success": True, "message": "Nota eliminada correctamente."})
    except Exception as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=500)


# -----------------------------------------------------------------------------
# Sync from GitHub
# -----------------------------------------------------------------------------
@app.post("/sync")
async def sync_notes(request: Request):
    user = get_current_user(request)
    res = await sync_manager.sync_user_notes(user)
    return JSONResponse(res)


# -----------------------------------------------------------------------------
# Graph Visualization
# -----------------------------------------------------------------------------
@app.get("/graph", response_class=HTMLResponse)
async def graph_page(request: Request):
    user = get_current_user(request)
    config = database.get_user_config(user)
    if not config:
        return RedirectResponse(url="/settings", status_code=status.HTTP_303_SEE_OTHER)

    return templates.TemplateResponse(
        request=request,
        name="graph.html",
        context={
            "current_user": user,
            "config": config
        }
    )


@app.get("/api/graph-data")
async def graph_data(request: Request):
    user = get_current_user(request)
    data = sync_manager.get_graph_data(user)
    return JSONResponse(data)


@app.get("/api/notes-search")
async def notes_search(request: Request):
    """Returns simplified notes list for link insert autocomplete/modal."""
    user = get_current_user(request)
    notes = database.get_all_notes_meta(user)
    return JSONResponse([{
        "file_path": n["file_path"],
        "note_id": n.get("note_id"),
        "title": n["title"],
        "tags": n.get("tags_list", [])
    } for n in notes])



@app.get("/api/tree-node")
async def api_tree_node(request: Request, identifier: str):
    user = get_current_user(request)
    note = database.get_note_by_path(user, identifier) or database.get_note_by_id(user, identifier)
    if not note:
        return JSONResponse({"success": False, "error": f"Nota '{identifier}' no encontrada."}, status_code=404)

    # Resolve outgoing notes
    outgoing = []
    for oid in (note.get("outgoing_links_list") or []):
        child = database.get_note_by_id(user, oid)
        if child:
            outgoing.append({
                "file_path": child["file_path"],
                "note_id": child.get("note_id"),
                "title": child["title"],
                "tags": child.get("tags_list", []),
                "sublinks_count": len(child.get("outgoing_links_list", []))
            })

    # Resolve backlinks
    backlinks = []
    if note.get("note_id"):
        bl_raw = database.get_backlinks_for_note(user, note["note_id"])
        for bl in bl_raw:
            backlinks.append({
                "file_path": bl["file_path"],
                "note_id": bl.get("note_id"),
                "title": bl["title"],
                "tags": bl.get("tags_list", [])
            })

    return JSONResponse({
        "success": True,
        "note": {
            "file_path": note["file_path"],
            "note_id": note.get("note_id"),
            "title": note["title"],
            "date": note.get("date"),
            "tags": note.get("tags_list", []),
            "rendered_html": note.get("rendered_html", "")
        },
        "outgoing": outgoing,
        "backlinks": backlinks
    })


@app.get("/api/tree-orphans")
async def api_tree_orphans(request: Request, exclude: Optional[str] = None):
    user = get_current_user(request)
    orphans = database.get_orphan_notes(user, exclude_file_path=exclude)
    return JSONResponse({
        "success": True,
        "orphans": orphans
    })


@app.get("/api/tree-hierarchy")
async def api_tree_hierarchy(request: Request, root: str, depth: int = 4):
    user = get_current_user(request)

    def build_hierarchy(target_id: str, visited: set, cur_depth: int):
        note = database.get_note_by_path(user, target_id) or database.get_note_by_id(user, target_id)
        if not note:
            return None

        nid = note.get("note_id") or note["file_path"]
        node = {
            "name": note["title"],
            "file_path": note["file_path"],
            "note_id": note.get("note_id"),
            "tags": note.get("tags_list", []),
            "children": []
        }

        if nid in visited or cur_depth >= depth:
            return node

        visited_copy = visited.copy()
        visited_copy.add(nid)

        for oid in (note.get("outgoing_links_list") or []):
            child = database.get_note_by_id(user, oid)
            if child:
                child_node = build_hierarchy(child["file_path"], visited_copy, cur_depth + 1)
                if child_node:
                    node["children"].append(child_node)
        return node

    tree_data = build_hierarchy(root, set(), 0)
    return JSONResponse(tree_data or {})



# -----------------------------------------------------------------------------
# Settings & Configuration (Per User)
# -----------------------------------------------------------------------------
@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, notice: Optional[str] = None):
    user = get_current_user(request)
    config = database.get_user_config(user) or {
        "repo_url": "https://github.com/sherlockes/brain" if user == "sherlockes" else "",
        "repo_owner": "sherlockes" if user == "sherlockes" else "",
        "repo_name": "brain" if user == "sherlockes" else "",
        "branch": "main",
        "notes_path": "org-files" if user == "sherlockes" else "",
        "github_token": "",
        "author_name": user,
        "author_email": "",
        "sync_interval_hours": 4
    }

    if config and (not config.get("repo_owner") or not config.get("repo_name")):
        if config.get("repo_url"):
            parsed = github_client.parse_github_url(config["repo_url"])
            if not config.get("repo_owner"):
                config["repo_owner"] = parsed.get("owner", "")
            if not config.get("repo_name"):
                config["repo_name"] = parsed.get("repo", "")

    notes = database.get_all_notes_meta(user)
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={
            "current_user": user,
            "config": config,
            "all_notes": notes,
            "notice": notice
        }
    )


@app.post("/settings")
async def save_settings(
    request: Request,
    repo_owner: str = Form(""),
    repo_name: str = Form(""),
    branch: str = Form("main"),
    notes_path: Optional[str] = Form(""),
    github_token: Optional[str] = Form(""),
    author_name: Optional[str] = Form(""),
    author_email: Optional[str] = Form(""),
    initial_note: Optional[str] = Form(""),
    sync_interval_hours: Optional[str] = Form("4"),
    repo_url: Optional[str] = Form("")
):
    user = get_current_user(request)

    owner = repo_owner.strip()
    repo = repo_name.strip()

    try:
        raw_interval = (sync_interval_hours or "4").strip()
        parsed_sync_interval = int(raw_interval) if raw_interval != "" else 4
    except ValueError:
        parsed_sync_interval = -1

    if not owner or not repo:
        if repo_url:
            parsed = github_client.parse_github_url(repo_url)
            owner = parsed.get("owner", "")
            repo = parsed.get("repo", "")
            if not branch:
                branch = parsed.get("branch", "main")
            if not notes_path:
                notes_path = parsed.get("notes_path", "")

    if not owner or not repo or parsed_sync_interval < 0:
        notes = database.get_all_notes_meta(user)
        err_msg = (
            "Por favor, introduce el usuario y el repositorio de GitHub."
            if (not owner or not repo)
            else "El intervalo de sincronización automática debe ser un número entero mayor o igual que 0."
        )
        return templates.TemplateResponse(
            request=request,
            name="settings.html",
            context={
                "current_user": user,
                "config": {
                    "repo_url": repo_url or "",
                    "repo_owner": owner,
                    "repo_name": repo,
                    "branch": branch,
                    "notes_path": notes_path or "",
                    "github_token": github_token or "",
                    "author_name": author_name or "",
                    "author_email": author_email or "",
                    "initial_note": initial_note or "",
                    "sync_interval_hours": parsed_sync_interval if parsed_sync_interval >= 0 else 4
                },
                "all_notes": notes,
                "error": err_msg
            }
        )

    target_branch = branch.strip() if branch and branch.strip() else "main"
    target_path = notes_path.strip().strip("/") if notes_path is not None else ""
    canonical_repo_url = f"https://github.com/{owner}/{repo}"

    # Save to SQLite
    database.save_user_config(
        username=user,
        repo_url=canonical_repo_url,
        repo_owner=owner,
        repo_name=repo,
        branch=target_branch,
        notes_path=target_path,
        github_token=(github_token or "").strip(),
        author_name=user,
        author_email="",
        initial_note=(initial_note or "").strip(),
        sync_interval_hours=parsed_sync_interval
    )

    # Trigger automatic sync
    asyncio.create_task(sync_manager.sync_user_notes(user))

    return RedirectResponse(url="/tree?notice=saved", status_code=status.HTTP_303_SEE_OTHER)


@app.post("/api/test-connection")
async def api_test_connection(request: Request):
    data = await request.json()
    owner = (data.get("repo_owner") or "").strip()
    repo = (data.get("repo_name") or "").strip()
    token = (data.get("github_token") or "").strip()
    branch = (data.get("branch") or "main").strip()
    notes_path = (data.get("notes_path") or "").strip()

    if not owner or not repo:
        repo_url = data.get("repo_url", "")
        if repo_url:
            parsed = github_client.parse_github_url(repo_url)
            owner = (parsed.get("owner") or "").strip()
            repo = (parsed.get("repo") or "").strip()
            if not branch:
                branch = (parsed.get("branch") or "main").strip()
            if not notes_path:
                notes_path = (parsed.get("notes_path") or "").strip()

    if not owner or not repo:
        return JSONResponse({
            "success": False,
            "error": "Debes especificar el usuario y el repositorio de GitHub."
        })

    target_branch = branch if branch else "main"
    target_path = notes_path.strip("/") if notes_path else ""

    result = await github_client.test_connection(
        token=token,
        owner=owner,
        repo=repo,
        branch=target_branch,
        notes_path=target_path
    )
    return JSONResponse(result)
