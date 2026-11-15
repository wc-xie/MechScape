# Building the Windows (x64) package

The Python sidecar is frozen with PyInstaller, which cannot cross-compile, so
it must be built by a **Windows** Python. On a Windows PC (recommended):

```bat
:: Python 3.10/3.11 env with the server extras + PyInstaller
pip install -e ".\mechscape[server]" pyinstaller imagecodecs tifffile scikit-learn
cd mechscape-web
npm ci
npm run desktop:dist        :: builds renderer, sidecar, then NSIS installer + zip
```

Outputs land in `mechscape-web/dist/`: `MechScape Setup <version>.exe` and
`MechScape-<version>-win.zip`.

## Building from Linux/macOS with Wine (how 0.1.7 was produced)

1. Windows CPython 3.11 from python-build-standalone
   (`cpython-3.11.9+…-x86_64-pc-windows-msvc-install_only.tar.gz`).
2. Wine **11** or newer. Wine 9/10 lack `ucrtbase.crealf`/`feholdexcept`, which
   breaks numpy ≥ 2.2, scikit-learn and spatialdata at import time.
3. Download Windows wheels with the host pip:
   `pip download --platform win_amd64 --python-version 3.11 --only-binary=:all: …`.
   Build pure wheels for sdist-only deps (`asciitree`, `pims`), list the
   `uvicorn[standard]` extras explicitly (without `uvloop`), and add the
   Windows-only `pefile` and `pywin32-ctypes`. Install them offline into the
   Windows Python under Wine.
4. `MECHSCAPE_PYTHON='Z:\path\python.exe' wine python.exe packaging/build_sidecar.py`
5. `npm ci && npx vite build`, then point `MECHSCAPE_ELECTRON_DIST` at an extracted
   `electron-v<version>-win32-x64.zip` and run
   `python3 packaging/build_desktop.py --win --x64`.

`package.json` sets `"build.publish": null`; without it electron-builder's
update-info step crashes because the project has no publish target.

## Windows-specific behaviour

On Windows the sidecar does **not** read stdin for its parent watchdog: a thread
blocked reading an anonymous pipe also blocks other calls on that handle, which
deadlocked the first project open. Electron passes `MECHSCAPE_PARENT_PID` and
spawns the sidecar with stdin ignored. The sidecar waits on that process handle
and exits when Electron exits, including after a crash.
