"""Свои классы исключений. Каждое сообщение должно быть понятно новичку."""

from __future__ import annotations


class RbmateError(Exception):
    """Базовая ошибка rbmate."""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        return f"{self.message}\nЧто делать: {self.hint}" if self.hint else self.message


class RekordboxRunningError(RbmateError):
    """rekordbox запущен, читать базу нельзя."""


class DatabaseNotFoundError(RbmateError):
    """master.db не найден."""


class DatabaseLockedError(RbmateError):
    """Базу не удалось расшифровать."""


class DependencyMissingError(RbmateError):
    """Не хватает пакета."""


class TrackNotFoundError(RbmateError):
    """Трек по запросу не найден."""


class AmbiguousTrackError(RbmateError):
    """Под запрос подходит несколько треков."""

    def __init__(self, message: str, matches: list[tuple[str, str]]) -> None:
        super().__init__(message)
        self.matches = matches
