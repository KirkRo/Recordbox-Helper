"""Тесты меры присутствия вокала.

Саму модель разделения здесь не гоняем: она большая и медленная. Проверяем чистую
арифметику, которая превращает выделенную дорожку в число на каждый такт.
"""

from __future__ import annotations

import numpy as np
import pytest

from rbmate.cache import Cache
from rbmate.config import Filters
from rbmate.errors import RbmateError
from rbmate.sources import Collection
from rbmate.vocals import vocal_ratio_per_bar

SAMPLE_RATE = 44100
BAR_SEC = 2.0


def tone(seconds: float, level: float) -> np.ndarray:
    count = int(SAMPLE_RATE * seconds)
    t = np.arange(count) / SAMPLE_RATE
    return np.stack([level * np.sin(2 * np.pi * 220 * t)] * 2).astype(np.float32)


def bars(count: int) -> list[float]:
    return [i * BAR_SEC for i in range(count)]


def test_silent_vocals_give_zero() -> None:
    mix = tone(4.0, 0.5)
    silence = np.zeros_like(mix)
    values = vocal_ratio_per_bar(mix, silence, SAMPLE_RATE, bars(2))
    assert values == pytest.approx([0.0, 0.0], abs=1e-6)


def test_vocals_equal_to_mix_give_one() -> None:
    mix = tone(4.0, 0.5)
    values = vocal_ratio_per_bar(mix, mix.copy(), SAMPLE_RATE, bars(2))
    assert values == pytest.approx([1.0, 1.0], abs=1e-3)


def test_ratio_is_half_when_vocal_is_half_as_loud() -> None:
    mix = tone(4.0, 0.8)
    vocals = tone(4.0, 0.4)
    values = vocal_ratio_per_bar(mix, vocals, SAMPLE_RATE, bars(2))
    assert values[0] == pytest.approx(0.5, abs=1e-3)


def test_ratio_does_not_depend_on_mastering_level() -> None:
    """Тихий и громкий мастер одного трека должны дать одинаковую долю вокала."""
    quiet = vocal_ratio_per_bar(tone(4.0, 0.2), tone(4.0, 0.1), SAMPLE_RATE, bars(2))
    loud = vocal_ratio_per_bar(tone(4.0, 0.9), tone(4.0, 0.45), SAMPLE_RATE, bars(2))
    assert quiet == pytest.approx(loud, abs=1e-3)


def test_ratio_is_computed_per_bar() -> None:
    """Первый такт инструментальный, второй с вокалом."""
    mix = tone(4.0, 0.5)
    vocals = np.concatenate([np.zeros_like(tone(2.0, 0.5)), tone(2.0, 0.5)], axis=1)
    values = vocal_ratio_per_bar(mix, vocals, SAMPLE_RATE, bars(2))
    assert values[0] == pytest.approx(0.0, abs=1e-3)
    assert values[1] == pytest.approx(1.0, abs=1e-2)


def test_ratio_is_clamped_to_one() -> None:
    """Разделение иногда даёт стем громче микса, но доля больше единицы бессмысленна."""
    values = vocal_ratio_per_bar(tone(2.0, 0.2), tone(2.0, 0.9), SAMPLE_RATE, bars(1))
    assert values[0] == 1.0


def test_ratio_on_empty_input() -> None:
    assert vocal_ratio_per_bar(np.zeros((2, 0)), np.zeros((2, 0)), SAMPLE_RATE, [0.0]) == []
    assert vocal_ratio_per_bar(tone(1.0, 0.5), tone(1.0, 0.5), SAMPLE_RATE, []) == []


def test_quiet_tail_is_not_counted_as_vocal() -> None:
    """В затухании шум разделения делится на такой же шум и даёт единицу на ровном месте."""
    loud = tone(6.0, 0.5)
    fade = tone(2.0, 0.0005)
    mix = np.concatenate([loud, fade], axis=1)
    # В хвосте «вокал» такой же тихий, как микс: без отсечки доля вышла бы 1.0.
    vocals = np.concatenate([np.zeros_like(loud), fade.copy()], axis=1)

    values = vocal_ratio_per_bar(mix, vocals, SAMPLE_RATE, bars(4))
    assert values[-1] == 0.0


def test_breakdown_keeps_its_high_ratio() -> None:
    """Тихий, но слышимый такт с голосом — это брейкдаун, а не тишина, и он важен."""
    loud = tone(6.0, 0.5)
    quiet = tone(2.0, 0.12)
    mix = np.concatenate([loud, quiet], axis=1)
    vocals = np.concatenate([np.zeros_like(loud), quiet.copy()], axis=1)

    values = vocal_ratio_per_bar(mix, vocals, SAMPLE_RATE, bars(4))
    assert values[-1] == pytest.approx(1.0, abs=1e-2)


def test_silence_floor_is_relative_to_the_track() -> None:
    """Порог тишины считается от самого трека, а не от абсолютной величины."""
    for level in (0.02, 0.9):
        mix = np.concatenate([tone(6.0, level), tone(2.0, level * 0.01)], axis=1)
        vocals = mix.copy()
        values = vocal_ratio_per_bar(mix, vocals, SAMPLE_RATE, bars(4))
        assert values[0] == pytest.approx(1.0, abs=1e-2)
        assert values[-1] == 0.0


def test_silence_everywhere_does_not_divide_by_zero() -> None:
    silence = np.zeros((2, SAMPLE_RATE * 2), dtype=np.float32)
    values = vocal_ratio_per_bar(silence, silence, SAMPLE_RATE, bars(1))
    assert values == [0.0]


def test_bars_past_the_end_are_zero() -> None:
    mix = tone(2.0, 0.5)
    values = vocal_ratio_per_bar(mix, mix.copy(), SAMPLE_RATE, bars(4))
    assert values[0] == pytest.approx(1.0, abs=1e-3)
    assert values[-1] == 0.0


def test_mono_input_is_accepted() -> None:
    mix = tone(2.0, 0.5)[0]
    assert vocal_ratio_per_bar(mix, mix.copy(), SAMPLE_RATE, bars(1)) == pytest.approx(
        [1.0], abs=1e-3
    )


# --- сшивка кусков ------------------------------------------------------
#
# Трек не помещается в память видеокарты целиком, поэтому он режется на куски с
# перекрытием и сшивается обратно. Настоящая модель для этой проверки не нужна:
# подставляем такую, которая возвращает вход без изменений, и смотрим, соберётся ли
# сигнал обратно один в один.


@pytest.fixture
def separator():  # type: ignore[no-untyped-def]
    torch = pytest.importorskip("torch")
    from rbmate.vocals import VocalSeparator

    class Identity:
        sources = ["drums", "bass", "other", "vocals"]

        def __call__(self, chunk):  # type: ignore[no-untyped-def]
            # (batch, каналы, отсчёты) -> (batch, источники, каналы, отсчёты)
            return torch.stack([chunk] * 4, dim=1)

    instance = VocalSeparator(device="cpu", segment_sec=1.0)
    instance._model = Identity()
    instance._sources = Identity.sources
    instance._sample_rate = SAMPLE_RATE
    return instance


def test_stitching_reconstructs_the_signal(separator) -> None:  # type: ignore[no-untyped-def]
    """Много кусков с перекрытием должны собраться обратно без швов."""
    original = tone(5.0, 0.5)  # пять секунд при куске в одну секунду
    result = separator.separate_vocals(original)

    assert result.shape == original.shape
    assert np.abs(result - original).max() < 1e-4


def test_stitching_handles_signal_shorter_than_one_chunk(separator) -> None:  # type: ignore[no-untyped-def]
    short = tone(0.3, 0.5)
    result = separator.separate_vocals(short)
    assert result.shape == short.shape
    assert np.abs(result - short).max() < 1e-4


def test_mono_input_is_upmixed_to_stereo(separator) -> None:  # type: ignore[no-untyped-def]
    """Модель ждёт стерео, но в коллекции попадаются моно-файлы."""
    mono = tone(2.0, 0.5)[:1]
    result = separator.separate_vocals(mono)
    assert result.shape[0] == 2


def test_silent_input_does_not_produce_nan(separator) -> None:  # type: ignore[no-untyped-def]
    """У тишины нулевое стандартное отклонение, а на него внутри делят."""
    silence = np.zeros((2, SAMPLE_RATE * 2), dtype=np.float32)
    result = separator.separate_vocals(silence)
    assert not np.isnan(result).any()


def test_close_releases_the_model(separator) -> None:  # type: ignore[no-untyped-def]
    separator.close()
    assert separator._model is None


def test_pick_device_respects_explicit_request() -> None:
    pytest.importorskip("torch")
    from rbmate.vocals import pick_device

    assert pick_device("cpu") == "cpu"
    assert pick_device() in ("cpu", "cuda")


# --- запись в кэш -------------------------------------------------------


def test_save_vocals_updates_windows(tmp_path, sample_collection: Collection) -> None:
    from tests.test_cache import sample_analysis

    with Cache(tmp_path / "c.db") as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)
        # Трек длиннее, чем окно сведения, иначе интро и хвост совпадут.
        cache.save_analysis("1", sample_analysis(bars=96))
        cache.save_vocals("1", [0.0] * 64 + [0.9] * 32)

        track = cache.get("1")
        assert track is not None
        assert track.vocal_intro == pytest.approx(0.0)
        assert track.vocal_outro == pytest.approx(0.9)

        loaded = cache.load_analysis("1")
        assert loaded is not None
        assert len(loaded.vocal_curve) == 96


def test_save_vocals_without_structure_explains(tmp_path, sample_collection: Collection) -> None:
    with Cache(tmp_path / "c.db") as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)
        with pytest.raises(RbmateError) as info:
            cache.save_vocals("1", [0.5])
    assert "analyze" in info.value.hint


def test_reanalysis_keeps_vocals(tmp_path, sample_collection: Collection) -> None:
    """rbmate analyze идёт часто и не должен стирать результат долгого прохода стемами."""
    from tests.test_cache import sample_analysis

    with Cache(tmp_path / "c.db") as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)
        cache.save_analysis("1", sample_analysis(bars=32))
        cache.save_vocals("1", [0.7] * 32)

        cache.save_analysis("1", sample_analysis(bars=32))

        loaded = cache.load_analysis("1")
        assert loaded is not None
        assert loaded.vocal_curve == pytest.approx([0.7] * 32)


def test_pending_vocals_skips_done(tmp_path, sample_collection: Collection) -> None:
    from tests.test_cache import sample_analysis

    with Cache(tmp_path / "c.db") as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)
        cache.save_analysis("1", sample_analysis())
        cache.save_analysis("2", sample_analysis())
        assert {row[0] for row in cache.pending_vocals()} == {"1", "2"}

        cache.save_vocals("1", [0.1] * 32)
        assert {row[0] for row in cache.pending_vocals()} == {"2"}
        assert {row[0] for row in cache.pending_vocals(only_missing=False)} == {"1", "2"}


def test_downbeats_are_rebuilt_from_grid(tmp_path, sample_collection: Collection) -> None:
    from tests.test_cache import sample_analysis

    with Cache(tmp_path / "c.db") as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)
        cache.save_analysis("1", sample_analysis(bars=8))
        downbeats = cache.downbeats_for("1")

    assert len(downbeats) == 8
    assert downbeats[0] == pytest.approx(0.0)
    assert downbeats[1] - downbeats[0] == pytest.approx(1.875)


def test_downbeats_of_unanalysed_track_are_empty(tmp_path, sample_collection: Collection) -> None:
    with Cache(tmp_path / "c.db") as cache:
        cache.sync(sample_collection, Filters(), hash_files=False)
        assert cache.downbeats_for("1") == []
