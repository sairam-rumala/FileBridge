# Run from the project root: python -m PyInstaller packaging/LANShare.spec
from pathlib import Path
import ssl
root = Path(SPECPATH).resolve().parent
# Managed Python runtimes may require this companion file for SSLContext.
runtime_ca = Path(ssl.__file__).with_name("codex-rejected-cas.pem")
runtime_data = [(runtime_ca.name, str(runtime_ca), "DATA")] if runtime_ca.is_file() else []
analysis = Analysis([str(root/'main.py')], pathex=[str(root)],
    binaries=[], datas=[(str(root/'assets'),'assets'),(str(root/'browser_share/templates'),'browser_share/templates')],
    hiddenimports=['ui.transfer_notifications','platform_windows.lan_access','uvicorn.logging','uvicorn.loops.auto','uvicorn.protocols.http.auto','uvicorn.protocols.http.h11_impl','uvicorn.lifespan.on'],
    hookspath=[], runtime_hooks=[], excludes=[])
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, analysis.binaries, analysis.datas + runtime_data,
    name='FileBridge', debug=False, strip=False, upx=False, console=False,
    icon=str(root/'assets/app.ico'))
