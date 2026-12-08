from displate_upscaler.engine import CREATE_NO_WINDOW
from displate_upscaler.pipeline import JobOptions, plan_job
from displate_upscaler.progress import estimate_remaining, format_eta, fraction_from_tool_line


def test_percent_lines_from_the_upscaler():
    assert fraction_from_tool_line("tile 12.5%") == 0.125
    assert fraction_from_tool_line("done") is None
    assert fraction_from_tool_line("nope 140%") is None


def test_eta_uses_completed_files_then_the_current_percent():
    assert estimate_remaining([], 3, None, 2) is None
    remaining = estimate_remaining([40, 50], 10, None, 1)
    assert remaining == 80
    # 20% done after 10s means this file is about 50s, 40s left, plus one more 45s file.
    remaining = estimate_remaining([40, 50], 10, 0.2, 1)
    assert abs(remaining - (40 + 45)) < 0.01
    assert format_eta(None) == "Estimating time…"
    assert format_eta(3) == "Almost done"
    assert "min" in format_eta(90)


def test_photo_model_stays_at_4x_when_a_smaller_scale_is_chosen():
    options = JobOptions(model="realesrgan-x4plus", scale_choice="2")
    assert plan_job(2000, 2800, options).ai_scale == 4
    anime = JobOptions(model="realesr-animevideov3", scale_choice="4")
    assert plan_job(2000, 2800, anime).ai_scale == 4
    assert plan_job(2000, 2800, JobOptions(model="realesr-animevideov3")).ai_scale == 2


def test_windows_child_processes_use_the_no_window_flag():
    assert CREATE_NO_WINDOW == 0x08000000
