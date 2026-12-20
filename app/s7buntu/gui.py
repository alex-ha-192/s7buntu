"""S7-buntu desktop app (Qt)."""
from __future__ import annotations

import sys
import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QStackedWidget,
    QVBoxLayout, QWidget,
)

from . import __version__, catalog, fetch, flasher, pipeline, tablet

ACCENT = "#7c3aed"
STYLE = f"""
* {{ font-size: 15px; }}
QMainWindow, QWidget#page, QScrollArea, QScrollArea > QWidget > QWidget {{ background: #f7f7fb; }}
QWidget#sidebar {{ background: #1f1b2e; }}
QLabel#brand {{ color: white; font-size: 22px; font-weight: 700; padding: 4px 0 18px 0; }}
QLabel#step {{ color: #a9a3c2; font-size: 15px; padding: 8px 10px; border-radius: 8px; }}
QLabel#step[current="true"] {{ color: white; background: #3a3354; font-weight: 600; }}
QLabel#step[done="true"] {{ color: #d4ccf5; }}
QLabel#title {{ font-size: 26px; font-weight: 700; color: #1b1830; }}
QLabel#lead {{ color: #4a4660; font-size: 16px; }}
QLabel#muted {{ color: #6d6883; font-size: 13px; }}
QLabel#warn {{ background: #fff4e5; color: #6b3d00; border: 1px solid #f5c98a;
              border-radius: 10px; padding: 12px 14px; }}
QLabel#ok {{ background: #e9f8ef; color: #12502c; border: 1px solid #9fd8b4;
            border-radius: 10px; padding: 12px 14px; }}
QFrame#card {{ background: white; border: 2px solid #e4e1ef; border-radius: 14px; }}
QFrame#card[selected="true"] {{ border: 2px solid {ACCENT}; background: #faf7ff; }}
QFrame#card[disabled="true"] {{ background: #f1f0f5; }}
QLabel#cardTitle {{ font-size: 18px; font-weight: 700; color: #1b1830; }}
QLabel#chip {{ background: #efeafd; color: #4c2a9c; border-radius: 9px; padding: 2px 9px; font-size: 12px; }}
QLabel#chipWarn {{ background: #fff0d6; color: #7a4a00; border-radius: 9px; padding: 2px 9px; font-size: 12px; }}
QPushButton {{ padding: 10px 20px; border-radius: 10px; border: 1px solid #d6d2e6; background: white; }}
QPushButton:hover {{ background: #f1eefb; }}
QPushButton#primary {{ background: {ACCENT}; color: white; border: none; font-weight: 600; }}
QPushButton#primary:hover {{ background: #6d28d9; }}
QPushButton#primary:disabled {{ background: #c9bdf0; }}
QPushButton#link {{ border: none; background: transparent; color: {ACCENT}; padding: 4px; }}
QProgressBar {{ border: none; background: #e7e4f2; border-radius: 6px; height: 12px; text-align: center; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 6px; }}
QPlainTextEdit {{ background: #15121f; color: #d9d4ee; border-radius: 10px; font-family: monospace; font-size: 12px; }}
QCheckBox {{ spacing: 10px; padding: 6px 0; }}
QCheckBox::indicator {{ width: 20px; height: 20px; }}
"""

# Where the kernel.yml workflow publishes the "kernel-latest" device package
DEFAULT_REPO = "alex-ha-192/s7buntu"

STEPS = ["Welcome", "Your tablet", "System", "Prepare tablet", "Install", "Done"]


def label(text: str, name: str = "", wrap: bool = True) -> QLabel:
    l = QLabel(text)
    if name:
        l.setObjectName(name)
    l.setWordWrap(wrap)
    l.setTextFormat(Qt.RichText)
    l.setOpenExternalLinks(True)
    return l


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


class Card(QFrame):
    """A large selectable option."""
    clicked = Signal()

    def __init__(self, title: str, body: str, chips: list[tuple[str, str]] = (), enabled: bool = True):
        super().__init__()
        self.setObjectName("card")
        self.setCursor(Qt.PointingHandCursor if enabled else Qt.ForbiddenCursor)
        self._enabled = enabled
        self.setProperty("disabled", not enabled)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(label(title, "cardTitle", wrap=False))
        top.addStretch()
        for text, kind in chips:
            top.addWidget(label(text, kind, wrap=False))
        lay.addLayout(top)
        lay.addWidget(label(body, "lead"))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

    def set_selected(self, on: bool) -> None:
        self.setProperty("selected", on)
        repolish(self)

    def mousePressEvent(self, e):
        if self._enabled:
            self.clicked.emit()


class Page(QWidget):
    def __init__(self, title: str, lead: str = ""):
        super().__init__()
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 34, 40, 24)
        outer.setSpacing(14)
        outer.addWidget(label(title, "title"))
        if lead:
            outer.addWidget(label(lead, "lead"))
        self.body = QVBoxLayout()
        self.body.setSpacing(12)
        outer.addLayout(self.body, 1)

    def ready(self) -> bool:
        return True


# ----------------------------------------------------------------- pages

class WelcomePage(Page):
    def __init__(self):
        super().__init__(
            "Desktop Linux on your Galaxy Tab S7",
            "S7-buntu installs Ubuntu or Fedora with the GNOME desktop on the Samsung Galaxy Tab S7, "
            "tuned for touch, the S Pen and the Book Cover Keyboard.")
        self.body.addWidget(label(
            "<b>Before you start</b><ul>"
            "<li>Android and <b>everything on the tablet will be erased</b>. Back up photos and files first.</li>"
            "<li>The bootloader must be unlocked. That permanently trips Samsung Knox "
            "(Samsung Pay, Secure Folder and some banking apps stop working, even if you go back to Android).</li>"
            "<li>You can return to Android at any time by flashing Samsung's firmware.</li>"
            "<li>The 11\" Tab S7 port is new. Some hardware is still being brought up; "
            "the next pages say what to expect.</li></ul>", "warn"))
        self.body.addWidget(label(
            "You'll need: a USB-C cable, about 20 GB of free space on this PC and an internet connection.",
            "lead"))
        self.body.addStretch()


class DevicePage(Page):
    changed = Signal()

    def __init__(self, cat: catalog.Catalog):
        super().__init__("Which tablet do you have?",
                         "Check <i>Settings → About tablet → Model number</i> on the tablet.")
        self.cards: dict[str, Card] = {}
        self.selected: catalog.Device | None = None
        for dev in cat.devices.values():
            c = Card(dev.name, f"Model {' / '.join(dev.models)} · {dev.screen}",
                     [(m, "chip") for m in dev.models[:1]])
            c.clicked.connect(lambda d=dev: self.select(d))
            self.cards[dev.id] = c
            self.body.addWidget(c)
        self.body.addWidget(label("The Tab S7+ (12.4\") and Tab S7 FE are different tablets and are not "
                                  "supported by this app.", "muted"))
        self.body.addStretch()

    def select(self, dev: catalog.Device):
        self.selected = dev
        for k, c in self.cards.items():
            c.set_selected(k == dev.id)
        self.changed.emit()

    def ready(self):
        return self.selected is not None


class DistroPage(Page):
    changed = Signal()

    def __init__(self, cat: catalog.Catalog):
        super().__init__("Choose your system",
                         "Both come with GNOME, set up for a tablet: large touch targets, on-screen "
                         "keyboard, landscape layout and S Pen input.")
        self.cat = cat
        self.selected: catalog.Distro | None = None
        self.kernel: catalog.Kernel | None = None
        self.holder = QVBoxLayout()
        self.body.addLayout(self.holder)
        self.gaming = QCheckBox("Gaming: also set up Steam and FEX-Emu (runs x86 programs and games;\n"
                                "installed by the tablet itself once it is on Wi-Fi, about 2 GB)")
        self.body.addWidget(self.gaming)
        self.lomiri = QCheckBox("Ubuntu Touch desktop (Lomiri): also install it as a second login session\n"
                                "next to GNOME (Ubuntu only, experimental; installed by the tablet itself)")
        self.lomiri.setVisible(False)
        self.body.addWidget(self.lomiri)
        self.status = label("", "muted")
        self.body.addWidget(self.status)
        self.body.addStretch()

    def set_device(self, dev: catalog.Device):
        while self.holder.count():
            w = self.holder.takeAt(0).widget()
            if w:
                w.deleteLater()
        kernels = self.cat.kernels_for(dev)
        self.kernel = kernels[0] if kernels else None
        self.selected = None
        self.cards = {}
        for d in self.cat.distros.values():
            why = d.incompatibility(self.kernel) if self.kernel else "No kernel for this tablet"
            chips = [(d.desktop, "chip"), (f"Updates until {d.support_until}", "chip")]
            if why:
                chips.append(("Not available", "chipWarn"))
            c = Card(d.name, d.summary + (f"<br><span style='color:#8a5300'>{why}</span>" if why else ""),
                     chips, enabled=not why)
            c.clicked.connect(lambda dd=d: self.select(dd))
            self.cards[d.id] = c
            self.holder.addWidget(c)
        if self.kernel:
            self.status.setText(f"<b>Tablet support:</b> {self.kernel.name} "
                                f"<span style='color:#8a5300'>({self.kernel.status})</span>. "
                                + " ".join(self.kernel.notes.split()))

    def select(self, d: catalog.Distro):
        self.selected = d
        self.lomiri.setVisible(d.family == "ubuntu")
        if d.family != "ubuntu":
            self.lomiri.setChecked(False)
        for k, c in self.cards.items():
            c.set_selected(k == d.id)
        self.changed.emit()

    def ready(self):
        return self.selected is not None


class PreparePage(Page):
    changed = Signal()

    def __init__(self):
        super().__init__("Prepare the tablet",
                         "Do these once, in Android. Tick each step when it's done.")
        steps = [
            "Back up everything you want to keep. The tablet will be erased.",
            "Enable <b>Developer options</b>: Settings → About tablet → Software information → "
            "tap <i>Build number</i> 7 times.",
            "In Settings → Developer options, turn on <b>OEM unlocking</b>. This only <i>allows</i> "
            "unlocking; the bootloader is still locked after this step.",
            "Unlock the bootloader: power off, hold <b>Volume Up + Volume Down</b> and plug in the USB "
            "cable. At the warning screen <b>hold Volume Up for a few seconds</b> (a short press only "
            "continues to Download Mode), then press Volume Up again to confirm. The tablet erases "
            "itself and restarts.",
            "Finish Android's setup quickly (skip everything), check <b>OEM unlocking</b> is still on and "
            "greyed out, then power the tablet off.",
        ]
        self.boxes = []
        for s in steps:
            row = QHBoxLayout()
            cb = QCheckBox()
            cb.stateChanged.connect(self.changed)
            self.boxes.append(cb)
            row.addWidget(cb, 0, Qt.AlignTop)
            row.addWidget(label(s, "lead"), 1)
            self.body.addLayout(row)
        self.body.addWidget(label(
            "Already unlocked (for example, you run LineageOS)? Just tick the boxes.", "muted"))
        self.body.addStretch()

    def ready(self):
        return all(b.isChecked() for b in self.boxes)


class InstallPage(Page):
    def __init__(self):
        super().__init__("Install", "")
        self.stages = {}
        order = [("kernel", "Tablet kernel"), ("boot", "Boot image"), ("download", "Download system"),
                 ("extract", "Unpack system"), ("flash", "Write boot partitions"),
                 ("connect", "Connect to installer"), ("install", "Copy system to tablet"),
                 ("verify", "Verify"), ("reboot", "Start new system")]
        grid = QVBoxLayout()
        grid.setSpacing(4)
        for key, text in order:
            l = label(f"○ {text}", "muted", wrap=False)
            self.stages[key] = (l, text)
            grid.addWidget(l)
        top = QHBoxLayout()
        top.addLayout(grid, 1)
        right = QVBoxLayout()
        self.headline = label("Ready when you are.", "cardTitle")
        self.detail = label("", "lead")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.action = label("", "warn")
        self.action.hide()
        self.flash_btn = QPushButton("Flash the tablet now")
        self.flash_btn.setObjectName("primary")
        self.flash_btn.hide()
        right.addWidget(self.headline)
        right.addWidget(self.detail)
        right.addWidget(self.bar)
        right.addWidget(self.action)
        right.addWidget(self.flash_btn, 0, Qt.AlignLeft)
        right.addStretch()
        top.addLayout(right, 2)
        self.body.addLayout(top)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setMinimumHeight(150)
        self.body.addWidget(self.log, 1)

    def mark(self, key: str, failed: bool = False):
        keys = list(self.stages)
        idx = keys.index(key) if key in keys else -1
        for i, k in enumerate(keys):
            l, text = self.stages[k]
            if i < idx:
                l.setText(f"<span style='color:#1d7a43'>✓ {text}</span>")
            elif i == idx:
                l.setText(f"<b style='color:#b42318'>✗ {text}</b>" if failed
                          else f"<b style='color:{ACCENT}'>● {text}</b>")
            else:
                l.setText(f"<span style='color:#8c87a3'>○ {text}</span>")
        self.current = key

    def complete(self):
        for k, (l, text) in self.stages.items():
            l.setText(f"<span style='color:#1d7a43'>✓ {text}</span>")


class DonePage(Page):
    def __init__(self):
        super().__init__("All done")
        self.msg = label("", "ok")
        self.body.addWidget(self.msg)
        self.body.addWidget(label(
            "<b>First start</b><ul>"
            "<li>The first boot takes a minute or two: the system grows to fill the tablet and copies "
            "the tablet's own firmware.</li>"
            "<li>The setup assistant then asks for your language, Wi-Fi and user account.</li>"
            "<li>To reinstall or switch systems, run S7-buntu again. To go back to Android, flash "
            "Samsung's firmware for your model in Download Mode.</li></ul>", "lead"))
        self.body.addStretch()


# ----------------------------------------------------------------- worker

class Bridge(QObject):
    stage = Signal(str, str)
    progress = Signal(int, int)
    log = Signal(str)
    need_download_mode = Signal()
    finished = Signal(bool, str)


class Worker(pipeline.Reporter):
    def __init__(self, plan: pipeline.Plan, bridge: Bridge):
        self.plan, self.b = plan, bridge
        self.go_flash = threading.Event()
        self.cancel = threading.Event()

    def stage(self, key, text):
        self.b.stage.emit(key, text)
        self.b.log.emit(f"== {text}")

    def progress(self, done, total):
        self.b.progress.emit(int(done >> 10), int(total >> 10))

    def log(self, text):
        self.b.log.emit(text)

    def cancelled(self):
        return self.cancel.is_set()

    def ensure_download_mode(self, why: str = "", link_timeout: float = 5) -> None:
        """Over USB when the tablet answers there; otherwise ask for the buttons.
        Either way the owner confirms with the Flash button before anything is written."""
        self.stage("flash", why or "Put the tablet in Download Mode")
        self.go_flash.clear()
        if not flasher.find_download_mode() and tablet.enter_download_mode(
                self.log, self.cancelled, link_timeout=link_timeout):
            self.automatic = True
        self.b.need_download_mode.emit()
        while not self.go_flash.wait(0.5):
            if self.cancelled():
                raise InterruptedError("cancelled")

    def reenter(self) -> bool:
        return tablet.enter_download_mode(self.log, self.cancelled, link_timeout=300, mode_timeout=120,
                                          leaving_timeout=60)

    def run(self):
        self.automatic = False
        try:
            pkg = pipeline.get_kernel_package(self.plan, self)
            self.log(f"kernel {pkg.manifest.get('kernel_release')} ({pkg.manifest.get('s7buntu_version')})")
            if self.plan.kernel_only:
                family = pipeline.kernel_only_update(
                    self.plan, pkg, self,
                    ensure_download_mode=lambda why: self.ensure_download_mode(why, link_timeout=300),
                    reenter=self.reenter, pit_cache=fetch.cache_dir(),
                    automatic=lambda: self.automatic)
                self.b.finished.emit(True, f"kernel updated: {family}")
                return
            images = (pipeline.build_boot_images(self.plan, pkg, self) if self.plan.test_boot
                      else pipeline.installer_boot_images(self.plan, pkg, self))
            root = None if self.plan.test_boot else pipeline.prepare_root(self.plan, self)
            self.ensure_download_mode()
            pipeline.flash_boot(images, self, reenter=self.reenter if self.automatic else None,
                                device_id=self.plan.device.id,
                                pit_cache=fetch.cache_dir())
            if self.plan.test_boot:
                hello = pipeline.test_boot(self)
                self.b.finished.emit(True, f"test boot passed: {hello.get('model')}, "
                                           f"kernel {hello.get('kernel')}")
                return
            pipeline.finish_install(self.plan, pkg, root, self,
                                    ensure_download_mode=lambda why: self.ensure_download_mode(why, link_timeout=300),
                                    reenter=self.reenter, pit_cache=fetch.cache_dir(),
                                    automatic=lambda: self.automatic)
            self.b.finished.emit(True, "")
        except InterruptedError:
            self.b.finished.emit(False, "Cancelled.")
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.b.log.emit(traceback.format_exc())
            self.b.finished.emit(False, str(e))


# ----------------------------------------------------------------- settings

class SettingsDialog(QDialog):
    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.s = settings
        form = QFormLayout(self)
        self.repo = QLineEdit(settings.value("github_repo", DEFAULT_REPO))
        self.repo.setPlaceholderText("owner/repository")
        form.addRow("Kernel releases (GitHub):", self.repo)
        row = QHBoxLayout()
        self.pkg = QLineEdit(settings.value("kernel_package", ""))
        self.pkg.setPlaceholderText("or a local s7buntu-kernel-*.tar.xz")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse)
        row.addWidget(self.pkg, 1)
        row.addWidget(browse)
        form.addRow("Kernel package file:", row)
        self.native = QCheckBox("Use the firmware framebuffer instead of the native display driver\n"
                                "(fallback: no brightness control or screen-off)")
        self.native.setChecked(self.s.value("framebuffer_display", False, type=bool))
        form.addRow("Display:", self.native)
        self.test_boot = QCheckBox("Test boot only: flash the kernel and check it answers over USB,\n"
                                   "without erasing or installing anything")
        self.test_boot.setChecked(settings.value("test_boot", False, type=bool))
        form.addRow("Bring-up:", self.test_boot)
        self.kernel_only = QCheckBox("Update kernel only (keep the installed system):\n"
                                     "new kernel and modules, nothing else on the tablet changes")
        self.kernel_only.setChecked(settings.value("kernel_only", False, type=bool))
        form.addRow("Update:", self.kernel_only)
        # One or the other
        self.test_boot.toggled.connect(lambda on: on and self.kernel_only.setChecked(False))
        self.kernel_only.toggled.connect(lambda on: on and self.test_boot.setChecked(False))
        self.cmdline = QLineEdit(settings.value("extra_cmdline", ""))
        self.cmdline.setPlaceholderText("e.g. s7.shell for a debug shell")
        form.addRow("Extra kernel options:", self.cmdline)
        form.addRow(label(f"Downloads are kept in {fetch.cache_dir()}", "muted"))
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.resize(660, 320)

    def browse(self):
        f, _ = QFileDialog.getOpenFileName(self, "Kernel package", str(Path.home()),
                                           "S7-buntu kernel package (*.tar.xz)")
        if f:
            self.pkg.setText(f)

    def save(self):
        self.s.setValue("github_repo", self.repo.text().strip())
        self.s.setValue("kernel_package", self.pkg.text().strip())
        self.s.setValue("extra_cmdline", self.cmdline.text().strip())
        self.s.setValue("framebuffer_display", self.native.isChecked())
        self.s.setValue("test_boot", self.test_boot.isChecked())
        self.s.setValue("kernel_only", self.kernel_only.isChecked())
        self.accept()


# ----------------------------------------------------------------- window

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("S7-buntu")
        self.resize(1080, 760)
        self.settings = QSettings("s7buntu", "s7buntu")
        self.cat = catalog.load()

        root = QWidget()
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(230)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(20, 26, 16, 20)
        sv.addWidget(label("S7-buntu", "brand", wrap=False))
        self.step_labels = []
        for s in STEPS:
            l = label(s, "step", wrap=False)
            self.step_labels.append(l)
            sv.addWidget(l)
        sv.addStretch()
        settings_btn = QPushButton("Settings")
        settings_btn.clicked.connect(self.open_settings)
        sv.addWidget(settings_btn)
        sv.addWidget(label(f"<span style='color:#7d7699'>v{__version__}</span>", wrap=False))
        h.addWidget(side)

        right = QWidget()
        right.setObjectName("page")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        self.p_welcome = WelcomePage()
        self.p_device = DevicePage(self.cat)
        self.p_distro = DistroPage(self.cat)
        self.p_prepare = PreparePage()
        self.p_install = InstallPage()
        self.p_done = DonePage()
        for p in (self.p_welcome, self.p_device, self.p_distro, self.p_prepare, self.p_install, self.p_done):
            sc = QScrollArea()
            sc.setWidget(p)
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.NoFrame)
            self.stack.addWidget(sc)
            if hasattr(p, "changed"):
                p.changed.connect(self.update_nav)
        rv.addWidget(self.stack, 1)
        nav = QHBoxLayout()
        nav.setContentsMargins(40, 10, 40, 22)
        self.back = QPushButton("Back")
        self.next = QPushButton("Continue")
        self.next.setObjectName("primary")
        self.back.clicked.connect(lambda: self.go(self.stack.currentIndex() - 1))
        self.next.clicked.connect(self.on_next)
        nav.addWidget(self.back)
        nav.addStretch()
        nav.addWidget(self.next)
        rv.addLayout(nav)
        h.addWidget(right, 1)
        self.setCentralWidget(root)

        self.p_device.changed.connect(lambda: self.p_distro.set_device(self.p_device.selected))
        self.p_install.flash_btn.clicked.connect(self.start_flash)
        self.usb_timer = QTimer(self)
        self.usb_timer.timeout.connect(self.poll_usb)
        self.worker: Worker | None = None
        self.thread: threading.Thread | None = None
        self.go(0)

    # navigation
    def page(self, i=None) -> Page:
        return self.stack.widget(self.stack.currentIndex() if i is None else i).widget()

    def go(self, i: int):
        i = max(0, min(i, self.stack.count() - 1))
        self.stack.setCurrentIndex(i)
        for n, l in enumerate(self.step_labels):
            l.setProperty("current", n == i)
            l.setProperty("done", n < i)
            repolish(l)
        self.update_nav()

    def update_nav(self):
        i = self.stack.currentIndex()
        busy = self.worker is not None
        self.back.setVisible(0 < i < 4 and not busy)
        self.next.setVisible(i != 5)
        self.next.setText({3: "Start installing", 4: "Cancel" if busy else "Install"}.get(i, "Continue"))
        self.next.setEnabled(self.page().ready() or i == 4)
        if i == 5:
            self.back.hide()

    def on_next(self):
        i = self.stack.currentIndex()
        if i == 3:
            self.go(4)
            self.start()
        elif i == 4:
            if self.worker:
                if QMessageBox.question(self, "Cancel", "Stop the installation?") == QMessageBox.Yes:
                    self.worker.cancel.set()
            else:
                self.start()
        else:
            self.go(i + 1)

    def open_settings(self):
        SettingsDialog(self.settings, self).exec()

    # install
    def start(self):
        pkg = self.settings.value("kernel_package", "")
        repo = self.settings.value("github_repo", DEFAULT_REPO)
        if not pkg and not repo:
            QMessageBox.information(self, "Kernel package needed",
                                    "Choose where the tablet kernel comes from (a GitHub repository with "
                                    "S7-buntu releases, or a downloaded kernel package).")
            self.open_settings()
            pkg = self.settings.value("kernel_package", "")
            repo = self.settings.value("github_repo", DEFAULT_REPO)
            if not pkg and not repo:
                return
        plan = pipeline.Plan(device=self.p_device.selected, kernel=self.p_distro.kernel,
                             distro=self.p_distro.selected,
                             kernel_package=Path(pkg) if pkg else None, github_repo=repo,
                             extra_cmdline=self.settings.value("extra_cmdline", ""),
                             display="framebuffer" if self.settings.value(
                                 "framebuffer_display", False, type=bool) else "native-display",
                             test_boot=self.settings.value("test_boot", False, type=bool),
                             kernel_only=self.settings.value("kernel_only", False, type=bool),
                             gaming=self.p_distro.gaming.isChecked(),
                             lomiri=self.p_distro.lomiri.isChecked())
        ip = self.p_install
        ip.headline.setText(f"Updating the kernel on your {plan.device.name}" if plan.kernel_only else
                            f"Installing {plan.distro.name} on your {plan.device.name}")
        ip.log.clear()
        b = Bridge()
        b.stage.connect(self.on_stage)
        b.progress.connect(self.on_progress)
        b.log.connect(ip.log.appendPlainText)
        b.need_download_mode.connect(self.on_need_download_mode)
        b.finished.connect(self.on_finished)
        self.bridge = b
        self.worker = Worker(plan, b)
        self.thread = threading.Thread(target=self.worker.run, daemon=True)
        self.thread.start()
        self.update_nav()

    def on_progress(self, done: int, total: int):
        bar = self.p_install.bar
        if total <= 0:
            bar.setMaximum(0)
        else:
            bar.setMaximum(total)
            bar.setValue(done)

    def on_stage(self, key, text):
        self.p_install.mark(key)
        self.p_install.detail.setText(text)
        if key in ("connect", "install"):
            self.p_install.action.setText(
                "The tablet restarts into the S7-buntu installer and connects over USB. "
                "Leave the cable plugged in." if key == "connect" else
                "Copying the system. Keep the tablet connected; this takes a few minutes.")
            self.p_install.action.show()

    def on_need_download_mode(self):
        ip = self.p_install
        if flasher.find_download_mode():
            ip.action.hide()
            self.usb_timer.start(1000)
            return
        ip.action.setText(
            "<b>Put the tablet in Download Mode:</b> power it off, then hold <b>Volume Up + Volume Down</b> "
            "while plugging in the USB cable. When the warning screen appears, press <b>Volume Up</b> "
            "once to continue.")
        ip.action.show()
        ip.bar.setMaximum(0)
        self.usb_timer.start(1000)

    def poll_usb(self):
        dev = flasher.find_download_mode()
        ip = self.p_install
        if not dev:
            ip.detail.setText("Waiting for the tablet in Download Mode…")
            ip.flash_btn.hide()
            return
        if not dev.writable:
            ip.detail.setText("Tablet found, but this user may not access it yet.")
            if not flasher.udev_rule_installed():
                self.usb_timer.stop()
                if QMessageBox.question(
                        self, "USB permission",
                        "S7-buntu needs a one-time system setting to talk to Samsung devices in "
                        "Download Mode. Install it now? (You'll be asked for your password.)") == QMessageBox.Yes:
                    try:
                        flasher.install_udev_rule()
                        ip.log.appendPlainText("USB permission rule installed; replug the tablet if needed.")
                    except flasher.FlashError as e:
                        QMessageBox.warning(self, "USB permission", str(e))
                self.usb_timer.start(1000)
            return
        ip.detail.setText("Tablet found in Download Mode.")
        ip.flash_btn.show()

    def start_flash(self):
        if self.worker and self.worker.plan.kernel_only:
            title, text = ("Update the kernel?",
                           "This replaces the tablet's boot partitions with the new S7-buntu kernel and "
                           "adds its modules to the installed system. Your files and settings are "
                           "kept.\n\nContinue?")
        elif self.worker and self.worker.plan.test_boot:
            title, text = ("Replace the boot partitions?",
                           "This replaces Android's boot partitions with the S7-buntu test kernel. "
                           "Your data is not touched, but Android won't start again until you "
                           "flash Samsung's firmware or install S7-buntu.\n\nContinue?")
        else:
            title, text = ("Erase the tablet?",
                           "This replaces Android's boot partitions and then erases all data on "
                           "the tablet.\n\nContinue?")
        if QMessageBox.warning(self, title, text,
                               QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        self.usb_timer.stop()
        self.p_install.flash_btn.hide()
        self.p_install.action.hide()
        self.worker.go_flash.set()

    def on_finished(self, ok: bool, msg: str):
        self.usb_timer.stop()
        self.worker = None
        self.p_install.flash_btn.hide()
        if ok and msg.startswith("kernel updated"):
            self.p_install.complete()
            self.p_done.msg.setText(f"<b>Kernel updated.</b> The installed system ({msg[16:]}) is "
                                    "starting with it now. Your files and settings were kept.")
            self.go(5)
        elif ok and msg.startswith("test boot passed"):
            self.p_install.complete()
            self.p_done.msg.setText(f"<b>Test boot passed.</b> The tablet runs the S7-buntu kernel and "
                                    f"answers over USB ({msg[18:]}). Nothing else was changed. Turn off "
                                    "<i>Test boot only</i> in Settings to install.")
            self.go(5)
        elif ok:
            self.p_install.complete()
            self.p_done.msg.setText(f"<b>{self.p_distro.selected.name} is installed.</b> "
                                    "The tablet is starting it now. You can unplug the cable.")
            self.go(5)
        else:
            self.p_install.mark(getattr(self.p_install, "current", ""), failed=True)
            self.p_install.headline.setText("The installation stopped")
            self.p_install.detail.setText(msg)
            self.p_install.action.setText(
                "Nothing is lost by trying again. If the tablet shows a blue Download Mode screen or "
                "the S7-buntu installer, it can be reused as it is.")
            self.p_install.action.show()
        self.update_nav()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("S7-buntu")
    app.setStyle("Fusion")
    pal = app.palette()
    pal.setColor(QPalette.Window, QColor("#f7f7fb"))
    pal.setColor(QPalette.WindowText, QColor("#1b1830"))
    pal.setColor(QPalette.Base, QColor("white"))
    pal.setColor(QPalette.Text, QColor("#1b1830"))
    pal.setColor(QPalette.Button, QColor("white"))
    pal.setColor(QPalette.ButtonText, QColor("#1b1830"))
    pal.setColor(QPalette.Highlight, QColor(ACCENT))
    app.setPalette(pal)
    app.setStyleSheet(STYLE)
    icon = Path(__file__).with_name("data") / "s7buntu.svg"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
