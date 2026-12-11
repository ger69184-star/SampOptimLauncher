"""Точки входа: PyInstaller-скрипт и `python main.py` не должны падать.

Регресс к багу v1.0.0: spec собирал ``sampoptim/__main__.py`` (относительный
импорт) как обычный скрипт → frozen exe падал с
«attempted relative import with no known parent package».
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestMainEntryScript:
    def test_main_py_exists(self):
        assert (ROOT / "main.py").is_file()

    def test_main_py_has_no_relative_imports(self):
        """Абсолютные импорты — иначе PyInstaller выполнит без пакета."""
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
        relative = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.level > 0
        ]
        assert relative == [], f"относительные импорты в main.py: {relative}"

    def test_main_py_uninstall_runs(self, tmp_path: Path):
        """Запуск скриптом: ``python main.py --uninstall`` завершается."""
        env = dict(os.environ)
        env.update({
            "XDG_DATA_HOME": str(tmp_path / "xdg"),
            "APPDATA": str(tmp_path / "appdata"),
            "USERPROFILE": str(tmp_path / "userprofile"),
        })
        proc = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--uninstall"],
            capture_output=True, text=True, timeout=60, env=env, cwd=ROOT,
        )
        assert proc.returncode == 0, proc.stderr


class TestSpec:
    def _spec(self) -> str:
        return (ROOT / "SampOptimLauncher.spec").read_text(encoding="utf-8")

    def test_entry_is_root_main_py(self):
        spec = self._spec()
        assert '[str(ROOT / "main.py")]' in spec
        assert '"sampoptim" / "__main__.py"' not in spec, (
            "spec не должен использовать sampoptim/__main__.py как вход"
        )

    def test_icon_bundled_in_datas(self):
        spec = self._spec()
        assert 'resources" / "icon.ico"' in spec or (
            "icon.ico" in spec and "datas" in spec
        )

    def test_entry_importable_as_module(self):
        """Точка входа экспортирует main (можно подхватить из тестов)."""
        sys.path.insert(0, str(ROOT))
        try:
            import main as entry_main  # noqa: PLC0415
            assert callable(entry_main.main)
        finally:
            sys.path.remove(str(ROOT))
