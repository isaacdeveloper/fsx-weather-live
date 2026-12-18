"""Floating window of the flight instructor: phase, checklist, what the instructor says and a chat box.

Runs on the Tk thread of the wind window (see overlay.py). Drag it by its title bar, "—" collapses it,
"✕" hides it (the checkbox in the web UI shows it again). Click an item the instructor cannot see
(no tick mark of its own) to mark it done. FSX must run in windowed mode.
"""
import json
import os

from .i18n import t

W, H, BAR = 400, 560, 26
BG, BAR_BG, FG, DIM = "#111820", "#1b2733", "#e8eef4", "#8a9aaa"
OK, TODO, WARN, YOU, ERR = "#4cd07d", "#e8eef4", "#ffc857", "#7fb8ff", "#ff6b5b"
KIND_COLOR = {"phase": FG, "call": WARN, "warn": ERR, "you": YOU, "coach": OK, "error": ERR}


class CoachWindow:
    def __init__(self, app):
        self.app = app
        self.path = os.path.join(app.base_dir, "coachwin.json")
        self.x, self.y = 700, 40
        self.minimized = False
        self.win = None
        self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.x, self.y, self.minimized = int(d["x"]), int(d["y"]), bool(d["minimized"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"x": self.x, "y": self.y, "minimized": self.minimized}, f)
        except OSError as e:
            self.app.log("coachwin.json: %s" % e)

    # ---------- Tk thread only ----------
    def attach(self, root):
        import tkinter as tk
        self.tk = tk
        win = tk.Toplevel(root)
        win.title("FSX Weather Live - instructor")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", max(0.85, float(self.app.cfg.get("overlay_alpha", 0.85))))
        except Exception:
            pass
        self.win = win
        self._keep_on_screen()

        bar = tk.Frame(win, bg=BAR_BG, height=BAR)
        bar.pack(fill="x")
        self.title = tk.Label(bar, bg=BAR_BG, fg=DIM, font=("Segoe UI", 9, "bold"), anchor="w")
        self.title.pack(side="left", padx=8)
        for text, fn in (("✕", self._close), ("—", self._minimize)):
            b = tk.Label(bar, text=text, bg=BAR_BG, fg=FG, font=("Segoe UI", 10), width=3, cursor="hand2")
            b.pack(side="right")
            b.bind("<Button-1>", lambda e, f=fn: f())
        self.voice = tk.Label(bar, bg=BAR_BG, font=("Segoe UI", 9), cursor="hand2", padx=6)
        self.voice.pack(side="right")
        self.voice.bind("<Button-1>", lambda e: self._toggle_voice())
        for w in (bar, self.title):
            w.bind("<ButtonPress-1>", self._press)
            w.bind("<B1-Motion>", self._motion)
            w.bind("<ButtonRelease-1>", lambda e: self._save())

        self.body = tk.Frame(win, bg=BG)
        self.phase = tk.Label(self.body, bg=BG, fg=OK, font=("Segoe UI", 12, "bold"), anchor="w")
        self.phase.pack(fill="x", padx=8, pady=(6, 0))
        self.sub = tk.Label(self.body, bg=BG, fg=DIM, font=("Segoe UI", 8), anchor="w")
        self.sub.pack(fill="x", padx=8)
        self.list = tk.Text(self.body, bg=BG, fg=FG, height=10, wrap="word", bd=0, highlightthickness=0,
                            font=("Segoe UI", 9), cursor="arrow", state="disabled", spacing1=2)
        self.list.pack(fill="x", padx=8, pady=4)
        self.list.tag_config("ok", foreground=OK)
        self.list.tag_config("todo", foreground=TODO)
        self.list.tag_config("manual", foreground=DIM)
        self.list.bind("<Button-1>", self._click_item)
        self.feed = tk.Text(self.body, bg="#0c1218", fg=FG, height=14, wrap="word", bd=0, highlightthickness=0,
                            font=("Segoe UI", 9), state="disabled", spacing1=3, padx=6, pady=4)
        self.feed.pack(fill="both", expand=True, padx=8)
        for kind, col in KIND_COLOR.items():
            self.feed.tag_config(kind, foreground=col)
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", padx=8, pady=6)
        self.entry = tk.Entry(row, bg="#1b2733", fg=FG, insertbackground=FG, bd=0, relief="flat",
                              font=("Segoe UI", 10))
        self.entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.entry.bind("<Button-1>", lambda e: self.entry.focus_force())   # a borderless window gets no focus by itself
        self.entry.bind("<Return>", lambda e: self._send())
        self.shot = tk.Label(row, text="📷", bg="#1b2733", fg=DIM, font=("Segoe UI", 11), padx=6, cursor="hand2")
        self.shot.pack(side="right", padx=(6, 0))
        self.shot.bind("<Button-1>", lambda e: self._toggle_shot())
        self.attach_shot = False
        self.send = tk.Label(row, bg="#2c3a48", fg=FG, font=("Segoe UI", 9), padx=10, pady=4, cursor="hand2")
        self.send.pack(side="right", padx=(6, 0))
        self.send.bind("<Button-1>", lambda e: self._send())

        self._shown = True
        self._last_msg = 0
        self._drawn = None
        self._items = []
        self._grab = (0, 0)
        self._layout()
        self._tick()

    def _keep_on_screen(self):
        try:
            import ctypes
            m = ctypes.windll.user32.GetSystemMetrics
            left, top, width, height = m(76), m(77), m(78), m(79)
        except (AttributeError, OSError):
            left, top = 0, 0
            width, height = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        self.x = max(left - W + 80, min(self.x, left + width - 80))
        self.y = max(top, min(self.y, top + height - BAR))

    def _layout(self):
        if self.minimized:
            self.body.pack_forget()
        else:
            self.body.pack(fill="both", expand=True)
        self.win.geometry("%dx%d+%d+%d" % (W, BAR if self.minimized else H, self.x, self.y))

    def _press(self, e):
        self._grab = (e.x_root - self.x, e.y_root - self.y)

    def _motion(self, e):
        self.x, self.y = e.x_root - self._grab[0], e.y_root - self._grab[1]
        self.win.geometry("+%d+%d" % (self.x, self.y))

    def _close(self):
        self.app.coach.visible = False

    def _minimize(self):
        self.minimized = not self.minimized
        self._layout()
        self._save()

    def _toggle_voice(self):
        self.app.coach.set_voice(not self.app.coach.speaker.enabled)

    def _toggle_shot(self):
        self.attach_shot = not self.attach_shot
        self.shot.config(fg=OK if self.attach_shot else DIM, bg="#2c3a48" if self.attach_shot else "#1b2733")

    def _send(self):
        text = self.entry.get().strip()
        if text:
            self.entry.delete(0, "end")
            self.app.coach.ask(text, with_screen=self.attach_shot)
            if self.attach_shot:
                self._toggle_shot()

    def _click_item(self, e):
        line = int(self.list.index("@%d,%d" % (e.x, e.y)).split(".")[0]) - 1
        if 0 <= line < len(self._items):
            self.app.coach.toggle(self._items[line]["id"])
            self._drawn = None
        return "break"

    def _tick(self):
        try:
            coach = self.app.coach
            if coach.visible != self._shown:
                self._shown = coach.visible
                self.win.deiconify() if self._shown else self.win.withdraw()
            if self._shown:
                self.win.attributes("-topmost", True)
                self._draw(coach)
        except Exception as e:
            self.app.log(t("ov_fail", err=e))
        self.win.after(300, self._tick)

    def _draw(self, coach):
        v = coach.view()
        key = (v["phase"], v["aircraft"], v["voice"], coach.busy, tuple((i["id"], i["ok"], i["text"]) for i in v["items"]))
        if key != self._drawn:
            self._drawn = key
            self.title.config(text=t("co_title"))
            self.voice.config(text="🔊 " + t("co_voice") if v["voice"] else "🔇 " + t("co_voice"),
                              fg=OK if v["voice"] else DIM)
            self.send.config(text=t("co_busy") if coach.busy else t("co_send"))
            self.phase.config(text=t("co_phase_" + v["phase"]) if v["phase"] else t("co_wait"))
            self.sub.config(text=" · ".join(x for x in (v["aircraft"], v["profile"]) if x))
            self._items = v["items"]
            self.list.config(state="normal")
            self.list.delete("1.0", "end")
            for n, i in enumerate(v["items"]):
                mark = "✔" if i["ok"] else "○" if i["manual"] else "☐"
                self.list.insert("end", "%s  %s%s" % (mark, i["text"], "\n" if n < len(v["items"]) - 1 else ""),
                                 "ok" if i["ok"] else "todo")
            self.list.config(state="disabled", height=min(10, max(3, sum(1 + len(i["text"]) // 52 for i in v["items"]))))
        if v["last"] != self._last_msg:
            new = coach.messages_after(self._last_msg)
            self._last_msg = v["last"]
            self.feed.config(state="normal")
            for m in new:
                prefix = {"you": "› ", "coach": "", "error": "⚠ "}.get(m["kind"], "")
                self.feed.insert("end", prefix + m["text"] + "\n", m["kind"])
            self.feed.config(state="disabled")
            self.feed.see("end")
