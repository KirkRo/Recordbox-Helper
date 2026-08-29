"""Тесты разбора файлов анализа rekordbox. Собираем байты сами, живых файлов нет."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from rbmate.anlz import (
    BREAKDOWN,
    BUILD,
    CHORUS,
    INTRO,
    OUTRO,
    VERSE,
    AnlzError,
    analysis_path,
    iter_tags,
    parse_pqtz,
    parse_pssi,
    parse_pwv5,
    read_analysis,
)


def make_tag(name: str, header_len: int, payload: bytes) -> bytes:
    """Собирает тег ANLZ: имя, длина заголовка, полная длина, тело."""
    total = 12 + len(payload)
    return name.encode("ascii") + struct.pack(">II", header_len, total) + payload


def make_file(*tags: bytes) -> bytes:
    body = b"".join(tags)
    header_len = 28
    header = b"PMAI" + struct.pack(">II", header_len, header_len + len(body))
    header += b"\x00" * (header_len - len(header))
    return header + body


def pqtz_tag(beats: list[tuple[int, float, int]]) -> bytes:
    payload = struct.pack(">II", 0, 0x80000) + struct.pack(">I", len(beats))
    for number, tempo, time_ms in beats:
        payload += struct.pack(">HHI", number, int(tempo * 100), time_ms)
    return make_tag("PQTZ", 24, payload)


def pssi_tag(entries: list[tuple[int, int]], mood: int = 1, end_beat: int = 0) -> bytes:
    payload = struct.pack(">IHH", 24, len(entries), mood)
    payload += b"\x00" * 6
    payload += struct.pack(">H", end_beat)
    payload += b"\x00" * 2
    payload += b"\x00\x00"  # bank + padding
    for i, (beat, kind) in enumerate(entries, 1):
        payload += struct.pack(">HHH", i, beat, kind) + b"\x00" * 18
    return make_tag("PSSI", 32, payload)


def pwv5_tag(samples: list[tuple[int, int, int, int]]) -> bytes:
    """samples: (красный, зелёный, синий, высота), каждое поле уже в своём диапазоне."""
    payload = struct.pack(">III", 2, len(samples), 0)
    for red, green, blue, height in samples:
        word = (red << 13) | (green << 10) | (blue << 7) | (height << 2)
        payload += struct.pack(">H", word)
    return make_tag("PWV5", 24, payload)


# --- контейнер ----------------------------------------------------------


def test_iter_tags_walks_all_tags() -> None:
    data = make_file(pqtz_tag([(1, 128.0, 0)]), pwv5_tag([(7, 0, 0, 31)]))
    assert [name for name, _ in iter_tags(data)] == ["PQTZ", "PWV5"]


def test_iter_tags_rejects_foreign_file() -> None:
    with pytest.raises(AnlzError):
        iter_tags(b"NOPE" + b"\x00" * 40)


def test_iter_tags_stops_on_broken_length() -> None:
    """Битая длина тега не должна уводить разбор в мусор."""
    good = pqtz_tag([(1, 128.0, 0)])
    broken = b"XXXX" + struct.pack(">II", 12, 10**9)
    data = make_file(good, broken)
    assert [name for name, _ in iter_tags(data)] == ["PQTZ"]


def test_unknown_tag_is_skipped_not_fatal() -> None:
    data = make_file(
        make_tag("PQT2", 56, b"\xff" * 40),  # именно этот тег ломает pyrekordbox
        pssi_tag([(1, 1), (17, 5)]),
    )
    names = [name for name, _ in iter_tags(data)]
    assert names == ["PQT2", "PSSI"]


# --- сетка битов --------------------------------------------------------


def test_parse_pqtz_reads_beats() -> None:
    tag = pqtz_tag([(1, 128.0, 0), (2, 128.0, 469), (3, 128.0, 938)])
    beats = parse_pqtz(tag)
    assert [b.number for b in beats] == [1, 2, 3]
    assert beats[0].tempo == pytest.approx(128.0)
    assert beats[1].time_sec == pytest.approx(0.469)


def test_parse_pqtz_survives_truncated_body() -> None:
    tag = pqtz_tag([(1, 128.0, 0), (2, 128.0, 469)])
    beats = parse_pqtz(tag[:-4])
    assert len(beats) == 1


def test_parse_pqtz_on_garbage_returns_empty() -> None:
    assert parse_pqtz(b"short") == []


# --- фразы --------------------------------------------------------------


def test_parse_pssi_maps_high_mood_kinds() -> None:
    tag = pssi_tag([(1, 1), (17, 2), (33, 3), (49, 5), (81, 6)], mood=1, end_beat=97)
    phrases, end_beat, mood = parse_pssi(tag)
    assert [p.kind for p in phrases] == [INTRO, BUILD, BREAKDOWN, CHORUS, OUTRO]
    assert end_beat == 97
    assert mood == 1


def test_parse_pssi_maps_mid_mood_kinds() -> None:
    """В mood 2 те же номера означают другое: 9 это припев, а не что-то ещё."""
    tag = pssi_tag([(1, 1), (17, 2), (33, 9), (65, 10)], mood=2)
    phrases, _, _ = parse_pssi(tag)
    assert [p.kind for p in phrases] == [INTRO, VERSE, CHORUS, OUTRO]


def test_parse_pssi_sorts_by_beat() -> None:
    tag = pssi_tag([(33, 5), (1, 1), (17, 2)])
    phrases, _, _ = parse_pssi(tag)
    assert [p.start_beat for p in phrases] == [1, 17, 33]


def test_parse_pssi_on_garbage_returns_empty() -> None:
    assert parse_pssi(b"tiny") == ([], 0, 0)


# --- энергия ------------------------------------------------------------


def test_parse_pwv5_unpacks_bands_and_height() -> None:
    heights, bands = parse_pwv5(pwv5_tag([(7, 0, 0, 31), (0, 0, 7, 0)]))
    assert heights == pytest.approx([1.0, 0.0])
    assert bands[0] == pytest.approx((1.0, 0.0, 0.0))  # только низ
    assert bands[1] == pytest.approx((0.0, 0.0, 1.0))  # только верх


def test_parse_pwv5_middle_values() -> None:
    heights, bands = parse_pwv5(pwv5_tag([(3, 4, 5, 15)]))
    assert heights[0] == pytest.approx(15 / 31)
    assert bands[0] == pytest.approx((3 / 7, 4 / 7, 5 / 7))


def test_parse_pwv5_on_garbage_returns_empty() -> None:
    assert parse_pwv5(b"\x00" * 10) == ([], [])


# --- чтение файла -------------------------------------------------------


def test_read_analysis_combines_dat_and_ext(tmp_path: Path) -> None:
    dat = tmp_path / "ANLZ0000.DAT"
    ext = tmp_path / "ANLZ0000.EXT"
    dat.write_bytes(make_file(pqtz_tag([(1, 128.0, 0), (2, 128.0, 469)])))
    ext.write_bytes(make_file(pssi_tag([(1, 1)]), pwv5_tag([(7, 7, 7, 31)])))

    data = read_analysis(dat)
    assert data.has_beats and data.has_phrases and data.has_energy


def test_read_analysis_recovers_when_one_tag_is_broken(tmp_path: Path) -> None:
    """Ровно тот случай, из-за которого pyrekordbox терял фразы у 16 треков."""
    dat = tmp_path / "ANLZ0000.DAT"
    ext = tmp_path / "ANLZ0000.EXT"
    dat.write_bytes(make_file(pqtz_tag([(1, 128.0, 0)])))
    ext.write_bytes(
        make_file(make_tag("PQT2", 56, b"\xff" * 40), pssi_tag([(1, 1), (17, 5)]))
    )

    data = read_analysis(dat)
    assert len(data.phrases) == 2


def test_read_analysis_without_ext_file(tmp_path: Path) -> None:
    dat = tmp_path / "ANLZ0000.DAT"
    dat.write_bytes(make_file(pqtz_tag([(1, 128.0, 0), (2, 128.0, 469)])))
    data = read_analysis(dat)
    assert data.has_beats
    assert not data.has_phrases


def test_single_beat_is_not_a_usable_grid(tmp_path: Path) -> None:
    """Из одного бита сетку не построить, длину такта считать не из чего."""
    dat = tmp_path / "ANLZ0000.DAT"
    dat.write_bytes(make_file(pqtz_tag([(1, 128.0, 0)])))
    assert not read_analysis(dat).has_beats


def test_read_analysis_on_missing_file(tmp_path: Path) -> None:
    data = read_analysis(tmp_path / "nope.DAT")
    assert not data.has_beats


def test_beat_time_lookup(tmp_path: Path) -> None:
    dat = tmp_path / "ANLZ0000.DAT"
    dat.write_bytes(make_file(pqtz_tag([(1, 128.0, 0), (2, 128.0, 500)])))
    data = read_analysis(dat)
    assert data.beat_time(2) == pytest.approx(0.5)
    assert data.beat_time(0) is None
    assert data.beat_time(99) is None


# --- путь к анализу -----------------------------------------------------


def test_analysis_path_resolves_relative_location(tmp_path: Path) -> None:
    target = tmp_path / "PIONEER" / "USBANLZ" / "abc" / "ANLZ0000.DAT"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"x")
    assert analysis_path(tmp_path, "/PIONEER/USBANLZ/abc/ANLZ0000.DAT") == target


@pytest.mark.parametrize("value", ["", "   ", "/nope/ANLZ0000.DAT"])
def test_analysis_path_returns_none_when_absent(tmp_path: Path, value: str) -> None:
    assert analysis_path(tmp_path, value) is None
