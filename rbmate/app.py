"""Настольное приложение: одно окно, внутри которого живёт весь rbmate.

Почему окно вокруг своего же сервера, а не переписанный на другом каркасе
интерфейс. Интерфейс уже написан, проверен тестами и работает: библиотека,
карточка трека, волна двух дек, разбор сессий. Переписывать его на Qt или Tk
значило бы выбросить работающее и получить взамен то же самое, только хуже
и без тестов. Поэтому сервер поднимается внутри процесса приложения, на
случайном свободном порту, и показывается в обычном окне Windows.

Снаружи это выглядит как программа: иконка, заголовок, крестик. Ни консоли, ни
браузера, ни адресной строки. Тот же сервер по-прежнему можно открыть с планшета,
если включить это в настройках.
"""

from __future__ import annotations

import logging
import socket
import threading
from pathlib import Path
from typing import Any

from .config import Config, load_config
from .web import SharedState, make_server
from .webapi import Backend

logger = logging.getLogger(__name__)

WINDOW_TITLE = "rbmate — помощник диджея"
MIN_WIDTH = 900
MIN_HEIGHT = 620
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 840


def free_port() -> int:
    """Свободный порт от системы.

    Фиксированный номер занял бы то, что могло понадобиться другому, и упал бы,
    если приложение запустили дважды. Просить порт у системы надёжнее.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def icon_path() -> Path | None:
    """Иконка приложения, если она лежит рядом с кодом."""
    candidate = Path(__file__).with_name("assets") / "rbmate.ico"
    return candidate if candidate.is_file() else None


class Bridge:
    """То, что страница может попросить у окна.

    Ровно одна вещь: показать родное окно выбора папки. Всё остальное страница
    делает через свой же сервер, и это правильно — тогда интерфейс одинаково
    работает и в приложении, и с планшета.

    **Все поля здесь обязаны начинаться с подчёркивания, наружу торчат только
    методы.** Загрузив страницу, pywebview обходит этот объект и строит по нему
    список того, что доступно из JavaScript. Обход рекурсивный и заходит внутрь
    любого поля, которое само не функция. Стоило положить сюда окно, как обход
    уходил в него, оттуда в элемент управления WebView2, и дальше по кругу
    (`AccessibilityObject.Bounds.Empty.Empty.Empty...`) до упора в предел
    рекурсии. Каждое обращение к COM-объекту не из его потока вдобавок выбрасывало
    исключение, которое записывалось в журнал. Окно висело «Не отвечает» минуту
    или две, потом оживало. Поля с подчёркиванием обход пропускает.
    """

    def __init__(self) -> None:
        self._window: Any | None = None

    def pick_folder(self) -> str:
        import webview

        if self._window is None:
            return ""
        chosen = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        if not chosen:
            return ""
        return str(chosen[0])


class Desktop:
    """Окно приложения вместе со своим сервером.

    Сервер живёт в фоновом потоке, окно — в главном: pywebview требует, чтобы
    цикл окна крутился именно там.
    """

    def __init__(self, config: Config | None = None, port: int | None = None) -> None:
        self.config = config or load_config()
        self.port = port or free_port()
        self.state = SharedState()
        self.backend = Backend(self.config)
        self.server: Any | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start_server(self) -> None:
        self.server = make_server(self.state, self.backend, "127.0.0.1", self.port)
        self._thread = threading.Thread(
            target=self.server.serve_forever, name="rbmate-web", daemon=True
        )
        self._thread.start()
        logger.info("Сервер приложения поднят на %s", self.url)

    def stop_server(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server = None

    def run(self) -> int:
        """Поднимает сервер и открывает окно. Возвращается, когда окно закрыли."""
        import webview

        self.start_server()
        try:
            bridge = Bridge()
            window = webview.create_window(
                WINDOW_TITLE,
                self.url,
                width=DEFAULT_WIDTH,
                height=DEFAULT_HEIGHT,
                min_size=(MIN_WIDTH, MIN_HEIGHT),
                background_color="#0f1413",
                text_select=True,
                js_api=bridge,
            )
            # Напрямую в приватное поле: обычный метод pywebview выставил бы
            # наружу, в JavaScript, а странице он не нужен.
            bridge._window = window
            self.window = window
            webview.start(icon=str(icon_path()) if icon_path() else None)
        finally:
            self.stop_server()
        return 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    return Desktop().run()


if __name__ == "__main__":
    raise SystemExit(main())
