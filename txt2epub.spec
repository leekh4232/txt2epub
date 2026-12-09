# PyInstaller 빌드 설정. 맥은 txt2epub.app, 윈도우는 txt2epub.exe 한 파일을 만든다.
#   pyinstaller --noconfirm txt2epub.spec
import os
import re
import subprocess
import sys
from pathlib import Path

version = re.search(r'__version__ = "(.+?)"', Path("txt2epub/__init__.py").read_text(encoding="utf-8")).group(1)

# 아이콘은 프로그램이 직접 그리는 그림을 쓴다 (png 를 icns·ico 로 바꾸는 일은 PyInstaller 가 Pillow 로 한다)
icon = Path("build") / "icon.png"
icon.parent.mkdir(exist_ok=True)
subprocess.run([sys.executable, "-m", "txt2epub", "--make-icon", str(icon)], check=True,
               env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})

# 내장 CSS·글꼴과 그 라이선스 전문을 프로그램 안에 함께 넣는다
a = Analysis(["run.py"], pathex=["."], excludes=["tkinter", "pytest"],
             datas=[("txt2epub/resources", "txt2epub/resources")])
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="txt2epub", console=False)
    coll = COLLECT(exe, a.binaries, a.datas, name="txt2epub")
    app = BUNDLE(
        coll,
        name="txt2epub.app",
        bundle_identifier="io.github.leekh4232.txt2epub",
        version=version,
        icon=str(icon),
        info_plist={"NSHighResolutionCapable": True, "CFBundleDisplayName": "txt2epub",
                    "LSApplicationCategoryType": "public.app-category.productivity"},
    )
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="txt2epub", console=False, icon=str(icon))
