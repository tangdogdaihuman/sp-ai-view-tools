"""Painter loads this module only after explicit activation."""
_panel = None


def start_plugin():
    global _panel
    if _panel is not None:
        return
    import substance_painter.ui as ui
    from .extension import ViewPanel
    widget = ViewPanel()
    try:
        ui.add_dock_widget(widget)
    except Exception:
        widget.cleanup()
        widget.deleteLater()
        raise
    _panel = widget


def close_plugin():
    global _panel
    widget, _panel = _panel, None
    if widget is None:
        return
    import substance_painter.ui as ui
    from shiboken6 import isValid
    if isValid(widget):
        widget.cleanup()
        if isValid(widget):
            ui.delete_ui_element(widget)
