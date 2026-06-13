/**
 * external_sort.cpp
 * Внешняя сортировка большого CSV-файла с автомобилями.
 *
 * Алгоритм: многопутевое слияние (k-way merge)
 *   Фаза 1 (разбиение): читаем чанки ≤ CHUNK_SIZE байт, сортируем std::sort,
 *                       сохраняем во временные файлы.
 *   Фаза 2 (слияние) : priority_queue объединяет временные файлы за один проход.
 *
 * Ограничение ОЗУ: ≤ 10% от размера исходного файла.
 * 
 * Поддерживается сортировка по возрастанию (reverse=0) или убыванию (reverse=1).
 * 
 * Компиляция:
 *   g++ -O2 -std=c++17 -o external_sort external_sort.cpp
 *
 * Запуск: ./external_sort data.csv sorted.txt id [reverse]
 *   reverse: 0 - возрастание (по умолчанию), 1 - убывание
 */
#include <algorithm>      // std::sort
#include <chrono>         // для замера времени
#include <cstdio>         // FILE, fopen, fputs, fprintf
#include <cstdlib>        // std::stod, std::stoll
#include <cstring>        // работа со строками
#include <filesystem>     // std::filesystem для временных директорий
#include <fstream>        // std::ifstream, std::ofstream
#include <iostream>       // std::cout, std::cerr
#include <queue>          // std::priority_queue
#include <string>         // std::string
#include <vector>         // std::vector

namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;

// Константы для ограничения памяти
static constexpr double RAM_FRACTION = 0.10;                 // 10% от размера файла
static constexpr size_t MIN_CHUNK_BYTES = 64ULL * 1024 * 1024; // Минимальный чанк 64 МБ
static constexpr size_t WRITE_BUF_SIZE = 32ULL * 1024 * 1024;  // Буфер записи 32 МБ

// Индексы полей CSV (для быстрого доступа к массиву fields в CarRow)
enum FieldIndex { F_ID=0, F_BRAND, F_MODEL, F_ENGINE_VOLUME, F_FUEL_TYPE, F_HORSEPOWER, F_COUNT };
static const char* FIELD_NAMES[F_COUNT] = {"id","brand","model","engine_volume","fuel_type","horsepower"};

// Структура для хранения одной строки (все поля как строки)
struct CarRow {
    std::string fields[F_COUNT];
};

// Разбор CSV-строки с учётом кавычек. Возвращает true при успешном разборе.
static bool parse_csv_line(const std::string& line, CarRow& row) {
    int col = 0;                // текущий индекс поля
    bool quoted = false;        // флаг "мы внутри кавычек"
    std::string token;          // буфер для текущего поля
    for (size_t i = 0; i <= line.size(); ++i) {
        char c = (i < line.size()) ? line[i] : '\0';
        if (c == '"') {
            quoted = !quoted;   // встретили кавычку — переключаем режим
        } else if ((c == ',' || c == '\0') && !quoted) {
            // разделитель или конец строки вне кавычек — сохраняем поле
            if (col < F_COUNT) row.fields[col++] = token;
            token.clear();
        } else {
            token += c;         // обычный символ — добавляем в буфер
        }
    }
    return col == F_COUNT;      // успех, если разобрали все поля
}

// Сборка CSV-строки из CarRow. Поля с запятыми заключаются в кавычки.
static std::string make_csv_line(const CarRow& row) {
    std::string out;
    for (int i = 0; i < F_COUNT; ++i) {
        if (i) out += ',';       // разделитель между полями
        bool need_quote = row.fields[i].find(',') != std::string::npos;
        if (need_quote) out += '"';
        out += row.fields[i];
        if (need_quote) out += '"';
    }
    out += '\n';
    return out;
}

// Компаратор для сортировки строк по выбранному полю.
// Параметры: key_idx - индекс поля, numeric - числовое сравнение,
//            reverse - направление (true = убывание).
struct RowComparator {
    int key_idx;
    bool numeric;
    bool reverse;
    bool operator()(const CarRow& a, const CarRow& b) const {
        int cmp;
        if (numeric) {
            double va = std::stod(a.fields[key_idx].empty() ? "0" : a.fields[key_idx]);
            double vb = std::stod(b.fields[key_idx].empty() ? "0" : b.fields[key_idx]);
            if (va < vb) cmp = -1;
            else if (va > vb) cmp = 1;
            else cmp = 0;
        } else {
            cmp = a.fields[key_idx].compare(b.fields[key_idx]);
        }
        // Ключи различны — учитываем reverse
        if (cmp != 0) {
            return reverse ? (cmp > 0) : (cmp < 0);
        }
        // Ключи равны — сравниваем id для стабильности
        long long id_a = std::stoll(a.fields[F_ID]);
        long long id_b = std::stoll(b.fields[F_ID]);
        return reverse ? (id_a > id_b) : (id_a < id_b);
    }
};

// Преобразование имени поля в индекс
static int field_index(const std::string& name) {
    for (int i = 0; i < F_COUNT; ++i)
        if (name == FIELD_NAMES[i]) return i;
    throw std::invalid_argument("Неизвестный ключ: " + name);
}
// Определение, является ли поле числовым
static bool is_numeric(int idx) {
    return idx == F_ID || idx == F_ENGINE_VOLUME || idx == F_HORSEPOWER;
}

// Вывод прогресса  
static void print_progress(const char* phase, double pct) {
    fprintf(stderr, "\r%s: %.0f%%", phase, pct);
    fflush(stderr);
}

// Фаза разбиения: читает исходный файл, формирует чанки заданного размера,
// сортирует каждый чанк и сохраняет во временный файл.
// Возвращает пару: (список путей к временным файлам, общее число записей).
static std::pair<std::vector<std::string>, long long> split_phase(
    const std::string& input_path, const std::string& tmp_dir,
    int key_idx, bool numeric, bool reverse, size_t chunk_bytes) {

    RowComparator cmp{key_idx, numeric, reverse};
    std::ifstream fin(input_path);
    if (!fin) throw std::runtime_error("Не удалось открыть " + input_path);
    fin.seekg(0, std::ios::end);
    size_t file_size = fin.tellg();
    fin.seekg(0, std::ios::beg);

    // Чтение заголовка — он будет скопирован в каждый чанк
    std::string header;
    std::getline(fin, header);

    std::vector<std::string> tmp_files;
    std::vector<CarRow> chunk;
    chunk.reserve(500000);          // предварительное выделение памяти для уменьшения переаллокаций
    size_t bytes_read = 0, chunk_mem = 0;
    std::string line;
    long long total_rows = 0;       // общее количество записей
    int last_percent = -1;          // для вывода прогресса только при смене десятка процентов

    // Лямбда для сброса текущего чанка на диск
    auto flush = [&]() {
        if (chunk.empty()) return;
        // Сортировка чанка в оперативной памяти
        std::sort(chunk.begin(), chunk.end(), cmp);
        // Имя временного файла (chunk_000001.csv, chunk_000002.csv, ...)
        std::string tmp_path = tmp_dir + "/chunk_" + std::to_string(tmp_files.size()) + ".csv";
        FILE* fp = fopen(tmp_path.c_str(), "w");
        if (!fp) throw std::runtime_error("Не удалось создать " + tmp_path);
        // Установка большого буфера для ускорения записи
        std::vector<char> buf(WRITE_BUF_SIZE);
        setvbuf(fp, buf.data(), _IOFBF, WRITE_BUF_SIZE);
        fputs((header + "\n").c_str(), fp);
        for (const auto& r : chunk) {
            fputs(make_csv_line(r).c_str(), fp);
        }
        fclose(fp);
        tmp_files.push_back(tmp_path);
        total_rows += chunk.size();
        chunk.clear();
        chunk_mem = 0;
    };

    // Основной цикл чтения строк исходного файла
    while (std::getline(fin, line)) {
        CarRow row;
        if (!parse_csv_line(line, row)) continue;   // пропуск повреждённых строк
        chunk.push_back(std::move(row));
        // Грубая оценка использования памяти (размер строки + накладные расходы)
        chunk_mem += line.size() + sizeof(CarRow) + 64;
        bytes_read += line.size() + 1;

        // Если чанк достиг лимита, записываем его на диск
        if (chunk_mem >= chunk_bytes) flush();

        // Вычисление процента выполнения (0..100) и вывод при достижении 10%,20%,...,100%
        int percent = static_cast<int>(std::min(double(bytes_read) / file_size * 100.0, 100.0));
        int milestone = (percent / 10) * 10;
        if (milestone > last_percent) {
            print_progress("Разбиение", milestone);
            last_percent = milestone;
        }
    }
    flush();    // запись последнего чанка
    if (last_percent < 100) {
        print_progress("Разбиение", 100);
    }
    fprintf(stderr, "\n");
    return {tmp_files, total_rows};
}

// Фаза слияния: k-way merge с использованием priority_queue (min-heap).
// Принимает общее количество записей (total_rows) для расчёта процентов.
static long long merge_phase(const std::vector<std::string>& tmp_files, const std::string& output_path,
                             const std::string& header, int key_idx, bool numeric, bool reverse,
                             long long total_rows) {
    RowComparator cmp{key_idx, numeric, reverse};

    // Компаратор для priority_queue: нужен min-heap, поэтому инвертируем сравнение
    auto heap_cmp = [&](const std::pair<CarRow, int>& a, const std::pair<CarRow, int>& b) {
        return cmp(b.first, a.first);
    };

    // Открываем все временные файлы и пропускаем их заголовки
    std::vector<std::ifstream> fin_vec(tmp_files.size());
    for (size_t i = 0; i < tmp_files.size(); ++i) {
        fin_vec[i].open(tmp_files[i]);
        if (!fin_vec[i]) throw std::runtime_error("Не удалось открыть " + tmp_files[i]);
        std::string hdr;
        std::getline(fin_vec[i], hdr);   // игнорируем заголовок чанка
    }

    // Тип элемента кучи: пара (строка, индекс файла)
    using HeapItem = std::pair<CarRow, int>;
    std::priority_queue<HeapItem, std::vector<HeapItem>, decltype(heap_cmp)> pq(heap_cmp);

    // Инициализация кучи: читаем первую строку из каждого временного файла
    for (int i = 0; i < (int)tmp_files.size(); ++i) {
        std::string line;
        if (std::getline(fin_vec[i], line)) {
            CarRow row;
            if (parse_csv_line(line, row)) {
                pq.push({std::move(row), i});
            }
        }
    }

    // Открываем выходной файл с большим буфером записи
    FILE* fout = fopen(output_path.c_str(), "w");
    if (!fout) throw std::runtime_error("Не удалось создать " + output_path);
    std::vector<char> buf(WRITE_BUF_SIZE);
    setvbuf(fout, buf.data(), _IOFBF, WRITE_BUF_SIZE);
    fputs((header + "\n").c_str(), fout);

    long long written = 0;
    int last_percent = -1;
    // Основной цикл слияния
    while (!pq.empty()) {
        auto [row, idx] = pq.top(); pq.pop();
        fputs(make_csv_line(row).c_str(), fout);
        ++written;

        // Читаем следующую строку из того же файла, откуда взяли текущую
        std::string line;
        if (std::getline(fin_vec[idx], line)) {
            CarRow next;
            if (parse_csv_line(line, next)) {
                pq.push({std::move(next), idx});
            }
        }

        // Вычисляем процент выполнения слияния на основе общего числа записей
        if (total_rows > 0) {
            int percent = static_cast<int>((double)written / total_rows * 100.0);
            int milestone = (percent / 10) * 10;
            if (milestone > last_percent) {
                fprintf(stderr, "\rСлияние: %lld записей (%d%%)", written, milestone);
                fflush(stderr);
                last_percent = milestone;
            }
        } else if (written % 500000 == 0) {
            // Запасной вывод без процентов (на случай, если total_rows не известно)
            fprintf(stderr, "\rСлияние: %lld записей", written);
            fflush(stderr);
        }
    }
    // Финальный вывод 100%
    fprintf(stderr, "\rСлияние: %lld записей (100%%)\n", written);
    fclose(fout);
    return written;
}

// Вспомогательная функция для получения размера файла (в байтах)
static size_t file_size(const std::string& path) {
    std::ifstream f(path, std::ios::ate | std::ios::binary);
    if (!f) return 0;
    return static_cast<size_t>(f.tellg());
}

// Главная функция
int main(int argc, char* argv[]) {
    // Проверка минимального количества аргументов
    if (argc < 3) {
        std::cerr << "Использование: " << argv[0] << " <входной> <выходной> [ключ] [reverse]\n"
                  << "  reverse: 0 = по возрастанию (по умолчанию), 1 = по убыванию\n";
        return 1;
    }
    std::string input = argv[1], output = argv[2];
    std::string key = (argc >= 4) ? argv[3] : "id";
    bool reverse = false;
    if (argc >= 5) {
        int rev = std::stoi(argv[4]);
        reverse = (rev != 0);
    }
    int key_idx;
    bool numeric;
    try {
        key_idx = field_index(key);
        numeric = is_numeric(key_idx);
    } catch (const std::exception& e) {
        std::cerr << e.what() << "\n";
        return 1;
    }

    size_t fsize = file_size(input);
    // Размер чанка = max(10% от файла, 64 МБ)
    size_t chunk_size = std::max((size_t)(fsize * RAM_FRACTION), MIN_CHUNK_BYTES);

    // Чтение заголовка из входного файла
    std::string header;
    { std::ifstream tmp(input); std::getline(tmp, header); }

    // Создание временной директории в системной temp
    std::string tmp_dir = fs::temp_directory_path().string() + "/ext_sort_cpp";
    fs::create_directories(tmp_dir);

    // Вывод параметров сортировки в консоль
    std::cout << "Входной файл : " << input << "\n"
              << "Выходной файл: " << output << "\n"
              << "Ключ         : " << key << "\n"
              << "Порядок      : " << (reverse ? "по убыванию" : "по возрастанию") << "\n"
              << "Размер файла : " << fsize / (1024.0*1024*1024) << " ГБ\n"
              << "Размер чанка : " << chunk_size/(1024*1024) << " МБ\n\n";

    try {
        auto t0 = Clock::now();
        auto [tmp_files, total_rows] = split_phase(input, tmp_dir, key_idx, numeric, reverse, chunk_size);
        double split_sec = std::chrono::duration<double>(Clock::now() - t0).count();
        std::cout << "Чанков создано: " << tmp_files.size() << ", время разбиения: " << split_sec << " с\n";

        t0 = Clock::now();
        long long written = merge_phase(tmp_files, output, header, key_idx, numeric, reverse, total_rows);
        double merge_sec = std::chrono::duration<double>(Clock::now() - t0).count();

        // Удаление временных файлов и директории
        fs::remove_all(tmp_dir);

        std::cout << "\nЗаписей      : " << written << "\n"
                  << "Разбиение    : " << split_sec << " с\n"
                  << "Слияние      : " << merge_sec << " с\n"
                  << "Всего        : " << (split_sec + merge_sec) << " с\n";
    } catch (const std::exception& e) {
        std::cerr << "Ошибка: " << e.what() << "\n";
        fs::remove_all(tmp_dir);
        return 1;
    }
    return 0;
}