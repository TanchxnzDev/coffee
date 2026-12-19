"""ของใช้ร่วมกันของทุกหน้าจอ: dialog ภาษาไทย, ตัวจับ error, งานเบื้องหลัง, หน้าจอฐาน, กรอบเลื่อน"""
from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import ttkbootstrap as tb

from app import constants as C
from app.errors import friendly_message
from app.ui.theme import FONTS

if TYPE_CHECKING:
    from app.ui.main_window import MainWindow

log = logging.getLogger(__name__)


# =============================================================== dialogs
class ModalDialog(tb.Toplevel):
    """Toplevel แบบ modal: Esc = ปิด, อยู่กลางหน้าต่างแม่, รอจนปิดด้วย show()"""

    def __init__(self, parent: tk.Misc, title: str, padding: int = C.PAD_M) -> None:
        super().__init__(master=parent)
        self.withdraw()
        self.title(title)
        self.result: Any = None
        self.transient(parent.winfo_toplevel())
        self.resizable(False, False)
        self.body = tb.Frame(self, padding=padding)
        self.body.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        try:
            self.iconbitmap(str(C.ICON_PATH))
        except Exception:
            pass

    def show(self) -> Any:
        self.update_idletasks()
        parent = self.master.winfo_toplevel()  # type: ignore[union-attr]
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.deiconify()
        self.lift()
        self.grab_set()
        self.focus_force()
        self.wait_window()
        return self.result

    def ok(self, result: Any = True) -> None:
        self.result = result
        self.destroy()

    def cancel(self) -> None:
        self.result = None
        self.destroy()


def _message(parent: tk.Misc, title: str, message: str, kind: str,
             buttons: list[tuple[str, Any, str]]) -> Any:
    dlg = ModalDialog(parent, title, padding=C.PAD_L)
    icon = {"error": "⛔", "warning": "⚠️", "info": "ℹ️", "question": "❓", "success": "✅"}.get(kind, "")
    row = tb.Frame(dlg.body)
    row.pack(fill="x")
    tb.Label(row, text=icon, font=(FONTS.family, 26)).pack(side="left", padx=(0, C.PAD_M), anchor="n")
    tb.Label(row, text=message, font=FONTS.body, wraplength=440, justify="left").pack(side="left", fill="x")
    bar = tb.Frame(dlg.body)
    bar.pack(fill="x", pady=(C.PAD_L, 0))
    first: tb.Button | None = None
    for text, value, style in reversed(buttons):
        b = tb.Button(bar, text=text, bootstyle=style, command=lambda v=value: dlg.ok(v))
        b.pack(side="right", padx=(C.PAD_S, 0))
        b.bind("<Return>", lambda e, v=value: dlg.ok(v))
        first = b
    dlg.after(50, lambda: first.focus_set() if first else None)
    if len(buttons) == 1:
        dlg.bind("<Return>", lambda e: dlg.ok(buttons[0][1]))
    return dlg.show()


def show_info(parent: tk.Misc, message: str, title: str = "แจ้งเตือน") -> None:
    _message(parent, title, message, "info", [("ตกลง", True, "primary")])


def show_success(parent: tk.Misc, message: str, title: str = "สำเร็จ") -> None:
    _message(parent, title, message, "success", [("ตกลง", True, "success")])


def show_warning(parent: tk.Misc, message: str, title: str = "คำเตือน") -> None:
    _message(parent, title, message, "warning", [("ตกลง", True, "warning")])


def show_error(parent: tk.Misc, error: BaseException | str, title: str = "เกิดข้อผิดพลาด") -> None:
    msg = error if isinstance(error, str) else friendly_message(error)
    _message(parent, title, msg, "error", [("ตกลง", True, "danger")])


def ask_yes_no(parent: tk.Misc, message: str, title: str = "ยืนยัน", yes: str = "ใช่",
               no: str = "ไม่", danger: bool = False) -> bool:
    res = _message(parent, title, message, "warning" if danger else "question",
                   [(yes, True, "danger" if danger else "primary"), (no, False, "light")])
    return bool(res)


def ask_text(parent: tk.Misc, title: str, prompt: str, initial: str = "", show: str = "",
             required: bool = True) -> str | None:
    dlg = ModalDialog(parent, title, padding=C.PAD_L)
    tb.Label(dlg.body, text=prompt, font=FONTS.body).pack(anchor="w")
    var = tk.StringVar(value=initial)
    entry = tb.Entry(dlg.body, textvariable=var, font=FONTS.body, width=34, show=show)
    entry.pack(fill="x", pady=C.PAD_S)
    err = tb.Label(dlg.body, text="", bootstyle="danger", font=FONTS.small)
    err.pack(anchor="w")

    def submit(*_: Any) -> None:
        if required and not var.get().strip():
            err.configure(text="กรุณากรอกข้อมูล")
            return
        dlg.ok(var.get())

    bar = tb.Frame(dlg.body)
    bar.pack(fill="x", pady=(C.PAD_S, 0))
    tb.Button(bar, text="ยกเลิก (Esc)", bootstyle="light", command=dlg.cancel).pack(side="right")
    tb.Button(bar, text="ตกลง (Enter)", bootstyle="primary", command=submit).pack(side="right", padx=C.PAD_S)
    entry.bind("<Return>", submit)
    dlg.after(50, lambda: (entry.focus_set(), entry.select_range(0, "end")))
    return dlg.show()


# =============================================================== error guard
def guard(parent: tk.Misc, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """เรียก fn แล้วถ้าพังให้แสดง error ภาษาไทยแทนการ crash คืนค่า None ถ้าพัง"""
    try:
        parent.winfo_toplevel().configure(cursor="watch")
        parent.update_idletasks()
        return fn(*args, **kwargs)
    except Exception as exc:
        log.warning("UI action failed: %s", exc, exc_info=True)
        show_error(parent, exc)
        return None
    finally:
        try:
            parent.winfo_toplevel().configure(cursor="")
        except tk.TclError:
            pass


def try_run(parent: tk.Misc, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> bool:
    """เหมือน guard แต่คืน True/False (ใช้กับฟังก์ชันที่ไม่คืนค่า)"""
    ok = [False]

    def wrapped() -> bool:
        fn(*args, **kwargs)
        ok[0] = True
        return True

    guard(parent, wrapped)
    return ok[0]


# =============================================================== background work
class Dispatcher:
    """ส่งผลจาก thread เบื้องหลังกลับมา UI thread อย่างปลอดภัย (Tk ไม่ thread-safe)"""

    _instance: "Dispatcher | None" = None

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self.q: queue.Queue[Callable[[], None]] = queue.Queue()
        Dispatcher._instance = self
        self._poll()

    def _poll(self) -> None:
        try:
            while True:
                cb = self.q.get_nowait()
                try:
                    cb()
                except Exception:
                    log.exception("dispatcher callback failed")
        except queue.Empty:
            pass
        self.root.after(50, self._poll)


def run_async(fn: Callable[[], Any], on_done: Callable[[Any], None] | None = None,
              on_error: Callable[[BaseException], None] | None = None) -> None:
    disp = Dispatcher._instance
    assert disp is not None, "Dispatcher not installed"

    def worker() -> None:
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001
            log.warning("background task failed: %s", exc, exc_info=True)
            if on_error:
                disp.q.put(lambda e=exc: on_error(e))
            return
        if on_done:
            disp.q.put(lambda r=result: on_done(r))

    threading.Thread(target=worker, daemon=True).start()


# =============================================================== screen base
class BaseScreen(tb.Frame):
    """หน้าจอทุกหน้า: มีหัวเรื่อง + ปุ่มกลับหน้าขายชัดเจน"""

    title_text = ""
    admin_only = False

    def __init__(self, master: tk.Misc, app: "MainWindow", show_back: bool = True) -> None:
        super().__init__(master, padding=C.PAD_M)
        self.app = app
        header = tb.Frame(self)
        header.pack(fill="x", pady=(0, C.PAD_M))
        tb.Label(header, text=self.title_text, font=FONTS.title).pack(side="left")
        self.header_actions = tb.Frame(header)
        self.header_actions.pack(side="right")
        if show_back:
            tb.Button(header, text="← กลับหน้าขาย (Esc)", bootstyle="dark-outline",
                      command=app.go_home).pack(side="right", padx=(C.PAD_S, 0))
        self.content = tb.Frame(self)
        self.content.pack(fill="both", expand=True)

    def on_show(self) -> None:
        """ถูกเรียกทุกครั้งที่สลับมาหน้านี้ (โหลดข้อมูลใหม่)"""

    def on_escape(self) -> bool:
        """คืน True ถ้าจัดการ Esc เองแล้ว"""
        return False


# =============================================================== scroll frame
class ScrollFrame(tb.Frame):
    """กรอบเลื่อนแนวตั้ง (Canvas + Frame) รองรับลูกล้อเมาส์"""

    def __init__(self, master: tk.Misc, **kw: Any) -> None:
        super().__init__(master, **kw)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        self.vsb = tb.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tb.Frame(self.canvas)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vsb.pack(side="right", fill="y")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        try:
            bg = tb.Style().lookup("TFrame", "background")
            self.canvas.configure(background=bg)
        except Exception:
            pass
        self.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>", self._wheel))
        self.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

    def _wheel(self, event: tk.Event) -> None:
        if self.inner.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def scroll_top(self) -> None:
        self.canvas.yview_moveto(0)

    def see(self, widget: tk.Misc) -> None:
        """เลื่อนให้เห็น widget (ใช้ตอนกด Tab ไปที่การ์ด)"""
        self.update_idletasks()
        total = max(1, self.inner.winfo_height())
        y = widget.winfo_y() + (widget.master.winfo_y() if widget.master is not self.inner else 0)
        top = self.canvas.canvasy(0)
        bottom = top + self.canvas.winfo_height()
        h = widget.winfo_height()
        if y < top:
            self.canvas.yview_moveto(y / total)
        elif y + h > bottom:
            self.canvas.yview_moveto((y + h - self.canvas.winfo_height()) / total)


def make_tree(master: tk.Misc, columns: list[tuple[str, str, int, str]], height: int = 10,
              selectmode: str = "browse") -> tuple[tb.Treeview, tb.Frame]:
    """สร้าง Treeview + scrollbar: columns = [(id, หัวตาราง, ความกว้าง, anchor)]"""
    frame = tb.Frame(master)
    tree = tb.Treeview(frame, columns=[c[0] for c in columns], show="headings", height=height,
                       selectmode=selectmode)  # type: ignore[arg-type]
    for cid, heading, width, anchor in columns:
        tree.heading(cid, text=heading, anchor=anchor)  # type: ignore[arg-type]
        tree.column(cid, width=width, anchor=anchor, stretch=anchor == "w")  # type: ignore[arg-type]
    vsb = tb.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=vsb.set)
    tree.pack(side="left", fill="both", expand=True)
    vsb.pack(side="right", fill="y")
    tree.tag_configure("muted", foreground=C.COLOR_MUTED)
    tree.tag_configure("low", foreground=C.COLOR_ERROR)
    tree.tag_configure("voided", foreground=C.COLOR_MUTED)
    return tree, frame


def fill_tree(tree: tb.Treeview, rows: list[tuple[str, tuple[Any, ...], tuple[str, ...]]]) -> None:
    """rows = [(iid, values, tags)]"""
    tree.delete(*tree.get_children())
    for iid, values, tags in rows:
        tree.insert("", "end", iid=iid, values=values, tags=tags)
