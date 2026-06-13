"""
generator.py
Генератор CSV-файла с данными об автомобилях. Создаёт файл размером более 1 ГБ.
Структура строки: id, brand, model, engine_volume, fuel_type, horsepower.
"""

import csv
import random
import os
import time

# Константы, управляющие генерацией
TARGET_SIZE_BYTES = 1 * 1024 ** 3   # Целевой размер файла в байтах (1 ГБ)
WRITE_BUFFER = 64 * 1024 * 1024     # Буфер записи 64 МБ для ускорения вывода на диск
BATCH_SIZE = 50000                  # Количество записей, формируемых за один вызов writerows

# Список марок автомобилей (20 популярных марок)
BRANDS = [
    "Toyota", "Honda", "BMW", "Mercedes-Benz", "Audi",
    "Volkswagen", "Ford", "Chevrolet", "Nissan", "Hyundai",
    "Kia", "Mazda", "Subaru", "Lexus", "Porsche",
    "Volvo", "Renault", "Peugeot", "Fiat", "Jeep",
]

# Словарь, сопоставляющий марку со списком возможных моделей
MODELS_BY_BRAND = {
    "Toyota": ["Camry", "Corolla", "RAV4", "Land Cruiser", "Prius"],
    "Honda": ["Civic", "Accord", "CR-V", "Pilot", "HR-V"],
    "BMW": ["3 Series", "5 Series", "7 Series", "X3", "X5"],
    "Mercedes-Benz": ["C-Class", "E-Class", "S-Class", "GLE", "GLC"],
    "Audi": ["A3", "A4", "A6", "Q3", "Q5"],
    "Volkswagen": ["Golf", "Passat", "Tiguan", "Polo", "Touareg"],
    "Ford": ["Focus", "Mustang", "Explorer", "F-150", "Fiesta"],
    "Chevrolet": ["Cruze", "Malibu", "Equinox", "Traverse", "Silverado"],
    "Nissan": ["Altima", "Sentra", "Rogue", "Pathfinder", "Murano"],
    "Hyundai": ["Elantra", "Sonata", "Tucson", "Santa Fe", "Kona"],
    "Kia": ["Rio", "Cerato", "Sportage", "Sorento", "Stinger"],
    "Mazda": ["Mazda3", "Mazda6", "CX-5", "CX-9", "MX-5"],
    "Subaru": ["Impreza", "Legacy", "Outback", "Forester", "WRX"],
    "Lexus": ["IS", "ES", "LS", "RX", "NX"],
    "Porsche": ["911", "Cayenne", "Macan", "Panamera", "Taycan"],
    "Volvo": ["S60", "S90", "V60", "XC40", "XC60"],
    "Renault": ["Logan", "Sandero", "Duster", "Megane", "Clio"],
    "Peugeot": ["208", "308", "508", "2008", "3008"],
    "Fiat": ["Punto", "500", "Bravo", "Tipo", "Doblo"],
}
# Для марок, отсутствующих в словаре, используются модели по умолчанию
DEFAULT_MODELS = ["Sedan", "Hatchback", "SUV", "Coupe", "Wagon"]

# Типы топлива (без электро, чтобы объём двигателя всегда был положительным)
FUEL_TYPES = ["Бензин", "Дизель", "Гибрид", "Газ (LPG)"]

# Диапазоны объёма двигателя (литры) для каждого типа топлива
ENGINE_RANGES = {
    "Бензин": (0.8, 6.2),
    "Дизель": (1.3, 5.0),
    "Гибрид": (1.5, 3.5),
    "Газ (LPG)": (1.2, 3.5),
}

# Диапазоны мощности (лошадиные силы) для каждого типа топлива
HP_RANGES = {
    "Бензин": (60, 700),
    "Дизель": (75, 450),
    "Гибрид": (100, 500),
    "Газ (LPG)": (70, 300),
}

def random_model(brand):
    """Возвращает случайную модель для заданной марки. Если марка не найдена, выбирает из DEFAULT_MODELS."""
    return random.choice(MODELS_BY_BRAND.get(brand, DEFAULT_MODELS))

def random_engine_volume(fuel):
    """
    Генерирует случайный объём двигателя в литрах для указанного топлива.
    Результат округляется до ближайших 0.5 литра (например, 1.5, 2.0, 2.5).
    """
    lo, hi = ENGINE_RANGES[fuel]
    # Умножение на 2, округление до целого, деление на 2 даёт шаг 0.5
    return round(random.uniform(lo, hi) * 2) / 2

def random_horsepower(fuel):
    """Генерирует случайную мощность в лошадиных силах в пределах диапазона для данного топлива."""
    lo, hi = HP_RANGES[fuel]
    return random.randint(lo, hi)

def generate(output_path="data.csv", target_bytes=TARGET_SIZE_BYTES, progress_callback=None):
    """
    Основная функция генерации CSV-файла.
    - output_path: путь для сохранения.
    - target_bytes: целевой размер в байтах.
    - progress_callback: опциональная функция для отображения прогресса (принимает done, total).
    Возвращает словарь со статистикой: количество записей, размер в байтах/ГБ, затраченное время.
    """
    start_time = time.perf_counter()   # засекаем время старта
    record_id = 1                      # счётчик записей, начинается с 1

    # Открываем файл с большим буфером записи (64 МБ) для производительности
    with open(output_path, "w", newline="", encoding="utf-8", buffering=WRITE_BUFFER) as f:
        writer = csv.writer(f)
        # Записываем заголовок CSV
        writer.writerow(["id", "brand", "model", "engine_volume", "fuel_type", "horsepower"])

        # Цикл продолжается, пока размер файла не достигнет target_bytes
        while True:
            batch = []   # пакет записей для массовой записи
            for _ in range(BATCH_SIZE):
                brand = random.choice(BRANDS)
                fuel = random.choice(FUEL_TYPES)
                # Формируем одну строку данных
                batch.append([
                    record_id,
                    brand,
                    random_model(brand),
                    random_engine_volume(fuel),
                    fuel,
                    random_horsepower(fuel),
                ])
                record_id += 1
            # Записываем весь пакет одним вызовом
            writer.writerows(batch)
            f.flush()   # принудительно сбрасываем буфер на диск, чтобы размер файла обновился

            current_size = os.path.getsize(output_path)
            if progress_callback:
                progress_callback(current_size, target_bytes)
            if current_size >= target_bytes:
                break

    elapsed = time.perf_counter() - start_time
    final_size = os.path.getsize(output_path)
    return {
        "records": record_id - 1,
        "size_bytes": final_size,
        "size_gb": final_size / 1024 ** 3,
        "elapsed_sec": elapsed,
    }

# Точка входа при запуске из командной строки
if __name__ == "__main__":
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else "data.csv"
    print(f"Генерация {out} (~1 ГБ)...")
    # Простой callback для отображения прогресса в консоли (полоска)
    def progress(done, total):
        pct = min(done / total * 100, 100)
        bar = "#" * int(pct / 2) + "." * (50 - int(pct / 2))
        print(f"\r[{bar}] {pct:.1f}%", end="")
    stats = generate(out, progress_callback=progress)
    print(f"\n\nГотово: {stats['records']} записей, {stats['size_gb']:.2f} ГБ, {stats['elapsed_sec']:.1f} с")