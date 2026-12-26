"""Speed Reader: shows an article one word at a time, always in the same place."""
import hashlib
import json
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, font as tkfont, ttk

import extract
import pacing

COUNT_MS = 600                                    # each step of the 3-2-1
MIN_SIZE, MAX_SIZE = 10, 150
BG, PANEL, FIELD = "#15181d", "#20252c", "#0f1115"
INK, DIM, ACCENT = "#f2f0ea", "#98a1ad", "#ff6b57"
HINT = ("%sPaste a link above, press Open file\u2026, or paste your text here.\n"
        "Then press Play. Double-click any word in this box to start from it.")
DROP_HINT = "Drag a PDF, Word or text file from its folder and drop it anywhere on this window.\n"


DEFAULTS = {"wpm": 300, "font": "Arial", "size": 20, "colour": "#ffffff",
            "pauses": True, "focus": True, "gentle": True}
REMEMBERED = 300                                  # articles whose place is kept


def settings_path(name="settings.json"):
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "SpeedReader", name)


def read_json(name):
    try:
        with open(settings_path(name), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_json(name, data):
    path = settings_path(name)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


class App:
    def __init__(self, root):
        self.root = root
        self.words, self.beats_left, self.pos = [], [], 0
        self.playing, self.timer, self.deadline = False, None, 0.0
        self.countdown, self.shown = 0, 0         # gentle start: 3-2-1, then words so far
        self.key = None                           # names this article in places.json
        self.places = read_json("places.json")
        self.dropping = False                     # a file is being held over the window
        self.dirty = False
        self.load_id, self.results = 0, queue.Queue()
        self.title = ""
        saved = self.read_settings()
        self.wpm = tk.IntVar(value=saved["wpm"])
        self.size = tk.StringVar(value=str(saved["size"]))
        self.family = tk.StringVar(value=saved["font"])
        self.colour = saved["colour"]
        self.pauses = tk.BooleanVar(value=saved["pauses"])
        self.focus = tk.BooleanVar(value=saved["focus"])
        self.gentle = tk.BooleanVar(value=saved["gentle"])
        self.source = tk.StringVar()

        root.title("Speed Reader")
        root.configure(bg=BG)
        self.unit = root.winfo_fpixels("1i") / 96.0
        width = min(self.px(1000), int(root.winfo_screenwidth() * 0.9))
        height = min(self.px(760), int(root.winfo_screenheight() * 0.85))
        root.geometry("%dx%d" % (width, height))
        root.minsize(min(self.px(860), width), min(self.px(520), height))
        self.word_font = tkfont.Font(family=self.family.get(), size=saved["size"])
        self.style()

        root.rowconfigure(0, weight=1, uniform="half")
        root.rowconfigure(1, weight=1, uniform="half")
        root.columnconfigure(0, weight=1)
        self.build_reader()
        self.build_source()
        root.protocol("WM_DELETE_WINDOW", self.close)
        problem = self.enable_drop()
        self.set_status(problem or "Ready.", bool(problem))
        self.draw()
        self.entry.focus_set()

    def px(self, n):
        return int(n * self.unit)

    # ---- layout ---------------------------------------------------------
    def style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure(".", background=PANEL, foreground=INK, font=("Segoe UI", 10),
                    bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL)
        s.configure("TButton", background="#323a45", padding=(self.px(12), self.px(6)),
                    focuscolor=DIM)
        s.map("TButton", background=[("disabled", PANEL), ("active", "#414b58")],
              foreground=[("disabled", "#5d6671")])
        s.configure("Play.TButton", background=ACCENT, foreground="#1b0d0a",
                    font=("Segoe UI", 10, "bold"), focuscolor="#1b0d0a")
        s.map("Play.TButton", background=[("active", "#ff8776")])
        s.configure("TCheckbutton", indicatorbackground=FIELD, indicatorforeground=ACCENT)
        s.map("TCheckbutton", background=[("active", PANEL)],
              indicatorbackground=[("selected", FIELD)])
        for kind in ("TCombobox", "TSpinbox"):
            s.configure(kind, fieldbackground=FIELD, background="#323a45", arrowcolor=INK,
                        insertcolor=INK, padding=self.px(4))
            s.map(kind, fieldbackground=[("readonly", FIELD)], foreground=[("readonly", INK)],
                  selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", INK)])
        for option, colour in (("background", FIELD), ("foreground", INK),
                               ("selectBackground", "#3d4b5e"), ("selectForeground", INK)):
            self.root.option_add("*TCombobox*Listbox." + option, colour)
        s.configure("TEntry", fieldbackground=FIELD, insertcolor=INK, padding=self.px(6))
        s.configure("Dim.TLabel", foreground=DIM)
        s.configure("Error.TLabel", foreground="#ff9a8a")
        s.configure("Vertical.TScrollbar", troughcolor=FIELD, background="#323a45", arrowcolor=DIM,
                    gripcount=0)
        s.map("Vertical.TScrollbar", background=[("disabled", FIELD)],
              arrowcolor=[("disabled", FIELD)])

    def build_reader(self):
        top = tk.Frame(self.root, bg=BG)
        top.grid(row=0, column=0, sticky="nsew")
        top.rowconfigure(0, weight=1)
        top.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(top, bg=BG, highlightthickness=0, takefocus=True)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda e: self.draw())
        self.canvas.bind("<Button-1>", lambda e: self.toggle())
        for key, action in (("<space>", self.toggle), ("<Left>", self.back_sentence),
                            ("<Right>", self.next_sentence),
                            ("<Up>", lambda: self.change_speed(10)),
                            ("<Down>", lambda: self.change_speed(-10)),
                            ("<Home>", self.restart)):
            self.canvas.bind(key, lambda e, a=action: (a(), "break")[1])
        self.root.bind("<Escape>", lambda e: self.pause())

        self.bar = tk.Canvas(top, bg=FIELD, height=self.px(10), highlightthickness=0,
                             cursor="hand2")
        self.bar.grid(row=1, column=0, sticky="ew")
        self.bar.bind("<Button-1>", self.seek)
        self.bar.bind("<B1-Motion>", self.seek)

        self.progress = tk.Label(top, bg=BG, fg=DIM, font=("Segoe UI", 9), anchor="e",
                                 padx=self.px(12))
        self.progress.grid(row=2, column=0, sticky="ew")
        # Shown over the lower part of the reading window while paused.
        self.context = tk.Text(top, wrap="word", bg=PANEL, fg=DIM, relief="flat", bd=0,
                               font=("Segoe UI", 11), padx=self.px(14), pady=self.px(6),
                               highlightthickness=0, cursor="arrow", takefocus=False)
        self.context.tag_configure("now", foreground="#1b0d0a", background=ACCENT)
        self.context.bind("<Button-1>", lambda e: (self.toggle(), "break")[1])

        row = ttk.Frame(top, padding=(self.px(12), self.px(8)))
        row.grid(row=4, column=0, sticky="ew")
        self.play_button = ttk.Button(row, text="Play", style="Play.TButton", width=7,
                                      command=self.toggle)
        self.play_button.pack(side="left")
        for label, action in (("Stop", self.stop), ("Restart", self.restart), ("\u25c0 Sentence", self.back_sentence),
                              ("Sentence \u25b6", self.next_sentence), ("New", self.new)):
            ttk.Button(row, text=label, width=max(5, len(label)), command=action).pack(side="left", padx=(self.px(6), 0))
        self.speed_label = ttk.Label(row, width=9, anchor="e", font=("Segoe UI", 11, "bold"))
        self.speed_label.pack(side="right")
        self.scale = tk.Scale(row, from_=pacing.MIN_WPM, to=pacing.MAX_WPM, resolution=10,
                              orient="horizontal", showvalue=False, bd=0, relief="flat",
                              sliderrelief="flat", bg=ACCENT, activebackground="#ff8776",
                              troughcolor=FIELD, highlightthickness=1, highlightcolor=DIM,
                              highlightbackground=PANEL, width=self.px(14),
                              sliderlength=self.px(22))
        self.scale.set(self.wpm.get())
        self.scale.configure(command=self.scale_moved)
        self.scale.pack(side="right", fill="x", expand=True, padx=(self.px(16), self.px(4)))

        row = ttk.Frame(top, padding=(self.px(12), 0, self.px(12), self.px(10)))
        row.grid(row=5, column=0, sticky="ew")
        ttk.Label(row, text="Words").pack(side="left")
        names = sorted({n for n in tkfont.families(self.root) if not n.startswith("@")},
                       key=str.lower)
        fonts = ttk.Combobox(row, textvariable=self.family, values=names, state="readonly",
                             width=16)
        fonts.pack(side="left", padx=self.px(6))
        fonts.bind("<<ComboboxSelected>>", self.font_chosen)
        sizes = ttk.Spinbox(row, textvariable=self.size, from_=MIN_SIZE, to=MAX_SIZE,
                            increment=2, width=4, command=self.draw)
        sizes.pack(side="left")
        sizes.bind("<Return>", self.size_typed)
        sizes.bind("<FocusOut>", self.size_typed)
        self.colour_button = tk.Button(row, text="Colour", command=self.pick_colour, bd=0,
                                       font=("Segoe UI", 10), padx=self.px(10), cursor="hand2")
        self.colour_button.pack(side="left", padx=self.px(6))
        self.show_colour()
        ttk.Checkbutton(row, text="Natural pauses", variable=self.pauses,
                        command=self.show_progress).pack(side="left", padx=(self.px(8), 0))
        ttk.Checkbutton(row, text="Focus letter", variable=self.focus,
                        command=self.draw).pack(side="left", padx=self.px(8))
        ttk.Checkbutton(row, text="Gentle start", variable=self.gentle).pack(side="left")

    def build_source(self):
        box = ttk.Frame(self.root, padding=self.px(12))
        box.grid(row=1, column=0, sticky="nsew")
        box.columnconfigure(1, weight=1)
        box.rowconfigure(1, weight=1)
        ttk.Label(box, text="Link or file").grid(row=0, column=0, padx=(0, self.px(8)))
        self.entry = ttk.Entry(box, textvariable=self.source, font=("Segoe UI", 11))
        self.entry.grid(row=0, column=1, sticky="ew")
        self.entry.bind("<Return>", lambda e: self.load())
        self.load_button = ttk.Button(box, text="Load", command=self.load)
        self.load_button.grid(row=0, column=2, padx=self.px(6))
        ttk.Button(box, text="Open file\u2026", command=self.browse).grid(row=0, column=3)

        frame = tk.Frame(box, bg=FIELD)
        frame.grid(row=1, column=0, columnspan=4, sticky="nsew", pady=self.px(8))
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.text = tk.Text(frame, wrap="word", undo=True, bg=FIELD, fg=INK, relief="flat",
                            insertbackground=INK, font=("Segoe UI", 11), padx=self.px(10),
                            pady=self.px(8), height=4, width=20, highlightthickness=0,
                            selectbackground="#3d4b5e", selectforeground=INK)
        self.text.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(frame, command=self.text.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=bar.set)
        self.text.tag_configure("now", background=ACCENT, foreground="#1b0d0a")
        self.text.bind("<<Modified>>", self.text_changed)
        for name in ("<<Undo>>", "<<Redo>>"):     # these don't always count as a change
            self.text.bind(name, lambda e: self.root.after_idle(self.undone))
        self.text.bind("<<Paste>>", self.replace_selection)
        self.text.bind("<Double-Button-1>", self.start_here)
        self.hint = tk.Label(frame, text=HINT % "", bg=FIELD, fg=DIM, font=("Segoe UI", 10),
                             justify="left")
        self.hint.bind("<Button-1>", lambda e: self.text.focus_set())
        self.hint.place(x=self.px(12), y=self.px(10))

        self.status = ttk.Label(box, style="Dim.TLabel")
        self.status.grid(row=2, column=0, columnspan=4, sticky="ew")
        box.bind("<Configure>", lambda e: self.status.configure(
            wraplength=max(200, e.width - self.px(24))))

    def enable_drop(self):
        """Let files be dropped anywhere. The app still works if this can't be set up."""
        try:
            import tkinterdnd2
            tkinterdnd2.TkinterDnD._require(self.root)
            events = (("<<DropEnter>>", self.drop_enter, ""), ("<<DropLeave>>", self.drop_leave, ""),
                      ("<<Drop:DND_Files>>", self.dropped, " %D"))
            commands = [(name, self.root.register(action) + data) for name, action, data in events]
            for widget in (self.root, self.canvas, self.context, self.text, self.hint, self.entry):
                self.root.tk.call("tkdnd::drop_target", "register", widget._w, ("DND_Files",))
                for name, command in commands:
                    self.root.tk.call("bind", widget._w, name, command)
        except Exception as error:
            return "Drag and drop is not available (%s). Use Open file instead." % error
        self.hint.configure(text=HINT % DROP_HINT)
        return ""

    def drop_enter(self):
        self.dropping = True
        self.draw()
        return "copy"

    def drop_leave(self):
        self.dropping = False
        self.draw()

    def dropped(self, data):
        self.dropping = False
        files = self.root.tk.splitlist(data)
        if files:
            self.source.set(files[0])
            self.root.after_idle(self.load, "Only the first file was opened."
                                 if len(files) > 1 else "")
        self.draw()
        return "copy"

    # ---- getting the text -----------------------------------------------
    def browse(self):
        path = filedialog.askopenfilename(parent=self.root, title="Open an article", filetypes=[
            ("Articles", " ".join("*" + e for e in extract.FILE_TYPES)), ("All files", "*.*")])
        if path:
            self.source.set(path)
            self.load()

    def load(self, note=""):
        source = self.source.get().strip()
        if not source:
            return self.set_status("Paste a link or choose a file first.", True)
        self.pause()
        self.load_id += 1
        self.load_button.state(["disabled"])
        self.set_status("Loading\u2026")
        threading.Thread(target=self.fetch, args=(self.load_id, source), daemon=True).start()
        self.root.after(80, self.check_loaded, self.load_id, source, note)

    def fetch(self, load_id, source):
        try:
            title, text = extract.load(source)
            self.results.put((load_id, title, text, None))
        except extract.LoadError as error:
            self.results.put((load_id, "", "", str(error)))
        except Exception as error:
            self.results.put((load_id, "", "", "Could not load that (%s: %s)." %
                              (type(error).__name__, error)))

    def check_loaded(self, load_id, source, note):
        if load_id != self.load_id:
            return
        try:
            done, title, text, error = self.results.get_nowait()
        except queue.Empty:
            self.root.after(80, self.check_loaded, load_id, source, note)
            return
        if done != load_id:                       # an older load that was replaced
            self.root.after(0, self.check_loaded, load_id, source, note)
            return
        self.load_button.state(["!disabled"])
        if error:
            return self.set_status(error, True)
        self.show_text(text, title, source)
        if note:
            self.set_status(note + " " + self.status.cget("text"))

    def show_text(self, text, title, source):
        self.remember_place()
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.edit_reset()
        self.text.see("1.0")
        self.title, self.pos = title, 0
        self.key = self.make_key(source)
        self.refresh_words()
        if not self.recall_place():
            self.set_status("Loaded: %s. Trim anything you don't want from the text above, "
                            "then press Play." % (title or "your text"))
        self.canvas.focus_set()
        self.draw()

    def cancel_load(self):
        self.load_id += 1
        self.load_button.state(["!disabled"])

    def new(self):
        """Put this article away, keeping its place, and get ready for another."""
        had_text = bool(self.words)
        self.cancel_load()
        self.pause()
        self.remember_place()
        self.key = None
        self.source.set("")
        self.text.delete("1.0", "end")
        self.title, self.pos = "", 0
        self.refresh_words()
        self.draw()
        self.set_status("Ready for a new article." + (
            " To get the last text back, click the big box and press Ctrl+Z." if had_text else ""))
        self.entry.focus_set()

    def replace_selection(self, event):
        if self.text.tag_ranges("sel"):
            if self.text.get("1.0", "sel.first").strip() + self.text.get(
                    "sel.last", "end-1c").strip() == "":
                self.remember_place()             # the whole article is being replaced
                self.key, self.pos, self.title = None, 0, ""
            self.text.delete("sel.first", "sel.last")
        self.root.after_idle(self.after_paste)

    def after_paste(self):
        whole = self.text.get("1.0", "end-1c").strip()
        if extract.looks_like_url(whole):
            self.source.set(whole)
            self.text.delete("1.0", "end")
            self.load()

    def text_changed(self, event=None):
        if not self.text.edit_modified():
            return
        self.text.edit_modified(False)
        self.pause()
        self.dirty = True
        self.root.after_idle(self.after_edit)

    def undone(self):
        self.pause()
        self.dirty = True
        self.after_edit()

    def after_edit(self):
        if self.dirty:
            self.refresh_words()
            if not self.words:
                self.key, self.title = None, ""
            elif self.key is None:
                self.key = self.make_key(" ".join(w.text for w in self.words))
                self.recall_place()
            self.draw()

    def refresh_words(self):
        self.dirty = False
        content = self.text.get("1.0", "end-1c")
        self.words = pacing.split_words(content)
        self.beats_left = [pacing.beats(w, True) for w in self.words]
        for i in range(len(self.words) - 2, -1, -1):
            self.beats_left[i] += self.beats_left[i + 1]
        self.pos = max(0, min(self.pos, len(self.words) - 1))
        if content:
            self.hint.place_forget()
        else:
            self.hint.place(x=self.px(12), y=self.px(10))

    @staticmethod
    def make_key(value):
        return hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()[:24]

    def remember_place(self):
        if not self.key or not self.words or self.dirty:
            return
        self.places.pop(self.key, None)           # re-adding moves it to the newest end
        if 0 < self.pos < len(self.words) - 1:
            self.places[self.key] = [self.pos, pacing.snippet(self.words, self.pos)]
        while len(self.places) > REMEMBERED:
            del self.places[next(iter(self.places))]
        write_json("places.json", self.places)

    def recall_place(self):
        try:
            index, wanted = self.places[self.key]
            self.pos = pacing.find_snippet(self.words, int(index), str(wanted))
        except (KeyError, TypeError, ValueError):
            return False
        if self.pos:
            self.mark_word()
            self.set_status("Welcome back. Play carries on from where you stopped; "
                            "Restart goes to the beginning.")
        return self.pos > 0

    def start_here(self, event):
        self.pause()
        line, column = map(int, self.text.index("@%d,%d" % (event.x, event.y)).split("."))
        for i, word in enumerate(self.words):
            if (word.line, word.end) > (line, column):
                self.pos = i
                self.mark_word()
                self.draw()
                break

    # ---- reading --------------------------------------------------------
    def toggle(self):
        self.canvas.focus_set()
        if self.playing:
            self.pause()
        else:
            self.play()

    def play(self):
        if self.dirty:
            self.refresh_words()
        if not self.words:
            if self.source.get().strip():
                return self.load()
            return self.set_status("There is nothing to read yet. Add a link, file or text.", True)
        if self.pos >= len(self.words) - 1:
            self.pos = 0
        self.playing = True
        self.play_button.configure(text="Pause")
        self.text.tag_remove("now", "1.0", "end")
        self.set_status(self.title)
        self.shown = 0
        self.countdown = 3 if self.gentle.get() else 0
        self.draw()
        if self.countdown:
            self.timer = self.root.after(COUNT_MS, self.count_down)
        else:
            self.deadline = time.perf_counter()
            self.schedule()

    def count_down(self):
        self.countdown -= 1
        self.draw()
        if self.countdown:
            self.timer = self.root.after(COUNT_MS, self.count_down)
        else:
            self.deadline = time.perf_counter()
            self.schedule()

    def schedule(self):
        # Work from a running deadline so small timer delays never add up.
        now = time.perf_counter()
        wpm = self.wpm.get()
        if self.gentle.get():
            wpm = pacing.gentle_speed(wpm, self.shown)
        step = pacing.beats(self.words[self.pos], self.pauses.get()) * 60.0 / wpm
        self.deadline += step
        if self.deadline < now - 0.25:            # the computer stalled: do not race to catch up
            self.deadline = now + step
        self.timer = self.root.after(max(1, round((self.deadline - now) * 1000)), self.tick)

    def tick(self):
        self.timer = None
        if self.pos >= len(self.words) - 1:
            self.pause()
            return self.set_status("Finished. Press Play to read it again.")
        self.pos += 1
        self.shown += 1
        self.draw()
        self.schedule()

    def pause(self):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.playing:
            self.playing, self.countdown = False, 0
            self.play_button.configure(text="Play")
            self.mark_word()
            self.remember_place()
            self.draw()

    def stop(self):
        """Stop reading (or loading) and go back to the first word."""
        if self.load_button.instate(["disabled"]):
            self.cancel_load()
            return self.set_status("Loading stopped.")
        if not self.words:
            return
        self.pause()
        self.go_to(0)
        self.remember_place()                     # at the start, so this forgets the old place
        self.set_status("Stopped. Play starts from the beginning.")

    def mark_word(self):
        self.text.tag_remove("now", "1.0", "end")
        if self.words and not self.dirty:
            word = self.words[self.pos]
            start = "%d.%d" % (word.line, word.start)
            self.text.tag_add("now", start, "%d.%d" % (word.line, word.end))
            self.text.see(start)

    def go_to(self, index):
        if not self.words:
            return
        self.pos = max(0, min(index, len(self.words) - 1))
        self.countdown = 0
        self.draw()
        if self.playing:
            self.root.after_cancel(self.timer)
            self.deadline = time.perf_counter()
            self.schedule()
        else:
            self.mark_word()

    def next_sentence(self):
        if self.words:
            self.go_to(pacing.next_sentence(self.words, self.pos))

    def restart(self):
        self.go_to(0)

    def back_sentence(self):
        if self.words:
            self.go_to(pacing.sentence_start(self.words, self.pos))

    def seek(self, event):
        self.go_to(int(event.x / max(1, self.bar.winfo_width()) * len(self.words)))

    # ---- settings -------------------------------------------------------
    def scale_moved(self, value):
        self.wpm.set(int(float(value)))
        self.show_progress()

    def change_speed(self, step):
        value = max(pacing.MIN_WPM, min(pacing.MAX_WPM, self.wpm.get() + step))
        self.scale.set(value)
        self.scale_moved(value)

    def word_size(self):
        try:
            return max(MIN_SIZE, min(MAX_SIZE, int(self.size.get())))
        except ValueError:                        # half-typed number
            return DEFAULTS["size"]

    def size_typed(self, event):
        self.size.set(str(self.word_size()))
        self.draw()

    def font_chosen(self, event):
        event.widget.selection_clear()
        self.word_font.configure(family=self.family.get())
        self.draw()

    def pick_colour(self):
        self.pause()
        chosen = colorchooser.askcolor(self.colour, parent=self.root, title="Word colour")[1]
        if chosen:
            self.colour = chosen
            self.show_colour()
            self.draw()

    def show_colour(self):
        red, green, blue = (v / 65535 for v in self.root.winfo_rgb(self.colour))
        ink = "#000000" if 0.3 * red + 0.59 * green + 0.11 * blue > 0.5 else "#ffffff"
        self.colour_button.configure(bg=self.colour, activebackground=self.colour, fg=ink,
                                     activeforeground=ink)

    def read_settings(self):
        saved = dict(DEFAULTS)
        data = read_json("settings.json")
        try:
            saved["wpm"] = max(pacing.MIN_WPM, min(pacing.MAX_WPM, int(data["wpm"])))
            saved["size"] = max(MIN_SIZE, min(MAX_SIZE, int(data["size"])))
            saved["font"] = str(data["font"])
            if re.match(r"#[0-9a-fA-F]{6}$", str(data["colour"])):
                saved["colour"] = data["colour"]
            saved["pauses"], saved["focus"] = bool(data["pauses"]), bool(data["focus"])
            saved["gentle"] = bool(data["gentle"])
        except (ValueError, KeyError, TypeError):
            pass
        return saved

    def close(self):
        self.pause()
        self.remember_place()
        write_json("settings.json", {
            "wpm": self.wpm.get(), "size": self.word_size(), "font": self.family.get(),
            "colour": self.colour, "pauses": self.pauses.get(), "focus": self.focus.get(),
            "gentle": self.gentle.get()})
        self.root.destroy()

    # ---- drawing --------------------------------------------------------
    def set_status(self, message, error=False):
        self.status.configure(text=message, style="Error.TLabel" if error else "Dim.TLabel")

    def draw(self):
        c = self.canvas
        c.delete("all")
        width, height = c.winfo_width(), c.winfo_height()
        middle = height / 2
        if self.dropping:
            c.create_text(width / 2, middle, text="Let go to open this file",
                          font=("Segoe UI", 18, "bold"), fill=ACCENT)
        elif self.words:
            word = str(self.countdown) if self.countdown else self.words[self.pos].text
            split = pacing.focus_index(word)
            anchor = width * (0.42 if self.focus.get() else 0.5)
            f = self.word_font
            size = self.word_size()
            f.configure(size=size)
            before, letter = f.measure(word[:split]), f.measure(word[split:split + 1])
            whole = f.measure(word)
            margin = self.px(16)
            if self.focus.get():
                left, right = before + letter / 2, whole - before - letter / 2
            else:
                left = right = whole / 2
            fit = min((anchor - margin) / max(1, left), (width - anchor - margin) / max(1, right),
                      height * 0.7 / f.metrics("linespace"))
            if fit < 1:                           # shrink only words too long for the window
                f.configure(size=max(8, int(size * fit)))
                before, letter = f.measure(word[:split]), f.measure(word[split:split + 1])
            if self.focus.get():
                x = anchor - before - letter / 2
                c.create_text(x, middle, text=word[:split], anchor="w", font=f, fill=self.colour)
                c.create_text(x + before, middle, text=word[split], anchor="w", font=f, fill=ACCENT)
                c.create_text(x + before + letter, middle, text=word[split + 1:], anchor="w",
                              font=f, fill=self.colour)
                gap, tick = height * 0.36, self.px(12)
                for y, d in ((middle - gap, -tick), (middle + gap, tick)):
                    c.create_line(anchor, y, anchor, y + d, fill="#4a525d", width=self.px(2))
            else:
                c.create_text(anchor, middle, text=word, font=f, fill=self.colour)
        else:
            c.create_text(width / 2, middle, text="Your article appears here, one word at a time.",
                          font=("Segoe UI", 14), fill=DIM)
        self.show_context()
        self.show_progress()

    def show_context(self):
        """While paused part-way through, show the paragraph with the current word marked."""
        if self.playing or self.dropping or not self.words or self.pos == 0:
            return self.context.place_forget()
        word = self.words[self.pos]
        self.context.delete("1.0", "end")
        self.context.insert("1.0", self.text.get("%d.0" % word.line, "%d.end" % word.line))
        self.context.tag_add("now", "1.%d" % word.start, "1.%d" % word.end)
        height = self.canvas.winfo_height()       # sit below the word if there is room
        below = height / 2 + self.word_font.metrics("linespace") / 2
        top = int(min(max(0.66 * height, below), height - self.px(54)))
        self.context.place(in_=self.canvas, x=0, y=top, relwidth=1, height=height - top)
        self.context.update_idletasks()
        self.context.see("1.%d" % word.start)

    def show_progress(self):
        self.speed_label.configure(text="%d wpm" % self.wpm.get())
        self.bar.delete("all")
        if not self.words:
            return self.progress.configure(text="")
        done = (self.pos + 1) / len(self.words)
        self.bar.create_rectangle(0, 0, self.bar.winfo_width() * done, self.px(10),
                                  fill=ACCENT, width=0)
        beats = self.beats_left[self.pos] if self.pauses.get() else len(self.words) - self.pos
        left = round(beats * 60 / self.wpm.get())
        self.progress.configure(text="Word %s of %s   about %d:%02d left" % (
            format(self.pos + 1, ","), format(len(self.words), ","), left // 60, left % 60))


def main():
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)      # sharp text on scaled screens
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    app = App(root)
    if len(sys.argv) > 1:
        app.source.set(sys.argv[1])
        app.load()
    root.mainloop()


if __name__ == "__main__":
    main()
