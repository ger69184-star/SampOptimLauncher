"""Точка входа для PyInstaller и прямого запуска скриптом.

ВАЖНО: только абсолютные импорты. PyInstaller выполняет этот файл как
обычный ``__main__``-скрипт без пакетного контекста — относительные
импорты (``from .app import ...``) здесь падают с
«attempted relative import with no known parent package».
Для ``python -m sampoptim`` остаётся ``sampoptim/__main__.py``.
"""

from sampoptim.app import main

if __name__ == "__main__":
    raise SystemExit(main())
