"""Каталог компонентов и модов: загрузка, валидация, поиск."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import github
from .paths import app_dir

CATALOG_CANDIDATES = [
    app_dir() / "resources" / "catalog.json",
    Path(__file__).resolve().parent.parent / "resources" / "catalog.json",
]

VALID_KINDS = {"github_zip", "github_tag_zip", "github_release_asset", "github_file", "bundled", "url"}


class CatalogError(Exception):
    pass


@dataclass
class CatalogItem:
    """Единое представление компонента или мода."""

    id: str
    name: str
    description: str
    category: str
    kind: str
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def requires(self) -> list[str]:
        return list(self.data.get("requires") or [])

    @property
    def size_hint(self) -> str:
        return str(self.data.get("size_hint") or "")

    @property
    def repo(self) -> str:
        return str(self.data.get("repo") or "")

    @property
    def is_component(self) -> bool:
        return "install" in self.data or self.kind == "bundled"


def _parse_entry(raw: dict[str, Any], fallback_id: str, kind_hint: str) -> CatalogItem:
    if not isinstance(raw, dict):
        raise CatalogError(f"Запись каталога должна быть объектом: {raw!r}")
    item_id = str(raw.get("id") or fallback_id)
    kind = str(raw.get("kind") or "github_file")
    if kind not in VALID_KINDS:
        raise CatalogError(f"{item_id}: неизвестный вид {kind!r}")
    return CatalogItem(
        id=item_id,
        name=str(raw.get("name") or item_id),
        description=str(raw.get("description") or ""),
        category=str(raw.get("category") or kind_hint),
        kind=kind,
        data=dict(raw),
    )


class Catalog:
    """Каталог компонентов (установка в игру) и модов (скрипты)."""

    def __init__(self, components: list[CatalogItem], mods: list[CatalogItem],
                 search_repos: list[str] | None = None) -> None:
        self.components = components
        self.mods = mods
        self.search_repos = search_repos or []
        self._by_id: dict[str, CatalogItem] = {}
        for item in components + mods:
            if item.id in self._by_id:
                raise CatalogError(f"Дублирующийся id в каталоге: {item.id}")
            self._by_id[item.id] = item

    # -- загрузка ----------------------------------------------------------

    @classmethod
    def load(cls, path: Path | None = None) -> Catalog:
        candidates = [path] if path else CATALOG_CANDIDATES
        payload: dict[str, Any] | None = None
        errors: list[str] = []
        for cand in candidates:
            if cand is None:
                continue
            try:
                payload = json.loads(Path(cand).read_text(encoding="utf-8"))
                break
            except (OSError, ValueError) as exc:
                errors.append(f"{cand}: {exc}")
        if payload is None:
            raise CatalogError("Каталог не найден: " + "; ".join(errors))
        return cls.from_dict(payload)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Catalog:
        if not isinstance(payload, dict):
            raise CatalogError("Каталог должен быть объектом")
        components = [
            _parse_entry(raw, f"component-{i}", "component")
            for i, raw in enumerate(payload.get("components") or [])
        ]
        mods = [
            _parse_entry(raw, f"mod-{i}", "mod")
            for i, raw in enumerate(payload.get("mods") or [])
        ]
        repos = [str(r) for r in (payload.get("search_repos") or []) if isinstance(r, str)]
        return cls(components, mods, repos)

    # -- поиск -------------------------------------------------------------

    def get(self, item_id: str) -> CatalogItem | None:
        return self._by_id.get(item_id)

    def component(self, item_id: str) -> CatalogItem:
        item = self.get(item_id)
        if item is None or not item.is_component:
            raise CatalogError(f"Компонент не найден: {item_id}")
        return item

    def search(self, query: str, kind: str = "all") -> list[CatalogItem]:
        """Поиск по названию/описанию/тегам в каталоге."""
        needle = (query or "").strip().lower()
        pool: list[CatalogItem] = []
        if kind in ("all", "components"):
            pool += self.components
        if kind in ("all", "mods"):
            pool += self.mods
        if not needle:
            return list(pool)
        result: list[CatalogItem] = []
        for item in pool:
            haystack = " ".join((
                item.id, item.name, item.description, item.category,
                item.repo, str(item.data.get("path") or ""),
            )).lower()
            if needle in haystack:
                result.append(item)
        return result

    def dependency_tree(self, item_id: str) -> list[str]:
        """Возвращает список id, которые нужно установить перед item_id (включая сам)."""
        ordered: list[str] = []
        seen: set[str] = set()

        def walk(item_id: str) -> None:
            if item_id in seen:
                return
            seen.add(item_id)
            item = self.get(item_id)
            if item is None:
                raise CatalogError(f"Зависимость не найдена: {item_id}")
            for dep in item.requires:
                walk(dep)
            ordered.append(item_id)

        walk(item_id)
        return ordered


# ---------------------------------------------------------------------------
# Поиск модов на GitHub
# ---------------------------------------------------------------------------

@dataclass
class RemoteMod:
    """Мод, найденный вне каталога (GitHub)."""

    repo: str
    path: str
    name: str
    url: str = ""

    @property
    def target(self) -> str:
        return "moonloader/" + Path(self.path).name


def search_github_repos(query: str, limit: int = 15) -> list[dict[str, Any]]:
    """Поиск репозиториев-модов (например: 'moonloader script fps')."""
    q = (query or "").strip()
    if not q:
        return []
    if "moonloader" not in q.lower():
        q = f"{q} moonloader"
    return github.search_repositories(q, limit=limit)


def search_repo_files(repo: str, query: str, limit: int = 30,
                      tree_cache: dict[str, list[dict[str, Any]]] | None = None) -> list[RemoteMod]:
    """Поиск .lua-файлов внутри известного репозитория модов."""
    q = (query or "").strip().lower()
    cache = tree_cache if tree_cache is not None else {}
    if repo not in cache:
        cache[repo] = github.repo_tree(repo)
    results: list[RemoteMod] = []
    for entry in cache[repo]:
        path = str(entry.get("path") or "")
        if not path.lower().endswith(".lua"):
            continue
        if any(part.startswith(".") for part in path.split("/")):
            continue
        if "template" in path.lower() or "example" in path.lower():
            continue
        name = Path(path).stem
        if q and q not in name.lower() and q not in path.lower():
            continue
        results.append(RemoteMod(
            repo=repo,
            path=path,
            name=name,
            url=f"https://github.com/{repo}/blob/HEAD/{path}",
        ))
        if len(results) >= limit:
            break
    return results


def search_mods(query: str, catalog: Catalog,
                extra_repos: list[str] | None = None,
                tree_cache: dict[str, list[dict[str, Any]]] | None = None,
                repo_limit: int = 15) -> tuple[list[CatalogItem], list[RemoteMod]]:
    """Комбинированный поиск: каталог + файлы в репозиториях-источниках.

    Поиск по GitHub-репозиториям опционален: при ошибке сети возвращается
    только результат по каталогу.
    """
    local = catalog.search(query, kind="mods")
    remote: list[RemoteMod] = []
    repos = list(extra_repos if extra_repos is not None else catalog.search_repos)
    if query.strip():
        for repo in repos:
            try:
                remote.extend(search_repo_files(repo, query, tree_cache=tree_cache))
            except github.GitHubError:
                continue
    return local, remote[:repo_limit]
