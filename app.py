"""
app.py — графический интерфейс (tkinter) для внешней сортировки.
- Генерация тестового файла.
- Сортировка (Python или C++) с выбором ключа и направления.
- Просмотр данных: начало, конец, все строки (с предупреждением).
- Проверка сортировки.
"""
import os
import sys
import csv
import time
import threading
import subprocess
import re                     # для регулярных выражений (парсинг прогресса C++)
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path

# Подключение каталога с модулями Python (генератор и сортировка)
HERE = Path(__file__).parent
PYTHON_DIR = HERE.parent / "python"
CPP_DIR = HERE.parent / "cpp"
sys.path.insert(0, str(PYTHON_DIR))
import generator as gen_module
import external_sort as sort_module

# Список ключей сортировки для выпадающего списка (внутреннее имя, отображаемый текст)
SORT_KEYS = [
    ("id", "id - числовой"),
    ("brand", "brand - текст"),
    ("model", "model - текст"),
    ("engine_volume", "engine_volume - число"),
    ("fuel_type", "fuel_type - текст"),
    ("horsepower", "horsepower - целое"),
]

# Максимальное количество строк для отображения за один раз (для кнопки "Все строки")
MAX_VIEW_ROWS = 500000

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Внешняя сортировка - Автомобили")
        self.geometry("1000x680")
        self.resizable(True, True)

        # Переменные состояния, привязанные к элементам GUI
        self.var_gen_path = tk.StringVar(value="data.csv")      # путь для генерации
        self.var_gen_size = tk.DoubleVar(value=1.0)             # размер файла в ГБ
        self.var_input = tk.StringVar()                         # входной файл для сортировки
        self.var_output = tk.StringVar(value="sorted.txt")      # выходной отсортированный файл
        self.var_key = tk.StringVar(value=SORT_KEYS[0][0])      # выбранный ключ
        self.var_impl = tk.StringVar(value="Python")            # реализация: Python или C++
        self.var_reverse = tk.BooleanVar(value=False)           # False = по возрастанию, True = по убыванию
        self.var_view_n = tk.IntVar(value=50)                   # количество строк для просмотра
        self.var_view_which = tk.StringVar(value="input")       # какой файл показывать (input/output)
        self.var_status = tk.StringVar(value="Готов")           # строка состояния
        self.var_progress = tk.DoubleVar(value=0.0)             # значение прогресс-бара (0..100)

        self._build()   # построение интерфейса

    # ---------------------- Построение интерфейса ----------------------
    def _build(self):
        # Две колонки: левая панель управления (фиксированная ширина) и правая (растягиваемая)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        left = tk.Frame(self, width=310, relief="groove", bd=1)
        right = tk.Frame(self)
        left.grid(row=0, column=0, sticky="ns", padx=4, pady=4)
        right.grid(row=0, column=1, sticky="nsew", padx=4, pady=4)
        left.grid_propagate(False)

        self._build_left(left)
        self._build_right(right)

        # Строка статуса внизу окна
        sb = tk.Frame(self, relief="sunken", bd=1)
        sb.grid(row=1, column=0, columnspan=2, sticky="ew")
        tk.Label(sb, textvariable=self.var_status, anchor="w").pack(side="left", padx=4)

    def _build_left(self, parent):
        """Левая панель: группы для генерации, выбора файла и сортировки (без статистики)."""
        pad = {"padx": 6, "pady": 3}

        # Блок 1: Генерация тестового файла
        lf1 = tk.LabelFrame(parent, text="1. Генерация data.csv", font=("", 9, "bold"))
        lf1.pack(fill="x", **pad)
        tk.Label(lf1, text="Путь:").grid(row=0, column=0, sticky="w", **pad)
        tk.Entry(lf1, textvariable=self.var_gen_path, width=18).grid(row=0, column=1, **pad)
        tk.Button(lf1, text="...", width=2, command=lambda: self._browse_save(self.var_gen_path)).grid(row=0, column=2, **pad)
        tk.Label(lf1, text="Размер (ГБ):").grid(row=1, column=0, sticky="w", **pad)
        tk.Spinbox(lf1, from_=0.1, to=20.0, increment=0.5, textvariable=self.var_gen_size, width=7, format="%.1f").grid(row=1, column=1, sticky="w", **pad)
        self.btn_gen = tk.Button(lf1, text="Генерировать", command=self._start_generate, bg="#2563eb", fg="white")
        self.btn_gen.grid(row=2, column=0, columnspan=3, sticky="ew", **pad)

        # Блок 2: Выбор файла для сортировки
        lf2 = tk.LabelFrame(parent, text="2. Выберите файл для сортировки", font=("", 9, "bold"))
        lf2.pack(fill="x", **pad)
        tk.Entry(lf2, textvariable=self.var_input, width=22).grid(row=0, column=0, **pad)
        tk.Button(lf2, text="Обзор", command=lambda: self._browse_open(self.var_input)).grid(row=0, column=1, **pad)

        # Блок 3: Параметры сортировки и запуск (без статистики)
        lf3 = tk.LabelFrame(parent, text="3. Сортировка", font=("", 9, "bold"))
        lf3.pack(fill="x", **pad)
        tk.Label(lf3, text="Ключ:").grid(row=0, column=0, sticky="w", **pad)
        self.key_combo = ttk.Combobox(lf3, values=[lbl for _, lbl in SORT_KEYS], state="readonly", width=22)
        self.key_combo.current(0)
        self.key_combo.grid(row=0, column=1, **pad)
        tk.Label(lf3, text="Реализация:").grid(row=1, column=0, sticky="w", **pad)
        frm_impl = tk.Frame(lf3)
        frm_impl.grid(row=1, column=1, sticky="w")
        tk.Radiobutton(frm_impl, text="Python", variable=self.var_impl, value="Python").pack(side="left")
        tk.Radiobutton(frm_impl, text="C++", variable=self.var_impl, value="C++").pack(side="left")
        tk.Label(lf3, text="Выходной файл:").grid(row=2, column=0, sticky="w", **pad)
        tk.Entry(lf3, textvariable=self.var_output, width=18).grid(row=2, column=1, **pad)
        tk.Checkbutton(lf3, text="По убыванию (обратный порядок)", variable=self.var_reverse).grid(row=3, column=0, columnspan=2, sticky="w", **pad)
        self.btn_sort = tk.Button(lf3, text="Запустить сортировку", command=self._start_sort, bg="#16a34a", fg="white")
        self.btn_sort.grid(row=4, column=0, columnspan=2, sticky="ew", **pad)

    def _build_right(self, parent):
        """Правая панель: прогресс-бар, вкладки для лога и просмотра данных."""
        parent.rowconfigure(1, weight=1)
        parent.columnconfigure(0, weight=1)

        # Прогресс-бар вверху
        frm_pb = tk.Frame(parent)
        frm_pb.grid(row=0, column=0, sticky="ew", pady=(0,4))
        frm_pb.columnconfigure(0, weight=1)
        self.progress_bar = ttk.Progressbar(frm_pb, variable=self.var_progress, maximum=100)
        self.progress_bar.grid(row=0, column=0, sticky="ew")

        # Вкладки
        nb = ttk.Notebook(parent)
        nb.grid(row=1, column=0, sticky="nsew")

        # Вкладка "Лог / Прогресс"
        tab_log = tk.Frame(nb)
        nb.add(tab_log, text="  Лог / Прогресс  ")
        tab_log.rowconfigure(0, weight=1)
        tab_log.columnconfigure(0, weight=1)
        self.log_box = tk.Text(tab_log, wrap="word", font=("Consolas", 9), state="disabled", relief="flat")
        sb_log = ttk.Scrollbar(tab_log, command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=sb_log.set)
        self.log_box.grid(row=0, column=0, sticky="nsew")
        sb_log.grid(row=0, column=1, sticky="ns")

        # Вкладка "Просмотр данных"
        tab_view = tk.Frame(nb)
        nb.add(tab_view, text="  Просмотр данных  ")
        tab_view.rowconfigure(1, weight=1)
        tab_view.columnconfigure(0, weight=1)

        # Панель управления просмотром
        ctrl = tk.Frame(tab_view)
        ctrl.grid(row=0, column=0, sticky="ew", padx=4, pady=4)
        tk.Label(ctrl, text="Файл:").pack(side="left")
        tk.Radiobutton(ctrl, text="Исходный", variable=self.var_view_which, value="input").pack(side="left")
        tk.Radiobutton(ctrl, text="Отсортированный", variable=self.var_view_which, value="output").pack(side="left", padx=(0,8))
        tk.Label(ctrl, text="Строк:").pack(side="left")
        self.spin_rows = tk.Spinbox(ctrl, from_=1, to=1000000, textvariable=self.var_view_n, width=8)
        self.spin_rows.pack(side="left", padx=(2,8))
        tk.Button(ctrl, text="Начало", command=self._view_head).pack(side="left", padx=2)
        tk.Button(ctrl, text="Конец", command=self._view_tail).pack(side="left", padx=2)
        tk.Button(ctrl, text="Все строки", command=self._view_all, fg="#1d4ed8").pack(side="left", padx=2)
        tk.Button(ctrl, text="Проверить сортировку", command=self._verify_sort, fg="#1d4ed8").pack(side="left", padx=(12,2))

        # Таблица для отображения данных
        cols = ["id","brand","model","engine_volume","fuel_type","horsepower"]
        self.tree = ttk.Treeview(tab_view, columns=cols, show="headings")
        for col, w in zip(cols, [60, 110, 120, 110, 110, 90]):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=w, anchor="center")
        sb_tree = ttk.Scrollbar(tab_view, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb_tree.set)
        self.tree.grid(row=1, column=0, sticky="nsew")
        sb_tree.grid(row=1, column=1, sticky="ns")
        # Чередование цветов строк для удобства чтения
        self.tree.tag_configure("even", background="#f0f4ff")
        self.tree.tag_configure("odd", background="#ffffff")

        self.nb = nb   # сохраняем ссылку на виджет вкладок для программного переключения

    # ---------------------- Вспомогательные методы ----------------------
    def _log(self, text):
        """Добавляет сообщение в лог с временной меткой."""
        ts = time.strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{ts}] {text}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _set_status(self, text):
        """Обновляет текст в строке состояния."""
        self.var_status.set(text)

    def _set_progress(self, pct):
        """Устанавливает значение прогресс-бара (ограничивая 100%)."""
        self.var_progress.set(min(pct, 100))

    def _browse_save(self, var):
        """Диалог сохранения файла (для генерации)."""
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV","*.csv")], initialfile=var.get())
        if path: var.set(path)

    def _browse_open(self, var):
        """Диалог открытия файла (для выбора входного CSV)."""
        path = filedialog.askopenfilename(filetypes=[("CSV","*.csv"),("Все файлы","*.*")])
        if path:
            var.set(path)
            sz = os.path.getsize(path)
            self._set_status(f"{path} ({sz/1024**3:.3f} ГБ)")

    def _current_key(self):
        """Возвращает имя ключа (внутреннее), соответствующее выбранному в комбобоксе."""
        return SORT_KEYS[self.key_combo.current()][0]

    def _lock(self, lock):
        """Блокирует/разблокирует кнопки генерации и сортировки во время выполнения операций."""
        state = "disabled" if lock else "normal"
        self.btn_gen.configure(state=state)
        self.btn_sort.configure(state=state)

    # ---------------------- Генерация файла ----------------------
    def _start_generate(self):
        """Запускает генерацию в отдельном потоке."""
        out = self.var_gen_path.get().strip() or "data.csv"
        size = self.var_gen_size.get()
        self._lock(True)
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        self._log(f"Генерация: {out} ({size} ГБ)")
        self._set_progress(0)
        self.nb.select(0)   # переключаемся на вкладку лога

        def worker():
            target = int(size * 1024 ** 3)
            def cb(done, total):
                pct = min(done / total * 100, 100)
                self.after(0, self._set_progress, pct)
                self.after(0, self._set_status, f"Генерация: {done//1024**2} / {total//1024**2} МБ ({pct:.1f}%)")
            try:
                stats = gen_module.generate(output_path=out, target_bytes=target, progress_callback=cb)
                self.after(0, self._on_gen_done, stats, out)
            except Exception as e:
                self.after(0, self._on_error, str(e))

        threading.Thread(target=worker, daemon=True).start()

    def _on_gen_done(self, stats, path):
        """Обработка завершения генерации."""
        self._lock(False)
        self._set_progress(100)
        self._log(f"Готово! Записей: {stats['records']:,}  Размер: {stats['size_gb']:.3f} ГБ  Время: {stats['elapsed_sec']:.1f} с")
        self.var_input.set(path)   # автоматически подставляем сгенерированный файл
        self._set_status(f"Файл создан: {path}")

    # ---------------------- Сортировка ----------------------
    def _start_sort(self):
        """Запускает сортировку (Python или C++) в отдельном потоке."""
        inp = self.var_input.get().strip()
        out = self.var_output.get().strip() or "sorted.txt"
        key = self._current_key()
        impl = self.var_impl.get()
        reverse = self.var_reverse.get()
        if not inp or not os.path.exists(inp):
            messagebox.showwarning("Ошибка", "Укажите существующий входной файл!")
            return
        self._lock(True)
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        order = "по убыванию" if reverse else "по возрастанию"
        self._log(f"Сортировка [{impl}]: {inp} -> {out} по ключу '{key}', {order}")
        self._set_progress(0)
        self.nb.select(0)

        if impl == "Python":
            threading.Thread(target=self._sort_py, args=(inp, out, key, reverse), daemon=True).start()
        else:
            threading.Thread(target=self._sort_cpp, args=(inp, out, key, reverse), daemon=True).start()

    def _sort_py(self, inp, out, key, reverse):
        """Сортировка через Python-модуль external_sort."""
        def cb(phase, current, total):
            if phase == "split":
                self.after(0, self._log, f"Разбиение: {current}%")
                # Прогресс разбиения занимает до 60% шкалы
                self.after(0, self._set_progress, current * 0.6)
            elif phase == "merge":
                self.after(0, self._log, f"Слияние: {current:,} записей")
                # Прогресс слияния от 60% до 100% (приблизительно)
                self.after(0, self._set_progress, 60 + min(current/5_000_000*40, 40))
            elif phase == "merge_done":
                self.after(0, self._log, f"Слияние: {current:,} записей - готово.")
        try:
            stats = sort_module.sort_file(inp, out, key, reverse=reverse, progress_callback=cb)
            self.after(0, self._on_sort_done, stats)
        except Exception as e:
            self.after(0, self._on_error, str(e))

    def _sort_cpp(self, inp, out, key, reverse):
        """Сортировка через скомпилированный C++ исполняемый файл."""
        # Поиск exe: сначала в корне cpp, потом в подпапках build (для разных конфигураций)
        candidates = [CPP_DIR / "external_sort.exe",
                      CPP_DIR / "build" / "Release" / "external_sort.exe",
                      CPP_DIR / "build" / "external_sort.exe",
                      CPP_DIR / "build" / "external_sort"]
        exe = next((str(p) for p in candidates if p.exists()), None)
        if not exe:
            self.after(0, messagebox.showerror, "C++ не найден",
                       "Скомпилируйте external_sort.cpp в папке cpp:\n  g++ -O2 -std=c++17 -o external_sort external_sort.cpp")
            self.after(0, self._lock, False)
            return

        t0 = time.perf_counter()
        try:
            rev_arg = "1" if reverse else "0"
            proc = subprocess.Popen([exe, inp, out, key, rev_arg],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, encoding="utf-8", errors="replace")
            # Регулярные выражения для извлечения процентов из вывода C++
            re_split = re.compile(r"Разбиение:\s*(\d+)%")
            re_merge = re.compile(r"Слияние:\s*\d+\s+записей\s*\((\d+)%\)")

            for line in proc.stderr:
                line = line.strip()
                if line:
                    self.after(0, self._log, line)
                    # Парсинг прогресса разбиения
                    m = re_split.search(line)
                    if m:
                        percent = int(m.group(1))
                        # Прогресс разбиения — до 60% шкалы
                        self.after(0, self._set_progress, percent * 0.6)
                    # Парсинг прогресса слияния
                    m = re_merge.search(line)
                    if m:
                        percent = int(m.group(1))
                        # Прогресс слияния — от 60% до 100%
                        self.after(0, self._set_progress, 60 + percent * 0.4)
            stdout, _ = proc.communicate()
            elapsed = time.perf_counter() - t0
            if proc.returncode != 0:
                self.after(0, self._on_error, f"C++ завершился с кодом {proc.returncode}")
                return
            output_size = os.path.getsize(out)/1024**3 if os.path.exists(out) else 0
            stats = {"total_sec": elapsed, "output_size_gb": output_size}
            # Попытка извлечь количество записей из stdout C++ программы
            for line in stdout.splitlines():
                if "Записей" in line:
                    parts = line.split(':')
                    if len(parts) >= 2:
                        try:
                            stats["total_rows"] = int(parts[1].strip().split()[0])
                        except:
                            pass
            self.after(0, self._on_sort_done, stats)
        except Exception as e:
            self.after(0, self._on_error, str(e))

    def _on_sort_done(self, stats):
        """Обработка завершения сортировки: отображение итоговой статистики в логе."""
        self._lock(False)
        self._set_progress(100)
        self._log("Сортировка успешно завершена.")
        self._log(f"   Записей: {stats.get('total_rows', '?')}")
        self._log(f"   Размер выхода: {stats.get('output_size_gb', 0):.3f} ГБ")
        self._log(f"   Общее время: {stats.get('total_sec', 0):.2f} с")
        self._set_status(f"Сортировка завершена за {stats.get('total_sec', 0):.1f} с")

    # ---------------------- Просмотр данных ----------------------
    def _get_view_path(self):
        """Возвращает путь к файлу для просмотра (исходный или отсортированный)."""
        if self.var_view_which.get() == "input":
            return self.var_input.get().strip() or "data.csv"
        return self.var_output.get().strip() or "sorted.txt"

    def _view_head(self):
        """Показать первые N строк файла."""
        self._load_table(self._get_view_path(), "head", self.var_view_n.get())

    def _view_tail(self):
        """Показать последние N строк файла."""
        self._load_table(self._get_view_path(), "tail", self.var_view_n.get())

    def _view_all(self):
        """Загружает все строки файла (с предупреждением и ограничением MAX_VIEW_ROWS)."""
        path = self._get_view_path()
        if not os.path.exists(path):
            messagebox.showwarning("Файл не найден", f"Не существует:\n{path}")
            return
        # Быстрый подсчёт строк для предупреждения
        try:
            with open(path, "r", encoding="utf-8") as f:
                total_lines = sum(1 for _ in f) - 1  # минус заголовок
        except:
            total_lines = 0
        if total_lines > MAX_VIEW_ROWS:
            answer = messagebox.askyesno(
                "Подтверждение",
                f"Файл содержит {total_lines:,} строк.\n"
                f"Загрузка всех строк может занять много времени и памяти.\n"
                f"Продолжить (будет загружено не более {MAX_VIEW_ROWS:,} строк)?"
            )
            if not answer:
                return
        self._load_table(path, "all", None)

    def _load_table(self, path, mode, n):
        """
        Загружает данные в таблицу.
        mode: 'head' — первые n строк, 'tail' — последние n строк, 'all' — все строки (не более MAX_VIEW_ROWS).
        """
        if not os.path.exists(path):
            messagebox.showwarning("Файл не найден", f"Не существует:\n{path}")
            return
        rows = []
        headers = []
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                headers = list(reader.fieldnames or [])
                if mode == "head":
                    for i, row in enumerate(reader):
                        if i >= n: break
                        rows.append([row.get(h, "") for h in headers])
                elif mode == "tail":
                    buf = []
                    for row in reader:
                        buf.append([row.get(h, "") for h in headers])
                        if len(buf) > n: buf.pop(0)
                    rows = buf
                elif mode == "all":
                    count = 0
                    for row in reader:
                        rows.append([row.get(h, "") for h in headers])
                        count += 1
                        if count >= MAX_VIEW_ROWS:
                            self._log(f"Загружено {count:,} строк (ограничение).")
                            break
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))
            return

        # Обновление таблицы
        self.tree.delete(*self.tree.get_children())
        self.tree["columns"] = headers
        for col in headers:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=110, anchor="center")
        for i, row_data in enumerate(rows):
            self.tree.insert("", "end", values=row_data, tags=("even" if i % 2 == 0 else "odd",))
        self.nb.select(1)   # переключаемся на вкладку просмотра
        if mode == "head":
            self._set_status(f"{path} | начало | {len(rows)} строк")
        elif mode == "tail":
            self._set_status(f"{path} | конец | {len(rows)} строк")
        else:
            self._set_status(f"{path} | все строки (показано {len(rows)})")

    # ---------------------- Проверка сортировки ----------------------
    def _verify_sort(self):
        """Проверяет, что файл (исходный или отсортированный) упорядочен по выбранному ключу."""
        path = self._get_view_path()
        key = self._current_key()
        reverse = self.var_reverse.get()
        if not os.path.exists(path):
            messagebox.showwarning("Файл не найден", f"Не существует:\n{path}")
            return
        self._set_status("Проверка порядка сортировки...")
        def worker():
            ok = sort_module.verify_sorted(path, key, reverse=reverse)
            direction = "убыванию" if reverse else "возрастанию"
            msg = f"Файл корректно отсортирован по полю '{key}' ({direction})." if ok else f"Файл НЕ отсортирован по полю '{key}'!"
            self.after(0, lambda: messagebox.showinfo("Результат", msg))
            self.after(0, self._set_status, "Готов")
        threading.Thread(target=worker, daemon=True).start()

    # ---------------------- Обработка ошибок ----------------------
    def _on_error(self, msg):
        """Обработка исключений: разблокировка интерфейса и вывод сообщения."""
        self._lock(False)
        self._set_progress(0)
        self._log(f"Ошибка: {msg}")
        messagebox.showerror("Ошибка", msg)

# Точка входа: запуск GUI
if __name__ == "__main__":
    app = App()
    app.mainloop()