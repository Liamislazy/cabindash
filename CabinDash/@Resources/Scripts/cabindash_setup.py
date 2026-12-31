#!/usr/bin/env python3
"""Dark-themed Tkinter Setup & Settings Wizard for CabinDash."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import filedialog, messagebox

SCRIPT_DIR = Path(__file__).resolve().parent
RESOURCES_DIR = SCRIPT_DIR.parent
CONFIG_PATH = RESOURCES_DIR / "config.json"
EXT_DIR = RESOURCES_DIR / "ColabExtension"
SERVICE_SCRIPT = SCRIPT_DIR / "cabindash_service.py"
STARTUP_VBS = (
    Path(os.environ.get("APPDATA", ""))
    / "Microsoft"
    / "Windows"
    / "Start Menu"
    / "Programs"
    / "Startup"
    / "CabinDashService.vbs"
)

BG = "#121A21"
CARD = "#1A252F"
BORDER = "#2B3B4A"
INPUT_BG = "#0F161C"
FG = "#F1F5F9"
MUTED = "#94A6B4"
ACCENT = "#FA7E00"
ACCENT_HOVER = "#FF9426"
OK_COLOR = "#4ADE80"
ERR_COLOR = "#F87171"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def load_config() -> dict:
    defaults = {
        "github_username": "",
        "github_token": "",
        "kaggle_username": "",
        "kaggle_key": "",
        "refresh_github_sec": 180,
        "refresh_kaggle_sec": 45,
        "notify_kaggle": True,
        "notify_colab": True,
        "toggle_hotkey": "Ctrl+Alt+H",
        "port": 47831,
    }
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                defaults.update(loaded)
        except Exception:
            pass
    return defaults


def get_pythonw() -> str:
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return str(pyw if pyw.exists() else exe)


def ensure_service_running() -> None:
    try:
        subprocess.Popen(
            [get_pythonw(), str(SERVICE_SCRIPT)],
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def api_call(port: int, path: str, method: str = "GET", payload: dict | None = None, timeout: int = 8) -> dict:
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


class SetupApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        self.port = int(self.cfg.get("port", 47831))

        self.title("CabinDash — Setup & Accounts")
        self.geometry("580x760")
        self.minsize(540, 680)
        self.configure(bg=BG)

        self.show_gh_tok = tk.BooleanVar(value=False)
        self.show_kg_key = tk.BooleanVar(value=False)
        self.notify_kg = tk.BooleanVar(value=bool(self.cfg.get("notify_kaggle", True)))
        self.notify_co = tk.BooleanVar(value=bool(self.cfg.get("notify_colab", True)))
        self.autostart = tk.BooleanVar(value=STARTUP_VBS.exists())
        self.toggle_hotkey = tk.StringVar(value=str(self.cfg.get("toggle_hotkey", "Ctrl+Alt+H") or "Ctrl+Alt+H"))

        self._build_ui()
        self._poll_health()

    def _section_card(self, parent: tk.Widget, title: str) -> tk.Frame:
        outer = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        outer.pack(fill="x", padx=18, pady=7)
        hdr = tk.Label(
            outer,
            text=title,
            bg=CARD,
            fg=ACCENT,
            font=("Segoe UI Semibold", 9),
            anchor="w",
        )
        hdr.pack(fill="x", padx=14, pady=(10, 6))
        body = tk.Frame(outer, bg=CARD)
        body.pack(fill="x", padx=14, pady=(0, 12))
        return body

    def _entry(self, parent: tk.Widget, initial: str = "", show: str = "") -> tk.Entry:
        ent = tk.Entry(
            parent,
            bg=INPUT_BG,
            fg=FG,
            insertbackground=FG,
            relief="flat",
            highlightbackground=BORDER,
            highlightthickness=1,
            highlightcolor=ACCENT,
            font=("Segoe UI", 10),
            show=show,
        )
        ent.insert(0, initial)
        return ent

    def _btn(self, parent: tk.Widget, text: str, cmd, primary: bool = False) -> tk.Button:
        bg_c = ACCENT if primary else "#243341"
        fg_c = "#0F161C" if primary else FG
        act_c = ACCENT_HOVER if primary else "#314456"
        return tk.Button(
            parent,
            text=text,
            command=cmd,
            bg=bg_c,
            fg=fg_c,
            activebackground=act_c,
            activeforeground=fg_c,
            relief="flat",
            bd=0,
            padx=12,
            pady=5,
            cursor="hand2",
            font=("Segoe UI Semibold" if primary else "Segoe UI", 9),
        )

    def _build_ui(self) -> None:
        # Header
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=18, pady=(14, 4))
        tk.Label(top, text="CABINDASH", bg=BG, fg=FG, font=("Segoe UI Bold", 15)).pack(side="left")
        self.health_lbl = tk.Label(top, text="● Checking service…", bg=BG, fg=MUTED, font=("Segoe UI", 9))
        self.health_lbl.pack(side="right", pady=4)

        tk.Label(
            self,
            text="Configure GitHub, Kaggle API, and the Google Colab live Chrome extension.",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 6))

        # GitHub card
        gh = self._section_card(self, "GITHUB TRACKER")
        tk.Label(gh, text="Username", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w", pady=3)
        self.gh_user = self._entry(gh, str(self.cfg.get("github_username", "")))
        self.gh_user.grid(row=0, column=1, sticky="ew", padx=(10, 0), pady=3, ipady=4)

        tk.Label(gh, text="Optional PAT", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).grid(row=1, column=0, sticky="w", pady=3)
        tok_row = tk.Frame(gh, bg=CARD)
        tok_row.grid(row=1, column=1, sticky="ew", padx=(10, 0), pady=3)
        self.gh_tok = self._entry(tok_row, str(self.cfg.get("github_token", "")), show="•")
        self.gh_tok.pack(side="left", fill="x", expand=True, ipady=4)
        tk.Checkbutton(
            tok_row,
            text="Show",
            variable=self.show_gh_tok,
            command=lambda: self.gh_tok.config(show="" if self.show_gh_tok.get() else "•"),
            bg=CARD,
            fg=MUTED,
            selectcolor=INPUT_BG,
            activebackground=CARD,
            activeforeground=FG,
            font=("Segoe UI", 8),
        ).pack(side="left", padx=(6, 0))

        gh_act = tk.Frame(gh, bg=CARD)
        gh_act.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self._btn(gh_act, "Test GitHub", self._test_github).pack(side="left")
        self.gh_status = tk.Label(gh_act, text="Public data works without a token.", bg=CARD, fg=MUTED, font=("Segoe UI", 8))
        self.gh_status.pack(side="left", padx=10)
        gh.columnconfigure(1, weight=1)

        # Kaggle card
        kg = self._section_card(self, "KAGGLE NOTEBOOKS & ACTIVITY")
        tk.Label(kg, text="Username", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w", pady=3)
        self.kg_user = self._entry(kg, str(self.cfg.get("kaggle_username", "")))
        self.kg_user.grid(row=0, column=1, sticky="ew", padx=(10, 0), pady=3, ipady=4)

        tk.Label(kg, text="API Key / KGAT_", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).grid(row=1, column=0, sticky="w", pady=3)
        k_row = tk.Frame(kg, bg=CARD)
        k_row.grid(row=1, column=1, sticky="ew", padx=(10, 0), pady=3)
        self.kg_key = self._entry(k_row, str(self.cfg.get("kaggle_key", "")), show="•")
        self.kg_key.pack(side="left", fill="x", expand=True, ipady=4)
        tk.Checkbutton(
            k_row,
            text="Show",
            variable=self.show_kg_key,
            command=lambda: self.kg_key.config(show="" if self.show_kg_key.get() else "•"),
            bg=CARD,
            fg=MUTED,
            selectcolor=INPUT_BG,
            activebackground=CARD,
            activeforeground=FG,
            font=("Segoe UI", 8),
        ).pack(side="left", padx=(6, 0))

        kg_act = tk.Frame(kg, bg=CARD)
        kg_act.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self._btn(kg_act, "Import kaggle.json…", self._import_kaggle_json).pack(side="left")
        self._btn(kg_act, "Test Kaggle", self._test_kaggle).pack(side="left", padx=(8, 0))
        self.kg_status = tk.Label(kg_act, text="Get key from kaggle.com/settings → API", bg=CARD, fg=MUTED, font=("Segoe UI", 8))
        self.kg_status.pack(side="left", padx=10)
        kg.columnconfigure(1, weight=1)

        # Colab Extension card
        co = self._section_card(self, "GOOGLE COLAB LIVE TRACKER (CHROME EXTENSION)")
        self.co_bridge_lbl = tk.Label(co, text="Bridge: checking…", bg=CARD, fg=MUTED, font=("Segoe UI Semibold", 9), anchor="w")
        self.co_bridge_lbl.pack(fill="x", pady=(0, 6))

        steps_txt = (
            "1. Open Chrome and navigate to  chrome://extensions\n"
            "2. Toggle on  Developer mode  (top-right corner)\n"
            "3. Click  Load unpacked  and select:\n"
            f"   {EXT_DIR}"
        )
        tk.Label(co, text=steps_txt, bg=CARD, fg=FG, font=("Segoe UI", 9), justify="left", anchor="w").pack(fill="x", pady=(0, 8))

        co_btns = tk.Frame(co, bg=CARD)
        co_btns.pack(fill="x")
        self._btn(co_btns, "Copy Extension Path", self._copy_ext_path).pack(side="left")
        self._btn(co_btns, "Open Folder", self._open_ext_folder).pack(side="left", padx=8)
        self._btn(co_btns, "Test Notification (6s)", self._test_colab_sim).pack(side="left")

        # Notifications & Startup card
        prefs = self._section_card(self, "NOTIFICATIONS, INTERVALS & STARTUP")
        tk.Checkbutton(
            prefs,
            text="Windows toast when a Kaggle notebook finishes or errors",
            variable=self.notify_kg,
            bg=CARD,
            fg=FG,
            selectcolor=INPUT_BG,
            activebackground=CARD,
            activeforeground=FG,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=2)
        tk.Checkbutton(
            prefs,
            text="Windows toast when a Colab notebook finishes or errors",
            variable=self.notify_co,
            bg=CARD,
            fg=FG,
            selectcolor=INPUT_BG,
            activebackground=CARD,
            activeforeground=FG,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=2)
        tk.Checkbutton(
            prefs,
            text="Auto-start CabinDash background service with Windows",
            variable=self.autostart,
            bg=CARD,
            fg=FG,
            selectcolor=INPUT_BG,
            activebackground=CARD,
            activeforeground=FG,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(2, 8))

        int_row = tk.Frame(prefs, bg=CARD)
        int_row.pack(fill="x")
        tk.Label(int_row, text="GitHub refresh (s):", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(side="left")
        self.gh_int = self._entry(int_row, str(self.cfg.get("refresh_github_sec", 180)))
        self.gh_int.config(width=6)
        self.gh_int.pack(side="left", padx=(6, 18), ipady=2)
        tk.Label(int_row, text="Kaggle refresh (s):", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(side="left")
        self.kg_int = self._entry(int_row, str(self.cfg.get("refresh_kaggle_sec", 45)))
        self.kg_int.config(width=6)
        self.kg_int.pack(side="left", padx=6, ipady=2)

        hk_row = tk.Frame(prefs, bg=CARD)
        hk_row.pack(fill="x", pady=(6, 0))
        tk.Label(hk_row, text="Hide/Show Shortcut:", bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(side="left")
        hk_choices = ["Ctrl+Alt+H", "Ctrl+Alt+D", "Ctrl+Shift+H", "Alt+Shift+H", "Ctrl+Alt+S", "Disabled"]
        if self.toggle_hotkey.get() not in hk_choices:
            hk_choices.insert(0, self.toggle_hotkey.get())
        hk_menu = tk.OptionMenu(hk_row, self.toggle_hotkey, *hk_choices)
        hk_menu.config(
            bg=INPUT_BG,
            fg=FG,
            activebackground="#243341",
            activeforeground=FG,
            highlightthickness=1,
            highlightbackground=BORDER,
            bd=0,
            font=("Segoe UI", 9),
        )
        hk_menu["menu"].config(bg=INPUT_BG, fg=FG, activebackground=ACCENT, activeforeground="#0F161C")
        hk_menu.pack(side="left", padx=10)

        # Footer
        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", padx=18, pady=(12, 16))
        self.banner = tk.Label(foot, text="", bg=BG, fg=OK_COLOR, font=("Segoe UI Semibold", 9), anchor="w")
        self.banner.pack(side="left", fill="x", expand=True)
        self._btn(foot, "Close", self.destroy).pack(side="right", padx=(8, 0))
        self._btn(foot, "Save & Apply", self._save_apply, primary=True).pack(side="right")

    def _poll_health(self) -> None:
        def worker() -> None:
            try:
                h = api_call(self.port, "/api/health", timeout=2)
                self.after(0, lambda: self._update_health_ui(h))
            except Exception:
                self.after(0, lambda: self._update_health_ui(None))

        threading.Thread(target=worker, daemon=True).start()
        self.after(4000, self._poll_health)

    def _update_health_ui(self, h: dict | None) -> None:
        if not h:
            self.health_lbl.config(text="● Service offline (Save starts it)", fg=ERR_COLOR)
            self.co_bridge_lbl.config(text="Bridge: waiting for CabinDash service", fg=MUTED)
            return
        self.health_lbl.config(text=f"● Service online (port {self.port})", fg=OK_COLOR)
        if h.get("colab_connected"):
            tabs = h.get("colab_tabs", 0)
            self.co_bridge_lbl.config(text=f"Bridge: Connected · {tabs} Colab tab(s) open", fg=OK_COLOR)
        else:
            self.co_bridge_lbl.config(text="Bridge: Ready · Load the Chrome extension below to connect", fg=ACCENT)

    def _test_github(self) -> None:
        user = self.gh_user.get().strip()
        tok = self.gh_tok.get().strip()
        self.gh_status.config(text="Testing…", fg=MUTED)

        def worker() -> None:
            try:
                ensure_service_running()
                res = api_call(self.port, "/api/test-github", "POST", {"username": user, "token": tok}, timeout=15)
                if res.get("ok"):
                    msg = f"OK: @{res['user']} · {res['total_year']} contribs/yr · {res['streak']}d streak"
                    self.after(0, lambda: self.gh_status.config(text=msg, fg=OK_COLOR))
                else:
                    err = res.get("error", "Failed")
                    self.after(0, lambda: self.gh_status.config(text=f"Error: {err}", fg=ERR_COLOR))
            except Exception as exc:
                self.after(0, lambda e=exc: self.gh_status.config(text=f"Error: {e}", fg=ERR_COLOR))

        threading.Thread(target=worker, daemon=True).start()

    def _import_kaggle_json(self) -> None:
        path = filedialog.askopenfilename(
            title="Select kaggle.json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            u = str(data.get("username", "")).strip()
            k = str(data.get("key", "")).strip()
            if u:
                self.kg_user.delete(0, tk.END)
                self.kg_user.insert(0, u)
            if k:
                self.kg_key.delete(0, tk.END)
                self.kg_key.insert(0, k)
            if messagebox.askyesno("Copy kaggle.json", "Also copy this file to ~/.kaggle/kaggle.json for the Kaggle CLI?"):
                dst = Path.home() / ".kaggle" / "kaggle.json"
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(json.dumps({"username": u, "key": k}), encoding="utf-8")
            self.kg_status.config(text="Imported! Click Test Kaggle or Save & Apply.", fg=OK_COLOR)
        except Exception as exc:
            messagebox.showerror("Import failed", str(exc))

    def _test_kaggle(self) -> None:
        user = self.kg_user.get().strip()
        key = self.kg_key.get().strip()
        self.kg_status.config(text="Testing…", fg=MUTED)

        def worker() -> None:
            try:
                ensure_service_running()
                res = api_call(self.port, "/api/test-kaggle", "POST", {"username": user, "key": key}, timeout=15)
                if res.get("ok"):
                    msg = f"OK: {res.get('summary', 'connected')}"
                    self.after(0, lambda: self.kg_status.config(text=msg, fg=OK_COLOR))
                else:
                    err = res.get("error", "Auth failed")
                    self.after(0, lambda: self.kg_status.config(text=f"Error: {err}", fg=ERR_COLOR))
            except Exception as exc:
                self.after(0, lambda e=exc: self.kg_status.config(text=f"Error: {e}", fg=ERR_COLOR))

        threading.Thread(target=worker, daemon=True).start()

    def _copy_ext_path(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(str(EXT_DIR))
        self.banner.config(text="Copied ColabExtension path to clipboard.", fg=OK_COLOR)

    def _open_ext_folder(self) -> None:
        try:
            os.startfile(str(EXT_DIR))
        except Exception as exc:
            messagebox.showerror("Error", str(exc))

    def _test_colab_sim(self) -> None:
        def worker() -> None:
            try:
                ensure_service_running()
                api_call(self.port, "/api/colab/simulate", "POST", {}, timeout=5)
                self.after(0, lambda: self.banner.config(text="Demo Colab run started — finishes in 6s!", fg=ACCENT))
            except Exception as exc:
                self.after(0, lambda e=exc: self.banner.config(text=f"Error: {e}", fg=ERR_COLOR))

        threading.Thread(target=worker, daemon=True).start()

    def _update_autostart(self, enable: bool) -> None:
        if enable:
            pyw = get_pythonw()
            vbs = (
                'Set WshShell = CreateObject("WScript.Shell")\n'
                f'WshShell.Run """{pyw}"" ""{SERVICE_SCRIPT}""", 0, False\n'
            )
            STARTUP_VBS.parent.mkdir(parents=True, exist_ok=True)
            STARTUP_VBS.write_text(vbs, encoding="utf-8")
        else:
            if STARTUP_VBS.exists():
                STARTUP_VBS.unlink()

    def _save_apply(self) -> None:
        try:
            gh_sec = max(30, int(self.gh_int.get().strip() or 180))
            kg_sec = max(20, int(self.kg_int.get().strip() or 45))
        except ValueError:
            messagebox.showerror("Invalid interval", "Refresh intervals must be whole numbers (seconds).")
            return

        new_cfg = {
            "github_username": self.gh_user.get().strip(),
            "github_token": self.gh_tok.get().strip(),
            "kaggle_username": self.kg_user.get().strip(),
            "kaggle_key": self.kg_key.get().strip(),
            "refresh_github_sec": gh_sec,
            "refresh_kaggle_sec": kg_sec,
            "notify_kaggle": bool(self.notify_kg.get()),
            "notify_colab": bool(self.notify_co.get()),
            "toggle_hotkey": self.toggle_hotkey.get().strip() or "Disabled",
            "port": self.port,
        }
        CONFIG_PATH.write_text(json.dumps(new_cfg, indent=2) + "\n", encoding="utf-8")
        try:
            self._update_autostart(self.autostart.get())
        except Exception as exc:
            self.banner.config(text=f"Saved config (startup shortcut warning: {exc})", fg=ACCENT)

        ensure_service_running()

        def notify_service() -> None:
            import time

            for _ in range(5):
                try:
                    api_call(self.port, "/api/reload", "POST", {}, timeout=3)
                    self.after(0, lambda: self.banner.config(text="Saved & applied! Refreshing widgets now.", fg=OK_COLOR))
                    return
                except Exception:
                    time.sleep(0.5)
            self.after(0, lambda: self.banner.config(text="Saved config.json. Service starting in background.", fg=ACCENT))

        threading.Thread(target=notify_service, daemon=True).start()


if __name__ == "__main__":
    app = SetupApp()
    app.mainloop()
