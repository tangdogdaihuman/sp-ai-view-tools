"""Isolated extension of the pinned AI View To Paint UI."""
from pathlib import Path
import json
import os
import threading
import queue
from PySide6 import QtCore, QtGui, QtWidgets as W
import substance_painter.ui as ui
from shiboken6 import isValid

from .gateway import Client, SERVICES, endpoint
from .geometry import compensate, valid_samples
from .upstream import panel as base
from .upstream import config
from .upstream.clients import NanoBananaClient


def prefs_path():
    folder = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.GenericConfigLocation)
    return Path(folder) / "SPAIViewTools" / "preferences.json"


def load():
    try:
        obj = json.loads(prefs_path().read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except (ValueError, OSError):
        return {}


def save(values):
    file = prefs_path()
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_suffix(".tmp")
    temp.write_text(json.dumps({k: values[k] for k in
        ("service", "base", "model", "output_dir", "resolution", "pan") if k in values},
        ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, file)


# The vendor package is private to this extension. Prevent legacy key migration
# or JSON writes, including calls made by inherited UI slots.
def initial_settings():
    folder = load().get("output_dir") or str(Path.home() / "Pictures" / "SPAIViews")
    return base.merge_plugin_settings({"output_dir": folder})


base.load_plugin_settings = initial_settings
base.save_plugin_settings = lambda data: data


def usable(image):
    if image.isNull() or min(image.width(), image.height()) < 128:
        return False
    small = image.scaled(48, 48).toImage()
    return any(valid_samples(getattr(small.pixelColor(x, y), channel)()
                             for x in range(48) for y in range(48))
               for channel in ("red", "green", "blue"))


class ViewPanel(base.AIGenPanel):
    def __init__(self):
        self._lines = queue.SimpleQueue()
        self._prefs = load()
        self._secret = ""
        self._closed = False
        self._view = None
        self._source = None
        self._sessions = {}
        self._protocol = self._prefs.get("service", "APIMart")
        if self._protocol not in SERVICES:
            self._protocol = "APIMart"
        try:
            self._base = endpoint(self._prefs.get("base", SERVICES[self._protocol][0]))
        except (ValueError, AttributeError):
            self._base = SERVICES[self._protocol][0]
        self._pan = bool(self._prefs.get("pan", True))
        super().__init__()
        self.setObjectName("SPAIViewToolsPanel")
        # The upstream sink can run on HTTP worker threads. Never call Qt there.
        base.set_ui_log_sink(self._lines.put)
        self._log_timer = QtCore.QTimer(self)
        self._log_timer.timeout.connect(self._drain_logs)
        self._log_timer.start(180)
        self.setWindowTitle("AI View Tools · " + self._protocol)
        self.model_combo.setEditable(True)
        self.model_combo.setInsertPolicy(W.QComboBox.InsertPolicy.NoInsert)
        self.set_models(self._prefs.get("model"))
        self.settings_btn.setText("API 设置")
        self.output_dir_edit.setText(self._prefs.get("output_dir") or str(Path.home() / "Pictures" / "SPAIViews"))
        self.size_combo.setCurrentText(self._prefs.get("resolution", "1K"))
        self.update_limits()
        self.prompt_ai_btn.hide()
        self.prompt_ai_btn.setEnabled(False)
        self.status_label.setText("请先打开 API 设置。生成前检查截图，选择结果后点击应用。")
        self.capture_btn.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.capture_btn.customContextMenuRequested.connect(self.pick_frame)
        self.capture_btn.setToolTip("左键采集视口，右键导入同机位截图（单视角）")
        W.QApplication.instance().aboutToQuit.connect(self.cleanup)

    def get_max_concurrent_tasks(self):
        return 1

    def _drain_logs(self):
        for _ in range(100):
            try:
                line = self._lines.get_nowait()
            except queue.Empty:
                break
            if not self._closed:
                self.append_ui_log_line(line)

    def set_models(self, current=None):
        with QtCore.QSignalBlocker(self.model_combo):
            self.model_combo.clear()
            self.model_combo.addItems(SERVICES[self._protocol][1])
            self.model_combo.setCurrentText(current or SERVICES[self._protocol][1][0])
        self.update_limits()

    def update_limits(self):
        model = self.model_combo.currentText()
        fixed = self._protocol == "OpenAI" or (self._protocol == "Gemini" and "2.5-flash" in model)
        self.size_combo.setEnabled(not fixed)
        if fixed:
            self.size_combo.setCurrentText("1K")
        self.update_quality_combo_state()
        self.quality_combo.setVisible(self._protocol == "GRSAI")

    def on_output_dir_changed(self):
        super().on_output_dir_changed()
        try:
            self.remember()
        except OSError:
            self.set_status("无法保存输出目录")

    def on_model_changed(self, text):
        if hasattr(self, "quality_combo"):
            self.update_limits()

    def remember(self):
        save(dict(service=self._protocol, base=self._base, model=self.model_combo.currentText().strip(),
                  output_dir=self.output_dir_edit.text(), resolution=self.size_combo.currentText(), pan=self._pan))

    def on_settings_clicked(self):
        if self.running_task_count():
            return self.set_status("请在当前生成结束后再切换接口")
        dlg = W.QDialog(self)
        dlg.setWindowTitle("图像生成接口")
        dlg.setMinimumWidth(430)
        form = W.QFormLayout(dlg)
        service = W.QComboBox()
        service.addItems(list(SERVICES))
        service.setCurrentText(self._protocol)
        url = W.QLineEdit(self._base)
        key = W.QLineEdit(self._secret)
        key.setEchoMode(W.QLineEdit.EchoMode.Password)
        key.setPlaceholderText("只在当前会话使用，切换地址后请重新输入")
        name = W.QComboBox()
        name.setEditable(True)
        name.addItems(SERVICES[self._protocol][1])
        name.setCurrentText(self.model_combo.currentText())
        pan = W.QCheckBox("正交视图平移补偿（实验性）")
        pan.setChecked(self._pan)
        form.addRow("协议", service)
        form.addRow("Base URL", url)
        form.addRow("模型 ID", name)
        form.addRow("API Key", key)
        form.addRow(pan)
        info = W.QLabel("地址须使用 HTTPS，包含版本路径。生成时会将提示词和所选图片发送到此地址。")
        info.setWordWrap(True)
        form.addRow(info)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Ok | W.QDialogButtonBox.Cancel)
        form.addRow(buttons)

        def switched(value):
            previous, model, token = self._sessions.get(value, (SERVICES[value][0], "", ""))
            url.setText(previous)
            name.clear()
            name.addItems(SERVICES[value][1])
            if model:
                name.setCurrentText(model)
            key.setText(token)

        def accept():
            try:
                dest = endpoint(url.text())
                if not name.currentText().strip():
                    raise ValueError("请输入模型名称")
            except ValueError as exc:
                info.setText(str(exc))
                return
            self._base, self._protocol = dest, service.currentText()
            self._secret = key.text().strip()
            self._sessions[self._protocol] = (dest, name.currentText().strip(), self._secret)
            self._pan = pan.isChecked()
            self.set_models(name.currentText().strip())
            self.refresh_client_settings()
            self.setWindowTitle("AI View Tools · " + self._protocol)
            try:
                self.remember()
            except OSError:
                self.set_status("设置仅本次有效，未能写入偏好文件")
            dlg.accept()

        service.currentTextChanged.connect(switched)
        url.textChanged.connect(lambda _: key.clear())
        buttons.accepted.connect(accept)
        buttons.rejected.connect(dlg.reject)
        dlg.exec()
        key.clear()
        dlg.deleteLater()

    def build_client_from_settings(self, settings_data):
        if self._protocol == "GRSAI":
            return NanoBananaClient(self._base, self._secret)
        return Client(self._protocol, self._base, self._secret)

    def refresh_client_settings(self):
        self.client = self.build_client_from_settings(self.settings_data)
        self.settings_data["provider"] = self._protocol

    def get_generate_attempts(self, *args, **kwargs):
        return 1

    def normalize_model_image_size(self, model, image_size):
        return image_size if image_size in {"1K", "2K", "4K"} else "1K"

    def on_generate_clicked(self):
        if not self._secret:
            self.on_settings_clicked()
        if not self._secret or not self.model_combo.currentText().strip():
            return self.set_status("请在 API 设置填写密钥和模型")
        if self.running_task_count():
            return self.set_status("请等待当前任务完成，避免重复提交")
        try:
            self.remember()
        except OSError:
            self.set_status("无法保存偏好，本次仍可生成")
        if self.mode_combo.currentText() == base.MODE_SINGLE:
            row = self.get_selected_capture_record()
            if row and not usable(QtGui.QPixmap(row["capture_path"])):
                return self.set_status("选中的视口截图无效，请重新截图")
        super().on_generate_clicked()

    def start_background_generate(self, *args, **kwargs):
        ctx = kwargs.get("ctx") or {}
        for view in ctx.get("multiview_views", []):
            if not usable(QtGui.QPixmap(view["capture_path"])):
                raise ValueError("多视角截图中有空白帧，请重新采集")
        return super().start_background_generate(*args, **kwargs)

    def find_viewport_widget(self):
        main = ui.get_main_window()
        if main is None:
            return None
        self._main_ref = main
        self._view = next((w for w in main.findChildren(W.QWidget, "Viewer3D")
                           if isValid(w) and w.isVisible() and min(w.width(), w.height()) >= 128), None)
        return self._view

    def capture_main_window(self):
        raise RuntimeError("已禁止抓取整个窗口，请显示 3D 视口")

    def capture_viewport_widget(self):
        if self._source is not None:
            return self._source
        view = self.find_viewport_widget()
        if view is None:
            raise RuntimeError("未找到可见的 Viewer3D，请切换到 3D 视图")
        for grab in (lambda: view.grabFramebuffer(), lambda: view.grab(), lambda: self.screen_region(view)):
            if not isValid(view):
                break
            try:
                result = grab()
                if isinstance(result, QtGui.QImage):
                    result = QtGui.QPixmap.fromImage(result)
                if usable(result):
                    result.setDevicePixelRatio(1.0)
                    return self.normalize_pixmap(result)
            except (AttributeError, RuntimeError, TypeError):
                continue
        raise RuntimeError("截图为空或近似纯色。请将 SP 置于前台，或右键截图按钮导入同机位图片。")

    @staticmethod
    def screen_region(view):
        if not view.window().isActiveWindow() or W.QApplication.activeModalWidget():
            raise RuntimeError("请保持视口在前台")
        for fx in (0.15, 0.5, 0.85):
            for fy in (0.15, 0.5, 0.85):
                pos = view.mapToGlobal(QtCore.QPoint(int(view.width()*fx), int(view.height()*fy)))
                hit = W.QApplication.widgetAt(pos)
                if hit is None or (hit != view and not view.isAncestorOf(hit)):
                    raise RuntimeError("视口被遮挡")
        screen = view.screen()
        pos = view.mapToGlobal(QtCore.QPoint(0, 0))
        if not screen.geometry().contains(QtCore.QRect(pos, view.size())):
            raise RuntimeError("视口跨屏")
        local = pos - screen.geometry().topLeft()
        return screen.grabWindow(0, local.x(), local.y(), view.width(), view.height())

    def pick_frame(self, _point):
        if self.mode_combo.currentText() != base.MODE_SINGLE:
            return self.set_status("导入同机位参考只适用于单视角模式")
        path, _ = W.QFileDialog.getOpenFileName(self, "选择与当前 3D 视口同构图的图", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if path:
            image = QtGui.QPixmap(path)
            if not usable(image):
                return self.set_status("图片无效或近似纯色")
            size = self.get_viewport_pixel_size()
            if not size or abs(image.width() / image.height() * size[1] / size[0] - 1) > .015:
                return self.set_status("图片与当前视口宽高比不一致，请勿拉伸或裁切")
            self._source = image
            try:
                self.on_capture_clicked()
            finally:
                self._source = None

    def _geometry_from_camera_state(self, camera_state):
        size = (camera_state or {}).get("viewport_size")
        if size:
            return dict(viewport_size=list(size), trim_rect=[0, 0, *size])

    def _build_default_geometry(self):
        return self._geometry_from_camera_state({"viewport_size": self.get_viewport_pixel_size()})

    def build_projection_anchor_from_camera_state(self, camera_state, *args, **kwargs):
        anchor = super().build_projection_anchor_from_camera_state(camera_state, *args, **kwargs)
        return compensate(anchor, camera_state) if self._pan else anchor

    def cleanup(self):
        if self._closed:
            return
        self._closed = True
        self._secret = ""
        self._sessions.clear()
        self.client.api_key = ""
        self.abort_prompt_ai()
        base.set_ui_log_sink(None)
        for timer in (self._log_timer, self._thumb_refit_timer, self._thumb_pump_timer):
            timer.stop()
        super().cleanup()
        self._image_pool.clear()
        self._image_pool.waitForDone(1500)
        with self.gen_tasks_lock:
            jobs = [task.get("thread") for task in self.gen_tasks.values()]
        for worker in jobs:
            if worker and worker.is_alive() and worker is not threading.current_thread():
                worker.join(timeout=.15)
