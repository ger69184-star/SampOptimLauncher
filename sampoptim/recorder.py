"""Встроенная запись экрана игры без сторонних программ.

Технология: GDI-захват окна игры (PrintWindow/BitBlt) → JPEG (Pillow) →
контейнер AVI (MJPEG), написанный вручную. Никаких внешних кодеков:
кадры лежат в AVI как обычные JPEG, проигрывают все плееры.

Работает только на Windows (там же хоткей F9); на других ОС модуль
безопасно импортируется, но start() сообщает об ошибке.
"""

from __future__ import annotations

import io
import struct
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .paths import data_dir

# ---------------------------------------------------------------------------
# Папка записей
# ---------------------------------------------------------------------------


def videos_dir() -> Path:
    path = data_dir() / "videos"
    path.mkdir(parents=True, exist_ok=True)
    return path


# ---------------------------------------------------------------------------
# AVI (MJPEG) — минимальный писатель контейнера
# ---------------------------------------------------------------------------


class MjpgAviWriter:
    """Пишет AVI с одним видеопотоком MJPEG (кадры — готовые JPEG).

    Контейнер собирается вручную: заголовки заполняются в close()
    (позиции зарезервированы заранее), индекс idx1 пишется в конце —
    это стандартный формат, который читают VLC/ffplay/Windows Media Player.
    """

    def __init__(self, path: Path, width: int, height: int, fps: int) -> None:
        if width <= 0 or height <= 0 or fps <= 0:
            raise ValueError("AVI: некорректные размеры/частота")
        self.path = Path(path)
        self.width = width
        self.height = height
        self.fps = fps
        self._frames: list[tuple[int, int]] = []  # (позиция чанка, размер)
        self._fh = open(self.path, "w+b")
        self._closed = False
        self._write_headers()

    # -- внутренняя разметка ---------------------------------------------

    def _write_headers(self) -> None:
        f = self._fh
        f.write(b"RIFF")
        self._pos_riff_size = f.tell()
        f.write(struct.pack("<I", 0))  # размер заплатим в close
        f.write(b"AVI ")

        # ---- hdrl ----
        f.write(b"LIST")
        self._pos_hdrl_size = f.tell()
        f.write(struct.pack("<I", 0))
        f.write(b"hdrl")

        f.write(b"avih")
        f.write(struct.pack("<I", 56))
        self._pos_avih = f.tell()
        # MainAVIHeader: заполняется в close (кадры/буфер), нули сейчас.
        f.write(struct.pack(
            "<14I",
            1_000_000 // self.fps,   # микросекунд на кадр
            0,                       # dwMaxBytesPerSec (close)
            0,                       # dwPaddingGranularity
            0x10,                    # dwFlags: AVIF_HASINDEX
            0,                       # dwTotalFrames (close)
            0,                       # dwInitialFrames
            1,                       # dwStreams
            0,                       # dwSuggestedBufferSize (close)
            self.width,
            self.height,
            0, 0, 0, 0,              # dwReserved[4]
        ))

        f.write(b"LIST")
        self._pos_strl_size = f.tell()
        f.write(struct.pack("<I", 0))
        f.write(b"strl")

        f.write(b"strh")
        f.write(struct.pack("<I", 56))
        self._pos_strh = f.tell()
        f.write(b"vidsMJPG")
        f.write(struct.pack(
            "<IHHIIIIIIII",
            0,        # dwFlags
            0, 0,     # wPriority, wLanguage
            0,        # dwInitialFrames
            1,        # dwScale
            self.fps, # dwRate
            0,        # dwStart
            0,        # dwLength (close)
            0,        # dwSuggestedBufferSize (close)
            0xFFFFFFFF,  # dwQuality (-1 = по умолчанию)
            0,        # dwSampleSize
        ))
        f.write(struct.pack("<hhhh", 0, 0, self.width, self.height))  # rcFrame

        f.write(b"strf")
        f.write(struct.pack("<I", 40))
        # BITMAPINFOHEADER для MJPG.
        f.write(struct.pack(
            "<IiiHHIIiiII",
            40,                 # biSize
            self.width,
            self.height,
            1,                  # biPlanes
            24,                 # biBitCount
            struct.unpack("<I", b"MJPG")[0],
            self.width * self.height * 3,
            0, 0, 0, 0,
        ))

        # Закрыть hdrl (патчи размеров — и сразу назад в конец: movi
        # пишется строго после hdrl).
        hdrl_end = f.tell()
        f.seek(self._pos_hdrl_size)
        f.write(struct.pack("<I", hdrl_end - self._pos_hdrl_size - 4))
        f.seek(self._pos_strl_size)
        f.write(struct.pack("<I", hdrl_end - self._pos_strl_size - 4))
        f.seek(hdrl_end)

        # ---- movi ----
        f.write(b"LIST")
        self._pos_movi_size = f.tell()
        f.write(struct.pack("<I", 0))
        self._pos_movi_data = f.tell()  # отсюда считаются offsets в idx1
        f.write(b"movi")
        self._pos_movi_start = f.tell()  # позиция первого чанка

    # -- кадры ------------------------------------------------------------

    def add_jpeg(self, jpeg: bytes) -> None:
        if self._closed:
            raise ValueError("AVI writer закрыт")
        if not jpeg:
            return
        pos = self._fh.tell()
        self._fh.write(b"00dc")
        self._fh.write(struct.pack("<I", len(jpeg)))
        self._fh.write(jpeg)
        if len(jpeg) % 2:
            self._fh.write(b"\x00")  # чанки выравниваются по чётности
        self._frames.append((pos, len(jpeg)))

    @property
    def frame_count(self) -> int:
        return len(self._frames)

    # -- завершение -------------------------------------------------------

    def close(self) -> Path:
        if self._closed:
            return self.path
        f = self._fh
        frames = len(self._frames)
        avg = (
            sum(size for _, size in self._frames) // frames if frames else 0
        )

        # movi LIST size.
        movi_end = f.tell()
        f.seek(self._pos_movi_size)
        f.write(struct.pack("<I", movi_end - self._pos_movi_size - 4))
        f.seek(movi_end)  # вернуться в конец: idx1 пишется после movi

        # idx1.
        f.write(b"idx1")
        f.write(struct.pack("<I", 16 * frames))
        for pos, size in self._frames:
            offset = pos - self._pos_movi_data  # первый чанк = 4
            f.write(b"00dc")
            f.write(struct.pack("<III", 0x10, offset, size))  # AVIIF_KEYFRAME

        # RIFF size.
        file_end = f.tell()
        f.seek(self._pos_riff_size)
        f.write(struct.pack("<I", file_end - 8))

        # avih: кадры, буфер, байт/сек.
        f.seek(self._pos_avih + 16)            # dwTotalFrames
        f.write(struct.pack("<I", frames))
        f.seek(self._pos_avih + 28)            # dwSuggestedBufferSize
        f.write(struct.pack("<I", max(avg, 64 * 1024)))
        f.seek(self._pos_avih + 4)             # dwMaxBytesPerSec
        f.write(struct.pack("<I", int(avg * self.fps * 1.2) + 1))

        # strh: dwLength + буфер.
        f.seek(self._pos_strh + 32)
        f.write(struct.pack("<I", frames))
        f.seek(self._pos_strh + 40)
        f.write(struct.pack("<I", max(avg, 64 * 1024)))

        f.flush()
        f.close()
        self._closed = True
        return self.path

    def __enter__(self) -> MjpgAviWriter:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Захват окна игры (Windows GDI)
# ---------------------------------------------------------------------------

PW_RENDERFULLCONTENT = 0x00000002
BI_RGB = 0
DIB_RGB_COLORS = 0
SRCCOPY = 0x00CC0020
WM_HOTKEY = 0x0312
VK_F9 = 0x78


def _win32() -> bool:
    import sys
    return sys.platform == "win32"


def find_game_window() -> int | None:
    """HWND крупнейшего видимого окна gta_sa.exe/samp.exe (или None)."""
    if not _win32():
        return None
    import ctypes

    from .game import GAME_EXE, SAMP_EXE, _pids_for_names

    pids = set(_pids_for_names({GAME_EXE, SAMP_EXE}))
    if not pids:
        return None
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    best = {"hwnd": 0, "area": 0}

    import ctypes.wintypes as wt

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def _cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in pids:
            return True
        rect = wt.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
        if area > best["area"]:
            best["hwnd"] = hwnd
            best["area"] = area
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return int(best["hwnd"]) or None


def grab_window_rgba(hwnd: int) -> tuple[int, int, bytes] | None:
    """Захват окна: (ширина, высота, BGRA-пиксели top-down) или None."""
    if not _win32() or not hwnd:
        return None
    import ctypes
    import ctypes.wintypes as wt

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    gdi32 = ctypes.windll.gdi32  # type: ignore[attr-defined]

    if user32.IsIconic(hwnd):
        return None
    rect = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", ctypes.c_uint32),
            ("biWidth", ctypes.c_int32),
            ("biHeight", ctypes.c_int32),
            ("biPlanes", ctypes.c_uint16),
            ("biBitCount", ctypes.c_uint16),
            ("biCompression", ctypes.c_uint32),
            ("biSizeImage", ctypes.c_uint32),
            ("biXPelsPerMeter", ctypes.c_int32),
            ("biYPelsPerMeter", ctypes.c_int32),
            ("biClrUsed", ctypes.c_uint32),
            ("biClrImportant", ctypes.c_uint32),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", ctypes.c_uint32 * 3),
        ]

    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = width
    bi.bmiHeader.biHeight = -height  # top-down
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = BI_RGB

    hdc_mem = gdi32.CreateCompatibleDC(0)
    if not hdc_mem:
        return None
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(
        hdc_mem, ctypes.byref(bi), DIB_RGB_COLORS, ctypes.byref(bits),
        None, 0)
    if not hbmp or not bits.value:
        gdi32.DeleteDC(hdc_mem)
        return None
    old = gdi32.SelectObject(hdc_mem, hbmp)
    try:
        ok = user32.PrintWindow(hwnd, hdc_mem, PW_RENDERFULLCONTENT)
        if not ok:
            # Резервный путь: копируем область окна с экрана.
            hdc_screen = user32.GetDC(0)
            if hdc_screen:
                gdi32.BitBlt(hdc_mem, 0, 0, width, height,
                             hdc_screen, rect.left, rect.top, SRCCOPY)
                user32.ReleaseDC(0, hdc_screen)
        data = ctypes.string_at(bits.value, width * height * 4)
    finally:
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
    if not data:
        return None
    return width, height, data


def encode_jpeg(bgra: bytes, width: int, height: int, quality: int) -> bytes:
    """BGRA → JPEG bytes (Pillow)."""
    from PIL import Image

    img = Image.frombuffer("RGBA", (width, height), bgra, "raw", "BGRA", 0, 1)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=int(quality))
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Рекордер
# ---------------------------------------------------------------------------


class ScreenRecorder:
    """Поток записи: захват окна → JPEG → AVI; старт/стоп + хоткей F9."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop_evt = threading.Event()
        self._writer: MjpgAviWriter | None = None
        self._hotkey_thread: threading.Thread | None = None
        self._hotkey_stop = threading.Event()
        self._hotkey_tid: list[int] = []
        self.last_error = ""
        self.last_path: Path | None = None
        self.started_at: float | None = None

    @property
    def is_recording(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    # -- запись -----------------------------------------------------------

    def start(self, fps: int = 30, quality: int = 90) -> str | None:
        """Начинает запись; None — ок, иначе текст ошибки."""
        self.last_path = None  # не возвращать путь прошлой записи при сбое
        if not _win32():
            return "Запись экрана доступна только на Windows"
        if find_game_window() is None:
            return "Окно игры не найдено — запустите GTA SA / SA-MP"
        with self._lock:
            if self.is_recording:
                return "Запись уже идёт"
            self.last_error = ""
            self._stop_evt.clear()
            stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
            path = videos_dir() / f"sampoptim_{stamp}.avi"
            self._thread = threading.Thread(
                target=self._record_loop, args=(path, int(fps), int(quality)),
                name="screen-recorder", daemon=True)
            self._thread.start()
            self.started_at = time.monotonic()
            return None

    def stop(self) -> Path | None:
        """Останавливает запись; возвращает путь к AVI (или None)."""
        with self._lock:
            thread = self._thread
            if thread is None or not thread.is_alive():
                return None
            self._stop_evt.set()
        thread.join(timeout=10)
        with self._lock:
            self._thread = None
        return self.last_path

    def toggle(self, fps: int = 30, quality: int = 90) -> tuple[str, Path | None]:
        """F9: старт, если не идёт, иначе стоп. (статус, путь)."""
        if self.is_recording:
            path = self.stop()
            if path:
                return ("stopped", path)
            return ("stopped", None)
        err = self.start(fps, quality)
        if err:
            return ("error:" + err, None)
        return ("started", None)

    def _record_loop(self, path: Path, fps: int, quality: int) -> None:
        writer: MjpgAviWriter | None = None
        missing_since: float | None = None
        try:
            interval = 1.0 / max(1, fps)
            next_frame = time.monotonic()
            while not self._stop_evt.is_set():
                hwnd = find_game_window()
                if not hwnd:
                    if missing_since is None:
                        missing_since = time.monotonic()
                    elif time.monotonic() - missing_since > 3.0:
                        self.last_error = "Окно игры не найдено — запись остановлена"
                        break
                    time.sleep(0.25)
                    continue
                missing_since = None
                frame = grab_window_rgba(hwnd)
                if frame is None:
                    time.sleep(0.05)
                    continue
                width, height, bgra = frame
                jpeg = encode_jpeg(bgra, width, height, quality)
                if writer is None:
                    writer = MjpgAviWriter(path, width, height, fps)
                    self.last_path = path
                writer.add_jpeg(jpeg)
                # Строгий темп: спим до следующего кадра.
                next_frame += interval
                delay = next_frame - time.monotonic()
                if delay > 0:
                    self._stop_evt.wait(delay)
                else:
                    # Отстали больше секунды — сбрасываем сетку, не копим.
                    next_frame = time.monotonic()
        except Exception as exc:  # noqa: BLE001 — показываем пользователю
            self.last_error = f"Ошибка записи: {exc}"
        finally:
            if writer is not None:
                try:
                    writer.close()
                except Exception as exc:  # noqa: BLE001
                    self.last_error = self.last_error or f"Ошибка: {exc}"

    # -- хоткей F9 --------------------------------------------------------

    def start_hotkey(self, on_pressed: Callable[[], None]) -> None:
        """Глобальный хоткей F9 (отдельный поток с циклом сообщений)."""
        if not _win32() or self._hotkey_thread is not None:
            return
        self._hotkey_stop.clear()
        self._hotkey_tid.clear()
        self._hotkey_thread = threading.Thread(
            target=self._hotkey_loop, args=(on_pressed,),
            name="rec-hotkey", daemon=True)
        self._hotkey_thread.start()

    def _hotkey_loop(self, on_pressed: Callable[[], None]) -> None:
        import ctypes
        import ctypes.wintypes as wt

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        try:
            if not user32.RegisterHotKey(None, 1, 0, VK_F9):
                # F9 занят другим приложением: снимаем ссылку, чтобы
                # следующий start_hotkey мог попробовать ещё раз.
                return
            self._hotkey_tid.append(kernel32.GetCurrentThreadId())
            msg = wt.MSG()
            while not self._hotkey_stop.is_set():
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    break
                if msg.message == WM_HOTKEY:
                    try:
                        on_pressed()
                    except Exception:
                        pass
        finally:
            user32.UnregisterHotKey(None, 1)
            self._hotkey_thread = None

    def shutdown(self) -> None:
        """Выход из лаунчера: стоп записи + снятие хоткея."""
        self._hotkey_stop.set()
        tid = self._hotkey_tid[0] if self._hotkey_tid else None
        if tid:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(tid, 0x0012, 0, 0)  # WM_QUIT
        self._hotkey_stop.set()
        if self.is_recording:
            self.stop()

