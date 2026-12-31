"""Desktop editor. No web server or accounts required."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from queue import Empty, Queue
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from .recognition import (
    DEFAULT_MODEL,
    LANGUAGES,
    MEDIA,
    Cue,
    check_model,
    recognize,
    render,
    timestamp,
)


def edited(cues: list[Cue], text: str, fmt: str) -> str:
    if not text.strip():
        raise ValueError("Добавьте текст для сохранения.")
    if fmt == "txt":
        return text.rstrip() + "\n"
    lines = text.strip().splitlines()
    if len(cues) != len(lines) or any(not line.strip() for line in lines):
        raise ValueError(
            f"Для сохранения времени оставьте по одной строке на каждый фрагмент ({len(cues)}). С любым числом строк можно сохранить TXT."
        )
    return render([Cue(c.start, c.end, line.strip()) for c, line in zip(cues, lines)], fmt)


class Editor:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.source = tk.StringVar()
        self.model = tk.StringVar(value=str(DEFAULT_MODEL))
        self.lang = tk.StringVar(value="Русский")
        self.notice = tk.StringVar(
            value="Выберите аудио. При первом запуске подготовьте модель через SetupAudio.cmd."
        )
        self.info = tk.StringVar(value="Одна строка соответствует одному фрагменту речи.")
        self.cancel = threading.Event()
        self.queue = Queue()
        self.cues = []
        self.origin = None
        self.busy = False
        root.title("Site API 3   ·   Аудио в текст")
        root.geometry("890x675")
        root.minsize(690, 560)
        root.configure(bg="#f1f5f3")
        root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), foreground="#183631", background="#f1f5f3")
        style.configure("TButton", padding=(12, 7), background="#e0ebe6", borderwidth=0)
        style.map(
            "TButton", background=[("active", "#cadfd7")], foreground=[("disabled", "#83968e")]
        )
        style.configure("Go.TButton", background="#16634d", foreground="white")
        style.map(
            "Go.TButton",
            background=[("disabled", "#c4d4ce"), ("active", "#0e4c3b")],
            foreground=[("disabled", "#557468")],
        )
        style.configure("TEntry", padding=7, fieldbackground="white")
        style.configure("TCombobox", padding=6)
        style.configure(
            "Horizontal.TProgressbar", background="#258266", troughcolor="#d9e8e0", borderwidth=0
        )
        header = tk.Frame(root, bg="#143832", padx=24, pady=14)
        header.pack(fill="x")
        tk.Label(
            header, text="Аудио в текст", fg="white", bg="#143832", font=("Segoe UI", 18, "bold")
        ).pack(side="left")
        tk.Label(
            header,
            text="SITE API 3    /    ЛОКАЛЬНО",
            fg="#bae4cf",
            bg="#143832",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")
        body = ttk.Frame(root, padding=(22, 14, 22, 16))
        body.pack(expand=True, fill="both")
        body.columnconfigure(1, weight=1)
        body.rowconfigure(6, weight=1)
        self.controls = []
        for row, title, var, cmd in (
            (0, "Запись", self.source, self.choose_audio),
            (1, "Модель", self.model, self.choose_model),
        ):
            ttk.Label(body, text=title).grid(row=row, column=0, sticky="w", padx=(0, 14))
            box = ttk.Entry(body, textvariable=var)
            box.grid(row=row, column=1, sticky="ew", pady=4)
            pick = ttk.Button(body, text="Выбрать…", command=cmd)
            pick.grid(row=row, column=2, padx=(10, 0), sticky="ew")
            self.controls.extend((pick, box))
        row = ttk.Frame(body)
        row.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(10, 8))
        ttk.Label(row, text="Язык").pack(side="left", padx=(0, 15))
        self.language = ttk.Combobox(
            row, values=list(LANGUAGES), textvariable=self.lang, state="readonly", width=15
        )
        self.language.pack(side="left")
        self.start = ttk.Button(row, text="Расшифровать", style="Go.TButton", command=self.run)
        self.start.pack(side="right")
        self.stop = ttk.Button(row, text="Остановить", command=self.interrupt, state="disabled")
        self.stop.pack(side="right", padx=10)
        self.controls.append(self.start)
        self.progress = ttk.Progressbar(body, maximum=100)
        self.progress.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(4, 6))
        ttk.Label(body, textvariable=self.notice, wraplength=625).grid(
            row=4, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(body, text="Текст для проверки", font=("Segoe UI", 12, "bold")).grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(12, 6)
        )
        self.text = ScrolledText(
            body,
            height=6,
            wrap="word",
            font=("Segoe UI", 12),
            fg="#183631",
            bg="white",
            padx=14,
            pady=12,
            relief="flat",
            undo=True,
            spacing3=6,
        )
        self.text.grid(row=6, column=0, columnspan=3, sticky="nsew")
        self.text.bind("<KeyRelease>", self.cursor)
        self.text.bind("<ButtonRelease-1>", self.cursor)
        ttk.Label(body, textvariable=self.info, wraplength=630).grid(
            row=7, column=0, columnspan=3, sticky="w", pady=7
        )
        buttons = ttk.Frame(body)
        buttons.grid(row=8, column=0, columnspan=3, sticky="e")
        self.exports = []
        for fmt, caption in (
            ("json", "JSON"),
            ("srt", "Субтитры SRT"),
            ("txt", "Сохранить TXT"),
        ):
            b = ttk.Button(
                buttons,
                text=caption,
                command=lambda f=fmt: self.export(f),
                state="disabled",
                style="Go.TButton" if fmt == "txt" else "TButton",
            )
            b.pack(side="left", padx=(8, 0))
            self.exports.append(b)
        self.text.edit_modified(False)
        self.root.after(100, self.poll)

    def choose_audio(self):
        path = filedialog.askopenfilename(
            title="Выберите локальную запись",
            filetypes=[
                ("Аудио и видео", " ".join("*" + ext for ext in sorted(MEDIA))),
                ("Все файлы", "*.*"),
            ],
        )
        if path:
            self.source.set(path)

    def choose_model(self):
        path = filedialog.askdirectory(title="Папка с model.bin и tokenizer.json")
        if path:
            self.model.set(path)

    def cursor(self, event=None):
        if not self.cues:
            return
        n = int(self.text.index("insert").split(".")[0]) - 1
        if n < len(self.cues):
            c = self.cues[n]
            self.info.set(
                f"Фрагмент {n + 1} из {len(self.cues)}     {timestamp(c.start)}  —  {timestamp(c.end)}"
            )
        else:
            self.info.set(
                "Дополнительная строка. Сохраните как TXT или восстановите число строк."
            )

    def ready_to_replace(self):
        return not self.text.edit_modified() or messagebox.askyesno(
            "Несохранённый текст", "Продолжить без сохранения текста?"
        )

    def close(self):
        if self.busy and not messagebox.askyesno(
            "Идёт распознавание", "Остановить работу и закрыть окно?"
        ):
            return
        if self.ready_to_replace():
            self.cancel.set()
            self.root.destroy()

    def set_busy(self, busy):
        self.busy = busy
        for widget in self.controls:
            widget.configure(state="disabled" if busy else "normal")
        self.language.configure(state="disabled" if busy else "readonly")
        self.stop.configure(state="normal" if busy else "disabled")
        self.text.configure(state="disabled" if busy else "normal")
        for widget in self.exports:
            widget.configure(state="normal" if self.cues and not busy else "disabled")

    def run(self):
        if self.busy:
            return
        source = Path(self.source.get().strip().strip('"')).expanduser()
        folder = Path(self.model.get().strip().strip('"')).expanduser()
        if not source.is_file() or source.suffix.lower() not in MEDIA:
            self.notice.set("Выберите существующую запись на этом компьютере.")
            return
        try:
            check_model(folder)
        except ValueError as error:
            self.notice.set(str(error))
            return
        if not self.ready_to_replace():
            return
        language = LANGUAGES[self.lang.get()]
        self.cancel.clear()
        self.set_busy(True)
        self.notice.set("Идёт локальное распознавание. Для длинной записи потребуется время.")
        self.progress["value"] = 0

        def worker():
            try:
                result = recognize(
                    source,
                    folder,
                    language,
                    lambda p: self.queue.put(("progress", p)),
                    self.cancel.is_set,
                )
                self.queue.put(("result", (source, result)))
            except InterruptedError:
                self.queue.put(("error", "Расшифровка остановлена."))
            except Exception as exc:
                self.queue.put(("error", str(exc)[:250] or "Проверьте модель и формат аудио."))

        threading.Thread(target=worker, daemon=True).start()

    def interrupt(self):
        self.cancel.set()
        self.stop.configure(state="disabled")
        self.notice.set("Остановка после обработки текущего фрагмента…")

    def poll(self):
        try:
            while True:
                kind, data = self.queue.get_nowait()
                if kind == "progress":
                    self.progress["value"] = data
                    continue
                if kind == "error" or self.cancel.is_set():
                    self.notice.set("Расшифровка остановлена." if self.cancel.is_set() else data)
                    self.progress["value"] = 0
                    self.set_busy(False)
                    continue
                self.origin, self.cues = data
                self.set_busy(False)
                self.text.delete("1.0", "end")
                self.text.insert("1.0", render(self.cues, "txt").rstrip())
                self.text.mark_set("insert", "1.0")
                self.text.edit_reset()
                self.text.edit_modified(True)
                self.notice.set(
                    "Готово. Проверьте имена, даты и числа. Для субтитров сохраняйте разбивку по строкам."
                )
                self.cursor()
        except Empty:
            pass
        self.root.after(100, self.poll)

    def export(self, fmt):
        try:
            data = edited(self.cues, self.text.get("1.0", "end-1c"), fmt)
            target = filedialog.asksaveasfilename(
                title="Сохранить результат",
                initialdir=str(self.origin.parent),
                initialfile=self.origin.stem + "." + fmt,
                defaultextension="." + fmt,
                filetypes=[(fmt.upper(), "*." + fmt)],
            )
            if not target:
                return
            path = Path(target)
            if path.suffix.lower() != "." + fmt or path.resolve() == self.origin.resolve():
                raise ValueError("Укажите новое имя файла с расширением ." + fmt)
            path.write_text(data, encoding="utf-8")
            self.notice.set("Сохранено · " + path.name)
            self.text.edit_modified(False)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Сохранение", str(exc))


def main():
    root = tk.Tk()
    Editor(root)
    root.mainloop()


if __name__ == "__main__":
    main()
