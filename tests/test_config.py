"""Тесты настроек и конфигурационного хранилища."""

from __future__ import annotations

import json

from sampoptim.config import (
    PRESETS,
    ConfigStore,
    OptimizeSettings,
    Settings,
)


class TestOptimizeSettings:
    def test_defaults_valid(self):
        opt = OptimizeSettings().validate()
        assert opt.far_clip == 0.75
        assert opt.particles is True
        assert opt.fps_limit == 60

    def test_clamping(self):
        opt = OptimizeSettings(far_clip=99.0, fog_start=-5.0, clouds=7.0,
                               water_saturation=0.0, night_glow=100.0)
        opt.validate()
        assert opt.far_clip == 2.0
        assert opt.fog_start == 0.2
        assert opt.clouds == 1.0
        assert opt.water_saturation == 0.5
        assert opt.night_glow == 2.0

    def test_bad_color_filter_reset(self):
        opt = OptimizeSettings(color_filter="фиолетовый").validate()
        assert opt.color_filter == "neutral"

    def test_fps_limit_whitelist(self):
        assert OptimizeSettings(fps_limit=77).validate().fps_limit == 60
        assert OptimizeSettings(fps_limit=0).validate().fps_limit == 0
        assert OptimizeSettings(fps_limit="120").validate().fps_limit == 120

    def test_from_dict_ignores_unknown(self):
        opt = OptimizeSettings.from_dict({"far_clip": 1.5, "mystery": 1})
        assert opt.far_clip == 1.5

    def test_presets_apply(self):
        for _key, preset in PRESETS.items():
            opt = OptimizeSettings(**preset).validate()
            assert opt.far_clip == preset["far_clip"]
            assert opt.particles == preset["particles"]


class TestSettings:
    def test_defaults(self):
        s = Settings()
        assert s.nickname == "Player"
        assert s.hide_on_game_start is True
        assert s.optimize.preset == "balanced"

    def test_nickname_truncated(self):
        # SA-MP принимает максимум 20 символов — раньше было 24.
        s = Settings(nickname=" " + "x" * 50)
        s.validate()
        assert len(s.nickname) <= 20
        assert s.nickname == "x" * 20

    def test_empty_nickname_fallback(self):
        s = Settings(nickname="   ")
        s.validate()
        assert s.nickname == "Player"

    def test_history_capped(self):
        s = Settings(history=[{"ip": str(i)} for i in range(100)])
        s.validate()
        assert len(s.history) == 50

    def test_roundtrip(self):
        s = Settings(nickname="Kolyan", game_dir="C:/Games/GTA")
        s.optimize.far_clip = 1.2
        s.favorites = [{"ip": "1.1.1.1", "port": 7777}]
        again = Settings.from_dict(json.loads(json.dumps(s.as_dict())))
        assert again.nickname == "Kolyan"
        assert again.optimize.far_clip == 1.2
        assert again.favorites[0]["ip"] == "1.1.1.1"

    def test_from_garbage(self):
        s = Settings.from_dict(None)
        assert s.nickname == "Player"
        s = Settings.from_dict([1, 2, 3])
        assert s.nickname == "Player"


class TestConfigStore:
    def test_save_and_reload(self, tmp_path):
        path = tmp_path / "config.json"
        store = ConfigStore(path=path)
        store.settings.nickname = "Tester"
        store.save()
        store2 = ConfigStore(path=path)
        assert store2.settings.nickname == "Tester"

    def test_corrupt_file_gives_defaults(self, tmp_path):
        path = tmp_path / "config.json"
        path.write_text("{broken", encoding="utf-8")
        store = ConfigStore(path=path)
        assert store.settings.nickname == "Player"

    def test_update_helper(self, tmp_path):
        store = ConfigStore(path=tmp_path / "c.json")
        store.update(nickname="New", refresh_interval=30)
        again = ConfigStore(path=tmp_path / "c.json")
        assert again.settings.nickname == "New"
        assert again.settings.refresh_interval == 30

    def test_atomic_write_no_tmp_left(self, tmp_path):
        store = ConfigStore(path=tmp_path / "c.json")
        store.save()
        leftovers = list(tmp_path.glob("*.tmp"))
        assert leftovers == []


def test_response_settings_roundtrip(store):
    s = store.reload()
    s.optimize.stable_input = False
    s.optimize.fps_overlay = True
    store.save(s)
    again = store.reload()
    assert again.optimize.stable_input is False
    assert again.optimize.fps_overlay is True


def test_latency_cpu_and_recording_settings_roundtrip(store):
    s = store.reload()
    s.optimize.low_latency = False
    s.optimize.cpu_boost = False
    s.rec_fps = 60
    s.rec_quality = 70
    store.save(s)
    again = store.reload()
    assert again.optimize.low_latency is False
    assert again.optimize.cpu_boost is False
    assert again.rec_fps == 60
    assert again.rec_quality == 70


def test_recording_settings_validation(store):
    s = store.reload()
    s.rec_fps = 999
    s.rec_quality = 500
    store.save(s)
    again = store.reload()
    assert again.rec_fps == 30       # недопустимое → по умолчанию
    assert again.rec_quality == 95   # зажато в 50..95
