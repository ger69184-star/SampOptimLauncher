"""Согласованность упаковки: версии, установщик Inno Setup, spec."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sampoptim import __version__

ROOT = Path(__file__).resolve().parent.parent
ISS = ROOT / "installer" / "SampOptimLauncher.iss"


class TestVersions:
    def test_iss_version_matches_package(self):
        text = ISS.read_text(encoding="utf-8-sig")
        match = re.search(r'#define MyAppVersion "([^"]+)"', text)
        assert match, "MyAppVersion не найден в iss"
        assert match.group(1) == __version__

    def test_uninstaller_uses_shared_version(self, tmp_path):
        # DisplayVersion берётся из __version__ — хардкода "1.0.0" нет
        src = (ROOT / "sampoptim" / "uninstaller.py").read_text(encoding="utf-8")
        assert '"1.0.0"' not in src
        assert "__version__" in src


class TestIssStructure:
    @pytest.fixture
    def text(self) -> str:
        return ISS.read_text(encoding="utf-8-sig")

    def test_utf8_bom_and_crlf(self):
        raw = ISS.read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf"), "нет UTF-8 BOM"
        assert b"\r\n" in raw
        assert b"\n" not in raw.replace(b"\r\n", b""), "смешанные переводы строк"

    def test_samp_task_present(self, text):
        assert 'Name: "samp"' in text
        assert "SA-MP" in text

    def test_code_section_downloads_samp(self, text):
        assert "[Code]" in text
        assert "DownloadTemporaryFile" in text
        assert "sa-mp-0.3.7-R5-2-MP-install.exe" in text
        # тихая установка NSIS в каталог игры
        assert "'/S /D=' + GtaDir" in text
        # три зеркала официального сайта
        assert text.count("https://") >= 3
        # сообщения в тихом режиме не должны показываться
        assert "WizardSilent" in text

    def test_gta_detection_present(self, text):
        assert "gta_sa.exe" in text
        assert "DetectGtaDir" in text

    def test_page_validation_and_autodetect(self, text):
        # Страница: автовыбор, кнопка, валидация перед продолжением
        assert "NextButtonClick" in text
        assert "CurPageChanged" in text
        assert "Автопоиск папки игры" in text
        assert "ForceDirectories" in text  # создание папки по запросу

    def test_steam_library_detection(self, text):
        # Кастомные библиотеки Steam: libraryfolders.vdf парсится и в Inno
        assert "libraryfolders.vdf" in text
        assert "LoadStringFromFile" in text
        assert "SteamLibrary" in text

    def test_interactive_flow_verifies_samp(self, text):
        # Интерактивно: окно SA-MP (SW_SHOW), после — проверка samp.exe
        assert "ewNoWait" in text  # открытие страницы скачивания
        assert "samp.exe отсутствует" in text or "samp.exe" in text
        assert "SW_SHOW" in text

    def test_uninstall_removes_everything(self, text):
        assert "CurUninstallStepChanged" in text
        assert "--from-uninstaller" in text  # защита от рекурсии
        assert "filesandordirs" in text  # {app}\data удаляется целиком
        assert "{userappdata}\\SampOptimLauncher" in text  # APPDATA-данные
