import asyncio
import code
import os
import re
import sys
import queue
import textwrap
import threading
import time
import subprocess
import traceback
from contextlib import redirect_stderr, redirect_stdout

from kivy.config import Config

# no red dots on right click
# desktop only: on a phone this line makes every touch count twice
from kivy.utils import platform
if platform in ("win", "linux", "macosx"):
    Config.set("input", "mouse", "mouse,disable_multitouch")
Config.set("graphics", "maxfps", "60")

import arabic_reshaper
from bidi.algorithm import get_display
from kivy.app import App
from kivy.cache import Cache
from kivy.core.clipboard import Clipboard
from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, Rectangle, RoundedRectangle, Triangle
from kivy.uix.behaviors import ButtonBehavior, FocusBehavior
from kivy.uix.widget import Widget
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.codeinput import CodeInput
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.utils import escape_markup
from pygments.lexers import PythonLexer, TextLexer


ARABIC = re.compile("[\u0600-\u06FF]")
FONT = "DejaVuSans"  # comes with Kivy and has Arabic letters

PARTS = re.compile(r"""("[^"]*"|'[^']*'|#.*)""")


def shape(text, direction):
    return get_display(arabic_reshaper.reshape(text), base_dir=direction)


def ar(text):
    # join Arabic letters and put them in reading order
    if not ARABIC.search(text):
        return text
    pieces = PARTS.split(text)
    if len(pieces) == 1:
        # plain sentence: the first letter decides the direction
        first = next((c for c in text if c.isalpha()), "a")
        return shape(text, "R" if ARABIC.match(first) else "L")
    shown = []
    for number, piece in enumerate(pieces):
        if not ARABIC.search(piece):
            shown.append(piece)
        elif number % 2 == 0:
            shown.append(shape(piece, "L"))
        else:
            start = 1
            end = len(piece) if piece.startswith("#") else len(piece) - 1
            shown.append(piece[:start] + shape(piece[start:end], "R") + piece[end:])
    return "".join(shown)


BLOCK_HEAD = re.compile(
    r"^\s*(?:async\s+def|def|class|if|elif|else|for|while|try|except|finally|with)\b.*$"
)


def auto_fix_code(source):
    """Automatically fixes common copy-paste & minor syntax issues in Python code."""
    if not source or not source.strip():
        return source
    # 1. Normalize line endings and invisible spaces from mobile copy-paste
    cleaned = source.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("\u2028", "\n").replace("\xa0", " ").replace("\u200b", "")
    cleaned = cleaned.replace("\t", "    ")

    raw_lines = cleaned.split("\n")
    # 2. Remove common leading indentation across the entire file (fixes unexpected indent)
    non_empty = [ln for ln in raw_lines if ln.strip()]
    if non_empty:
        min_indent = min(len(ln) - len(ln.lstrip(" ")) for ln in non_empty)
        if min_indent > 0:
            raw_lines = [ln[min_indent:] if len(ln) >= min_indent else ln.lstrip(" ") for ln in raw_lines]

    fixed_lines = []
    for ln in raw_lines:
        ln = ln.rstrip(" ")
        stripped = ln.strip()
        if not stripped or stripped.startswith("#"):
            fixed_lines.append(ln)
            continue

        # Split code from inline comment to avoid touching comments
        code_part, comment_part = ln, ""
        in_quote = None
        for idx, ch in enumerate(ln):
            if ch in ('"', "'") and (idx == 0 or ln[idx - 1] != "\\"):
                if in_quote is None:
                    in_quote = ch
                elif in_quote == ch:
                    in_quote = None
            elif ch == "#" and in_quote is None:
                code_part = ln[:idx].rstrip(" ")
                comment_part = "  " + ln[idx:]
                break

        # 3. Add missing ':' on block headers (if, for, def, else, try, etc.)
        if BLOCK_HEAD.match(code_part) and not code_part.endswith((":", "\\", "(", "[", "{", ",")):
            if code_part.count("(") == code_part.count(")") and code_part.count("[") == code_part.count("]"):
                code_part += ":"

        # 4. Close unclosed brackets on single-line statements
        if not code_part.endswith((",", "\\")):
            for open_b, close_b in (("(", ")"), ("[", "]"), ("{", "}")):
                diff = code_part.count(open_b) - code_part.count(close_b)
                if 0 < diff <= 2:
                    code_part += close_b * diff

        fixed_lines.append(code_part + comment_part)

    result = "\n".join(fixed_lines)
    # Only apply changes if the fixed version is valid or has fewer/equal errors
    try:
        compile(result, "<autofix>", "exec")
        return result
    except SyntaxError:
        try:
            compile(source, "<original>", "exec")
            return source  # Original was actually valid, keep it untouched
        except SyntaxError:
            return result


class Btn(Button):
    def __init__(self, color=(0.17, 0.17, 0.17, 1), **kwargs):
        kwargs.setdefault("font_size", dp(13))
        super().__init__(background_normal="", background_down="",
                         background_color=(0, 0, 0, 0), font_name=FONT, **kwargs)
        with self.canvas.before:
            Color(*color)
            self.box = RoundedRectangle(radius=[dp(2)])
        self.bind(pos=self.redraw, size=self.redraw)

    def redraw(self, *args):
        self.box.pos = (self.x + dp(1), self.y + dp(1))
        self.box.size = (self.width - dp(2), self.height - dp(2))


# lists, so the theme can change them
BG, CARD, ROW, FG, ACCENT = [], [], [], [], []


def set_palette(light):
    BG[:] = (0.95, 0.96, 0.97, 1) if light else (0.08, 0.09, 0.11, 1)
    CARD[:] = (0.86, 0.88, 0.91, 1) if light else (0.15, 0.17, 0.21, 1)
    ROW[:] = (1, 1, 1, 1) if light else (0.11, 0.13, 0.16, 1)
    FG[:] = (0.1, 0.11, 0.13, 1) if light else (0.92, 0.94, 0.97, 1)
    ACCENT[:] = (0.0, 0.45, 0.4, 1) if light else (0.35, 0.85, 0.72, 1)


set_palette(False)


def paint(widget, color, radius=12):
    with widget.canvas.before:
        Color(*color)
        box = RoundedRectangle(radius=[dp(radius)])
    widget.bind(pos=lambda w, v: setattr(box, "pos", v),
                size=lambda w, v: setattr(box, "size", v))
    return widget


def text_label(text, **kwargs):
    kwargs.setdefault("color", tuple(FG))
    label = Label(text=ar(text), font_name=FONT, halign="left", valign="middle", **kwargs)
    label.bind(size=label.setter("text_size"))
    return label


# line icons, drawn on a 10x10 grid
SHAPES = {
    "menu": [(1, 8, 9, 8), (1, 5, 9, 5), (1, 2, 9, 2)],
    "new": [(5, 1, 5, 9), (1, 5, 9, 5)],
    "open": [(1, 2, 1, 8, 4, 8, 5, 7, 9, 7, 9, 2, 1, 2)],
    "save": [(1, 1, 1, 9, 7, 9, 9, 7, 9, 1, 1, 1), (3, 9, 3, 6, 7, 6, 7, 9), (3, 1, 3, 4, 7, 4, 7, 1)],
    "files": [(1, 6, 5, 9, 9, 6), (2, 7, 2, 1, 8, 1, 8, 7)],
    "tools": [(0.5, 1.5, 0.5, 8.5, 9.5, 8.5, 9.5, 1.5, 0.5, 1.5), (2.5, 6.5, 4, 5, 2.5, 3.5), (5, 3.5, 7.5, 3.5)],
    "settings": [(1, 7.5, 9, 7.5), (1, 2.5, 9, 2.5), (3, 6, 3, 9), (7, 1, 7, 4)],
}
SHAPES.update({
    "project": [(1, 5, 5, 9, 9, 5), (2, 6, 2, 1, 8, 1, 8, 6)],
    "assistant": [(1, 2, 1, 9, 9, 9, 9, 2, 5, 2, 2, 0.5, 2, 2, 1, 2), (3.5, 5.5, 6.5, 5.5)],
    "analysis": [(3.5, 8, 0.5, 5, 3.5, 2), (6.5, 8, 9.5, 5, 6.5, 2)],
    "appearance": [(1, 6, 1, 9, 9, 9, 9, 6, 1, 6), (1, 1, 1, 4, 9, 4, 9, 1, 1, 1)],
    "editor": [(2, 1, 1, 3, 7, 9, 9, 7, 3, 1, 1, 1)],
    "about": [(3, 0.5, 7, 0.5, 9.5, 3, 9.5, 7, 7, 9.5, 3, 9.5, 0.5, 7, 0.5, 3, 3, 0.5),
              (5, 7.5, 5, 4), (5, 2.5, 5, 2.7)],
    "share": [(2, 5, 8, 8.5), (2, 5, 8, 1.5), (1.5, 5, 2.5, 5), (7.5, 8.5, 8.5, 8.5), (7.5, 1.5, 8.5, 1.5)],
})

SHAPES.update({"interpreter": SHAPES["tools"], "terminal": SHAPES["analysis"],
               "libraries": [(1, 1, 1, 7, 7, 7, 7, 1, 1, 1), (3, 7, 3, 9, 9, 9, 9, 3, 7, 3),
                             (4, 2.5, 4, 5.5), (2.5, 4, 5.5, 4)],
               "samples": SHAPES["files"]})

CODE_SCHEMES = ["monokai", "dracula", "native", "vim"]
BACKGROUNDS = {"Graphite": (0.12, 0.13, 0.15, 1), "Deep Sea": (0.07, 0.13, 0.17, 1),
               "Night": (0.04, 0.04, 0.06, 1),
               "White": (1, 1, 1, 1)}
THEMES = {"Dark": (0.08, 0.09, 0.11, 1), "Black": (0, 0, 0, 1), "Light": (0.95, 0.96, 0.97, 1)}
FONTS = {"Roboto Mono": "RobotoMono-Regular", "Roboto": "Roboto", "DejaVu": "DejaVuSans"}


def after(current, options):
    options = list(options)
    return options[(options.index(current) + 1) % len(options)]


class Row(ButtonBehavior, BoxLayout):
    pass


class IconButton(ButtonBehavior, Widget):
    def __init__(self, shape, title, tint=(0.92, 0.94, 0.97, 1), **kwargs):
        super().__init__(**kwargs)
        self.shape, self.tint, self.selected = shape, tint, False
        self.label = Label(text=title, font_name=FONT, font_size=dp(11), color=tint)
        self.add_widget(self.label)
        self.bind(pos=self.draw, size=self.draw)

    def draw(self, *args):
        self.label.pos, self.label.size = (self.x, self.y), (self.width, dp(20))
        u = dp(2)  # one grid step
        left, bottom = self.center_x - 5 * u, self.center_y - 5 * u + dp(8)
        self.canvas.before.clear()
        with self.canvas.before:
            if self.selected:
                Color(*CARD)
                RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(12), dp(12), 0, 0])
            Color(*self.tint)
            if self.shape == "play":
                Triangle(points=[left + u, bottom, left + u, bottom + 10 * u, left + 10 * u, bottom + 5 * u])
            elif self.shape == "stop":
                Rectangle(pos=(left + u, bottom + u), size=(8 * u, 8 * u))
            for points in SHAPES.get(self.shape, []):
                Line(points=[(left if i % 2 == 0 else bottom) + v * u for i, v in enumerate(points)],
                     width=dp(1.3))

    def set_look(self, shape=None, tint=None, selected=False):
        self.shape, self.tint, self.selected = shape or self.shape, tint or self.tint, selected
        self.label.color = self.tint
        self.draw()


class Toggle(ButtonBehavior, Widget):
    def __init__(self, active, action, **kwargs):
        super().__init__(size_hint_x=None, width=dp(52), **kwargs)
        self.active, self.action = active, action
        self.bind(pos=self.draw, size=self.draw)

    def on_release(self):
        self.active = not self.active
        self.draw()
        self.action(self.active)

    def draw(self, *args):
        self.canvas.clear()
        with self.canvas:
            Color(*((0.2, 0.45, 0.4, 1) if self.active else (0.3, 0.32, 0.37, 1)))
            RoundedRectangle(pos=(self.x, self.center_y - dp(13)), size=(dp(50), dp(26)), radius=[dp(13)])
            Color(*(ACCENT if self.active else (0.75, 0.77, 0.8, 1)))
            Ellipse(pos=(self.x + dp(26 if self.active else 2), self.center_y - dp(11)), size=(dp(22), dp(22)))


class StopCode(BaseException):
    pass


def arabic_texture(widget, text):
    label = CoreLabel(text=ar(text.replace("\n", "").replace("\t", "    ")),
                      font_name=FONT, font_size=widget.font_size,
                      color=getattr(widget, "ink", (1, 1, 1, 1)))
    label.refresh()
    return label.texture


class CommandInput(TextInput):
    def _create_line_label(self, text, hint=False):
        if ARABIC.search(text):
            return arabic_texture(self, text)
        return super()._create_line_label(text, hint)


class Console(CommandInput):
    def _create_line_label(self, text, hint=False):
        if not ARABIC.search(text):
            return super(CommandInput, self)._create_line_label(text, hint)
        line = text.replace("\n", "").replace("\t", "    ").strip()
        width = max(dp(100), self.width - self.padding[0] - self.padding[2])
        label = CoreLabel(text=shape(line, "R"), font_name=FONT, font_size=self.font_size,
                          color=getattr(self, "ink", (1, 1, 1, 1)), halign="right", text_size=(width, None))
        label.refresh()
        return label.texture

    locked = 0  # everything before this was printed and cannot be edited
    on_command = None

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos) and not touch.is_double_tap:
            self.cancel_selection()
        return super().on_touch_down(touch)

    def insert_text(self, substring, from_undo=False):
        if self.readonly:
            return
        if self.cursor_index() < self.locked:
            self.cursor = self.get_cursor_from_index(len(self.text))
        if "\n" in substring:
            typed = self.text[self.locked:] + substring.split("\n")[0]
            self.text = self.text[:self.locked] + typed + "\n"
            self.locked = len(self.text)
            self.cursor = self.get_cursor_from_index(self.locked)
            self.on_command(typed)
            return
        return super().insert_text(substring, from_undo=from_undo)

    def do_backspace(self, from_undo=False, mode="bkspc"):
        if self.cursor_index() > self.locked or self.selection_text:
            return super().do_backspace(from_undo, mode)

    def delete_selection(self, from_undo=False):
        if self.selection_text and min(self.selection_from, self.selection_to) < self.locked:
            return
        return super().delete_selection(from_undo)

    def write_output(self, text):
        room = max(20, int(self.width / (self.font_size * 0.62)))
        text = "\n".join(
            "\n".join(textwrap.wrap(line, room)) if ARABIC.search(line) and len(line) > room else line
            for line in text.split("\n"))
        typed = self.text[self.locked:]
        printed = (self.text[:self.locked] + text)[-4000:]
        self.text = printed + typed
        self.locked = len(printed)
        self.cursor = self.get_cursor_from_index(len(self.text))


def clean_paste(text):
    text = re.sub("\(\r+\\)n", "\n", text).replace("\(\r\)", "\n")
    lines = text.split("\n")
    # every second line empty means the clipboard doubled the line breaks
    if len(lines) > 6 and not any(line.strip() for line in lines[1::2]):
        text = "\n".join(lines[::2])
    return text


AI_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash"]  # stable official models


def gemini(key, system, messages):
    import requests
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "model" if m["role"] == "assistant" else "user",
                          "parts": [{"text": m["content"]}]} for m in messages]}
    for model in AI_MODELS:
        answer = requests.post(
            "https://googleapis.com" % model,
            headers={"x-goog-api-key": key}, json=body, timeout=180)
        if answer.status_code not in (404, 429, 503):
            break
    data = answer.json()
    if answer.status_code != 200:
        raise RuntimeError(data.get("error", {}).get("message", "HTTP %d" % answer.status_code))
    first = (data.get("candidates") or [{}])[0]
    if first.get("finishReason") == "MAX_TOKENS":
        raise RuntimeError("The answer was cut because it is too long. Nothing was changed.")
    text = "".join(p.get("text", "") for p in first.get("content", {}).get("parts", []) if not p.get("thought"))
    return text or "The AI did not answer this request."


def ask_ai(key, instruction, code):
    return gemini(key, "You edit the person's Python file. Reply with the whole new file in one ```python block.",
                  [{"role": "user", "content": instruction + "\n\n```python\n" + code + "\n```"}])


def chat_ai(key, history, file_text):
    return gemini(key, "You are a coding assistant inside a phone editor. Answer briefly, in the person's language. "
                       "When you change the file, give the whole new file in one ```python block. The open file is:\n"
                       "```python\n" + file_text + "\n```", history)


def code_from(reply):
    found = re.search("```(?:python)?[ \t]*\n(.*)```", reply, re.S)
    return found.group(1) if found else None


SAMPLES = [
    ("hello.py", "Print a few lines", 'name = "PyraCode"\nfor i in range(1, 6):\n    print(i, "Hello", name)\n'),
    ("calculator.py", "Simple math", 'a, b = 12, 4\nprint("sum", a + b)\nprint("difference", a - b)\nprint("product", a * b)\nprint("division", a / b)\n'),
    ("timer.py", "Count down", 'import time\n\nfor second in range(10, 0, -1):\n    print(second)\n    time.sleep(1)\nprint("Done")\n'),
    ("guess.py", "Random numbers", 'import random\n\nfor i in range(5):\n    print("dice:", random.randint(1, 6))\n'),
    ("web_request.py", "requests example", 'import requests\n\nanswer = requests.get("https://github.com", timeout=20)\nprint(answer.status_code)\n'),
]
class Editor(CodeInput):
    auto_indent = True
    enters = enter_time = enter_start = enter_end = 0

    # draw Arabic lines joined and right-to-left (the saved code is not changed)
    def _create_line_label(self, text, hint=False):
        if ARABIC.search(text):
            return arabic_texture(self, text)
        return super()._create_line_label(text, hint)

    def on_touch_down(self, touch):
        if platform != "android" or not self.collide_point(*touch.pos):
            return super().on_touch_down(touch)
        FocusBehavior.ignored_touch.append(touch)  # do not close the keyboard
        touch.grab(self)
        touch.ud["drag"] = [self.scroll_x, self.scroll_y, False]
        return True

    def on_touch_move(self, touch):
        if touch.grab_current is not self or "drag" not in touch.ud:
            return "drag" in touch.ud or super().on_touch_move(touch)
        start = touch.ud["drag"]
        dx, dy = touch.x - touch.ox, touch.y - touch.oy
        if start[2] or max(abs(dx), abs(dy)) > dp(12):
            start[2] = True
            widest = max((t.width for t in self._lines_labels if t), default=0)
            max_x = max(start[0], widest - self.width + dp(60))
            max_y = max(start[1], self.minimum_height - self.height)
            self.scroll_x = min(max_x, max(0, start[0] - dx))
            self.scroll_y = min(max_y, max(0, start[1] + dy))
            self._trigger_update_graphics()
        return True

    def on_touch_up(self, touch):
        if touch.grab_current is not self or "drag" not in touch.ud:
            return "drag" in touch.ud or super().on_touch_up(touch)
        if not touch.ud["drag"][2]:  # a tap: let the text box handle it now
            super().on_touch_down(touch)
            super().on_touch_up(touch)
        touch.ungrab(self)
        return True

    def keyboard_on_key_down(self, window, keycode, text, modifiers):
        if keycode[1] in ("backspace", "delete") and self.selection_text:
            self.delete_selection()
            return True
        return super().keyboard_on_key_down(window, keycode, text, modifiers)

    def show_start(self, dt):
        # after a big paste, jump to the top and draw the lines again
        self.cursor = (0, 0)
        self.scroll_x = self.scroll_y = 0
        self._refresh_text(self.text)

    def do_backspace(self, from_undo=False, mode="bkspc"):
        if self.selection_text:
            return self.delete_selection()
        return super().do_backspace(from_undo, mode)

    # Auto indent after ":"
    def insert_text(self, substring, from_undo=False):
        substring = clean_paste(substring)
        # A keyboard paste first sends one Enter per line, then the text itself.
        # Remember quick Enters, and remove them when that text arrives.
        now = time.time()
        if substring == "\n":
            start = self.cursor_index()
            if now - self.enter_time > 0.5 or start != self.enter_end:
                self.enter_start, self.enters = start, 0
            self.enters, self.enter_time = self.enters + 1, now
        elif "\n" in substring and self.enters > 1 and now - self.enter_time < 1:
            a, b = self.enter_start, self.enter_end
            self.enters = 0
            if not self.text[a:b].strip():
                cursor = self.cursor_index()
                self.text = self.text[:a] + self.text[b:]
                self.cursor = self.get_cursor_from_index(cursor - (b - a) if cursor >= b else a)
        substring = substring.replace("\u2028", "\n").replace("\xa0", " ")
        if len(substring) > 1 and "\n" in substring:
            substring = substring.replace("\t", "    ")
            start = self.cursor_index()
            self.text = self.text[:start] + substring + self.text[start:]
            # the next piece of the paste goes after this one
            self.cursor = self.get_cursor_from_index(start + len(substring))
            # wait until the last piece of the paste has arrived
            Clock.unschedule(self.show_start)
            Clock.schedule_once(self.show_start, 0.4)
            return
        if substring == "\n" and self.auto_indent:
            line = self.text[:self.cursor_index()].split("\n")[-1]
            indent = line[:len(line) - len(line.lstrip())]
            if line.rstrip().endswith(":"):
                indent += "    "
            substring += indent
        result = super().insert_text(substring, from_undo=from_undo)
        if substring.startswith("\n"):
            self.enter_end = self.cursor_index()
        return result


class LineNumbers(Widget):
    def __init__(self, editor, **kwargs):
        super().__init__(size_hint_x=None, width=dp(36), **kwargs)
        self.editor, self.state, self.cache = editor, None, {}
        Clock.schedule_interval(self.refresh, 1 / 8)

    def refresh(self, dt):
        e = self.editor
        count = len(e._lines)
        state = (count, e.scroll_y, e.top, self.right, self.y, e.line_height, e.font_size)
        if state == self.state:  # nothing moved, draw nothing
            return
        self.state = state
        step = e.line_height + e.line_spacing
        self.canvas.clear()
        with self.canvas:
            Color(0.5, 0.52, 0.58, 1)
            number = 0
            for i in range(count):
                # flag 1 marks a row that starts after a real line break
                starts_line = i == 0 or (i < len(e._lines_flags) and e._lines_flags[i] & 1)
                number += bool(starts_line)
                if not starts_line or i < int(e.scroll_y // step):
                    continue
                y = e.top - e.padding[1] - (i + 1) * step + e.scroll_y
                if y < self.y:
                    break
                if y + e.line_height > self.top + 1:
                    continue
                key = (number, e.font_size)
                texture = self.cache.get(key)
                if texture is None:
                    label = CoreLabel(text=str(number), font_size=e.font_size * 0.85)
                    label.refresh()
                    texture = self.cache[key] = label.texture
                Rectangle(texture=texture, size=texture.size,
                          pos=(self.right - texture.width - dp(4), y + (e.line_height - texture.height) / 2))


class Writer:
    def __init__(self, q):
        self.q = q

    def write(self, text):
        while True:
            try:
                self.q.put_nowait((text, "00FF00"))
                return len(text)
            except queue.Full:
                try:
                    self.q.get_nowait()  # drop the oldest line
                except queue.Empty:
                    pass

    def flush(self):
        pass


if platform == "android":
    # lets https connections (bots, requests) find the certificates
    import certifi
    os.environ["SSL_CERT_FILE"] = certifi.where()


VERSION = "1.1"


class IDEApp(App):
    title = "PyraCode"

    def build(self):
        if platform in ("win", "linux", "macosx"):
            Window.size = (400, 600)  # preview it like a phone
        Window.clearcolor = (0.1, 0.1, 0.1, 1)
        Window.softinput_mode = ""
        self.navigation_bar = 0
        if platform == "android":
            Clock.schedule_interval(self.fit_keyboard, 0.3)
        self.q = queue.Queue(maxsize=500)
        self.stop_flag = threading.Event()
        self.thread = self.proc = self.mode = None
        self.dirty, self.auto_save = False, True
        self.font_label, self.theme = "Roboto Mono", "Dark"
        self.code_scheme, self.editor_scheme = "monokai", "Graphite"
        self.saved_path = None
        self.running, self.log_position, self.started = False, 0, 0
        self.shell, self.more = code.InteractiveConsole(), False
        self.chat, self.waiting = [], False

        root = self.main_box = BoxLayout(orientation="vertical", padding=0, spacing=dp(2))

        top = BoxLayout(size_hint_y=None, height=dp(52))
        top.add_widget(self.icon_button("menu", "Menu", self.open_menu))
        self.name_box = TextInput(text="test.py", multiline=False, background_normal="", background_active="",
                                  background_color=(0.12, 0.12, 0.12, 1), foreground_color=(1, 1, 1, 1),
                                  cursor_color=(1, 1, 1, 1), padding=(dp(8), dp(12)))
        top.add_widget(self.name_box)
        top.add_widget(self.icon_button("new", "New", self.new))
        top.add_widget(self.icon_button("open", "Open", self.open_file))
        top.add_widget(self.icon_button("save", "Save", self.save_button))
        self.run_button = self.icon_button("play", "Run", self.run_or_stop, tint=(0.35, 0.85, 0.45, 1))
        top.add_widget(self.run_button)
        root.add_widget(top)

        self.editor = Editor(lexer=TextLexer() if platform == "android" else PythonLexer(), style_name="monokai", foreground_color=(1, 1, 1, 1),
                             background_normal="", background_active="",
                             background_color=(0.12, 0.12, 0.12, 1), cursor_color=(1, 1, 1, 1),
                             font_size=dp(14), do_wrap=True, keyboard_suggestions=False)
        editor_row = BoxLayout()
        editor_row.add_widget(LineNumbers(self.editor))
        editor_row.add_widget(self.editor)
        self.docs, self.current, self.confirm_close = [{}], 0, None
        self.doc_bar = BoxLayout(size_hint_x=None)
        self.doc_bar.bind(minimum_width=self.doc_bar.setter("width"))
        doc_scroll = ScrollView(size_hint_y=None, height=dp(34), do_scroll_y=False, bar_width=0)
        doc_scroll.add_widget(self.doc_bar)
        self.name_box.bind(focus=lambda w, focused: focused or self.refresh_tabs())
        root.add_widget(doc_scroll)
        root.add_widget(editor_row)
        self.editor.use_bubble = self.editor.use_handles = True
        self.editor.bind(text=lambda *a: self.font_later())
        self.editor.bind(text=self.mark_dirty)
self.editor.bind(selection_text=lambda w, v: v and setattr(self, "picked", v))
self.editor.bind(text=lambda *a: setattr(self, "picked", ""))
Clock.schedule_interval(self.auto_save_tick, 3)
self.font_later = Clock.create_trigger(self.update_font, 0.6)
self.update_font()
bar = BoxLayout(size_hint_x=None)
bar.bind(minimum_width=bar.setter("width"))
for symbol in ["COPY", "CUT", "\u25c0", "\u25b6", "END", "PASTE", "ALL", "TAB", ":", "(", ")", "[", "]", '"', "'", "=", "#", "_"]:
bar.add_widget(Btn(text=symbol, size_hint_x=None, width=dp(58 if len(symbol) > 2 else 38),
font_size=dp(13), on_release=self.add_symbol))
bar_scroll = ScrollView(size_hint_y=None, height=dp(34), do_scroll_y=False, bar_width=0)
bar_scroll.add_widget(bar)
root.add_widget(bar_scroll)
self.console = Console(font_name=FONT, font_size=dp(14), readonly=True, keyboard_suggestions=False,
use_handles=False, use_bubble=False,
background_normal="", background_active="")
self.console.on_command = self.send_command
self.need_prompt = False
self.editor_views = [top, doc_scroll, editor_row, bar_scroll]
self.screen_title = Label(font_name=FONT, font_size=dp(15))
self.screen_bar = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(2))
self.screen_bar.add_widget(Btn(text="\u2716 Close", size_hint_x=None, width=dp(84),
color=(0.55, 0.2, 0.2, 1), on_release=lambda b: self.set_mode(None)))
self.screen_bar.add_widget(Widget())
self.screen_bar.add_widget(Btn(text="\u25b6 Run", size_hint_x=None, width=dp(64),
color=(0.16, 0.55, 0.33, 1),
on_release=lambda b: self.busy() or self.run_or_stop()))
self.screen_bar.add_widget(Btn(text="\u25a0 Stop", size_hint_x=None, width=dp(72), font_size=dp(13),
on_release=lambda b: self.stop_running()))
Clock.schedule_interval(self.update_output, 0.2)
return root     def tool_button(self, text, action, **kwargs):
        return Btn(text=text, halign="center", font_size=dp(11), size_hint_x=None,
                   width=dp(46), on_release=lambda *a: action(), **kwargs)

    def icon_button(self, shape, title, action, **kwargs):
        return IconButton(shape, title, size_hint_x=None, width=dp(46),
                          on_release=lambda *a: action(), **kwargs)

    def covered_bottom(self):
        from jnius import autoclass
        view = autoclass("org.kivy.android.PythonActivity").mActivity.getWindow().getDecorView()
        frame = autoclass("android.graphics.Rect")()
        view.getWindowVisibleDisplayFrame(frame)
        return view.getRootView().getHeight() - frame.bottom

    def fit_keyboard(self, dt):
        covered = self.covered_bottom()
        if covered < dp(120):
            self.navigation_bar, height = covered, 0  # no keyboard
        else:
            height = covered - self.navigation_bar
        if self.main_box.padding[3] != height:
            self.main_box.padding = [0, 0, 0, height]
            Clock.schedule_once(self.show_cursor, 0.1)

    def show_cursor(self, dt):
        box = self.console if self.mode else self.editor
        place = box.cursor
        box.cursor = (0, 0)
        box.cursor = place

    def apply_look(self):
        Window.clearcolor = THEMES[self.theme]
        light = self.theme == "Light"
        set_palette(light)
        white = light or self.editor_scheme == "White"
        # dark letters and cursor on the white background
        self.editor.ink = (0.1, 0.1, 0.1, 1) if white else (1, 1, 1, 1)
        self.editor.cursor_color = self.editor.ink
        self.editor.style_name = "friendly" if white else self.code_scheme
        self.editor.background_color = (1, 1, 1, 1) if white else BACKGROUNDS[self.editor_scheme]
        self.console.background_color = ROW[:]
        self.console.ink = self.console.foreground_color = self.console.cursor_color = FG[:]
        self.name_box.background_color = CARD[:]
        self.name_box.foreground_color = self.name_box.cursor_color = FG[:]
        self.screen_title.color = FG[:]
        for button in self.editor_views[0].children:
            if isinstance(button, IconButton) and button is not self.run_button:
                button.set_look(tint=tuple(FG))
        self.update_font()
        self.redraw_editor()

    def fix_code(self):
        fixed = auto_fix_code(self.editor.text)
        if fixed != self.editor.text:
            self.editor.text = fixed
            self.toast("Simple errors & spaces fixed")
        else:
            self.toast("No simple errors found")

    def check_code(self):
        self.set_mode("output")
        try:
            compile(self.editor.text, self.name_box.text, "exec")
            self.show("No syntax errors\n")
        except (SyntaxError, ValueError) as error:
            self.show("Line %s: %s\n" % (getattr(error, "lineno", "?"), getattr(error, "msg", error)), "FF5555")

    def count_code(self):
        self.set_mode("output")
        self.show("Lines: %d   Characters: %d\n" % (len(self.editor.text.split("\n")), len(self.editor.text)))

    def share_code(self):
        self.set_mode("output")
        Clipboard.copy(self.editor.text)
        self.show("Code copied\n")

    def open_menu(self):
        menu = ModalView(size_hint=(0.94, 1), pos_hint={"x": 0}, background="", background_color=(0, 0, 0, 0))
        root = paint(BoxLayout(orientation="vertical", spacing=dp(8), padding=(0, dp(10))), BG, 0)
        grey = (0.68, 0.71, 0.77, 1)

        def run(action):
            menu.dismiss()
            action()

        holder = BoxLayout(size_hint_y=None, height=dp(112), padding=(dp(12), 0))
        card = paint(BoxLayout(padding=dp(12)), CARD)
        info = BoxLayout(orientation="vertical")
        info.add_widget(text_label(self.name_box.text + ("*" if self.dirty else ""), font_size=dp(16)))
        for line in ("unsaved" if self.dirty else "saved",
                     "Line %d/%d" % (self.editor.cursor_row + 1, len(self.editor.text.split("\n"))),
                     "Column %d" % (self.editor.cursor_col + 1)):
            info.add_widget(text_label(line, color=grey, font_size=dp(12)))
        card.add_widget(info)
        card.add_widget(IconButton("share", "", size_hint=(None, None), size=(dp(40), dp(48)),
                                   pos_hint={"top": 1}, on_release=lambda b: run(self.share_code)))
        holder.add_widget(card)
        root.add_widget(holder)

        tabs = BoxLayout(size_hint_y=None, height=dp(56))
        subtabs = paint(BoxLayout(size_hint_y=None, height=0), CARD, 0)
        page = BoxLayout(orientation="vertical", size_hint_y=None, padding=(dp(10), 0))
        page.bind(minimum_height=page.setter("height"))

        def row(title, control=None, value="", action=None):
            line = Row(size_hint_y=None, height=dp(44), padding=(dp(12), 0))
            paint(line, ROW, 0)
            line.add_widget(text_label(title, font_size=dp(14)))
            if control:
                line.add_widget(control)
            elif value:
                right = text_label(value, color=grey, size_hint_x=0.8)
                right.halign = "right"
                line.add_widget(right)
            if action:
                line.bind(on_release=lambda w: action())
            elif isinstance(control, Toggle):
                line.bind(on_release=lambda w: control.on_release())
            page.add_widget(line)

        def header(title):
            line = paint(BoxLayout(size_hint_y=None, height=dp(40), padding=(dp(12), 0)), CARD)
            line.add_widget(text_label(title, color=ACCENT, font_size=dp(15)))
            page.add_widget(line)

        def choose(attribute, options):
            setattr(self, attribute, after(getattr(self, attribute), options))
            self.apply_look()
            with open(os.path.join(self.user_data_dir, "theme.txt"), "w") as f:
                f.write(self.theme)
            menu.dismiss()
            self.open_menu()

        def show_sub(name):
            page.clear_widgets()
            for button in subtabs.children:
                button.set_look(tint=ACCENT if button.shape == name.lower() else tuple(FG))
            header(name)
            if name == "Interpreter":
                row("Open Python shell", action=lambda: run(lambda: self.set_mode("interpreter")))
            elif name == "Terminal":
                row("Open terminal", action=lambda: run(lambda: self.set_mode("terminal")))
                row("Clear output", action=lambda: run(self.clear))
            elif name == "Libraries":
                row("Installed libraries", action=lambda: run(self.open_libraries))
                row("Install with pip", action=lambda: run(lambda: self.set_mode("pip")))
            elif name == "Samples":
                for file_name, about, code in SAMPLES:
                    row(file_name, value=about, action=lambda n=file_name, c=code: run(lambda: self.use_sample(n, c)))
            elif name == "Appearance":
                row("Font", value=self.font_label, action=lambda: choose("font_label", FONTS))
                size = BoxLayout(size_hint_x=None, width=dp(120))
                number = Label(text=str(int(self.editor.font_size)), color=tuple(FG))

                def change(step):
                    self.zoom(step)
                    number.text = str(int(self.editor.font_size))

                size.add_widget(Btn(text="-", on_release=lambda b: change(-2)))
                size.add_widget(number)
                size.add_widget(Btn(text="+", on_release=lambda b: change(2)))
                row("Font Size", control=size)
                row("Auto Save", control=Toggle(self.auto_save, self.set_auto_save))
                row("Theme", value=self.theme, action=lambda: choose("theme", THEMES))
                row("Code Color Scheme", value=self.code_scheme.title(),
                    action=lambda: choose("code_scheme", CODE_SCHEMES))
                row("Editor Color Scheme", value=self.editor_scheme,
                    action=lambda: choose("editor_scheme", BACKGROUNDS))
            elif name == "Editor":
                row("Auto Indent", control=Toggle(self.editor.auto_indent,
                                                  lambda v: setattr(self.editor, "auto_indent", v)))
                row("Code Colors", control=Toggle(not isinstance(self.editor.lexer, TextLexer), self.set_colors))
            else:
                row("App", value="PyraCode " + VERSION)
                row("Python", value=sys.version.split()[0])

        def show_tab(name):
            for button in tabs.children:
                on = button.shape == name.lower()
                button.set_look(tint=ACCENT if on else tuple(FG), selected=on)
            page.clear_widgets()
            subtabs.clear_widgets()
            groups = {"Settings": ("Appearance", "Editor", "About"),
                      "Tools": ("Interpreter", "Terminal", "Libraries", "Samples")}
            subtabs.height = dp(56) if name in groups else 0
            subtabs.opacity = 1 if name in groups else 0
            if name in groups:
                for sub in groups[name]:
                    subtabs.add_widget(IconButton(sub.lower(), sub, on_release=lambda b, n=sub: show_sub(n)))
                show_sub(groups[name][0])
                return
            header(name)
            items = {
                "Project": [("New file", self.new), ("Open file", self.open_file), ("Save", self.save_button), ("Save as...", self.save_as)],
                "Assistant": [("Chat", self.chat_window), ("Edit code with AI", self.ai_window), ("Set API key", self.ai_key_window)],
                "Analysis": [("Auto-fix simple errors", self.fix_code), ("Check for errors", self.check_code), ("Count lines", self.count_code)],
                "Tools": [("Terminal", lambda: self.set_mode("terminal")),
 self.open_samples), ("Clear output", self.clear)],
}
for title, action in items[name]:
row(title, action=(lambda a=action: run(a)) if action else None)
for name in ("Project", "Assistant", "Analysis", "Tools", "Settings"):
tab = IconButton(name.lower(), name, on_release=lambda b, n=name: show_tab(n))
tab.label.font_size = dp(9.5)
tabs.add_widget(tab)
for widget in (tabs, subtabs, page, Widget()):
root.add_widget(widget)
show_tab("Settings")
menu.add_widget(root)
menu.open()    def set_colors(self, on):
        self.editor.lexer = PythonLexer() if on else TextLexer()
        self.redraw_editor()

    def mark_dirty(self, *args):
        self.dirty = True

    def set_auto_save(self, on):
        self.auto_save = on
        try:
            with open(os.path.join(self.user_data_dir, "autosave.txt"), "w") as f:
                f.write("1" if on else "0")
        except OSError:
            pass
        if not on:
            return
        path = self.path()
        # a new file can be saved now, an existing one that was not opened is left alone
        if path == self.saved_path or not os.path.exists(path):
            self.save()
        else:
            self.show("Auto save: press Save once for this file first\n", "FFD866")

    def on_pause(self):
        # save when the person leaves the app
        self.auto_save_tick(0)
        return True

    def auto_save_tick(self, dt):
        if not (self.auto_save and self.dirty):
            return
        path = self.saved_path
        if not path:
            # a file that was never saved gets a free name, so nothing is overwritten
            if not self.editor.text.strip():
                return
            path, number = os.path.join(self.user_data_dir, "new.py"), 1
            while os.path.exists(path):
                path, number = os.path.join(self.user_data_dir, "new%d.py" % number), number + 1
            self.folder, self.name_box.text = os.path.split(path)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.editor.text)
        except OSError as error:
            self.show("Auto save error: %s\n" % error)
            return
        self.dirty, self.saved_path = False, path
        self.remember(path)
        self.refresh_tabs()

    def redraw_editor(self):
        # Kivy keeps old drawings of the lines, so throw them away
        Cache.remove("textinput.label")
        Cache.remove("textinput.width")
        self.editor._line_options = None
        self.editor._refresh_text(self.editor.text)

    def zoom(self, step):
        size = min(dp(32), max(dp(10), self.editor.font_size + dp(step)))
        self.editor.font_size = self.console.font_size = size
        self.redraw_editor()

    def set_mode(self, mode):
        self.mode = mode
        self.main_box.clear_widgets()
        if not mode:
            self.console.focus = False
            for widget in self.editor_views:
                self.main_box.add_widget(widget)
            return
        self.screen_title.text = mode.title()
        self.main_box.add_widget(self.screen_bar)
        self.main_box.add_widget(self.console)
        self.console.readonly = mode == "output"
        self.console.is_focusable = mode != "output"
        if mode != "output":
            self.need_prompt = True
            Clock.schedule_once(lambda dt: setattr(self.console, "focus", True), 0.3)

    def open_libraries(self):
        from importlib.metadata import distributions, version
        found = {}
        for name in ("requests", "kivy", "pygments", "arabic-reshaper", "python-bidi", "urllib3",
                     "idna", "certifi", "charset-normalizer", "six", "pip"):
            try:
                found[name] = version(name)
            except Exception:
                found[name] = "built in"
        extra = distributions(path=[self.packages_dir()]) if platform == "android" else distributions()
        for item in extra:
            found[item.metadata["Name"]] = item.version

        window = ModalView(size_hint=(0.95, 0.92))
        box = paint(BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(6)), BG)
        cards = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8))
        cards.bind(minimum_height=cards.setter("height"))
        for name in sorted(found, key=str.lower):
            card = paint(BoxLayout(orientation="vertical", size_hint_y=None, height=dp(58),
                                   padding=(dp(14), dp(6))), CARD)
            card.add_widget(text_label(name, font_size=dp(15)))
            card.add_widget(text_label(found[name], font_size=dp(12), color=tuple(ACCENT)))
            cards.add_widget(card)
        scroll = ScrollView()
        scroll.add_widget(cards)
        box.add_widget(text_label("Libraries (%d)" % len(found), size_hint_y=None, height=dp(34)))
        box.add_widget(scroll)
        box.add_widget(Btn(text="Close", size_hint_y=None, height=dp(44),
                           on_release=lambda b: window.dismiss()))
        window.add_widget(box)
        window.open()

    def use_sample(self, name, code):
        self.new()
        if not os.path.exists(os.path.join(self.user_data_dir, name)):
            self.name_box.text = name
        self.editor.text = code
        self.refresh_tabs()

    def interpret(self, line):
        # one line at a time, variables stay until the app closes
        def work():
            try:
                with redirect_stdout(Writer(self.q)), redirect_stderr(Writer(self.q)):
                    self.more = self.shell.push(line)
            except BaseException:
                Writer(self.q).write(traceback.format_exc())

        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()

    def open_samples(self):
        window = ModalView(size_hint=(0.95, 0.92))
        box = paint(BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(8)), BG)
        box.add_widget(text_label("Samples", size_hint_y=None, height=dp(34)))

        def use(name, code):
            window.dismiss()
            self.new()
            if not os.path.exists(os.path.join(self.user_data_dir, name)):
                self.name_box.text = name
            self.editor.text = code
            self.refresh_tabs()

        for name, about, code in SAMPLES:
            card = paint(Row(orientation="vertical", size_hint_y=None, height=dp(62),
                             padding=(dp(14), dp(6))), CARD)
            card.add_widget(text_label(name, font_size=dp(15)))
            card.add_widget(text_label(about, font_size=dp(12), color=tuple(ACCENT)))
            card.bind(on_release=lambda w, n=name, c=code: use(n, c))
            box.add_widget(card)
        box.add_widget(Widget())
        box.add_widget(Btn(text="Close", size_hint_y=None, height=dp(44),
                           on_release=lambda b: window.dismiss()))
        window.add_widget(box)
        window.open()

    def stop_running(self):
        if self.busy():
            self.stop_flag.set()
            self.kill_process()
            if self.running:
                service, activity = self.runner()
                service.stop(activity)
                open(self.data_file("run.done"), "w").close()
                self.running = False
            self.show("\nStopped\n", "FF5555")

    def busy(self):
        return self.running or (self.thread and self.thread.is_alive()) or (self.proc and self.proc.poll() is None)

    def start_process(self, command, shell=False):
        folder = os.path.dirname(sys.executable)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
                   PATH=folder + os.pathsep + os.environ.get("PATH", ""))
        try:
            self.proc = subprocess.Popen(command, shell=shell, env=env, cwd=self.user_data_dir,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
        except OSError as error:
            self.show("Error: %s\n" % error, "FF5555")
            return
        self.thread = threading.Thread(target=self.read_process, args=(self.proc,), daemon=True)
        self.thread.start()

    def kill_process(self):
        if not self.proc or self.proc.poll() is not None:
            return
        if platform == "win":
            # also kill the programs that the command started
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True)
        else:
            self.proc.kill()

    def on_stop(self):
        self.auto_save_tick(0)
        self.kill_process()

    def send_command(self, typed):
        text = typed.strip()
        self.need_prompt = True
        if self.mode == "interpreter":
            if not self.busy():
                self.interpret(typed)
            return
        if not text:
            return
        if self.busy():
            self.show("Press Stop first: something is still running\n", "FF5555")
            return
        words = text.split()
        pip_args = None
        if words[0] in ("pip", "pip3"):
            pip_args = words[1:]
        elif self.mode == "pip":
            pip_args = words if words[0] in ("install", "list", "show", "uninstall") else ["install"] + words
        if pip_args is not None:
            self.run_pip(pip_args)
            return
        command = text
        if self.mode == "terminal" and platform == "win":
            command = "chcp 65001>nul & " + command  # UTF-8, so Arabic is readable
        self.start_process(command, shell=self.mode == "terminal")

    def packages_dir(self):
        return os.path.join(self.user_data_dir, "site-packages")

    def run_pip(self, args):
        if platform != "android":
            self.start_process([sys.executable, "-m", "pip"] + args)
            return
        if args[:1] == ["install"]:
            args = ["install", "--target", self.packages_dir(), "--upgrade", "--only-binary=:all:",
                    "--no-cache-dir", "--progress-bar", "off"] + args[1:]
        elif args[:1] == ["list"]:
            args = ["list", "--path", self.packages_dir()]
        self.thread = threading.Thread(target=self.phone_pip, args=(args,), daemon=True)
        self.thread.start()

    def phone_pip(self, args):
# no separate python on the phone, so pip runs inside the app
try:
writer = Writer(self.q)
with redirect_stdout(writer), redirect_stderr(writer):
from pip._internal.cli.main import main
main(args + ["--disable-pip-version-check"])
except SystemExit:
pass
except BaseException:
self.q.put((traceback.format_exc(), "FF5555"))
def read_process(self, proc):
for line in proc.stdout:
self.q.put((line, "00FF00"))
proc.wait()
def clear(self):
self.console.text = ""
self.console.locked = 0
    def phone_pip(self, args):
        # no separate python on the phone, so pip runs inside the app
        try:
            writer = Writer(self.q)
            with redirect_stdout(writer), redirect_stderr(writer):
                from pip._internal.cli.main import main
                main(args + ["--disable-pip-version-check"])
        except SystemExit:
            pass
        except BaseException:
            self.q.put((traceback.format_exc(), "FF5555"))

    def read_process(self, proc):
        for line in proc.stdout:
            self.q.put((line, "00FF00"))
        proc.wait()

    def clear(self):
        self.console.text = ""
        self.console.locked = 0

    def add_symbol(self, button):
        if button.text in ("\u25c0", "\u25b6", "END"):
            key = {"\u25c0": "cursor_left", "\u25b6": "cursor_right", "END": "cursor_end"}[button.text]
            self.editor.do_cursor_movement(key)
            Clock.schedule_once(lambda dt: setattr(self.editor, "focus", True))
            return
        if button.text in ("COPY", "CUT"):
            picked = self.editor.selection_text or self.picked
            if not picked:
                self.toast("Select some text first")
                return
            Clipboard.copy(picked)
            if button.text == "CUT" and self.editor.selection_text:
                self.editor.delete_selection()
            self.picked = ""
            self.toast("Copied")
            return
        if button.text == "PASTE":
            self.editor.delete_selection()
            self.editor.insert_text(Clipboard.paste())
            Clock.schedule_once(lambda dt: setattr(self.editor, "focus", True))
            return
        if button.text == "ALL":
            self.editor.focus = True
            Clock.schedule_once(lambda dt: self.editor.select_all(), 0.1)
            return
        self.editor.insert_text("    " if button.text == "TAB" else button.text)
        Clock.schedule_once(lambda dt: setattr(self.editor, "focus", True))

    def update_font(self, *args):
        font = FONT if ARABIC.search(self.editor.text) else FONTS[self.font_label]
        if self.editor.font_name != font:
            self.editor.font_name = font

    def show(self, text, color=None):
        self.console.write_output(text)

    def on_start(self):
        # bring back the last file
        self.folder = self.user_data_dir
        try:
            with open(os.path.join(self.user_data_dir, "theme.txt")) as f:
                saved_theme = f.read()
            if saved_theme in THEMES:
                self.theme = saved_theme
        except OSError:
            pass
        self.apply_look()
        self.docs = [dict(folder=self.folder, name=self.name_box.text, text="", saved=None, dirty=False)]
        self.refresh_tabs()
        if platform == "android":
            # installed libraries come first, even if the app has another version
            sys.path.insert(0, self.packages_dir())
            # code that was still running when the app was closed
            if os.path.exists(self.data_file("run.log")) and not os.path.exists(self.data_file("run.done")):
                self.running = self.service_alive()
                if self.running:
                    self.set_mode("output")
        try:
            with open(os.path.join(self.user_data_dir, "autosave.txt")) as f:
                self.auto_save = f.read() == "1"
        except OSError:
            pass
        try:
            with open(os.path.join(self.user_data_dir, "last.txt"), encoding="utf-8") as f:
                last = f.read()
        except OSError:
            return
        if os.path.isfile(last):
            self.load(last)

    def path(self):
        return os.path.join(self.folder, os.path.basename(self.name_box.text.strip()))

    def remember(self, path):
        try:
            with open(os.path.join(self.user_data_dir, "last.txt"), "w", encoding="utf-8") as f:
                f.write(path)
        except OSError:
            pass

    def save(self, quiet=False):
        try:
            path = self.path()
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.editor.text)
            self.remember(path)
            self.dirty, self.saved_path = False, path
            self.refresh_tabs()
            if not quiet:
                self.show("Saved: %s\n" % path)
        except OSError as error:
            self.set_mode("output")
            self.show("Error: %s\n" % error, "FF5555")

    def free_name(self):
        used = {doc.get("name") for doc in self.docs}
        name, number = "new.py", 1
        while name in used or os.path.exists(os.path.join(self.user_data_dir, name)):
            name, number = "new%d.py" % number, number + 1
        return name

    def store(self):
        self.auto_save_tick(0)
        self.docs[self.current] = dict(folder=self.folder, name=self.name_box.text, text=self.editor.text,
                                       saved=self.saved_path, dirty=self.dirty)

    def restore(self, index):
        self.current, self.confirm_close = index, None
        doc = self.docs[index]
        self.folder, self.name_box.text, self.saved_path = doc["folder"], doc["name"], doc["saved"]
        self.editor.text = doc["text"]
        self.editor.cursor = (0, 0)
        self.dirty = doc["dirty"]
        self.refresh_tabs()

    def switch(self, index):
        if index != self.current:
            self.store()
            self.restore(index)

    def blank(self):
        return dict(folder=self.user_data_dir, name=self.free_name(), text="", saved=None, dirty=False)

    def refresh_tabs(self):
        self.doc_bar.clear_widgets()
        for i, doc in enumerate(self.docs):
            active = i == self.current
            name = self.name_box.text if active else doc["name"]
            color = (0.2, 0.4, 0.38, 1) if active else (0.17, 0.17, 0.17, 1)
            self.doc_bar.add_widget(Btn(text=ar(name), color=color, size_hint_x=None, width=dp(100), shorten=True,
                                        on_release=lambda b, n=i: self.switch(n)))
            self.doc_bar.add_widget(Btn(text="?" if self.confirm_close == i else "\u2716", color=color,
                                        size_hint_x=None, width=dp(30),
                                        on_release=lambda b, n=i: self.close_tab(n)))

    def close_tab(self, index, ask=True):
        if index == self.current:
            self.store()
        doc = self.docs[index]
        # unsaved work needs a second tap
        if ask and doc.get("dirty") and doc.get("text", "").strip() and self.confirm_close != index:
            self.confirm_close = index
            self.refresh_tabs()
            return
        del self.docs[index]
        if not self.docs:
            self.current = 0
            self.docs = [self.blank()]
            self.restore(0)
        elif index == self.current:
            self.restore(min(index, len(self.docs) - 1))
        else:
            self.current -= index < self.current
            self.confirm_close = None
            self.refresh_tabs()

    def load(self, path):
        self.store()
        for i, doc in enumerate(self.docs):
            if doc.get("saved") == path:
                self.restore(i)
                return
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except (OSError, ValueError) as error:
            self.show("Error: %s\n" % error, "FF5555")
            return
        folder, name = os.path.split(path)
        doc = dict(folder=folder, name=name, text=text, saved=path, dirty=False)
        if self.editor.text.strip() or self.saved_path:
            self.docs.append(doc)
            self.restore(len(self.docs) - 1)
        else:
            self.docs[self.current] = doc
            self.restore(self.current)
        self.remember(path)

    def delete_file(self, path):
        self.store()  # save first, then delete
        try:
            os.remove(path)
        except OSError:
            return False
        for i, doc in enumerate(self.docs):
            if doc.get("saved") == path:
                doc["dirty"] = False
                if i == self.current:
                    self.dirty, self.saved_path = False, None
                self.close_tab(i, ask=False)
                break
        return True

    def toast(self, text):
        box = ModalView(size_hint=(0.9, None), height=dp(90), pos_hint={"top": 0.9}, background_color=(0, 0, 0, 0.2))
        label = Label(text=ar(text), font_name=FONT, font_size=dp(13), halign="center", valign="middle")
        label.bind(size=label.setter("text_size"))
        box.add_widget(label)
        box.open()
        Clock.schedule_once(lambda dt: box.dismiss(), 2)

    def save_button(self):
        if not self.saved_path:
            self.save_as()
            return
        self.save(quiet=True)
        self.toast("Saved:\n" + self.saved_path if not self.dirty else "Could not save this file")
            def save_as(self):
        window = ModalView(size_hint=(0.95, 0.9))
        box = BoxLayout(orientation="vertical", padding=dp(4), spacing=dp(4))
        chooser = FileChooserListView(path=self.folder)
        name = TextInput(text=self.name_box.text, multiline=False, size_hint_y=None, height=dp(44))

        def go(folder):
            chooser.path = folder

        def save_here(button):
            file_name = os.path.basename(name.text.strip())
            if not file_name:
                return
            path = os.path.join(chooser.path, file_name)
            if os.path.exists(path) and path != self.saved_path and button.text != "Replace?":
                button.text = "Replace?"
                return
            self.folder, self.name_box.text = chooser.path, file_name
            self.save(quiet=True)
            window.dismiss()
            self.toast("Saved:\n" + path if self.saved_path == path else "Cannot save in this folder")

        places = BoxLayout(size_hint_y=None, height=dp(40))
        places.add_widget(Btn(text="My saved files", on_release=lambda b: go(self.user_data_dir)))
        places.add_widget(Btn(text="This device", on_release=lambda b: self.open_device(go, window)))
        buttons = BoxLayout(size_hint_y=None, height=dp(44))
        buttons.add_widget(Btn(text="Cancel", on_release=lambda b: window.dismiss()))
        buttons.add_widget(Btn(text="Save here", color=(0.16, 0.55, 0.33, 1), on_release=save_here))
        title = Label(text="Choose a folder, type a name", font_name=FONT, size_hint_y=None, height=dp(30))
        for widget in (title, places, chooser, name, buttons):
            box.add_widget(widget)
        window.add_widget(box)
        window.open()

    def ai_key_window(self):
        window = ModalView(size_hint=(0.95, None), height=dp(170), pos_hint={"top": 0.95})
        box = paint(BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(6)), CARD)
        field = TextInput(hint_text="Paste your Gemini API key", password=True, multiline=False)

        def keep(button):
            with open(os.path.join(self.user_data_dir, "gemini_key.txt"), "w") as f:
                f.write(field.text.strip())
            window.dismiss()
            self.toast("API key saved on this phone")

        box.add_widget(field)
        box.add_widget(Btn(text="Paste", on_release=lambda b: setattr(field, "text", Clipboard.paste().strip())))
        box.add_widget(Btn(text="Save key", color=(0.16, 0.55, 0.33, 1), on_release=keep))
        window.add_widget(box)
        window.open()

    def chat_window(self):
        try:
            with open(os.path.join(self.user_data_dir, "gemini_key.txt")) as f:
                key = f.read().strip()
        except OSError:
            key = ""
        if not key:
            self.ai_key_window()
            return
        window = ModalView(size_hint=(0.97, 0.9), pos_hint={"top": 0.98}, auto_dismiss=False)
        box = paint(BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(6)), CARD)
        talk = CommandInput(readonly=True, font_name=FONT, font_size=dp(13))
        ask = CommandInput(hint_text="Message", font_name=FONT, size_hint_y=None, height=dp(80))
        buttons = BoxLayout(size_hint_y=None, height=dp(44))

        def redraw():
            talk.text = "\n\n".join(("You: " if m["role"] == "user" else "AI: ") + m["content"]
                                    for m in self.chat)
            talk.cursor = talk.get_cursor_from_index(len(talk.text))

        def done(reply, ok):
            self.waiting = False
            if ok:
                self.chat.append({"role": "assistant", "content": reply})
                redraw()
            else:
                ask.text = self.chat.pop()["content"]
                redraw()
                talk.text += "\n\n" + reply

        def work(history, file_text):
            try:
                reply, ok = chat_ai(key, history, file_text), True
            except Exception as error:
                reply, ok = "Error: %s" % error, False
            Clock.schedule_once(lambda dt: done(reply, ok))

        def send(button):
            if self.waiting or not ask.text.strip():
                return
            self.waiting = True
            self.chat.append({"role": "user", "content": ask.text.strip()})
            ask.text = ""
            redraw()
            talk.text += "\n\n..."
            history = self.chat[-9:]
            threading.Thread(target=work, args=(history, self.editor.text), daemon=True).start()

        def apply(button):
            replies = [m["content"] for m in self.chat if m["role"] == "assistant"]
            new_text = code_from(replies[-1]) if replies else None
            if new_text:
                self.editor.text = new_text
                window.dismiss()
            else:
                self.toast("No code in the last answer")

        buttons.add_widget(Btn(text="Close", on_release=lambda b: window.dismiss()))
        buttons.add_widget(Btn(text="Apply code", on_release=apply))
        buttons.add_widget(Btn(text="Send", color=(0.16, 0.55, 0.33, 1), on_release=send))
        for widget in (talk, ask, buttons):
            box.add_widget(widget)
        window.add_widget(box)
        redraw()
        window.open()

    def ai_window(self):
        try:
            with open(os.path.join(self.user_data_dir, "gemini_key.txt")) as f:
                key = f.read().strip()
        except OSError:
            key = ""
        if not key:
            self.ai_key_window()
            return
        window = ModalView(size_hint=(0.95, 0.85), pos_hint={"top": 0.97}, auto_dismiss=False)
        box = paint(BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(6)), CARD)
        wish = TextInput(hint_text="What should change?", size_hint_y=None, height=dp(90), font_name=FONT)
        result = TextInput(readonly=True, font_name=FONT, font_size=dp(12))
        buttons = BoxLayout(size_hint_y=None, height=dp(44))
        state = {"code": None, "open": True}
        before = self.editor.text

        def show(reply):
            if not state["open"]:
                return
            state["code"] = code_from(reply)
            result.text = state["code"] or reply
            send.text = "Send"

        def work(instruction):
            try:
                reply = ask_ai(key, instruction, before)
            except Exception as error:
                reply = "Error: %s" % error
            Clock.schedule_once(lambda dt: show(reply))

        def start(button):
            if button.text == "Send" and wish.text.strip():
                button.text = "Waiting..."
                state["code"] = None
                threading.Thread(target=work, args=(wish.text,), daemon=True).start()

        def apply(button):
            if state["code"]:
                self.editor.text = state["code"]
                close()

        def close(*args):
            state["open"] = False
            window.dismiss()

        send = Btn(text="Send", on_release=start)
        buttons.add_widget(Btn(text="Cancel", on_release=close))
        buttons.add_widget(send)
        buttons.add_widget(Btn(text="Apply", color=(0.16, 0.55, 0.33, 1), on_release=apply))
        for widget in (wish, result, buttons):
            box.add_widget(widget)
        window.add_widget(box)
        window.open()

    def open_file(self):
        window = ModalView(size_hint=(0.95, 0.9))
        box = BoxLayout(orientation="vertical", padding=dp(4), spacing=dp(4))
        chooser = FileChooserListView(
            path=self.user_data_dir,
            filters=[lambda folder, name: name.endswith((".py", ".txt"))
                     and os.path.basename(name) not in ("_run.py", "last.txt")])

        def open_selected(*args):
            if chooser.selection:
                self.load(chooser.selection[0])
                window.dismiss()

        def go(folder):
            chooser.path = folder

        places = BoxLayout(size_hint_y=None, height=dp(40))
        places.add_widget(Btn(text="My saved files", on_release=lambda b: go(self.user_data_dir)))
        places.add_widget(Btn(text="This device", on_release=lambda b: self.open_device(go, window)))
        places.add_widget(Btn(text="App folder",
                              on_release=lambda b: go(os.path.dirname(os.path.abspath(__file__)))))
        buttons = BoxLayout(size_hint_y=None, height=dp(44))

        def delete_selected(button):
            if not chooser.selection:
                return
            if button.text != "Sure?":
                button.text = "Sure?"
            elif self.delete_file(chooser.selection[0]):
                button.text = "Delete"
                chooser.selection = []
                chooser._update_files()
            else:
                button.text = "Not allowed"

        buttons.add_widget(Btn(text="Delete", color=(0.55, 0.2, 0.2, 1), on_release=delete_selected))
        buttons.add_widget(Btn(text="Cancel", on_release=lambda b: window.dismiss()))
        buttons.add_widget(Btn(text="Open", color=(0.16, 0.55, 0.33, 1), on_release=open_selected))
        for widget in (places, chooser, buttons):
            box.add_widget(widget)
        window.add_widget(box)
        window.open()

    def open_device(self, go, window):
        if platform != "android":
            go(os.path.expanduser("~"))
            return
        from jnius import autoclass
        if autoclass("android.os.Build$VERSION").SDK_INT >= 30:
            if not autoclass("android.os.Environment").isExternalStorageManager():
                activity = autoclass("org.kivy.android.PythonActivity").mActivity
                intent = autoclass("android.content.Intent")(
                    "android.settings.MANAGE_APP_ALL_FILES_ACCESS_PERMISSION")
                intent.setData(autoclass("android.net.Uri").parse("package:" + activity.getPackageName()))
window.dismiss()
activity.startActivity(intent)
return
else:
from android.permissions import Permission, check_permission, request_permissions
if not check_permission(Permission.READ_EXTERNAL_STORAGE):
request_permissions([Permission.READ_EXTERNAL_STORAGE, Permission.WRITE_EXTERNAL_STORAGE])
return
go("/storage/emulated/0")
def new(self):
self.store()
self.docs.append(self.blank())
self.restore(len(self.docs) - 1)
def run_or_stop(self):
if self.running and not self.service_alive():
self.running = False
if self.busy():
self.stop_running()
self.set_mode("output")
return
fixed = auto_fix_code(self.editor.text)
auto_fixed = False
if fixed != self.editor.text:
self.editor.text = fixed
auto_fixed = True
self.clear()
self.set_mode("output")
if auto_fixed:
self.show("Auto-fixed minor formatting issues\n")
self.stop_flag.clear()
if platform in ("win", "linux", "macosx"):
script = os.path.join(self.user_data_dir, "_run.py")
with open(script, "w", encoding="utf-8") as f:
f.write(self.editor.text)
self.start_process([sys.executable, script])
else:
self.show("Starting...\n")
Clock.schedule_once(lambda dt: self.start_service(), 0.05)
def data_file(self, name):
return os.path.join(self.user_data_dir, name)
def runner(self):
from jnius import autoclass
activity = autoclass("org.kivy.android.PythonActivity").mActivity
return autoclass(activity.getPackageName() + ".ServiceRunner"), activity
def start_service(self):
with open(self.data_file("_run.py"), "w", encoding="utf-8") as f:
f.write(self.editor.text)
open(self.data_file("run.log"), "w").close()
if os.path.exists(self.data_file("run.done")):
os.remove(self.data_file("run.done"))
service, activity = self.runner()
service.start(activity, self.user_data_dir)
self.running, self.log_position = True, 0
self.started = time.time()
def service_alive(self):
from jnius import autoclass
activity = self.runner()[1]
context = autoclass("android.content.Context")
services = activity.getSystemService(context.ACTIVITY_SERVICE).getRunningServices(100)
return any(services.get(i).service.getClassName().endswith("ServiceRunner")
for i in range(services.size()))
def read_log(self):
done = os.path.exists(self.data_file("run.done"))
try:
with open(self.data_file("run.log"), encoding="utf-8", errors="replace") as f:
f.seek(self.log_position)
text = f.read(4000)
self.log_position = f.tell()
except OSError:
return
if text:
self.show(text)
elif done:
self.running = False
elif time.time() - self.started > 8 and not self.service_alive():
self.running = False
self.show("The background service stopped or did not start\n")
def update_output(self, dt):
for _ in range(50):
if self.q.empty():
break
self.show(*self.q.get())
if self.running:
self.read_log()
if self.need_prompt and self.mode in ("terminal", "pip", "interpreter") and self.q.empty() and not self.busy():
self.need_prompt = False
self.show({"terminal": "$ ", "pip": "pip> "}.get(self.mode, "... " if self.more else ">>> "))
shape, title = ("stop", "Stop") if self.busy() else ("play", "Run")
if self.run_button.shape != shape:
self.run_button.label.text = title
self.run_button.set_look(shape=shape)
if name == "main":
IDEApp().run()
