import asyncio
import importlib
import os
import re
import sys
import queue
import threading
import subprocess
import traceback
from contextlib import redirect_stdout

from kivy.config import Config

Config.set("input", "mouse", "mouse,disable_multitouch")

import arabic_reshaper
from bidi.algorithm import get_display
from kivy.app import App
from kivy.cache import Cache
from kivy.core.clipboard import Clipboard
from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, Rectangle, RoundedRectangle, Triangle
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.widget import Widget
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.codeinput import CodeInput
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.utils import platform
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.utils import escape_markup
from pygments.lexers import PythonLexer, TextLexer

ARABIC = re.compile("[\u0600-\u06FF]")
FONT = "DejaVuSans"


def get_app_version():
    if platform == "android":
        try:
            from jnius import autoclass
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            context = PythonActivity.mActivity
            pm = context.getPackageManager()
            pkg_info = pm.getPackageInfo(context.getPackageName(), 0)
            return str(pkg_info.versionName)
        except Exception:
            pass
    try:
        spec_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "buildozer.spec")
        if os.path.isfile(spec_path):
            with open(spec_path, encoding="utf-8") as f:
                for line in f:
                    if line.strip().startswith("version"):
                        return line.split("=", 1)[1].strip()
    except Exception:
        pass
    return "0.1"


def ar(text):
    if not ARABIC.search(text):
        return text
    return get_display(arabic_reshaper.reshape(text))


class Btn(Button):
    def __init__(self, color=(0.17, 0.17, 0.17, 1), **kwargs):
        super().__init__(background_normal="", background_down="",
                         background_color=(0, 0, 0, 0), font_name=FONT, **kwargs)
        with self.canvas.before:
            Color(*color)
            self.box = RoundedRectangle(radius=[dp(4)])
        self.bind(pos=self.redraw, size=self.redraw)

    def redraw(self, *args):
        self.box.pos = (self.x + dp(1), self.y + dp(1))
        self.box.size = (self.width - dp(2), self.height - dp(2))


BG = (0.08, 0.09, 0.11, 1)
CARD = (0.15, 0.17, 0.21, 1)
ACCENT = (0.35, 0.85, 0.72, 1)


def paint(widget, color, radius=12):
    with widget.canvas.before:
        Color(*color)
        box = RoundedRectangle(radius=[dp(radius)])
    widget.bind(pos=lambda w, v: setattr(box, "pos", v),
                size=lambda w, v: setattr(box, "size", v))
    return widget


def text_label(text, **kwargs):
    label = Label(text=ar(text), font_name=FONT, halign="left", valign="middle", **kwargs)
    label.bind(size=label.setter("text_size"))
    return label
SHAPES = {
    "menu": [(1, 8, 9, 8), (1, 5, 9, 5), (1, 2, 9, 2)],
    "new": [(5, 1, 5, 9), (1, 5, 9, 5)],
    "open": [(1, 2, 1, 8, 4, 8, 5, 7, 9, 7, 9, 2, 1, 2)],
    "save": [(1, 1, 1, 9, 7, 9, 9, 7, 9, 1, 1, 1), (3, 9, 3, 6, 7, 6, 7, 9), (3, 1, 3, 4, 7, 4, 7, 1)],
    "files": [(1, 6, 5, 9, 9, 6), (2, 7, 2, 1, 8, 1, 8, 7)],
    "tools": [(0.5, 1.5, 0.5, 8.5, 9.5, 8.5, 9.5, 1.5, 0.5, 1.5), (2.5, 6.5, 4, 5, 2.5, 3.5), (5, 3.5, 7.5, 3.5)],
    "settings": [(1, 7.5, 9, 7.5), (1, 2.5, 9, 2.5), (3, 6, 3, 9), (7, 1, 7, 4)],
    "project": [(1, 5, 5, 9, 9, 5), (2, 6, 2, 1, 8, 1, 8, 6)],
    "assistant": [(1, 2, 1, 9, 9, 9, 9, 2, 5, 2, 2, 0.5, 2, 2, 1, 2), (3.5, 5.5, 6.5, 5.5)],
    "analysis": [(3.5, 8, 0.5, 5, 3.5, 2), (6.5, 8, 9.5, 5, 6.5, 2)],
    "appearance": [(1, 6, 1, 9, 9, 9, 9, 6, 1, 6), (1, 1, 1, 4, 9, 4, 9, 1, 1, 1)],
    "editor": [(2, 1, 1, 3, 7, 9, 9, 7, 3, 1, 1, 1)],
    "about": [(3, 0.5, 7, 0.5, 9.5, 3, 9.5, 7, 7, 9.5, 3, 9.5, 0.5, 7, 0.5, 3, 3, 0.5),
              (5, 7.5, 5, 4), (5, 2.5, 5, 2.7)],
    "share": [(2, 5, 8, 8.5), (2, 5, 8, 1.5), (1.5, 5, 2.5, 5), (7.5, 8.5, 8.5, 8.5), (7.5, 1.5, 8.5, 1.5)],
    "back": [(8, 5, 2, 5), (5, 8, 2, 5, 5, 2)],
}

CODE_SCHEMES = ["monokai", "dracula", "native", "vim"]
BACKGROUNDS = {"Graphite": (0.12, 0.13, 0.15, 1), "Deep Sea": (0.07, 0.13, 0.17, 1),
               "Night": (0.04, 0.04, 0.06, 1),
               "White": (1, 1, 1, 1)}
THEMES = {"Dark": (0.08, 0.09, 0.11, 1), "Black": (0, 0, 0, 1)}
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
        self.label = Label(text=title, font_name=FONT, font_size=sp(11), color=tint)
        self.add_widget(self.label)
        self.bind(pos=self.draw, size=self.draw)

    def draw(self, *args):
        self.label.pos, self.label.size = (self.x, self.y), (self.width, dp(20))
        u = dp(2)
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


class Editor(CodeInput):
    auto_indent = True

    def _create_line_label(self, text, hint=False):
        if ARABIC.search(text):
            return arabic_texture(self, text)
        return super()._create_line_label(text, hint)

    def insert_text(self, substring, from_undo=False):
        if substring == "\n" and self.auto_indent:
            line = self.text[:self.cursor_index()].split("\n")[-1]
            indent = line[:len(line) - len(line.lstrip())]
            if line.rstrip().endswith(":"):
                indent += "    "
            substring += indent
        return super().insert_text(substring, from_undo=from_undo)


class Writer:
    def __init__(self, q):
        self.q = q

    def write(self, text):
        self.q.put((text, "00FF00"))
        return len(text)

    def flush(self):
        pass
class IDEApp(App):
    def build(self):
        if platform in ("win", "linux", "macosx"):
            Window.size = (400, 600)
        Window.clearcolor = (0.1, 0.1, 0.1, 1)
        Window.softinput_mode = "below_target"
        self.q = queue.Queue(maxsize=500)
        self.term_q = queue.Queue(maxsize=500)
        self.stop_flag = threading.Event()
        self.thread = self.proc = self.mode = None
        self.log = []
        self.term_log = []
        self.dirty = self.auto_save = False
        self.font_label, self.theme = "Roboto Mono", "Dark"
        self.code_scheme, self.editor_scheme = "monokai", "Graphite"
        self.saved_path = None
        self.app_version = get_app_version()

        root = self.main_box = BoxLayout(orientation="vertical", padding=0, spacing=dp(2))

        top = BoxLayout(size_hint_y=None, height=dp(52))
        top.add_widget(self.icon_button("menu", "Menu", self.open_menu))
        self.name_box = TextInput(text="test.py", multiline=False, background_normal="", background_active="",
                                  background_color=(0.12, 0.12, 0.12, 1), foreground_color=(1, 1, 1, 1),
                                  cursor_color=(1, 1, 1, 1), padding=(dp(8), dp(12)))
        top.add_widget(self.name_box)
        top.add_widget(self.icon_button("new", "New", self.new))
        top.add_widget(self.icon_button("open", "Open", self.open_file))
        top.add_widget(self.icon_button("save", "Save", self.save))
        self.run_button = self.icon_button("play", "Run", self.run_or_stop, tint=(0.35, 0.85, 0.45, 1))
        top.add_widget(self.run_button)
        root.add_widget(top)

        self.editor = Editor(lexer=PythonLexer(), style_name="monokai", foreground_color=(1, 1, 1, 1),
                             background_normal="", background_active="",
                             background_color=(0.12, 0.12, 0.12, 1), cursor_color=(1, 1, 1, 1),
                             font_size=sp(14), size_hint_y=0.65,
                             text='print("أهلا بك في DF Python")\n')
        root.add_widget(self.editor)
        self.editor.bind(text=self.update_font)
        self.editor.bind(text=self.mark_dirty)
        Clock.schedule_interval(self.auto_save_tick, 3)
        self.update_font()

        bar = BoxLayout(size_hint_x=None)
        bar.bind(minimum_width=bar.setter("width"))
        for symbol in ["TAB", ":", "(", ")", "[", "]", '"', "'", "=", "#", "_"]:
            bar.add_widget(Btn(text=symbol, size_hint_x=None, width=dp(38), on_release=self.add_symbol))
        bar_scroll = ScrollView(size_hint_y=None, height=dp(34), do_scroll_y=False, bar_width=0)
        bar_scroll.add_widget(bar)
        root.add_widget(bar_scroll)

        self.output = Label(markup=True, font_name=FONT, size_hint_y=None,
                            halign="left", valign="top")
        self.output.bind(width=lambda w, v: setattr(w, "text_size", (v, None)),
                         texture_size=lambda w, v: setattr(w, "height", v[1]))
        out_scroll = self.out_scroll = ScrollView(size_hint_y=0.35)
        out_scroll.add_widget(self.output)
        root.add_widget(out_scroll)

        Clock.schedule_interval(self.update_output, 0.1)
        return root

    def tool_button(self, text, action, **kwargs):
        return Btn(text=text, halign="center", font_size=sp(11), size_hint_x=None,
                   width=dp(54), on_release=lambda *a: action(), **kwargs)

    def icon_button(self, shape, title, action, **kwargs):
        return IconButton(shape, title, size_hint_x=None, width=dp(46),
                          on_release=lambda *a: action(), **kwargs)

    def apply_look(self):
        Window.clearcolor = THEMES[self.theme]
        white = self.editor_scheme == "White"
        self.editor.ink = (0.1, 0.1, 0.1, 1) if white else (1, 1, 1, 1)
        self.editor.cursor_color = self.editor.ink
        self.editor.style_name = "friendly" if white else self.code_scheme
        self.editor.background_color = BACKGROUNDS[self.editor_scheme]
        self.update_font()
        self.redraw_editor()

    def check_code(self):
        try:
            compile(self.editor.text, self.name_box.text, "exec")
            self.show("No syntax errors\n")
        except (SyntaxError, ValueError) as error:
            self.show("Line %s: %s\n" % (getattr(error, "lineno", "?"), getattr(error, "msg", error)), "FF5555")

    def count_code(self):
        self.show("Lines: %d   Characters: %d\n" % (len(self.editor.text.split("\n")), len(self.editor.text)))

    def share_code(self):
        Clipboard.copy(self.editor.text)
        self.show("Code copied\n")
class IDEApp(App):
    def build(self):
        if platform in ("win", "linux", "macosx"):
            Window.size = (400, 600)
        Window.clearcolor = (0.1, 0.1, 0.1, 1)
        Window.softinput_mode = "below_target"
        self.q = queue.Queue(maxsize=500)
        self.term_q = queue.Queue(maxsize=500)
        self.stop_flag = threading.Event()
        self.thread = self.proc = self.mode = None
        self.log = []
        self.term_log = []
        self.dirty = self.auto_save = False
        self.font_label, self.theme = "Roboto Mono", "Dark"
        self.code_scheme, self.editor_scheme = "monokai", "Graphite"
        self.saved_path = None
        self.app_version = get_app_version()

        root = self.main_box = BoxLayout(orientation="vertical", padding=0, spacing=dp(2))

        top = BoxLayout(size_hint_y=None, height=dp(52))
        top.add_widget(self.icon_button("menu", "Menu", self.open_menu))
        self.name_box = TextInput(text="test.py", multiline=False, background_normal="", background_active="",
                                  background_color=(0.12, 0.12, 0.12, 1), foreground_color=(1, 1, 1, 1),
                                  cursor_color=(1, 1, 1, 1), padding=(dp(8), dp(12)))
        top.add_widget(self.name_box)
        top.add_widget(self.icon_button("new", "New", self.new))
        top.add_widget(self.icon_button("open", "Open", self.open_file))
        top.add_widget(self.icon_button("save", "Save", self.save))
        self.run_button = self.icon_button("play", "Run", self.run_or_stop, tint=(0.35, 0.85, 0.45, 1))
        top.add_widget(self.run_button)
        root.add_widget(top)

        self.editor = Editor(lexer=PythonLexer(), style_name="monokai", foreground_color=(1, 1, 1, 1),
                             background_normal="", background_active="",
                             background_color=(0.12, 0.12, 0.12, 1), cursor_color=(1, 1, 1, 1),
                             font_size=sp(14), size_hint_y=0.65,
                             text='print("أهلا بك في DF Python")\n')
        root.add_widget(self.editor)
        self.editor.bind(text=self.update_font)
        self.editor.bind(text=self.mark_dirty)
        Clock.schedule_interval(self.auto_save_tick, 3)
        self.update_font()

        bar = BoxLayout(size_hint_x=None)
        bar.bind(minimum_width=bar.setter("width"))
        for symbol in ["TAB", ":", "(", ")", "[", "]", '"', "'", "=", "#", "_"]:
            bar.add_widget(Btn(text=symbol, size_hint_x=None, width=dp(38), on_release=self.add_symbol))
        bar_scroll = ScrollView(size_hint_y=None, height=dp(34), do_scroll_y=False, bar_width=0)
        bar_scroll.add_widget(bar)
        root.add_widget(bar_scroll)

        self.output = Label(markup=True, font_name=FONT, size_hint_y=None,
                            halign="left", valign="top")
        self.output.bind(width=lambda w, v: setattr(w, "text_size", (v, None)),
                         texture_size=lambda w, v: setattr(w, "height", v[1]))
        out_scroll = self.out_scroll = ScrollView(size_hint_y=0.35)
        out_scroll.add_widget(self.output)
        root.add_widget(out_scroll)

        Clock.schedule_interval(self.update_output, 0.1)
        return root

    def tool_button(self, text, action, **kwargs):
        return Btn(text=text, halign="center", font_size=sp(11), size_hint_x=None,
                   width=dp(54), on_release=lambda *a: action(), **kwargs)

    def icon_button(self, shape, title, action, **kwargs):
        return IconButton(shape, title, size_hint_x=None, width=dp(46),
                          on_release=lambda *a: action(), **kwargs)

    def apply_look(self):
        Window.clearcolor = THEMES[self.theme]
        white = self.editor_scheme == "White"
        self.editor.ink = (0.1, 0.1, 0.1, 1) if white else (1, 1, 1, 1)
        self.editor.cursor_color = self.editor.ink
        self.editor.style_name = "friendly" if white else self.code_scheme
        self.editor.background_color = BACKGROUNDS[self.editor_scheme]
        self.update_font()
        self.redraw_editor()

    def check_code(self):
        try:
            compile(self.editor.text, self.name_box.text, "exec")
            self.show("No syntax errors\n")
        except (SyntaxError, ValueError) as error:
            self.show("Line %s: %s\n" % (getattr(error, "lineno", "?"), getattr(error, "msg", error)), "FF5555")

    def count_code(self):
        self.show("Lines: %d   Characters: %d\n" % (len(self.editor.text.split("\n")), len(self.editor.text)))

    def share_code(self):
        Clipboard.copy(self.editor.text)
        self.show("Code copied\n")
            def open_menu(self):
        menu = ModalView(size_hint=(0.88, 1), pos_hint={"x": 0}, background="", background_color=(0, 0, 0, 0))
        root = paint(BoxLayout(orientation="vertical", spacing=dp(8), padding=(0, dp(10))), BG, 0)
        grey = (0.68, 0.71, 0.77, 1)

        def run(action):
            menu.dismiss()
            action()

        holder = BoxLayout(size_hint_y=None, height=dp(112), padding=(dp(12), 0))
        card = paint(BoxLayout(padding=dp(12)), CARD)
        info = BoxLayout(orientation="vertical")
        info.add_widget(text_label(self.name_box.text + ("*" if self.dirty else ""), font_size=sp(16)))
        for line in ("unsaved" if self.dirty else "saved",
                     "Line %d/%d" % (self.editor.cursor_row + 1, len(self.editor.text.split("\n"))),
                     "Column %d" % (self.editor.cursor_col + 1)):
            info.add_widget(text_label(line, color=grey, font_size=sp(12)))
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
            paint(line, (0.11, 0.13, 0.16, 1), 0)
            line.add_widget(text_label(title, font_size=sp(14)))
            if control:
                line.add_widget(control)
            elif value:
                right = text_label(value, color=grey, size_hint_x=0.8)
                right.halign = "right"
                line.add_widget(right)
            if action:
                line.bind(on_release=lambda w: action())
            page.add_widget(line)

        def header(title):
            line = paint(BoxLayout(size_hint_y=None, height=dp(40), padding=(dp(12), 0)), CARD)
            line.add_widget(text_label(title, color=ACCENT, font_size=sp(15)))
            page.add_widget(line)

        def choose(attribute, options):
            setattr(self, attribute, after(getattr(self, attribute), options))
            self.apply_look()
            show_sub("Appearance")

        def show_sub(name):
            page.clear_widgets()
            for button in subtabs.children:
                button.set_look(tint=ACCENT if button.shape == name.lower() else (0.92, 0.94, 0.97, 1))
            header(name)
            if name == "Appearance":
                row("Font", value=self.font_label, action=lambda: choose("font_label", FONTS))
                size = BoxLayout(size_hint_x=None, width=dp(120))
                number = Label(text=str(int(round(self.editor.font_size / sp(1)))))

                def change(step):
                    self.zoom(step)
                    number.text = str(int(round(self.editor.font_size / sp(1))))

                size.add_widget(Btn(text="-", on_release=lambda b: change(-1)))
                size.add_widget(number)
                size.add_widget(Btn(text="+", on_release=lambda b: change(1)))
                row("Font Size", control=size)
                row("Auto Save", control=Toggle(self.auto_save, lambda v: setattr(self, "auto_save", v)))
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
                row("App", value="DF Python")
                row("Version", value=self.app_version)
                row("Python", value=sys.version.split()[0])

        def show_tab(name):
            for button in tabs.children:
                on = button.shape == name.lower()
                button.set_look(tint=ACCENT if on else (0.92, 0.94, 0.97, 1), selected=on)
            page.clear_widgets()
            subtabs.clear_widgets()
            subtabs.height = dp(56) if name == "Settings" else 0
            subtabs.opacity = 1 if name == "Settings" else 0
            if name == "Settings":
                for sub in ("Appearance", "Editor", "About"):
                    subtabs.add_widget(IconButton(sub.lower(), sub, on_release=lambda b, n=sub: show_sub(n)))
                show_sub("Appearance")
                return
            header(name)
            items = {
                "Project": [("New file", self.new), ("Open file", self.open_file), ("Save", self.save)],
                "Assistant": [("AI helper: not added yet", None)],
                "Analysis": [("Check for errors", self.check_code), ("Count lines", self.count_code)],
                "Tools": [("Terminal", lambda: self.open_fullscreen_tool("terminal")),
                          ("Pip", lambda: self.open_fullscreen_tool("pip")),
                          ("Clear output", self.clear)],
            }
            for title, action in items[name]:
                row(title, action=(lambda a=action: run(a)) if action else None)

        for name in ("Project", "Assistant", "Analysis", "Tools", "Settings"):
            tabs.add_widget(IconButton(name.lower(), name, on_release=lambda b, n=name: show_tab(n)))
        for widget in (tabs, subtabs, page, Widget()):
            root.add_widget(widget)
        show_tab("Settings")
        menu.add_widget(root)
        menu.open()
    def set_colors(self, on):
        self.editor.lexer = PythonLexer() if on else TextLexer()
        self.redraw_editor()

    def mark_dirty(self, *args):
        self.dirty = True

    def auto_save_tick(self, dt):
        if self.auto_save and self.dirty and self.path() == self.saved_path:
            self.save(quiet=True)

    def redraw_editor(self):
        Cache.remove("textinput.label")
        Cache.remove("textinput.width")
        self.editor._line_options = None
        self.editor._refresh_text(self.editor.text)

    def zoom(self, step):
        current = int(round(self.editor.font_size / sp(1)))
        new_size = min(40, max(10, current + step))
        self.editor.font_size = self.output.font_size = sp(new_size)
        self.redraw_editor()

    def open_fullscreen_tool(self, mode):
        self.mode = mode
        modal = ModalView(size_hint=(1, 1), background="", background_color=(0, 0, 0, 0))
        root = paint(BoxLayout(orientation="vertical", spacing=dp(4), padding=dp(6)), BG, 0)

        header = paint(BoxLayout(size_hint_y=None, height=dp(52), padding=(dp(8), 0), spacing=dp(8)), CARD, 8)
        title_txt = "Terminal" if mode == "terminal" else "Pip Package Manager"
        header.add_widget(IconButton("back", "Back", size_hint_x=None, width=dp(48),
                                     on_release=lambda b: modal.dismiss()))
        header.add_widget(text_label(title_txt, color=ACCENT, font_size=sp(16)))
        header.add_widget(Btn(text="Clear", size_hint_x=None, width=dp(60),
                              color=(0.25, 0.28, 0.34, 1), on_release=lambda b: clear_term()))
        root.add_widget(header)

        term_out = Label(markup=True, font_name=FONT, font_size=sp(13), size_hint_y=None,
                         halign="left", valign="top")
        term_out.bind(width=lambda w, v: setattr(w, "text_size", (v, None)),
                      texture_size=lambda w, v: setattr(w, "height", v[1]))
        term_scroll = ScrollView(size_hint_y=1)
        term_scroll.add_widget(term_out)
        out_card = paint(BoxLayout(padding=dp(10)), (0.05, 0.06, 0.08, 1), 8)
        out_card.add_widget(term_scroll)
        root.add_widget(out_card)

        input_row = paint(BoxLayout(size_hint_y=None, height=dp(48), padding=dp(4), spacing=dp(6)), CARD, 8)
        cmd_box = CommandInput(font_name=FONT, multiline=False, background_normal="", background_active="",
                               background_color=(0.12, 0.14, 0.17, 1), foreground_color=(1, 1, 1, 1),
                               cursor_color=ACCENT, font_size=sp(14), text_validate_unfocus=False,
                               hint_text="Enter shell command..." if mode == "terminal" else "Library name (e.g. discord.py-self)...")

        def show_term(text, color="00FF00"):
            if self.term_log and self.term_log[-1][1] == color:
                self.term_log[-1][0] += text
            else:
                self.term_log.append([text, color])
            self.term_log = self.term_log[-40:]
            self.term_log[-1][0] = self.term_log[-1][0][-3000:]
            parts = ["[color=%s]%s[/color]" % (c, escape_markup("\n".join(ar(l) for l in ch.split("\n"))))
                     for ch, c in self.term_log]
            term_out.text = "".join(parts)
            Clock.schedule_once(lambda dt: setattr(term_scroll, "scroll_y", 0) if term_out.height > term_scroll.height else None)

        def clear_term():
            self.term_log = []
            term_out.text = ""

        def run_cmd(*args):
            text = cmd_box.text.strip()
            if not text:
                return
            if self.busy():
                show_term("Another process is running...\n", "FF5555")
                return
            cmd_box.text = ""
            if mode == "terminal":
                command = "chcp 65001>nul & " + text if platform == "win" else text
            else:
                command = [sys.executable, "-m", "pip", "install",
                           "--target", self.custom_libs, "--upgrade", "--force-reinstall"] + text.split()
            show_term("$ %s\n" % text, "FFD866")
            self.start_process(command, shell=(mode == "terminal"), target_q=self.term_q)

        cmd_box.bind(on_text_validate=run_cmd)
        run_btn = Btn(text="Run" if mode == "terminal" else "Install", size_hint_x=None, width=dp(72),
                      color=(0.18, 0.55, 0.42, 1), on_release=run_cmd)
        input_row.add_widget(cmd_box)
        input_row.add_widget(run_btn)
        root.add_widget(input_row)

        def pump_term(dt):
            for _ in range(50):
                if self.term_q.empty():
                    break
                show_term(*self.term_q.get())

        ev = Clock.schedule_interval(pump_term, 0.1)
        modal.bind(on_dismiss=lambda *a: (ev.cancel(), setattr(self, "mode", None)))
        modal.add_widget(root)
        modal.open()
        show_term("--- %s Ready ---\n" % title_txt, "35D9B8")
    def busy(self):
        return (self.thread and self.thread.is_alive()) or (self.proc and self.proc.poll() is None)

    def start_process(self, command, shell=False, target_q=None):
        q_to_use = target_q or self.q
        folder = os.path.dirname(sys.executable)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1",
                   PATH=folder + os.pathsep + os.environ.get("PATH", ""))
        try:
            self.proc = subprocess.Popen(command, shell=shell, env=env, cwd=self.user_data_dir,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
        except OSError as error:
            q_to_use.put(("Error: %s\n" % error, "FF5555"))
            return
        self.thread = threading.Thread(target=self.read_process, args=(self.proc, q_to_use), daemon=True)
        self.thread.start()

    def kill_process(self):
        if not self.proc or self.proc.poll() is not None:
            return
        if platform == "win":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True)
        else:
            self.proc.kill()

    def on_stop(self):
        self.kill_process()

    def read_process(self, proc, target_q):
        for line in proc.stdout:
            target_q.put((line, "00FF00"))
        proc.wait()
        importlib.invalidate_caches()
        if "discord" in sys.modules:
            del sys.modules["discord"]

    def clear(self):
        self.log = []
        self.output.text = ""

    def add_symbol(self, button):
        self.editor.insert_text("    " if button.text == "TAB" else button.text)
        Clock.schedule_once(lambda dt: setattr(self.editor, "focus", True))

    def update_font(self, *args):
        font = FONT if ARABIC.search(self.editor.text) else FONTS[self.font_label]
        if self.editor.font_name != font:
            self.editor.font_name = font

    def show(self, text, color="00FF00"):
        if self.log and self.log[-1][1] == color:
            self.log[-1][0] += text
        else:
            self.log.append([text, color])
        self.log = self.log[-20:]
        self.log[-1][0] = self.log[-1][0][-2000:]
        parts = []
        for chunk, c in self.log:
            body = "\n".join(ar(line) for line in chunk.split("\n"))
            parts.append("[color=%s]%s[/color]" % (c, escape_markup(body)))
        self.output.text = "".join(parts)
        Clock.schedule_once(self.scroll_to_end)

    def scroll_to_end(self, *args):
        if self.output.height > self.out_scroll.height:
            self.out_scroll.scroll_y = 0

    def on_start(self):
        self.custom_libs = os.path.join(self.user_data_dir, "user_packages")
        os.makedirs(self.custom_libs, exist_ok=True)
        if self.custom_libs not in sys.path:
            sys.path.insert(0, self.custom_libs)
        self.folder = self.user_data_dir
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
            if not quiet:
                self.show("Saved: %s\n" % path)
        except OSError as error:
            self.show("Error: %s\n" % error, "FF5555")

    def load(self, path):
        try:
            with open(path, encoding="utf-8") as f:
                self.editor.text = f.read()
        except (OSError, ValueError) as error:
            self.show("Error: %s\n" % error, "FF5555")
            return
        self.folder, self.name_box.text = os.path.split(path)
        self.dirty, self.saved_path = False, path
        self.remember(path)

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
        places.add_widget(Btn(text="This device", on_release=lambda b: go(os.path.expanduser("~"))))
        places.add_widget(Btn(text="App folder",
                              on_release=lambda b: go(os.path.dirname(os.path.abspath(__file__)))))
        buttons = BoxLayout(size_hint_y=None, height=dp(44))
        buttons.add_widget(Btn(text="Cancel", on_release=lambda b: window.dismiss()))
        buttons.add_widget(Btn(text="Open", color=(0.16, 0.55, 0.33, 1), on_release=open_selected))
        for widget in (places, chooser, buttons):
            box.add_widget(widget)
        window.add_widget(box)
        window.open()

    def new(self):
        self.saved_path = None
        self.editor.text = ""
        self.folder = self.user_data_dir
        self.name_box.text = "new.py"

    def run_or_stop(self):
        if self.busy():
            self.stop_flag.set()
            self.kill_process()
            self.show("\nStopped\n", "FF5555")
            return
        self.clear()
        self.stop_flag.clear()
        if platform in ("win", "linux", "macosx"):
            script = os.path.join(self.user_data_dir, "_run.py")
            with open(script, "w", encoding="utf-8") as f:
                f.write(self.editor.text)
            self.start_process([sys.executable, script])
        else:
            self.thread = threading.Thread(target=self.execute, args=(self.editor.text,), daemon=True)
            self.thread.start()

    def tracer(self, frame, event, arg):
        if self.stop_flag.is_set():
            raise StopCode()
        return self.tracer

    def execute(self, code):
        def no_input(*args):
            raise RuntimeError("input() is not supported in this version yet")
        try:
            with redirect_stdout(Writer(self.q)):
                compiled = compile(code, "<code>", "exec")
                sys.settrace(self.tracer)
                exec(compiled, {"__name__": "__main__", "input": no_input})
        except StopCode:
            self.q.put(("\nStopped\n", "FF5555"))
        except BaseException:
            sys.settrace(None)
            self.q.put((traceback.format_exc(), "FF5555"))
        finally:
            sys.settrace(None)

    def update_output(self, dt):
        for _ in range(50):
            if self.q.empty():
                break
            self.show(*self.q.get())
        shape, title = ("stop", "Stop") if self.busy() else ("play", "Run")
        if self.run_button.shape != shape:
            self.run_button.label.text = title
            self.run_button.set_look(shape=shape)

if __name__ == "__main__":
    IDEApp().run()
