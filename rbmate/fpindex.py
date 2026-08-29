"""Индекс отпечатков коллекции: построение, хранение и быстрый поиск.

Хранится не в sqlite и не в словаре Python, а тремя параллельными массивами numpy,
отсортированными по хэшу. Причина в размерах: у коллекции из трёхсот с лишним треков
получается порядка трёх миллионов хэшей, и словарь Python на таком количестве занял
бы полгигабайта против сорока мегабайт у массивов. Поиск идёт двоичным по
отсортированному массиву и целиком векторизован, без циклов Python.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .fingerprint import (
    OFFSET_BUCKET_FRAMES,
    TEMPO_SHIFTS,
    Match,
    fingerprint,
    frames_to_seconds,
    resample_for_tempo,
)

logger = logging.getLogger(__name__)

INDEX_VERSION = 1

# Хэш, встречающийся в коллекции слишком часто, ничего не различает: это какой-то
# универсальный призвук вроде бочки. При поиске такие пропускаются — они только
# добавляют шум в голосование и тратят время.
MAX_HASH_OCCURRENCES = 400


@dataclass
class IndexStats:
    tracks: int = 0
    hashes: int = 0
    unique_hashes: int = 0
    seconds: float = 0.0
    skipped: int = 0

    @property
    def hashes_per_second(self) -> float:
        return self.hashes / self.seconds if self.seconds else 0.0


class FingerprintIndex:
    """Индекс отпечатков. Только чтение после построения."""

    def __init__(
        self,
        hashes: np.ndarray,
        track_idx: np.ndarray,
        frames: np.ndarray,
        track_ids: list[str],
    ) -> None:
        self.hashes = hashes
        self.track_idx = track_idx
        self.frames = frames
        self.track_ids = track_ids
        # Границы одинаковых хэшей ищем двоичным поиском, поэтому массив обязан
        # быть отсортирован. Это инвариант, на котором держится весь поиск.
        self._occurrences: np.ndarray | None = None

    def __len__(self) -> int:
        return int(self.hashes.size)

    @property
    def track_count(self) -> int:
        return len(self.track_ids)

    # --- построение -----------------------------------------------------

    @classmethod
    def build(cls, entries: list[tuple[str, list[tuple[int, int]]]]) -> FingerprintIndex:
        """Собирает индекс из пар (идентификатор трека, отпечаток)."""
        track_ids = [track_id for track_id, _ in entries]
        total = sum(len(fp) for _, fp in entries)

        hashes = np.empty(total, dtype=np.int32)
        track_idx = np.empty(total, dtype=np.int32)
        frames = np.empty(total, dtype=np.int32)

        position = 0
        for index, (_, fp) in enumerate(entries):
            if not fp:
                continue
            chunk = np.asarray(fp, dtype=np.int64)
            size = chunk.shape[0]
            hashes[position : position + size] = chunk[:, 0]
            frames[position : position + size] = chunk[:, 1]
            track_idx[position : position + size] = index
            position += size

        order = np.argsort(hashes[:position], kind="stable")
        return cls(
            hashes=hashes[:position][order],
            track_idx=track_idx[:position][order],
            frames=frames[:position][order],
            track_ids=track_ids,
        )

    def entries_for(self, wanted: set[str]) -> list[tuple[str, list[tuple[int, int]]]]:
        """Разбирает индекс обратно в отпечатки нужных треков.

        Нужно при пересборке. Отпечаток считается один раз, по звуку, а дальше
        трек узнаётся уже без файла — файл может переехать или пропасть, индекс
        от этого работать не перестаёт. Значит, пересборка не имеет права
        выбрасывать то, что уже посчитано: перечитать эти файлы может быть
        неоткуда, а узнавать треки нужно по-прежнему.
        """
        keep = {
            index for index, track_id in enumerate(self.track_ids) if track_id in wanted
        }
        if not keep:
            return []
        collected: dict[int, list[tuple[int, int]]] = {index: [] for index in keep}
        for position in range(self.hashes.size):
            index = int(self.track_idx[position])
            if index in collected:
                collected[index].append(
                    (int(self.hashes[position]), int(self.frames[position]))
                )
        return [(self.track_ids[index], collected[index]) for index in sorted(collected)]

    # --- хранение -------------------------------------------------------

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            path,
            version=np.array([INDEX_VERSION]),
            hashes=self.hashes,
            track_idx=self.track_idx,
            frames=self.frames,
            track_ids=np.array(self.track_ids, dtype=object),
        )

    @classmethod
    def load(cls, path: Path) -> FingerprintIndex:
        with np.load(path, allow_pickle=True) as data:
            version = int(data["version"][0])
            if version != INDEX_VERSION:
                raise ValueError(
                    f"Индекс отпечатков версии {version}, а нужна {INDEX_VERSION}. "
                    "Пересобери его: rbmate index --force"
                )
            return cls(
                hashes=data["hashes"],
                track_idx=data["track_idx"],
                frames=data["frames"],
                track_ids=[str(t) for t in data["track_ids"]],
            )

    # --- поиск ----------------------------------------------------------

    def _too_common(self) -> np.ndarray:
        """Маска хэшей, которые встречаются в коллекции слишком часто."""
        if self._occurrences is None:
            unique, counts = np.unique(self.hashes, return_counts=True)
            self._occurrences = unique[counts > MAX_HASH_OCCURRENCES]
        return self._occurrences

    def lookup(self, query: list[tuple[int, int]], tempo_shift: float = 0.0) -> list[Match]:
        """Голосование за (трек, смещение) целиком на numpy."""
        if not query or self.hashes.size == 0:
            return []

        pairs = np.asarray(query, dtype=np.int64)
        query_hashes = pairs[:, 0].astype(np.int32)
        query_frames = pairs[:, 1]

        common = self._too_common()
        if common.size:
            keep = ~np.isin(query_hashes, common)
            query_hashes = query_hashes[keep]
            query_frames = query_frames[keep]
        if query_hashes.size == 0:
            return []

        left = np.searchsorted(self.hashes, query_hashes, side="left")
        right = np.searchsorted(self.hashes, query_hashes, side="right")
        counts = right - left
        found = int(counts.sum())
        if found == 0:
            return []

        # Разворачиваем срезы в один плоский набор индексов без циклов Python.
        starts = np.repeat(left, counts)
        group_starts = np.repeat(np.cumsum(counts) - counts, counts)
        flat = starts + (np.arange(found) - group_starts)

        tracks = self.track_idx[flat]
        offsets = (self.frames[flat] - np.repeat(query_frames, counts)) // OFFSET_BUCKET_FRAMES

        # Пакуем (трек, смещение) в одно число, чтобы посчитать голоса одним вызовом.
        bias = int(offsets.min())
        span = int(offsets.max()) - bias + 1
        keys = tracks.astype(np.int64) * span + (offsets - bias)
        unique_keys, votes = np.unique(keys, return_counts=True)

        # Отдельно считаем, сколько РАЗНЫХ хэшей запроса дало голоса. Постоянный тон
        # набирает сотню голосов от нескольких повторяющихся хэшей, и по голосам его
        # не отличить от музыки, а по разнообразию — сразу.
        contributing = np.repeat(query_hashes.astype(np.int64), counts) & 0xFFFFFFFF
        distinct_pairs = np.unique(keys * (1 << 32) + contributing) >> 32
        distinct_keys, distinct_counts = np.unique(distinct_pairs, return_counts=True)
        distinct_lookup = dict(zip(distinct_keys.tolist(), distinct_counts.tolist(), strict=True))

        track_of = (unique_keys // span).astype(np.int64)
        offset_of = (unique_keys % span) + bias

        # Лучшее смещение каждого трека: иначе один трек занял бы весь список
        # соседними смещениями.
        order = np.lexsort((-votes, track_of))
        first = np.ones(track_of.size, dtype=bool)
        first[1:] = track_of[order][1:] != track_of[order][:-1]
        chosen = order[first]

        ranked = chosen[np.argsort(-votes[chosen])]
        total = int(query_hashes.size)
        matches: list[Match] = []
        for rank, i in enumerate(ranked[:10]):
            runner_up = int(votes[ranked[rank + 1]]) if rank + 1 < ranked.size else 0
            matches.append(
                Match(
                    track_id=self.track_ids[int(track_of[i])],
                    offset_sec=frames_to_seconds(int(offset_of[i]) * OFFSET_BUCKET_FRAMES),
                    votes=int(votes[i]),
                    total_hashes=total,
                    runner_up_votes=runner_up,
                    tempo_shift=tempo_shift,
                    distinct_hashes=distinct_lookup.get(int(unique_keys[i]), 0),
                )
            )
        return matches

    def identify_candidates(
        self, samples: np.ndarray, shifts: tuple[float, ...] = TEMPO_SHIFTS
    ) -> list[Match]:
        """Кандидаты того варианта темпа, который дал больше всего голосов.

        Возвращается список, а не один результат: во время сведения звучат два
        трека, и второй по голосам — это честно играющий второй трек, а не ошибка.
        """
        best: list[Match] = []
        for shift in shifts:
            scaled = resample_for_tempo(samples, shift) if shift else samples
            candidates = self.lookup(fingerprint(scaled), tempo_shift=shift)
            if candidates and (not best or candidates[0].votes > best[0].votes):
                best = candidates
        return best

    def identify(
        self, samples: np.ndarray, shifts: tuple[float, ...] = TEMPO_SHIFTS
    ) -> Match | None:
        """Опознаёт трек, перебирая возможные положения питч-фейдера."""
        candidates = self.identify_candidates(samples, shifts)
        return candidates[0] if candidates else None
