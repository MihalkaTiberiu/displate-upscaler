from pathlib import Path

from displate_upscaler.files import collect_images, output_filename, output_path_for


def test_collect_images_skips_notes_subfolders_and_our_own_output(tmp_path: Path):
    (tmp_path / "art.png").write_bytes(b"not really")
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "done-2900x4060-300dpi.png").write_bytes(b"png")
    nested = tmp_path / "more"
    nested.mkdir()
    (nested / "hidden.png").write_bytes(b"png")

    found = collect_images([tmp_path])
    assert found == [tmp_path / "art.png"]


def test_output_name_and_never_replaces_the_original(tmp_path: Path):
    source = tmp_path / "photo.png"
    source.write_bytes(b"original")
    assert output_filename(source, (4060, 2900)) == "photo-4060x2900-300dpi.png"
    assert output_filename(Path("photo-4060x2900-300dpi.png"), (4060, 2900)) == "photo-4060x2900-300dpi.png"

    named_like_output = tmp_path / "photo-4060x2900-300dpi.png"
    named_like_output.write_bytes(b"original")
    dest = output_path_for(named_like_output, (4060, 2900), None)
    assert dest != named_like_output
    assert dest.name == "photo-4060x2900-300dpi (2).png"
    assert named_like_output.read_bytes() == b"original"
