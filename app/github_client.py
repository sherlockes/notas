import re
import base64
from typing import Dict, Any, List, Optional, Tuple
import httpx

GITHUB_API_BASE = "https://api.github.com"


def parse_github_url(url_or_slug: str) -> Dict[str, str]:
    """
    Parses various GitHub URL formats into (owner, repo, branch, path).
    Examples:
      - https://github.com/sherlockes/brain/tree/main/org-files
      - https://github.com/sherlockes/brain/tree/main
      - https://github.com/sherlockes/brain
      - git@github.com:sherlockes/brain.git
      - sherlockes/brain
    """
    cleaned = url_or_slug.strip().rstrip("/")
    result = {
        "owner": "",
        "repo": "",
        "branch": "main",
        "notes_path": ""
    }

    # Match https://github.com/{owner}/{repo}/tree/{branch}/{path...}
    m_tree = re.match(r"https?://github\.com/([^/]+)/([^/]+)/tree/([^/]+)(?:/(.+))?", cleaned)
    if m_tree:
        result["owner"] = m_tree.group(1)
        result["repo"] = m_tree.group(2).removesuffix(".git")
        result["branch"] = m_tree.group(3)
        result["notes_path"] = m_tree.group(4) or ""
        return result

    # Match https://github.com/{owner}/{repo}
    m_repo = re.match(r"https?://github\.com/([^/]+)/([^/]+)", cleaned)
    if m_repo:
        result["owner"] = m_repo.group(1)
        result["repo"] = m_repo.group(2).removesuffix(".git")
        return result

    # Match git@github.com:{owner}/{repo}.git
    m_git = re.match(r"git@github\.com:([^/]+)/([^/]+)", cleaned)
    if m_git:
        result["owner"] = m_git.group(1)
        result["repo"] = m_git.group(2).removesuffix(".git")
        return result

    # Match owner/repo
    m_slug = re.match(r"^([^/]+)/([^/]+)$", cleaned)
    if m_slug:
        result["owner"] = m_slug.group(1)
        result["repo"] = m_slug.group(2).removesuffix(".git")
        return result

    return result


def get_headers(token: str) -> Dict[str, str]:
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "Notas-OrgRoam-App"
    }
    if token and token.strip():
        # Fine-grained PATs and classic PATs work with Bearer
        headers["Authorization"] = f"Bearer {token.strip()}"
    return headers


async def test_connection(
    token: str,
    owner: str,
    repo: str,
    branch: str = "main",
    notes_path: str = ""
) -> Dict[str, Any]:
    """Comprehensive test of GitHub credentials, repo, branch, and notes path."""
    headers = get_headers(token)

    async with httpx.AsyncClient(timeout=15.0) as client:
        # 1. Test authenticated user
        user_login = "Anónimo (público)"
        if token:
            user_resp = await client.get(f"{GITHUB_API_BASE}/user", headers=headers)
            if user_resp.status_code == 401:
                return {
                    "success": False,
                    "error": "Token de GitHub no válido o expirado (Error 401: Unauthorized)."
                }
            if user_resp.status_code == 200:
                user_login = user_resp.json().get("login", "Desconocido")

        # 2. Test repository access
        repo_resp = await client.get(f"{GITHUB_API_BASE}/repos/{owner}/{repo}", headers=headers)
        if repo_resp.status_code == 404:
            return {
                "success": False,
                "error": f"Repositorio '{owner}/{repo}' no encontrado o sin permisos de acceso (Error 404)."
            }
        elif repo_resp.status_code != 200:
            return {
                "success": False,
                "error": f"Error al acceder al repositorio: HTTP {repo_resp.status_code} ({repo_resp.text})"
            }

        repo_info = repo_resp.json()
        permissions = repo_info.get("permissions", {})
        has_push = permissions.get("push", False)
        default_branch = repo_info.get("default_branch", "main")

        target_branch = branch.strip() if branch else default_branch

        # 3. Test branch exists
        branch_resp = await client.get(
            f"{GITHUB_API_BASE}/repos/{owner}/{repo}/branches/{target_branch}",
            headers=headers
        )
        if branch_resp.status_code == 404:
            return {
                "success": False,
                "error": f"La rama '{target_branch}' no existe en el repositorio."
            }

        # 4. Check files in tree
        tree_resp = await client.get(
            f"{GITHUB_API_BASE}/repos/{owner}/{repo}/git/trees/{target_branch}?recursive=1",
            headers=headers
        )
        org_files_count = 0
        detected_path = notes_path.strip().strip("/")
        suggested_folder = None

        if tree_resp.status_code == 200:
            tree_data = tree_resp.json().get("tree", [])
            all_org = [item["path"] for item in tree_data if item.get("path", "").endswith(".org")]
            
            # If user specified a notes_path
            if detected_path:
                matching = [p for p in all_org if p.startswith(detected_path + "/") or p == detected_path]
                org_files_count = len(matching)
            else:
                org_files_count = len(all_org)
                # Check if there is an obvious subfolder like org-files or notes
                for p in all_org:
                    if "/" in p:
                        suggested_folder = p.split("/")[0]
                        break

        # 5. Check actual write permission via non-destructive probe
        can_write = False
        write_warning = None
        if token:
            probe_payload = {
                "message": "perm_probe",
                "content": base64.b64encode(b"probe").decode("ascii"),
                "sha": "0000000000000000000000000000000000000000",
                "branch": target_branch
            }
            probe_resp = await client.put(
                f"{GITHUB_API_BASE}/repos/{owner}/{repo}/contents/.perm_check_probe",
                headers=headers,
                json=probe_payload
            )
            if probe_resp.status_code in (409, 422):
                can_write = True
            elif probe_resp.status_code == 403:
                can_write = False
                write_warning = (
                    "⚠️ El token solo tiene permisos de LECTURA (Read-only). "
                    "Puede descargar notas pero NO modificarlas. "
                    "Edita tu Fine-grained token en GitHub y en 'Repository permissions' cambia 'Contents' a 'Read and write'."
                )
            else:
                can_write = has_push

        return {
            "success": True,
            "user_login": user_login,
            "repo_name": f"{owner}/{repo}",
            "branch": target_branch,
            "notes_path": detected_path,
            "suggested_folder": suggested_folder,
            "has_push_permission": can_write,
            "write_warning": write_warning,
            "org_files_count": org_files_count,
            "message": f"Conexión con GitHub (@{user_login}) verificada."
        }


async def fetch_repo_tree(
    token: str,
    owner: str,
    repo: str,
    branch: str = "main"
) -> List[Dict[str, Any]]:
    """Fetches full git tree recursively."""
    headers = get_headers(token)
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(url, headers=headers)
        if resp.status_code != 200:
            raise RuntimeError(f"Error al obtener el árbol del repositorio: {resp.status_code} {resp.text}")
        data = resp.json()
        return data.get("tree", [])


async def fetch_file(
    token: str,
    owner: str,
    repo: str,
    path: str,
    branch: str = "main"
) -> Tuple[str, str]:
    """
    Fetches raw content and SHA of a file from GitHub.
    Returns (content_str, sha).
    """
    headers = get_headers(token)
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/contents/{path}?ref={branch}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(url, headers=headers)
        if resp.status_code != 200:
            raise RuntimeError(f"Error al descargar archivo {path}: {resp.status_code} {resp.text}")
        data = resp.json()
        sha = data.get("sha", "")
        raw_b64 = data.get("content", "")
        # GitHub base64 can contain newlines
        content = base64.b64decode(raw_b64.encode("ascii")).decode("utf-8", errors="replace")
        return content, sha


async def save_file(
    token: str,
    owner: str,
    repo: str,
    path: str,
    content: str,
    message: str,
    branch: str = "main",
    sha: Optional[str] = None,
    author_name: str = "",
    author_email: str = ""
) -> Dict[str, Any]:
    """
    Commits or updates a file on GitHub using GitHub REST API.
    """
    headers = get_headers(token)
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/contents/{path}"

    payload: Dict[str, Any] = {
        "message": message,
        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        "branch": branch
    }
    if sha:
        payload["sha"] = sha

    if author_name:
        commit_email = author_email.strip() if author_email else f"{author_name}@users.noreply.github.com"
        payload["committer"] = {
            "name": author_name,
            "email": commit_email
        }
        payload["author"] = {
            "name": author_name,
            "email": commit_email
        }

    async with httpx.AsyncClient(timeout=25.0) as client:
        resp = await client.put(url, headers=headers, json=payload)
        if resp.status_code not in (200, 201):
            err_msg = resp.text
            try:
                err_msg = resp.json().get("message", resp.text)
            except Exception:
                pass
            if resp.status_code == 403 and "personal access token" in err_msg.lower():
                raise RuntimeError(
                    "El token de GitHub no tiene permisos de ESCRITURA (Contents: Read and write). "
                    "Tu token actual solo tiene permisos de lectura. "
                    "Por favor, ve a GitHub (Settings → Developer settings → Personal access tokens), "
                    "edita tu Fine-grained token y en 'Repository permissions' cambia 'Contents' a 'Read and write'."
                )
            raise RuntimeError(f"Error al guardar en GitHub (HTTP {resp.status_code}): {err_msg}")
        return resp.json()


async def delete_file(
    token: str,
    owner: str,
    repo: str,
    path: str,
    message: str,
    sha: str,
    branch: str = "main",
    author_name: str = "",
    author_email: str = ""
) -> Dict[str, Any]:
    """Deletes a file on GitHub."""
    headers = get_headers(token)
    url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/contents/{path}"

    payload: Dict[str, Any] = {
        "message": message,
        "sha": sha,
        "branch": branch
    }
    if author_name:
        commit_email = author_email.strip() if author_email else f"{author_name}@users.noreply.github.com"
        payload["committer"] = {
            "name": author_name,
            "email": commit_email
        }

    async with httpx.AsyncClient(timeout=25.0) as client:
        resp = await client.request("DELETE", url, headers=headers, json=payload)
        if resp.status_code != 200:
            err_msg = resp.text
            try:
                err_msg = resp.json().get("message", resp.text)
            except Exception:
                pass
            raise RuntimeError(f"Error al eliminar en GitHub (HTTP {resp.status_code}): {err_msg}")
        return resp.json()
