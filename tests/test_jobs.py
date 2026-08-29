"""Тесты долгих работ: чтение коллекции, разбор, отпечатки и показ хода."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from rbmate.cache import Cache
from rbmate.config import Config, Filters
from rbmate.errors import RbmateError
from rbmate.jobs import JobRunner, JobState, run_index


def test_progress_percent_survives_zero_total() -> None:
    """Пока неизвестно, сколько всего, доля не считается и делить не на что."""
    state = JobState(total=0, done=5)
    assert state.percent == 0
    state.total = 200
    state.done = 50
    assert state.percent == 25
    state.done = 999
    assert state.percent == 100


def test_only_one_job_at_a_time(tmp_path: Path) -> None:
    """Все три работы пишут в один кэш: параллельный запуск — драка за файл."""
    runner = JobRunner(Config(cache_path=tmp_path / "c.db"))
    started: list[bool] = []

    def slow(*_: object, **__: object) -> object:
        time.sleep(0.4)
        from rbmate.jobs import JobResult

        return JobResult(lines=["готово"])

    runner._step = slow  # type: ignore[assignment]
    started.append(runner.start("analyze")["started"])
    started.append(runner.start("analyze")["started"])
    assert started == [True, False]

    for _ in range(50):
        if not runner.busy:
            break
        time.sleep(0.1)
    assert runner.snapshot()["lines"] == ["готово"]


def test_unknown_job_is_refused(tmp_path: Path) -> None:
    from rbmate.webapi import Backend

    backend = Backend(Config(cache_path=tmp_path / "c.db"))
    assert backend.start_job("выдумка")["started"] is False


def test_failed_job_reports_instead_of_crashing(tmp_path: Path) -> None:
    """Работа не имеет права уронить приложение: окно должно остаться."""
    runner = JobRunner(Config(cache_path=tmp_path / "c.db"))

    def boom(*_: object, **__: object) -> object:
        raise RbmateError("не получилось", "попробуй иначе")

    runner._step = boom  # type: ignore[assignment]
    runner.start("scan")
    for _ in range(50):
        if not runner.busy:
            break
        time.sleep(0.1)

    state = runner.snapshot()
    assert state["error"] == "не получилось"
    assert state["hint"] == "попробуй иначе"
    assert state["running"] is False


def test_index_keeps_fingerprints_of_missing_files(
    tmp_path: Path, sample_collection
) -> None:
    """Отпечаток считается по звуку один раз, дальше файл не нужен.

    Музыку переносят, и пути в коллекции устаревают. Если пересборка выбрасывает
    треки, чьих файлов сейчас нет, теряется то, что заново взять неоткуда —
    узнавать эти треки станет нечем.
    """
    from rbmate.fpindex import FingerprintIndex

    cache_path = tmp_path / "c.db"
    index_path = tmp_path / "fp.npz"
    with Cache(cache_path) as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)

    # Индекс, посчитанный когда-то раньше: файлов на диске нет и не было.
    FingerprintIndex.build(
        [("1", [(11, 0), (22, 5), (33, 9)]), ("2", [(44, 1), (55, 7)])]
    ).save(index_path)

    config = Config(cache_path=cache_path, index_path=index_path)
    result = run_index(config, force=True)

    rebuilt = FingerprintIndex.load(index_path)
    assert set(rebuilt.track_ids) == {"1", "2"}
    assert len(rebuilt) == 5
    assert any("посчитанным раньше" in line for line in result.lines)


def test_index_reports_tracks_it_can_neither_read_nor_remember(
    tmp_path: Path, sample_collection
) -> None:
    cache_path = tmp_path / "c.db"
    with Cache(cache_path) as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)

    config = Config(cache_path=cache_path, index_path=tmp_path / "fp.npz")
    result = run_index(config, force=True)
    assert any("узнаваться не будут" in w for w in result.warnings)


def test_entries_round_trip_through_the_index() -> None:
    from rbmate.fpindex import FingerprintIndex

    original = {"a": [(1, 0), (2, 4)], "b": [(3, 9)]}
    index = FingerprintIndex.build(list(original.items()))

    back = dict(index.entries_for({"a", "b"}))
    assert {k: sorted(v) for k, v in back.items()} == {
        k: sorted(v) for k, v in original.items()
    }
    assert index.entries_for({"нет такого"}) == []


def test_music_folder_refuses_a_path_that_does_not_exist(tmp_path: Path) -> None:
    from rbmate.webapi import Backend

    backend = Backend(Config(cache_path=tmp_path / "c.db"))
    answer = backend.set_music_folder(str(tmp_path / "нет такой папки"))
    assert answer["ok"] is False
    assert "не найдена" in answer["error"]


def test_privacy_text_is_shipped() -> None:
    """Политика должна открываться из приложения, а не существовать на бумаге."""
    from rbmate.webapi import read_privacy

    text = read_privacy()
    assert "Политика конфиденциальности" in text
    assert "Ничего" in text  # раздел про то, что уходит в интернет
    assert "не найден" not in text.split("\n")[0]


@pytest.mark.parametrize("name", ["scan", "analyze", "index", "setup"])
def test_every_offered_job_has_a_title(name: str) -> None:
    from rbmate.jobs import TITLES

    assert TITLES[name]
