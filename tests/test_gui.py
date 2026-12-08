from pathlib import Path

import pytest
from PIL import Image


def test_window_lists_a_picture_and_shows_the_heavy_upscale_warning(tmp_path: Path):
    pytest.importorskip("customtkinter")
    tk = pytest.importorskip("tkinter")
    try:
        probe = tk.Tk()
        probe.destroy()
    except tk.TclError:
        pytest.skip("no display")
    from displate_upscaler.app import App

    picture = tmp_path / "small.png"
    Image.new("RGB", (80, 80), (240, 180, 40)).save(picture)
    app = App()
    try:
        app.update_idletasks()
        app.add_paths([picture])
        app.update()
        assert len(app.items) == 1
        assert "Displate" in app.warning_label.cget("text")
        assert "2900" in app.detail.cget("text")
        assert str(app.start_button.cget("state")) == "normal"
        assert app.winfo_viewable()
    finally:
        app.destroy()
