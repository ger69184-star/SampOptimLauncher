"""Настройки лаунчера: загрузка, сохранение, значения по умолчанию."""

from __future__ import annotations

import json
import threading
from copy import deepcopy
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .paths import config_path

# ---------------------------------------------------------------------------
# Настройки оптимизации (применяются в игре Lua-скриптом sampoptim.lua)
# ---------------------------------------------------------------------------

PRESETS = {
    # Название: (far_clip, fog_start, particles, shadows, postfx, clouds, fps_limit)
    "max_fps": {
        "far_clip": 0.45,
        "fog_start": 0.45,
        "particles": False,
        "shadows": False,
        "postfx": False,
        "clouds": 0.2,
        "fps_limit": 60,
    },
    "balanced": {
        "far_clip": 0.75,
        "fog_start": 0.75,
        "particles": True,
        "shadows": True,
        "postfx": False,
        "clouds": 0.6,
        "fps_limit": 60,
    },
    "beautiful": {
        "far_clip": 1.15,
        "fog_start": 1.1,
        "particles": True,
        "shadows": True,
        "postfx": True,
        "clouds": 1.0,
        "fps_limit": 0,
    },
}


@dataclass
class OptimizeSettings:
    """Всё, что регулируется в меню «Оптимизация»."""

    preset: str = "balanced"
    # Прорисовка / туман: множители к оригинальному timecyc.
    far_clip: float = 0.75
    fog_start: float = 0.75
    # Частицы и тени: False = выключено (максимальный FPS).
    particles: bool = True
    shadows: bool = True
    # Пост-обработка (motion blur и пр.): False = выключено.
    postfx: bool = True
    # Облака: 0..1 (доля от оригинальной плотности).
    clouds: float = 0.6
    # «Красота» (применяется поверх, только когда включена пост-обработка
    # или отдельно — см. Lua-скрипт).
    water_saturation: float = 1.0     # насыщенность воды 0.5..1.8
    night_glow: float = 1.0           # яркость ночных огней 0.5..2.0
    color_filter: str = "neutral"     # warm | neutral | cold
    # Лимит FPS: 0 = без лимита, иначе 30/60/100...
    fps_limit: int = 60
    # Ровный отклик: убирает 14-мс «двойной кадр» движка, чтобы отклик
    # управления не дёргался при капе FPS (только при включённом лимите).
    stable_input: bool = True
    # Оверлей FPS/времени кадра поверх игры (рисует Lua-скрипт).
    fps_overlay: bool = False
    # Низкая задержка: vsync выключается при капе FPS (патч движка) —
    # кадр показывается сразу, отклик «рука → экран» меньше.
    low_latency: bool = True
    # Максимум CPU при запуске игры: приоритет HIGH, привязка к
    # производительным ядрам (гибридные CPU), схема питания на максимум.
    cpu_boost: bool = True

    def validate(self) -> OptimizeSettings:
        self.far_clip = _float(self.far_clip, 0.75, 0.2, 2.0)
        self.fog_start = _float(self.fog_start, 0.75, 0.2, 2.0)
        self.clouds = _float(self.clouds, 0.6, 0.0, 1.0)
        self.water_saturation = _float(self.water_saturation, 1.0, 0.5, 1.8)
        self.night_glow = _float(self.night_glow, 1.0, 0.5, 2.0)
        if self.color_filter not in ("warm", "neutral", "cold"):
            self.color_filter = "neutral"
        try:
            self.fps_limit = int(self.fps_limit)
        except (TypeError, ValueError):
            self.fps_limit = 60
        if self.fps_limit not in (0, 30, 60, 100, 120):
            self.fps_limit = 60
        self.stable_input = bool(self.stable_input)
        self.fps_overlay = bool(self.fps_overlay)
        self.low_latency = bool(self.low_latency)
        self.cpu_boost = bool(self.cpu_boost)
        if self.preset not in PRESETS:
            self.preset = "balanced"
        return self

    def as_dict(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> OptimizeSettings:
        obj = cls()
        if data:
            for f in fields(cls):
                if f.name in data:
                    setattr(obj, f.name, data[f.name])
        return obj.validate()


@dataclass
class Settings:
    """Полный набор настроек лаунчера."""

    game_dir: str = ""
    nickname: str = "Player"
    hide_on_game_start: bool = True
    auto_refresh_servers: bool = True
    refresh_interval: int = 60           # секунд
    low_priority_when_idle: bool = True
    optimize: OptimizeSettings = field(default_factory=OptimizeSettings)
    favorites: list[dict[str, Any]] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)
    last_servers: list[dict[str, Any]] = field(default_factory=list)
    language: str = "ru"
    # Встроенная запись экрана игры (AVI/MJPG).
    rec_fps: int = 30
    rec_quality: int = 90

    def validate(self) -> Settings:
        self.nickname = str(self.nickname or "").strip()[:24] or "Player"
        try:
            self.refresh_interval = int(_clamp(int(self.refresh_interval), 15, 3600))
        except (TypeError, ValueError):
            self.refresh_interval = 60
        self.optimize = OptimizeSettings.from_dict(
            self.optimize.as_dict() if isinstance(self.optimize, OptimizeSettings) else self.optimize
        )
        for name in ("favorites", "history", "last_servers"):
            value = getattr(self, name)
            if not isinstance(value, list):
                setattr(self, name, [])
        self.history = self.history[:50]
        self.last_servers = self.last_servers[:50]
        try:
            self.rec_fps = int(self.rec_fps)
        except (TypeError, ValueError):
            self.rec_fps = 30
        if self.rec_fps not in (15, 24, 30, 60):
            self.rec_fps = 30
        try:
            self.rec_quality = int(self.rec_quality)
        except (TypeError, ValueError):
            self.rec_quality = 90
        self.rec_quality = int(_clamp(self.rec_quality, 50, 95))
        return self

    # -- сериализация -------------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        return {
            "game_dir": self.game_dir,
            "nickname": self.nickname,
            "hide_on_game_start": bool(self.hide_on_game_start),
            "auto_refresh_servers": bool(self.auto_refresh_servers),
            "refresh_interval": self.refresh_interval,
            "low_priority_when_idle": bool(self.low_priority_when_idle),
            "optimize": self.optimize.as_dict(),
            "favorites": self.favorites,
            "history": self.history,
            "last_servers": self.last_servers,
            "language": self.language,
            "rec_fps": self.rec_fps,
            "rec_quality": self.rec_quality,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Settings:
        obj = cls()
        if isinstance(data, dict):
            for name in (
                "game_dir",
                "nickname",
                "hide_on_game_start",
                "auto_refresh_servers",
                "refresh_interval",
                "low_priority_when_idle",
                "language",
                "rec_fps",
                "rec_quality",
            ):
                if name in data:
                    setattr(obj, name, data[name])
            if "optimize" in data:
                obj.optimize = OptimizeSettings.from_dict(data["optimize"])
            for name in ("favorites", "history", "last_servers"):
                if name in data and isinstance(data[name], list):
                    setattr(obj, name, data[name])
        return obj.validate()


class ConfigStore:
    """Потокобезопасное чтение/запись настроек на диск."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else config_path()
        # RLock: вложенные вызовы (save внутри update и т.п.) безопасны.
        self._lock = threading.RLock()
        self.settings = self._load()

    def _load(self) -> Settings:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return Settings.from_dict(raw)
        except (OSError, ValueError, TypeError, AttributeError):
            # Битый/правленый вручную конфиг не должен ломать запуск.
            return Settings()

    def reload(self) -> Settings:
        with self._lock:
            self.settings = self._load()
        return self.settings

    def save(self, settings: Settings | None = None) -> None:
        with self._lock:
            if settings is not None:
                settings = settings.validate()
                self.settings = settings
            payload = json.dumps(self.settings.as_dict(), ensure_ascii=False, indent=2)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(self.path)

    def update(self, **kwargs: Any) -> Settings:
        with self._lock:
            for key, value in kwargs.items():
                setattr(self.settings, key, value)
            self.settings = self.settings.validate()
        self.save()
        return self.settings


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _float(value: Any, default: float, low: float, high: float) -> float:
    """Коэрция в float без исключений: мусор → default (затем clamp)."""
    try:
        return _clamp(float(value), low, high)
    except (TypeError, ValueError):
        return default


def default_settings() -> Settings:
    return deepcopy(Settings())
