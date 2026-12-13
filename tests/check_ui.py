"""Isolated Windows smoke test. No Painter process or network calls."""
import os
from pathlib import Path
import sys
import types

sdk = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(Path(sys.argv[2]).resolve()), str(sdk/"resources/pythonsdk/Lib/site-packages")]
handle = os.add_dll_directory(str(sdk))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = str(sdk/"PlugIns/platforms")
from PySide6 import QtWidgets as W, QtGui, QtCore

for name in ("substance_painter", "substance_painter.ui", "substance_painter.project"):
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    if "." in name:
        setattr(sys.modules["substance_painter"], name.split(".")[-1], mod)
from sp_ai_view_tools import extension as ex
import sp_ai_view_tools as plugin
app = W.QApplication([])
scratch = Path(sys.argv[2]).resolve().parent / "scratch"
scratch.mkdir(exist_ok=True)
ex.prefs_path = lambda: scratch/"prefs.json"
ex.base.DEFAULT_OUTPUT_DIR = str(scratch)
ex.config.DEFAULT_SETTINGS["output_dir"] = str(scratch)
ex.save({"output_dir": str(scratch), "service": "APIMart", "api_key": "never-persist-this"})
ex.ui.add_dock_widget = lambda widget: widget
ex.ui.delete_ui_element = lambda widget: widget.deleteLater()
for _ in range(3):
    plugin.start_plugin()
    p = plugin._panel
    assert p.model_combo.isEditable()
    test = QtGui.QPixmap(256,256)
    test.fill(QtGui.QColor("black"))
    assert not ex.usable(test)
    paint = QtGui.QPainter(test)
    paint.fillRect(0, 0, 120, 256, QtGui.QColor("white"))
    paint.end()
    assert ex.usable(test)
    for service in ex.SERVICES:
        def fill():
            dialog = app.activeModalWidget()
            combo = dialog.findChildren(W.QComboBox)
            combo[0].setCurrentText(service)
            combo[1].setCurrentText("test-model")
            key = next(field for field in dialog.findChildren(W.QLineEdit)
                       if field.echoMode() == W.QLineEdit.EchoMode.Password)
            key.setText("never-persist-this")
            dialog.findChild(W.QDialogButtonBox).button(W.QDialogButtonBox.Ok).click()
        QtCore.QTimer.singleShot(1, fill)
        p.on_settings_clicked()
        assert p.model_combo.currentText() == "test-model"
        assert p._protocol == service and p.client.api_key == "never-persist-this"
        assert "never-persist-this" not in ex.prefs_path().read_text()
    if _ == 0:
        import time
        import json
        source = scratch / "check.png"
        assert test.save(str(source))
        p._protocol = "APIMart"
        p._base = "https://mock.invalid/v1"
        p.set_models("gpt-image-2")
        p.prompt_edit.setPlainText("synthetic test")
        p.mode_combo.setCurrentText(ex.base.MODE_SINGLE)
        p._source = test
        cam = dict(position=[.3,0,2], rotation=[0,0,0], orthographic_height=3.,
                   projection_type="Orthographic", viewport_size=[256,256])
        p.get_camera_state_safe = lambda: cam
        p._flush_viewport_frames = lambda **kw: None
        sys.modules["substance_painter.project"].is_open = lambda: True
        p.get_scene_bbox_safe = lambda: types.SimpleNamespace(center=[0.,0.,0.],radius=1.,
            minimum=[-1.,-1.,0.],maximum=[1.,1.,0.])
        anchor = p.build_projection_anchor_from_camera_state(cam)
        assert abs(anchor["offset"][0]-.3) < 1e-6, anchor
        assert round((1 + anchor["offset"][0])*512) == 666
        p.on_capture_clicked()
        assert p.get_selected_capture_record(), p.status_label.text()
        calls = []
        def send(url, headers, data=None, binary=False):
            calls.append(url)
            if binary:
                assert not headers
                return source.read_bytes()
            if data:
                assert len(json.loads(data)["image_urls"]) == 1
                return {"data":[{"task_id":"test"}]}
            return {"data":{"status":"completed","result":{"images":[{"url":["https://mock.invalid/img"]}]}}}
        p.build_client_from_settings = lambda _: ex.Client(p._protocol,p._base,p._secret,send)
        p.on_generate_clicked()
        deadline = time.monotonic() + 8
        while p.running_task_count() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.02)
        assert len(calls)==3 and p.last_result_path and Path(p.last_result_path).is_file(), p.status_label.text()
        assert "never-persist-this" not in "".join(f.read_text(encoding="utf8") for f in scratch.glob("*.json"))
        print("PASS: synthetic frame -> APIMart mock -> gallery")
    plugin.close_plugin()
    plugin.close_plugin()
    app.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
print("PASS: 3 dock lifecycles, 12 settings switches, frame checks, no key saved")
