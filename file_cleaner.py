"""File Cleaner — графическое приложение для поиска и удаления
случайно скачанных копий файлов вида «Practice task 1 (1) (1).pdf».

Запуск:  python file_cleaner.py
"""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from duplicate_finder import DuplicateGroup, human_size, scan

try:  # удаление в Корзину, если установлен send2trash
    from send2trash import send2trash
except ImportError:  # pragma: no cover
    send2trash = None

CHECKED = "☑"
UNCHECKED = "☐"


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("File Cleaner — поиск дубликатов «(1) (1)»")
        self.geometry("1000x620")
        self.minsize(760, 420)

        self.groups: list[DuplicateGroup] = []
        self.checked: dict[str, bool] = {}       # iid -> отмечен ли файл
        self.item_path: dict[str, Path] = {}     # iid -> путь к копии
        self.item_size: dict[str, int] = {}
        self.events: queue.Queue = queue.Queue()
        self.stop_requested = False

        default = Path.home() / "Downloads"
        self.folder_var = tk.StringVar(value=str(default if default.is_dir() else Path.home()))
        self.recursive_var = tk.BooleanVar(value=True)
        self.compare_var = tk.BooleanVar(value=True)
        self.trash_var = tk.BooleanVar(value=send2trash is not None)
        self.status_var = tk.StringVar(value="Выберите папку и нажмите «Сканировать».")

        self._build_ui()
        self.after(100, self._poll_events)

    # ---------- интерфейс ----------
    def _build_ui(self) -> None:
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        ttk.Label(top, text="Папка:").pack(side="left")
        ttk.Entry(top, textvariable=self.folder_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(top, text="Обзор…", command=self.choose_folder).pack(side="left")
        self.scan_btn = ttk.Button(top, text="Сканировать", command=self.start_scan)
        self.scan_btn.pack(side="left", padx=(6, 0))

        opts = ttk.Frame(self, padding=(8, 0))
        opts.pack(fill="x")
        ttk.Checkbutton(opts, text="Включая подпапки", variable=self.recursive_var).pack(side="left")
        ttk.Checkbutton(opts, text="Сравнивать содержимое с оригиналом",
                        variable=self.compare_var).pack(side="left", padx=12)
        trash_cb = ttk.Checkbutton(opts, text="Удалять в Корзину", variable=self.trash_var)
        trash_cb.pack(side="left")
        if send2trash is None:
            trash_cb.state(["disabled"])
            ttk.Label(opts, text="(pip install send2trash)", foreground="gray").pack(side="left")

        mid = ttk.Frame(self, padding=8)
        mid.pack(fill="both", expand=True)
        cols = ("size", "same", "folder")
        self.tree = ttk.Treeview(mid, columns=cols, selectmode="extended")
        self.tree.heading("#0", text="Файл")
        self.tree.heading("size", text="Размер")
        self.tree.heading("same", text="Содержимое")
        self.tree.heading("folder", text="Папка")
        self.tree.column("#0", width=380)
        self.tree.column("size", width=90, anchor="e")
        self.tree.column("same", width=150, anchor="center")
        self.tree.column("folder", width=320)
        self.tree.tag_configure("group", font=("TkDefaultFont", 10, "bold"))
        self.tree.tag_configure("diff", foreground="#b05000")
        ysb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        ysb.pack(side="left", fill="y")
        self.tree.bind("<Button-1>", self._on_click)
        self.tree.bind("<space>", self._on_space)
        self.tree.bind("<Double-1>", self._on_double)

        bottom = ttk.Frame(self, padding=8)
        bottom.pack(fill="x")
        ttk.Button(bottom, text="Отметить все", command=lambda: self.set_all(True)).pack(side="left")
        ttk.Button(bottom, text="Только идентичные", command=self.check_identical).pack(side="left", padx=6)
        ttk.Button(bottom, text="Снять все", command=lambda: self.set_all(False)).pack(side="left")
        ttk.Button(bottom, text="Открыть папку", command=self.open_folder).pack(side="left", padx=6)
        self.delete_btn = ttk.Button(bottom, text="Удалить отмеченные", command=self.delete_checked)
        self.delete_btn.pack(side="right")

        ttk.Label(self, textvariable=self.status_var, padding=(8, 0, 8, 8),
                  anchor="w").pack(fill="x")

    def choose_folder(self) -> None:
        d = filedialog.askdirectory(initialdir=self.folder_var.get() or str(Path.home()))
        if d:
            self.folder_var.set(d)

    # ---------- сканирование ----------
    def start_scan(self) -> None:
        if self.scan_btn["text"] == "Стоп":
            self.stop_requested = True
            return
        folder = Path(self.folder_var.get()).expanduser()
        if not folder.is_dir():
            messagebox.showerror("Ошибка", f"Папка не найдена:\n{folder}")
            return
        self.stop_requested = False
        self.scan_btn.configure(text="Стоп")
        self.delete_btn.state(["disabled"])
        self.tree.delete(*self.tree.get_children())
        self.status_var.set("Сканирование…")

        def worker() -> None:
            try:
                groups = scan(folder, self.recursive_var.get(), self.compare_var.get(),
                              progress=lambda t: self.events.put(("progress", t)),
                              stop_flag=lambda: self.stop_requested)
                self.events.put(("done", groups))
            except Exception as e:  # noqa: BLE001
                self.events.put(("error", e))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_events(self) -> None:
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "progress":
                    self.status_var.set(f"Сканирование: {data}")
                elif kind == "done":
                    self._finish_scan(data)
                elif kind == "error":
                    self._finish_scan([])
                    messagebox.showerror("Ошибка", str(data))
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def _finish_scan(self, groups: list[DuplicateGroup]) -> None:
        self.scan_btn.configure(text="Сканировать")
        self.delete_btn.state(["!disabled"])
        self.groups = groups
        self._fill_tree()

    def _fill_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.checked.clear()
        self.item_path.clear()
        self.item_size.clear()
        for g in self.groups:
            keep_label = "оригинал" if g.original else "оставляем (оригинала нет)"
            gid = self.tree.insert("", "end", text=f"📄 {g.keeper.name}   — {keep_label}",
                                   values=("", "", str(g.folder)), open=True, tags=("group",))
            for c in g.copies:
                if c.identical is True:
                    same = "✔ идентично"
                elif c.identical is False:
                    same = "✖ отличается"
                else:
                    same = "не проверено"
                # по умолчанию отмечаем копии, если содержимое совпадает или не проверялось
                mark = c.identical is not False
                iid = self.tree.insert(gid, "end",
                                       text=f"{CHECKED if mark else UNCHECKED} {c.path.name}",
                                       values=(human_size(c.size), same, ""),
                                       tags=() if c.identical is not False else ("diff",))
                self.checked[iid] = mark
                self.item_path[iid] = c.path
                self.item_size[iid] = c.size
        self._update_status()

    def _update_status(self) -> None:
        total = len(self.item_path)
        sel = [i for i, v in self.checked.items() if v]
        size = sum(self.item_size[i] for i in sel)
        if not total:
            self.status_var.set("Мусорных копий не найдено 🎉")
        else:
            self.status_var.set(
                f"Групп: {len(self.groups)}  |  копий: {total}  |  "
                f"отмечено: {len(sel)} ({human_size(size)})")

    # ---------- отметки ----------
    def _toggle(self, iid: str, value: bool | None = None) -> None:
        if iid in self.checked:
            new = (not self.checked[iid]) if value is None else value
            self.checked[iid] = new
            name = self.item_path[iid].name
            self.tree.item(iid, text=f"{CHECKED if new else UNCHECKED} {name}")
        else:  # строка группы — переключаем все копии внутри
            children = self.tree.get_children(iid)
            if not children:
                return
            target = not all(self.checked[c] for c in children) if value is None else value
            for c in children:
                self._toggle(c, target)

    def _on_click(self, event) -> str | None:
        if self.tree.identify_region(event.x, event.y) != "tree":
            return None
        iid = self.tree.identify_row(event.y)
        if not iid:
            return None
        # клик по треугольнику раскрытия — оставляем стандартное поведение
        if self.tree.identify_element(event.x, event.y).endswith("indicator"):
            return None
        self._toggle(iid)
        self._update_status()
        return None

    def _on_space(self, _event) -> str:
        for iid in self.tree.selection():
            self._toggle(iid)
        self._update_status()
        return "break"

    def _on_double(self, event) -> str:
        iid = self.tree.identify_row(event.y)
        path = self.item_path.get(iid)
        if path:
            _open_path(path)
        return "break"

    def set_all(self, value: bool) -> None:
        for iid in list(self.checked):
            self._toggle(iid, value)
        self._update_status()

    def check_identical(self) -> None:
        for g_iid in self.tree.get_children():
            for iid in self.tree.get_children(g_iid):
                same = self.tree.set(iid, "same").startswith("✔")
                self._toggle(iid, same)
        self._update_status()

    def open_folder(self) -> None:
        sel = self.tree.selection()
        if sel:
            iid = sel[0]
            path = self.item_path.get(iid)
            folder = path.parent if path else Path(self.tree.set(iid, "folder"))
        else:
            folder = Path(self.folder_var.get())
        _open_path(folder)

    # ---------- удаление ----------
    def delete_checked(self) -> None:
        targets = [i for i, v in self.checked.items() if v]
        if not targets:
            messagebox.showinfo("Нечего удалять", "Отметьте файлы, которые нужно удалить.")
            return
        size = sum(self.item_size[i] for i in targets)
        to_trash = self.trash_var.get() and send2trash is not None
        how = "переместить в Корзину" if to_trash else "удалить НАВСЕГДА"
        diff = [i for i in targets if self.tree.set(i, "same").startswith("✖")]
        warn = (f"\n\n⚠ {len(diff)} из них отличаются по содержимому от оригинала!"
                if diff else "")
        if not messagebox.askyesno(
                "Подтверждение",
                f"{how.capitalize()} {len(targets)} файл(ов) ({human_size(size)})?{warn}",
                icon="warning"):
            return

        errors = []
        deleted = 0
        freed = 0
        for iid in targets:
            path = self.item_path[iid]
            try:
                if to_trash:
                    send2trash(str(path))
                else:
                    path.unlink()
                deleted += 1
                freed += self.item_size[iid]
                parent = self.tree.parent(iid)
                self.tree.delete(iid)
                del self.checked[iid], self.item_path[iid], self.item_size[iid]
                if parent and not self.tree.get_children(parent):
                    self.tree.delete(parent)
            except OSError as e:
                errors.append(f"{path.name}: {e}")

        # обновляем список групп по оставшимся элементам
        remaining = {str(p) for p in self.item_path.values()}
        for g in self.groups:
            g.copies = [c for c in g.copies if str(c.path) in remaining]
        self.groups = [g for g in self.groups if g.copies]
        self._update_status()

        msg = f"Удалено файлов: {deleted} ({human_size(freed)})."
        if errors:
            msg += "\n\nНе удалось удалить:\n" + "\n".join(errors[:15])
            messagebox.showwarning("Готово с ошибками", msg)
        else:
            messagebox.showinfo("Готово", msg)


def _open_path(path: Path) -> None:
    import subprocess
    import sys
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as e:  # noqa: BLE001
        messagebox.showerror("Ошибка", f"Не удалось открыть:\n{path}\n\n{e}")


if __name__ == "__main__":
    App().mainloop()
