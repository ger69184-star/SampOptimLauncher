"""Минимальный клиент GitHub API (без токена) для установки модов.

Используется для:
  * получения свежего релиза (release) и списка ассетов;
  * скачивания одного файла из репозитория (raw через contents API);
  * поиска репозиториев (моды для MoonLoader).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import __version__

API_ROOT = "https://api.github.com"
USER_AGENT = f"SampOptimLauncher/{__version__}"
RAW_ACCEPT = "application/vnd.github.raw"


class GitHubError(Exception):
    pass


class GitHubNetworkError(GitHubError):
    """Сетевая ошибка: GitHub может быть недоступен из некоторых сетей."""


def _request(url: str, accept: str | None = None, timeout: float = 20.0) -> bytes:
    headers = {"User-Agent": USER_AGENT, "Accept": accept or "application/vnd.github+json"}
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            raise GitHubError("GitHub: превышен лимит запросов, попробуйте позже") from exc
        raise GitHubError(f"GitHub HTTP {exc.code}: {url}") from exc
    except OSError as exc:
        raise GitHubNetworkError(
            f"Ошибка сети при обращении к GitHub: {exc} — "
            "возможно, GitHub недоступен из вашей сети (попробуйте позже "
            "или включите VPN)"
        ) from exc


def _request_json(url: str, timeout: float = 20.0) -> Any:
    raw = _request(url, timeout=timeout)
    try:
        return json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise GitHubError("GitHub вернул некорректный JSON") from exc


def split_repo(repo: str) -> tuple[str, str]:
    parts = (repo or "").strip().split("/")
    if len(parts) != 2 or not all(parts):
        raise GitHubError(f"Некорректное имя репозитория: {repo!r}")
    return parts[0], parts[1]


def latest_release(repo: str) -> dict[str, Any]:
    """Последний релиз репозитория (или пустой dict, если релизов нет)."""
    owner, name = split_repo(repo)
    data = _request_json(f"{API_ROOT}/repos/{owner}/{name}/releases/latest")
    if isinstance(data, dict) and data.get("tag_name"):
        return data
    return {}


def release_assets(repo: str, pattern: str | None = None) -> list[dict[str, Any]]:
    """Ассеты последнего релиза; pattern — glob-подобный шаблон ('fixes-*.zip')."""
    release = latest_release(repo)
    assets = release.get("assets") or []
    if not pattern:
        return list(assets)
    import fnmatch

    return [a for a in assets if fnmatch.fnmatch(str(a.get("name", "")), pattern)]


def resolve_release_asset_url(repo: str, pattern: str) -> tuple[str, str]:
    """Возвращает (url, name) ассета последнего релиза по шаблону."""
    assets = release_assets(repo, pattern)
    if not assets:
        raise GitHubError(f"В релизах {repo} нет ассета {pattern!r}")
    asset = assets[0]
    url = asset.get("browser_download_url") or asset.get("url")
    if not url:
        raise GitHubError(f"У ассета {asset.get('name')} нет ссылки")
    return str(url), str(asset.get("name") or "download.zip")


def repo_zip_url(repo: str, ref: str = "HEAD") -> str:
    """URL zip-архива репозитория (codeload)."""
    owner, name = split_repo(repo)
    if ref in ("", "HEAD", "main", "master"):
        # codeload сам разберёт ветку по умолчанию, но укажем явно для надёжности
        branch = ref if ref not in ("", "HEAD") else "HEAD"
        return f"https://codeload.github.com/{owner}/{name}/zip/{branch}"
    return f"https://codeload.github.com/{owner}/{name}/zip/{urllib.parse.quote(ref)}"


def _fetch_file_jsdelivr(owner: str, name: str, path: str,
                         ref: str) -> bytes | None:
    """Файл через CDN jsDelivr — доступен там, где api.github.com закрыт.

    Возвращает None, если зеркало тоже не ответило (или файла нет).
    """
    quoted = "/".join(urllib.parse.quote(part) for part in path.split("/"))
    refs = [ref] if ref and ref not in ("HEAD", "") else ["main", "master"]
    for branch in refs:
        url = (f"https://cdn.jsdelivr.net/gh/{owner}/{name}"
               f"@{urllib.parse.quote(branch)}/{quoted}")
        try:
            data = _request(url)
        except GitHubError:
            continue
        if data:
            return data
    return None


def fetch_file(repo: str, path: str, ref: str = "HEAD") -> bytes:
    """Сырой файл из репозитория: contents API, при сбое — зеркало jsDelivr."""
    owner, name = split_repo(repo)
    quoted = "/".join(urllib.parse.quote(part) for part in path.split("/"))
    url = f"{API_ROOT}/repos/{owner}/{name}/contents/{quoted}"
    if ref and ref != "HEAD":
        url += "?ref=" + urllib.parse.quote(ref)
    try:
        return _request(url, accept=RAW_ACCEPT)
    except GitHubError as exc:
        data = _fetch_file_jsdelivr(owner, name, path, ref)
        if data:
            return data
        raise exc


def search_repositories(query: str, limit: int = 20,
                        sort: str = "stars") -> list[dict[str, Any]]:
    """Поиск репозиториев (для раздела «Поиск модов»)."""
    params = urllib.parse.urlencode({
        "q": query,
        "per_page": max(1, min(limit, 50)),
        "sort": sort,
        "order": "desc",
    })
    data = _request_json(f"{API_ROOT}/search/repositories?{params}")
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise GitHubError("Неожиданный формат поиска GitHub")
    return items


def repo_tree(repo: str, ref: str = "HEAD") -> list[dict[str, Any]]:
    """Полное дерево файлов репозитория (только blob-записи)."""
    owner, name = split_repo(repo)
    data = _request_json(f"{API_ROOT}/repos/{owner}/{name}/git/trees/{urllib.parse.quote(ref)}?recursive=1")
    tree = data.get("tree") if isinstance(data, dict) else None
    if not isinstance(tree, list):
        raise GitHubError("Не удалось получить дерево репозитория")
    return [t for t in tree if isinstance(t, dict) and t.get("type") == "blob"]
