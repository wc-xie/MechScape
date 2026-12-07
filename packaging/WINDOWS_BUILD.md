# Building the Windows x64 package

Build on Windows x64 with Python 3.12 and Node.js 22 or newer to reproduce this
release's packaging environment. The engine supports Python 3.10–3.12; the
Windows constraints below were captured with Python 3.12.7. PyInstaller
freezes the local Python runtime, so a macOS sidecar cannot be reused on Windows.
Install the renderer dependencies on Windows as well; an existing macOS
`node_modules` directory contains the wrong Electron binary.

Run these commands in PowerShell from the repository root. `python` must select
Python 3.12; check with `python --version` first.

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install `
  -c .\packaging\constraints\windows-x64-py312.txt -e ".[server,cli]" pyinstaller

$env:MECHSCAPE_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
$env:MECHSCAPE_SIDECAR_OUTPUT = Join-Path $PWD "dist-sidecar-windows"
$env:MECHSCAPE_SIDECAR_DIST = $env:MECHSCAPE_SIDECAR_OUTPUT
$version = (Get-Content .\apps\desktop\package.json | ConvertFrom-Json).version
$env:MECHSCAPE_PACKAGE_OUTPUT = Join-Path $PWD "dist\windows-$version"

Push-Location .\apps\desktop
npm.cmd ci --legacy-peer-deps
node .\node_modules\electron\install.js
npm.cmd run build
node --test tests/*.test.cjs
Pop-Location

& $env:MECHSCAPE_PYTHON .\packaging\build_sidecar.py
& $env:MECHSCAPE_PYTHON .\packaging\build_desktop.py --win --x64
```

The [Windows constraints](constraints/windows-x64-py312.txt) record the captured
build dependencies. Run the bundled-service verification below before
distributing a package built from them.

The output directory contains `MechScape Setup <version>.exe`,
`MechScape-<version>-win.zip`, and the unpacked `win-unpacked` application.
The installer and ZIP include Python and the scientific dependencies; end users
do not need to install Python or Node.js. Signing requires release credentials.

Use `--legacy-peer-deps` with this repository's npm lockfile. The explicit
Electron install step downloads the Windows runtime; the Electron package used
by this release does not download it through an npm postinstall hook.

The environment variables keep Windows products separate from existing macOS
builds. Without overrides, desktop products go to `apps/desktop/dist` and the
sidecar goes to `dist-sidecar`. Electron Builder stages its work on the system
volume and excludes AppleDouble metadata when copying products back.

For an offline build, set `MECHSCAPE_ELECTRON_DIST` to a local extracted Windows
x64 Electron distribution matching the version installed by `npm ci`.
`build.publish` remains `null`; this project does not publish update metadata.

### Electron download settings

If GitHub downloads are unavailable, select an Electron mirror before running
the install step. If your network requires the proxy already configured in
`HTTPS_PROXY` or `HTTP_PROXY`, enable Electron's proxy support in the same
PowerShell session:

```powershell
# Optional mirror:
$env:ELECTRON_MIRROR = "https://npmmirror.com/mirrors/electron/"
# Optional proxy support:
$env:ELECTRON_GET_USE_PROXY = "true"

Push-Location .\apps\desktop
node .\node_modules\electron\install.js
Pop-Location
```

The download must provide Windows x64 Electron matching the installed npm
package version. An extracted runtime supplied through
`MECHSCAPE_ELECTRON_DIST` can replace this download during packaging.

## Validate the bundled service

From the repository root, using the same environment and output variables:

```powershell
& $env:MECHSCAPE_PYTHON .\tools\verify_desktop.py `
  --resources "$env:MECHSCAPE_PACKAGE_OUTPUT\win-unpacked\resources" `
  --output .\_validation\windows
& $env:MECHSCAPE_PYTHON .\tools\capture_environment.py `
  --output "$env:MECHSCAPE_PACKAGE_OUTPUT\runtime-lock.json"
```

The verification creates a disposable synthetic project and exercises the frozen
service, authenticated requests, PCA, queries, annotations, all export formats,
restart, and interrupted-write recovery. It retains the fixture and
`frozen-results.json` under `_validation/windows`. Open
`win-unpacked/MechScape.exe` for native UI validation as well.

## Windows process ownership

Electron passes `MECHSCAPE_PARENT_PID` and starts the service with stdin ignored.
The service watches that process handle and exits when Electron exits, including
after a crash. A watchdog blocked on an anonymous stdin pipe can deadlock other
Windows handle operations, so the verification tool uses the same PID-based
ownership and explicitly terminates each service before testing its restart.
