"""Тесты каталога компонентов и поиска модов."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sampoptim import catalog as cat
from sampoptim.catalog import Catalog, CatalogError


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load()


class TestBundledCatalog:
    def test_loads(self, catalog: Catalog):
        assert catalog.components, "каталог компонентов пуст"
        assert catalog.mods, "каталог модов пуст"

    def test_required_components_present(self, catalog: Catalog):
        for component_id in ("asi-loader", "moonloader", "sampfuncs", "fixes",
                             "sampoptim"):
            item = catalog.component(component_id)
            assert item.id == component_id

    def test_moonloader_requires_asi_loader(self, catalog: Catalog):
        item = catalog.component("moonloader")
        assert "asi-loader" in item.requires

    def test_fixes_requires_moonloader_and_sampfuncs(self, catalog: Catalog):
        item = catalog.component("fixes")
        assert "moonloader" in item.requires
        assert "sampfuncs" in item.requires

    def test_sampfuncs_requires_cleo(self, catalog: Catalog):
        """SAMPFUNCS по документации требует CLEO 4.1+ — без него не грузится."""
        item = catalog.component("sampfuncs")
        assert "asi-loader" in item.requires
        assert "cleo" in item.requires

    def test_dependency_tree_orders_deps_first(self, catalog: Catalog):
        order = catalog.dependency_tree("fixes")
        assert order[0] == "asi-loader"
        assert order.index("moonloader") < order.index("fixes")
        assert order.index("sampfuncs") < order.index("fixes")
        assert order[-1] == "fixes"

    def test_dependency_tree_no_duplicates(self, catalog: Catalog):
        order = catalog.dependency_tree("fixes")
        assert len(order) == len(set(order))

    def test_bundled_script_component(self, catalog: Catalog):
        item = catalog.component("sampoptim")
        assert item.kind == "bundled"
        assert item.data["bundle"] == "lua/sampoptim.lua"

    def test_all_kinds_valid(self, catalog: Catalog):
        for item in catalog.components + catalog.mods:
            assert item.kind in cat.VALID_KINDS
            assert item.name
            assert item.id


class TestSearch:
    def test_search_empty_query_returns_all(self, catalog: Catalog):
        assert len(catalog.search("", kind="mods")) == len(catalog.mods)

    def test_search_component(self, catalog: Catalog):
        found = catalog.search("moonloader", kind="components")
        assert any(i.id == "moonloader" for i in found)

    def test_search_mod_by_description(self, catalog: Catalog):
        found = catalog.search("калькулятор", kind="mods")
        assert any(i.id == "mini-calc" for i in found)

    def test_search_case_insensitive(self, catalog: Catalog):
        found = catalog.search("CLICKWARP", kind="mods")
        assert any(i.id == "clickwarp" for i in found)

    def test_search_no_results(self, catalog: Catalog):
        assert catalog.search("несуществующиймодxyz") == []

    def test_get_missing(self, catalog: Catalog):
        assert catalog.get("нет-такого") is None
        with pytest.raises(CatalogError):
            catalog.component("нет-такого")


class TestCatalogValidation:
    def test_rejects_non_dict(self):
        with pytest.raises(CatalogError):
            Catalog.from_dict([1, 2])

    def test_rejects_unknown_kind(self):
        payload = {"components": [{"id": "x", "name": "x", "kind": "ftp"}]}
        with pytest.raises(CatalogError):
            Catalog.from_dict(payload)

    def test_rejects_duplicate_ids(self):
        payload = {
            "components": [
                {"id": "same", "name": "a", "kind": "bundled"},
                {"id": "same", "name": "b", "kind": "bundled"},
            ],
        }
        with pytest.raises(CatalogError):
            Catalog.from_dict(payload)

    def test_missing_dependency_raises(self):
        payload = {"components": [
            {"id": "a", "name": "a", "kind": "bundled", "requires": ["ghost"]},
        ]}
        catalog = Catalog.from_dict(payload)
        with pytest.raises(CatalogError):
            catalog.dependency_tree("a")

    def test_load_missing_file(self, tmp_path: Path):
        with pytest.raises(CatalogError):
            Catalog.load(tmp_path / "nope.json")

    def test_broken_json_file(self, tmp_path: Path):
        p = tmp_path / "bad.json"
        p.write_text("{oops", encoding="utf-8")
        with pytest.raises(CatalogError):
            Catalog.load(p)

    def test_bundled_catalog_is_valid_json_on_disk(self):
        path = Path(__file__).resolve().parent.parent / "resources" / "catalog.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "components" in data and "mods" in data


class TestSearchMods:
    def test_search_mods_local_only_on_error(self, catalog: Catalog, monkeypatch):
        def boom(*_a, **_k):
            raise cat.github.GitHubError("офлайн")

        monkeypatch.setattr(cat.github, "repo_tree", boom)
        local, remote = cat.search_mods("clickwarp", catalog)
        assert any(i.id == "clickwarp" for i in local)
        assert remote == []

    def test_search_mods_uses_tree_cache(self, catalog: Catalog, monkeypatch):
        calls = {"n": 0}

        def fake_tree(repo, ref="HEAD"):
            calls["n"] += 1
            return [
                {"path": "folder/CoolScript.lua"},
                {"path": "folder/example.lua"},
                {"path": "README.md"},
            ]

        monkeypatch.setattr(cat.github, "repo_tree", fake_tree)
        cache: dict = {}
        _, remote = cat.search_mods("cool", catalog, tree_cache=cache)
        assert remote and all(m.name == "CoolScript" for m in remote)
        assert remote[0].target.endswith("CoolScript.lua")
        # Второй поиск использует кэш — repo_tree больше не зовётся.
        calls_after_first = calls["n"]
        assert calls_after_first > 0
        cat.search_mods("cool", catalog, tree_cache=cache)
        assert calls["n"] == calls_after_first


class TestFetchFileMirror:
    """При недоступности api.github.com моды берутся с CDN-зеркала."""

    def test_jsdelivr_fallback(self, monkeypatch):
        from sampoptim import github
        calls: list[str] = []

        def fake_request(url, accept=None, timeout=20.0):
            calls.append(url)
            if "api.github.com" in url:
                raise github.GitHubNetworkError("заблокировано")
            return b"-- lua --"

        monkeypatch.setattr(github, "_request", fake_request)
        data = github.fetch_file("ins1x/moonloader-scripts",
                                 "uif-fixes/noPostFX.lua")
        assert data == b"-- lua --"
        assert any("cdn.jsdelivr.net" in u for u in calls)
        assert calls[1].endswith("@main/uif-fixes/noPostFX.lua")

    def test_fallback_failure_raises_original(self, monkeypatch):
        from sampoptim import github

        def fake_request(url, accept=None, timeout=20.0):
            raise github.GitHubNetworkError("сеть недоступна")

        monkeypatch.setattr(github, "_request", fake_request)
        with pytest.raises(github.GitHubNetworkError, match="сеть недоступна"):
            github.fetch_file("owner/repo", "file.lua")
