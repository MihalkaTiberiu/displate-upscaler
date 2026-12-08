# Displate Upscaler

Windows desktop app that turns an image into a Displate-sized print file: **2900×4060** (tall) or **4060×2900** (wide), PNG, **300 DPI**. It crops to that 5:7 shape without stretching, then uses the GPU (Real-ESRGAN over Vulkan) when the picture needs to be enlarged.

Designed for an 8 GB NVIDIA GPU. CUDA and PyTorch are not required.

![Displate Upscaler window](docs/screenshot.png)

Displate’s review can still reject an image that was enlarged in software. Generating the artwork already large, at 5:7, and using this app only to crop is the safer route. The app says so when a file needs more than about 2× enlargement.

## Features

- Drag-and-drop or browse for files and folders, with thumbnails and a before/after crop preview
- Automatic tall or wide output, or a fixed 2900×4060 / 4060×2900 target
- Model choice: photos and paintings, anime and flat art, or a faster anime model (2×, 3×, or 4×)
- Center crop by default, with sliders to move the cut. The picture is never stretched
- GPU upscale, then a Lanczos fit to the exact pixel size. Optional light film grain. No sharpening
- Batch queue with a progress bar, per-file status, a time estimate, and cancel
- Remembers settings. Opens the output folder when a file is saved
- Originals are never overwritten or uploaded. The only network call is the optional engine download
- Windowed executable: no console window on launch, and the upscaler process is started with `CREATE_NO_WINDOW`

## Architecture

```
app.py          CustomTkinter window, queue, preview, progress
pipeline.py     orientation, 5:7 crop, scale choice, Lanczos, grain, PNG + 300 DPI
engine.py       download, SHA-256 check, and the ncnn process (stdout/stderr captured)
batch.py        one image at a time, ETA from finished files and any percent lines
settings.py     JSON settings beside the app data folder
```

The print size 2900×4060 is exactly 5:7. The app crops the largest matching region, then either resizes down or upscales. The photo models are fixed 4× networks, so a smaller enlargement is a 4× pass followed by a shrink. If the cropped image is already within about 2% of the target, the GPU step is skipped.

## Tech stack

- Python 3.12
- CustomTkinter and tkinterdnd2
- Pillow and NumPy
- Real-ESRGAN ncnn Vulkan (separate program, not vendored)
- PyInstaller for a windowed onedir build
- pytest

## The upscaling engine

This repository does not contain the GPU binary or the model weights. On first use the app downloads the official Windows build and checks its SHA-256:

[realesrgan-ncnn-vulkan-20220424-windows.zip](https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-windows.zip)

from [Real-ESRGAN v0.2.5.0](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0). Files land in an `engine` folder next to the app (`realesrgan-ncnn-vulkan.exe` and `models/`). That folder is gitignored.

Real-ESRGAN is **BSD 3-Clause** (Copyright 2021, Xintao Wang). BSD-3 allows linking to the program and redistributing the binary and weights, as long as the copyright notice and license travel with them, and the author’s name is not used to endorse this app. The notice is in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). This project does not ship the engine, so a clone stays small and the weights stay on the official release.

## Build and run

Windows 10 or 11, Python 3.12, and a current NVIDIA driver (Vulkan is included; CUDA is not).

From source, double-click `Run Displate Upscaler.bat`, or:

```bat
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m displate_upscaler
```

To build the windowed app (no console):

```bat
Build Windows App.bat
```

That runs PyInstaller with `DisplateUpscaler.spec` (`console=False`) and writes `dist\DisplateUpscaler\DisplateUpscaler.exe`. The spec embeds `assets/displate-upscaler.ico`. Copy the whole `dist\DisplateUpscaler` folder. Do not commit `dist/` or `engine/`.

On macOS or Linux, use `.venv/bin/python` instead of `.venv\Scripts\python`. The GUI and the crop pipeline run there. The ncnn binary in the official zip is the Windows build; a Linux zip exists on the same release if you want to exercise the subprocess locally.

`samples/` holds two synthetic pictures so the window can be tried without using anyone’s artwork.

## Tests

```bat
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

The tests check exact output size, PNG, 300 DPI, crop position, metadata stripping, the no-window process flag, ETA math, and that the window lists a file and shows the heavy-upscale warning.

## License

MIT. See [LICENSE](LICENSE).
