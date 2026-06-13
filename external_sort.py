"""
external_sort.py
Внешняя сортировка CSV (k-way merge). ОЗУ ≤ 10% от файла.
Поддерживается сортировка по возрастанию (reverse=False) или убыванию (reverse=True).
"""

import csv
import heapq
import os
import time
import tempfile
import shutil
from typing import Callable, Optional

# Заголовки столбцов и типы данных для преобразования ключей
FIELDNAMES = ["id", "brand", "model", "engine_volume", "fuel_type", "horsepower"]
SORT_KEYS = {
    "id": int,
    "brand": str,
    "model": str,
    "engine_volume": float,
    "fuel_type": str,
    "horsepower": int,
}

# Параметры ограничения памяти
RAM_FRACTION = 0.10                     # 10% от размера файла
MIN_CHUNK_BYTES = 64 * 1024 * 1024      # Минимальный размер чанка 64 МБ
WRITE_BUFFER = 32 * 1024 * 1024         # Буфер записи 32 МБ

class SortableRow:
    """
    Обёртка для строки CSV, позволяющая сравнивать строки по заданному ключу.
    При равенстве ключей используется id для стабильности сортировки.
    Параметр reverse управляет направлением сортировки.
    """
    __slots__ = ("key_value", "row_id", "raw", "reverse")
    def __init__(self, raw: dict, key_field: str, key_type, reverse: bool = False):
        self.raw = raw                              # исходный словарь строки
        # Преобразуем значение ключа в нужный тип (int, float, str)
        self.key_value = key_type(raw[key_field]) if raw[key_field] != "" else key_type()
        self.row_id = int(raw["id"])                # id нужен для стабильности
        self.reverse = reverse                      # флаг направления

    def __lt__(self, other):
        """Сравнение: сначала по ключу с учётом reverse, затем по id."""
        if self.reverse:
            # Для убывания: считаем "меньшим" тот, у которого ключ больше
            if self.key_value != other.key_value:
                return self.key_value > other.key_value
            return self.row_id > other.row_id
        else:
            # Для возрастания: стандартное сравнение
            if self.key_value != other.key_value:
                return self.key_value < other.key_value
            return self.row_id < other.row_id

def _split_phase(input_path, tmp_dir, key_field, chunk_bytes, reverse, progress_callback):
    """
    Фаза разбиения.
    Читает исходный файл чанками размером не более chunk_bytes.
    Каждый чанк сортируется в памяти и сохраняется во временный файл.
    Возвращает список путей к временным файлам и общее количество записей.
    """
    key_type = SORT_KEYS[key_field]
    tmp_files = []
    total_rows = 0
    file_size = os.path.getsize(input_path)
    bytes_read = 0
    last_percent = -1   # для вывода прогресса только при смене десятка процентов

    with open(input_path, "r", encoding="utf-8", newline="") as f_in:
        reader = csv.DictReader(f_in)

        while True:
            chunk = []           # текущий чанк (список SortableRow)
            chunk_mem = 0        # примерный объём памяти, занятый чанком
            eof = False

            # Читаем строки, пока не превысим лимит памяти chunk_bytes
            for row in reader:
                chunk.append(SortableRow(row, key_field, key_type, reverse))
                # Грубая оценка памяти: длина всех значений + накладные расходы
                chunk_mem += sum(len(v) for v in row.values()) + 200
                if chunk_mem >= chunk_bytes:
                    break
            else:
                eof = True   # итератор reader исчерпан

            if not chunk:
                break

            # Сортируем чанк в памяти с использованием перегруженного __lt__
            chunk.sort()
            total_rows += len(chunk)

            # Записываем отсортированный чанк во временный файл
            tmp_path = os.path.join(tmp_dir, f"chunk_{len(tmp_files):06d}.csv")
            with open(tmp_path, "w", newline="", encoding="utf-8", buffering=WRITE_BUFFER) as f_tmp:
                writer = csv.DictWriter(f_tmp, fieldnames=FIELDNAMES)
                writer.writeheader()
                for sr in chunk:
                    writer.writerow(sr.raw)

            tmp_files.append(tmp_path)

            # Обновляем счётчик прочитанных байтов для прогресса
            bytes_read += chunk_mem

            # Вычисляем процент выполнения (0..100) и выводим каждые 10%
            percent = int(min(bytes_read / file_size * 100, 100))
            milestone = (percent // 10) * 10
            if milestone > last_percent and progress_callback:
                progress_callback("split", milestone, None)
                last_percent = milestone

            del chunk  # освобождаем память перед следующим чанком
            if eof:
                break

    # Если последний milestone не достиг 100, выводим 100%
    if last_percent < 100 and progress_callback:
        progress_callback("split", 100, None)
    return tmp_files, total_rows

def _merge_phase(tmp_files, output_path, key_field, reverse, progress_callback):
    """
    Фаза слияния.
    Открывает все временные файлы одновременно и выполняет многопутевое слияние
    с помощью heapq.merge, который использует min-кучу.
    Результат записывается в выходной файл.
    """
    key_type = SORT_KEYS[key_field]

    # Открываем все временные файлы и создаём csv.DictReader для каждого
    open_files = [open(p, "r", encoding="utf-8", newline="") for p in tmp_files]
    readers = [csv.DictReader(f) for f in open_files]

    # Функция-генератор, превращающая строки reader в SortableRow
    def make_iter(reader):
        for row in reader:
            yield SortableRow(row, key_field, key_type, reverse)

    # heapq.merge объединяет несколько отсортированных итераторов в один
    merged_iter = heapq.merge(*[make_iter(r) for r in readers])

    written = 0
    try:
        with open(output_path, "w", newline="", encoding="utf-8", buffering=WRITE_BUFFER) as f_out:
            writer = csv.DictWriter(f_out, fieldnames=FIELDNAMES)
            writer.writeheader()
            for sr in merged_iter:
                writer.writerow(sr.raw)
                written += 1
                # Каждые 500 000 записей уведомляем о прогрессе слияния
                if written % 500000 == 0 and progress_callback:
                    progress_callback("merge", written, None)
    finally:
        # Закрываем все открытые файлы, чтобы не допустить утечек
        for f in open_files:
            f.close()

    if progress_callback:
        progress_callback("merge_done", written, written)

def sort_file(input_path: str, output_path: str, key_field: str = "id", reverse: bool = False, progress_callback: Optional[Callable] = None) -> dict:
    """
    Главная функция внешней сортировки.
    - input_path: путь к исходному CSV-файлу.
    - output_path: путь для сохранения отсортированного файла.
    - key_field: поле, по которому выполняется сортировка.
    - reverse: если True, сортировка по убыванию.
    - progress_callback: опциональная функция для обновления прогресса.
    Возвращает словарь со статистикой (время фаз, количество записей, размер и т.д.).
    """
    if key_field not in SORT_KEYS:
        raise ValueError(f"Invalid key: {key_field}")

    file_size = os.path.getsize(input_path)
    # Размер чанка = 10% от файла, но не менее 64 МБ
    chunk_bytes = max(int(file_size * RAM_FRACTION), MIN_CHUNK_BYTES)

    # Создаём временную директорию, которая будет автоматически удалена
    tmp_dir = tempfile.mkdtemp(prefix="ext_sort_")
    stats = {"input_size_gb": file_size / 1024 ** 3, "chunk_bytes": chunk_bytes}

    try:
        # Фаза разбиения
        t0 = time.perf_counter()
        tmp_files, total_rows = _split_phase(input_path, tmp_dir, key_field, chunk_bytes, reverse, progress_callback)
        t_split = time.perf_counter() - t0
        stats["split_chunks"] = len(tmp_files)
        stats["total_rows"] = total_rows
        stats["split_sec"] = t_split

        # Фаза слияния
        t0 = time.perf_counter()
        _merge_phase(tmp_files, output_path, key_field, reverse, progress_callback)
        t_merge = time.perf_counter() - t0
        stats["merge_sec"] = t_merge
        stats["total_sec"] = t_split + t_merge
        stats["output_size_gb"] = os.path.getsize(output_path) / 1024 ** 3

    finally:
        # Удаляем временные файлы и директорию
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return stats

def verify_sorted(path: str, key_field: str, reverse: bool = False, sample: int = 100000) -> bool:
    """
    Проверяет, что файл отсортирован по указанному ключу с учётом направления.
    Читает первые sample строк и убеждается, что значения ключа не убывают (или не возрастают).
    Возвращает True, если порядок соблюдён, иначе False.
    """
    key_type = SORT_KEYS[key_field]
    prev = None
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader):
            val = key_type(row[key_field]) if row[key_field] != "" else key_type()
            if prev is not None:
                if not reverse:
                    if val < prev:
                        return False
                else:
                    if val > prev:
                        return False
            prev = val
            if i >= sample:
                break
    return True

# Точка входа для CLI
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Внешняя сортировка CSV-файла")
    parser.add_argument("input", help="Входной CSV-файл")
    parser.add_argument("output", help="Выходной CSV-файл")
    parser.add_argument("--key", default="id", choices=list(SORT_KEYS), help="Ключ сортировки")
    parser.add_argument("--reverse", action="store_true", help="Сортировка по убыванию")
    args = parser.parse_args()

    # Функция обратного вызова для отображения прогресса в консоли CLI
    def cli_progress(phase, current, total):
        if phase == "split":
            print(f"\rРазбиение: {current}%", end="")
        elif phase == "merge":
            print(f"\rСлияние: {current:,} записей", end="")
        elif phase == "merge_done":
            print(f"\rСлияние: {current:,} записей - готово.          ")

    stats = sort_file(args.input, args.output, args.key, reverse=args.reverse, progress_callback=cli_progress)
    print("\n")
    print(f"Разбиение: {stats['split_sec']:.2f} с, Слияние: {stats['merge_sec']:.2f} с, Всего: {stats['total_sec']:.2f} с")
    print(f"Записей: {stats['total_rows']}, Размер выхода: {stats['output_size_gb']:.3f} ГБ")
    ok = verify_sorted(args.output, args.key, reverse=args.reverse)
    print(f"Проверка сортировки: {'OK' if ok else 'ОШИБКА'}")