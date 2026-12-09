"""Markdown/TXT → EPUB 변환기 (pandoc GUI, PySide6 · macOS·Windows)

- pandoc 설치 여부 확인, 없으면 자동 설치(공식 최신판을 ~/.config/txt2epub/bin 에 받음)·설치 페이지·설치 파일 실행 제공
- pandoc-works.bat 의 값을 기본값으로 사용
- style.css 와 글꼴을 프로그램에 내장 (사용자 지정 파일로 교체 가능)
- 새 버전이 나오면 알리고, 받아서 바꾼 뒤 다시 실행 (update.py)

명령줄 (빌드한 실행 파일도 같은 인자를 받는다):
  python -m txt2epub --check                              # pandoc 확인만 하고 종료 (GUI 없음)
  python -m txt2epub --input 책.md [--output 책.epub] [--cover cover.png]
                     [--meta title=제목 --meta author=작가 ...]
                     [--auto] [--close-on-done] [--result-json 결과.json]
  --auto            창을 띄우자마자 기본값으로 변환 시작
  --close-on-done   변환에 성공하면 창을 자동으로 닫음
  --result-json     마지막 변환 결과를 JSON으로 저장 (status: done/fail/cancelled/aborted/closed)
  --selftest [파일]  화면 없이 창·변환을 점검 (빌드 확인용)
  종료 코드: 마지막 변환이 성공했으면 0, 아니면 1
"""
import argparse
import json
import os
import platform
import re
import shlex
import shutil
import string
import struct
import subprocess
import sys
import tempfile
import threading
import time
import queue
import traceback
import webbrowser
import zipfile
from pathlib import Path

from . import __version__, txt2md, update

APP_TITLE = 'EPUB 변환기 (pandoc)'
PANDOC_INSTALL_URL = 'https://pandoc.org/installing.html'
RES_DIR = Path(__file__).resolve().parent / 'resources'
PANDOC_DIR = update.CONFIG_DIR / 'bin'   # 자동 설치한 pandoc 위치
# 이 프로그램이 text-to-epub 스킬 안에 있던 때 자동 설치한 pandoc 도 찾아 쓴다
OLD_PANDOC_DIR = Path.home() / '.config' / 'text-to-epub' / 'bin'
UA = {'User-Agent': 'txt2epub'}

# --- pandoc-works.bat 에 명시된 값 (기본값) ---
BAT_DEFAULTS = {
    'from': 'markdown-tex_math_dollars-tex_math_single_backslash',
    'to': 'epub3',
    'toc_depth': 2,
    'css': 'style.css',
    'cover': 'cover.png',
    # 배치 파일은 KoPub 돋움·바탕을 썼다. 공개 프로그램에는 다시 배포해도 되는(OFL) 글꼴을 같은 자리에 넣었다
    'fonts': ['Pretendard-Medium.otf', 'Pretendard-Bold.otf', 'NotoSerifKR-Light.otf', 'Crimson-Roman.otf'],
    'resource_path': '.',
    'verbose': True,
    # 배치 파일에는 다른 책의 예시값이 들어 있었다. 공개 프로그램에서는 언어만 채우고 나머지는 비워 둔다
    'meta': {'lang': 'ko-KR'},
}
# 권장 추가 설정 (배치 파일에 없던 값)
RECOMMENDED = {
    'shift': -1,          # md 1수준(도서명)을 제목으로 쓰고 목차는 2~3수준으로 구성
    'split_level': 3,     # 회차(md ####)마다 XHTML 분리 → 전자책 뷰어 로딩 속도 개선
    'toc_page': True,     # 본문 앞에 목차 페이지 표시
    'title_page': True,
    'fix_font_urls': True,
}
META_FIELDS = [
    ('title', '제목'), ('author', '작가'), ('publisher', '출판사'), ('date', '날짜'),
    ('lang', '언어'), ('description', '소개'), ('rights', '저작권'), ('identifier', '식별자(ISBN 등)'),
]
FONT_EXTS = {'.otf', '.ttf', '.woff', '.woff2'}
COVER_EXTS = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}
INPUT_EXTS = {'.md', '.markdown', '.txt'}
CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0
IS_WIN = sys.platform == 'win32'
IS_MAC = sys.platform == 'darwin'
# 운영체제별 pandoc 설치 파일 이름 (폴더에 받아 둔 설치 파일 실행용)
INSTALLER_GLOB = 'pandoc-*-windows-*.msi' if IS_WIN else 'pandoc-*-macOS*.pkg' if IS_MAC else 'pandoc-*.deb'
# pandoc 은 진행 상황을 출력하지 않으므로, 입력 크기 ÷ 기준 변환 속도로 예상 시간을 잡아 진행률을 표시한다
# (지난 변환 속도를 홈 폴더에 저장하던 방식은 뺐다. 홈에 파일을 남기지 않기 위해서다)
DEFAULT_RATE = 700_000   # 바이트/초 (8.9MB 원고 기준 실측 약 12초)


class UserAbort(Exception):
    """사용자가 확인 대화상자에서 취소함."""


class CheckError(Exception):
    """변환 전 검사에서 진행 불가능한 문제가 발견됨."""


# ---------------------------------------------------------------- 유틸리티

def find_pandoc(custom=None):
    cands = []
    if custom:
        cands.append(Path(custom))
    w = shutil.which('pandoc')
    if w:
        cands.append(Path(w))
    for d in (PANDOC_DIR, OLD_PANDOC_DIR):
        cands.append(d / ('pandoc.exe' if IS_WIN else 'pandoc'))
    if IS_WIN:
        for env in ('LOCALAPPDATA', 'ProgramFiles', 'ProgramFiles(x86)'):
            base = os.environ.get(env)
            if base:
                cands.append(Path(base) / 'Pandoc' / 'pandoc.exe')
    else:
        # Finder 에서 띄우면 PATH 에 Homebrew 경로가 없을 수 있어 직접 찾는다
        cands += [Path('/opt/homebrew/bin/pandoc'), Path('/usr/local/bin/pandoc'), Path.home() / '.local/bin/pandoc']
    for c in cands:
        if c.is_file():
            return c
    return None


def open_path(path):
    """파일·폴더를 운영체제 기본 프로그램으로 연다 (Windows: 탐색기, macOS: Finder)."""
    if IS_WIN:
        os.startfile(str(path))
    else:
        subprocess.Popen(['open' if IS_MAC else 'xdg-open', str(path)])


def pandoc_version(exe):
    """(버전 튜플, 버전 문자열) 반환. 실행 실패 시 예외."""
    r = subprocess.run([str(exe), '--version'], capture_output=True, timeout=20,
                       creationflags=CREATE_NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode('utf-8', 'replace').strip() or f'종료 코드 {r.returncode}')
    first = r.stdout.decode('utf-8', 'replace').splitlines()[0]
    m = re.search(r'(\d+)\.(\d+)(?:\.(\d+))?', first)
    if not m:
        raise RuntimeError(f'버전 정보를 해석할 수 없습니다: {first}')
    return tuple(int(x or 0) for x in m.groups()), m.group(0)


def image_size(path):
    """PNG/JPEG/GIF 이미지 크기와 실제 형식. 판별 불가 시 (None, None, 형식)."""
    with open(path, 'rb') as f:
        head = f.read(32)
        if head.startswith(b'\x89PNG\r\n\x1a\n'):
            w, h = struct.unpack('>II', head[16:24])
            return w, h, 'png'
        if head[:6] in (b'GIF87a', b'GIF89a'):
            w, h = struct.unpack('<HH', head[6:10])
            return w, h, 'gif'
        if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
            return None, None, 'webp'
        if head[:2] == b'\xff\xd8':
            f.seek(2)
            while True:
                b = f.read(1)
                while b and b != b'\xff':
                    b = f.read(1)
                while b == b'\xff':
                    b = f.read(1)
                if not b:
                    break
                marker = b[0]
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                    continue
                seg = f.read(2)
                if len(seg) < 2:
                    break
                ln = struct.unpack('>H', seg)[0]
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    data = f.read(5)
                    h, w = struct.unpack('>HH', data[1:5])
                    return w, h, 'jpeg'
                f.seek(ln - 2, 1)
            return None, None, 'jpeg'
    return None, None, None


def font_signature_ok(path):
    with open(path, 'rb') as f:
        head = f.read(4)
    return head in (b'OTTO', b'\x00\x01\x00\x00', b'true', b'wOFF', b'wOF2', b'ttcf')


def decode_text(data):
    for enc in ('utf-8-sig', 'cp949', 'utf-16'):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise CheckError('파일 인코딩을 판별할 수 없습니다 (UTF-8/CP949/UTF-16 모두 실패).')


def decode_head(path, size):
    """파일 앞부분만 읽어 해독한다. 잘린 끝의 깨진 멀티바이트 글자는 버린다."""
    with open(path, 'rb') as f:
        data = f.read(size + 1)
    if len(data) <= size:
        return decode_text(data)
    data = data[:size]
    for enc in ('utf-8-sig', 'cp949'):
        for cut in range(4):  # 글자 중간에서 잘렸으면 최대 3바이트까지 덜어낸다
            try:
                return data[:len(data) - cut].decode(enc), enc
            except UnicodeDecodeError:
                continue
    return decode_text(data)


def glob_escape(path):
    """pandoc 은 --epub-embed-font 값을 glob 패턴으로 읽는다. 경로의 [ * ? < 를 글자 그대로 찾게 바꾼다.

    바꾸지 않으면 '[소설] 원고' 같은 폴더 안의 글꼴을 찾지 못해, 경고만 남기고 글꼴 없는 EPUB 이 만들어진다.
    """
    return re.sub(r'([\[*?<])', r'[\1]', str(path))


def epub_filename(title, author):
    """EPUB 파일 이름 규칙: '도서명ㅣ작가명.epub' (구분자는 한글 모음 'ㅣ'). 작가가 없으면 '도서명.epub'."""
    clean = lambda t: re.sub(r'\s+', ' ', re.sub(r'[\\/:*?"<>|]', '_', t)).strip(' .')
    title, author = clean(title or ''), clean(author or '')
    if not title:
        return None
    return f'{title}ㅣ{author}.epub' if author else f'{title}.epub'


def read_yaml_meta(text):
    """md 앞머리 YAML 블록에서 'key: value' 형식의 단순 값만 읽는다."""
    m = re.match(r'^---\r?\n(.*?)\r?\n(?:---|\.\.\.)\r?\n', text, re.S)
    if not m:
        return {}
    meta = {}
    for line in m.group(1).splitlines():
        mm = re.match(r'^([A-Za-z_-]+):\s*(.*)$', line)
        if mm:
            v = mm.group(2).strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in '"\'':
                v = v[1:-1].replace('\\"', '"').replace('\\\\', '\\')
            meta[mm.group(1)] = v
    return meta


def isbn13_valid(digits):
    if len(digits) != 13 or not digits.isdigit():
        return False
    s = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits[:12]))
    return (10 - s % 10) % 10 == int(digits[12])


def parse_bat(text):
    """pandoc-works.bat 의 pandoc 인자를 해석한다."""
    joined = re.sub(r'\^\s*\r?\n', ' ', text)
    m = re.search(r'^\s*pandoc(?:\.exe)?\s+(.*)$', joined, re.M | re.I)
    if not m:
        raise CheckError('배치 파일에서 pandoc 명령을 찾지 못했습니다.')
    args = shlex.split(m.group(1), posix=True)
    res = {'fonts': [], 'meta': {}}
    for a in args:
        if not a.startswith('--'):
            res['input'] = a
            continue
        key, _, val = a[2:].partition('=')
        if key == 'from':
            res['from'] = val
        elif key == 'to':
            res['to'] = val
        elif key == 'output':
            res['output'] = val
        elif key == 'toc-depth':
            res['toc_depth'] = int(val)
        elif key == 'css':
            res['css'] = val
        elif key == 'epub-cover-image':
            res['cover'] = val
        elif key == 'epub-embed-font':
            res['fonts'].append(val)
        elif key == 'resource-path':
            res['resource_path'] = val
        elif key == 'verbose':
            res['verbose'] = True
        elif key == 'metadata':
            k, _, v = val.partition('=')
            res['meta']['lang' if k == 'language' else k] = v
    return res


# ---------------------------------------------------------------- pandoc 자동 설치

def install_pandoc(on_progress, stop=None):
    """GitHub 의 pandoc 최신 배포판(zip)에서 실행 파일만 PANDOC_DIR 에 받는다. 받은 경로를 돌려준다."""
    import urllib.request
    req = urllib.request.Request('https://api.github.com/repos/jgm/pandoc/releases/latest', headers=UA)
    with update.urlopen(req, timeout=30) as r:
        rel = json.load(r)
    if IS_WIN:
        want = 'windows-x86_64.zip'
    elif IS_MAC:
        want = ('arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x86_64') + '-macOS.zip'
    else:
        raise RuntimeError('이 운영체제는 자동 설치를 지원하지 않습니다. 패키지 관리자로 pandoc 을 설치하세요.')
    asset = next((a for a in rel['assets'] if a['name'].endswith(want)), None)
    if not asset:
        raise RuntimeError(f'pandoc {rel.get("tag_name")} 배포판에서 {want} 파일을 찾지 못했습니다.')
    work = Path(tempfile.mkdtemp(prefix='pandoc_dl_'))
    try:
        z = work / asset['name']
        req = urllib.request.Request(asset['browser_download_url'], headers=UA)
        with update.urlopen(req, timeout=60) as r, open(z, 'wb') as f:
            total = int(r.headers.get('content-length') or 0)
            done = 0
            while True:
                if stop and stop():
                    raise UserAbort()
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if total:
                    on_progress(f'pandoc {rel["tag_name"]} 받는 중 {done * 100 // total}% ({done / 1e6:.0f}/{total / 1e6:.0f}MB)',
                                done * 100 // total)
        exe_name = 'pandoc.exe' if IS_WIN else 'pandoc'
        with zipfile.ZipFile(z) as zf:
            member = next((n for n in zf.namelist() if n.endswith('/' + exe_name) or n == exe_name), None)
            if not member:
                raise RuntimeError('받은 파일에 pandoc 실행 파일이 없습니다.')
            PANDOC_DIR.mkdir(parents=True, exist_ok=True)
            dest = PANDOC_DIR / exe_name
            tmp = dest.with_suffix('.part')
            tmp.write_bytes(zf.read(member))
            os.chmod(tmp, 0o755)
            os.replace(tmp, dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    pandoc_version(dest)  # 실행되는지 확인
    return dest


# ---------------------------------------------------------------- 화면 (PySide6)

from PySide6.QtCore import QRectF, QSettings, Qt, QTimer, QUrl  # noqa: E402
from PySide6.QtGui import (QAction, QBrush, QColor, QDesktopServices, QFont, QGuiApplication, QIcon,  # noqa: E402
                           QImage, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog,  # noqa: E402
                               QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMainWindow,
                               QMenu, QMessageBox, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSpinBox,
                               QSplitter, QTabWidget, QTextBrowser, QTextEdit, QVBoxLayout, QWidget)

THEMES = {
    'light': dict(bg='#f3f4f6', surface='#ffffff', surface2='#f1f2f5', border='#e3e5e9', text='#16181b',
                  sub='#5f6672', faint='#9aa1ab', accent='#4f46e5', accent_hover='#4338ca', accent_soft='#eef0fe',
                  ok='#15803d', ok_soft='#e8f6ed', warn='#b45309', warn_soft='#fdf4e3', err='#d42b2b',
                  err_soft='#fdeeee', info='#2f5fd0', info_soft='#eef3fd', track='#e6e8ec'),
    'dark': dict(bg='#0e1012', surface='#16181b', surface2='#1e2125', border='#2a2e34', text='#e9ebee',
                 sub='#a0a6ae', faint='#6c727a', accent='#6366f1', accent_hover='#7c7ff5', accent_soft='#22244a',
                 ok='#4ade80', ok_soft='#12261a', warn='#fbbf24', warn_soft='#2b2412', err='#f87171',
                 err_soft='#2f1819', info='#7aa2f7', info_soft='#162036', track='#2a2e34'),
}

QSS = string.Template("""
* { font-size: 13px; }
QWidget { color: $text; }
QMainWindow, QWidget#root { background: $bg; }
QFrame#card { background: $surface; border: 1px solid $border; border-radius: 14px; }
QLabel { background: transparent; }
QLabel#h1 { font-size: 19px; font-weight: 700; }
QLabel#h2 { font-size: 15px; font-weight: 700; }
QLabel#book { font-size: 17px; font-weight: 800; }
QLabel#sub { color: $sub; }
QLabel#section { color: $sub; font-size: 11px; font-weight: 700; }
QLabel#hint { color: $faint; font-size: 12px; }
QLabel#chip { background: $surface2; border: 1px solid $border; border-radius: 10px; padding: 3px 10px; color: $sub;
              font-size: 12px; font-weight: 600; }
QLabel#chip[tone="ok"] { color: $ok; } QLabel#chip[tone="warn"] { color: $warn; }
QLabel#chip[tone="err"] { color: $err; border-color: $err; }
QLabel#cover { background: $surface2; border: 1px dashed $border; border-radius: 10px; color: $faint; }
QLineEdit, QComboBox, QSpinBox, QTextEdit {
    background: $surface2; border: 1px solid $border; border-radius: 9px; padding: 7px 10px;
    selection-background-color: $accent; selection-color: white; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border: 1px solid $accent; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled { color: $faint; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox QAbstractItemView { background: $surface; border: 1px solid $border; outline: 0; padding: 4px;
    selection-background-color: $accent_soft; selection-color: $text; }
QSpinBox::up-button, QSpinBox::down-button { width: 18px; border: none; }
QPushButton { background: $surface2; border: 1px solid $border; border-radius: 9px; padding: 7px 14px; font-weight: 600; }
QPushButton:hover { border-color: $faint; }
QPushButton:disabled { color: $faint; }
QPushButton[kind="primary"] { background: $accent; border: 1px solid $accent; color: white; padding: 9px 22px; }
QPushButton[kind="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[kind="primary"]:disabled { background: $track; border-color: $track; color: $faint; }
QPushButton[kind="ghost"] { background: transparent; border: none; color: $sub; padding: 6px 10px; }
QPushButton[kind="ghost"]:hover { color: $text; background: $surface2; }
QPushButton[kind="danger"] { color: $err; }
QPushButton[kind="danger"]:hover { border-color: $err; }
QPushButton[kind="danger"]:disabled { color: $faint; }
QListWidget { background: $surface2; border: 1px solid $border; border-radius: 9px; padding: 4px; }
QListWidget::item { padding: 5px 6px; border-radius: 6px; }
QListWidget::item:selected { background: $accent_soft; color: $text; }
QTabWidget::pane { border: none; }
QTabBar::tab { background: transparent; color: $sub; padding: 9px 14px; border: none;
    border-bottom: 2px solid transparent; font-weight: 700; }
QTabBar::tab:selected { color: $text; border-bottom: 2px solid $accent; }
QTabBar::tab:hover { color: $text; }
QProgressBar { background: $track; border: none; border-radius: 5px; max-height: 10px; min-height: 10px; color: transparent; }
QProgressBar::chunk { background: $accent; border-radius: 5px; }
QProgressBar#thin { max-height: 4px; min-height: 4px; border-radius: 2px; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 4px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { width: 0; height: 0; background: none; }
QFrame#banner { border-radius: 12px; border: 1px solid $border; background: $surface; }
QFrame#banner[tone="ok"] { background: $ok_soft; border-color: $ok; }
QFrame#banner[tone="warn"] { background: $warn_soft; border-color: $warn; }
QFrame#banner[tone="err"] { background: $err_soft; border-color: $err; }
QFrame#banner[tone="info"] { background: $info_soft; border-color: $info; }
QFrame#radiocard { background: $surface2; border: 1px solid $border; border-radius: 11px; }
QMenu { background: $surface; border: 1px solid $border; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 7px 18px; border-radius: 6px; }
QMenu::item:selected { background: $accent_soft; }
QMenu::separator { height: 1px; background: $border; margin: 5px 8px; }
QToolTip { background: $surface; color: $text; border: 1px solid $border; padding: 6px; border-radius: 6px; }
QSplitter::handle { background: transparent; }
QCheckBox { spacing: 8px; }
""")


def apply_theme(app, mode):
    dark = (QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark) if mode == 'system' else mode == 'dark'
    t = THEMES['dark' if dark else 'light']
    pal = QPalette()
    for role, key in ((QPalette.Window, 'bg'), (QPalette.Base, 'surface2'), (QPalette.Text, 'text'),
                      (QPalette.WindowText, 'text'), (QPalette.Button, 'surface2'), (QPalette.ButtonText, 'text'),
                      (QPalette.Highlight, 'accent'), (QPalette.ToolTipBase, 'surface'), (QPalette.ToolTipText, 'text'),
                      (QPalette.PlaceholderText, 'faint')):
        pal.setColor(role, QColor(t[key]))
    pal.setColor(QPalette.HighlightedText, QColor('white'))
    app.setPalette(pal)
    app.setStyleSheet(QSS.substitute(t))
    app.setProperty('theme', t)
    return t


def theme():
    return QApplication.instance().property('theme') or THEMES['light']


def repolish(w):
    w.style().unpolish(w)
    w.style().polish(w)


def make_icon_pixmap(size=256):
    """앱 아이콘: 남색 둥근 사각형 위의 펼친 책"""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size
    g = QLinearGradient(0, 0, s, s)
    g.setColorAt(0, QColor('#6d6af7'))
    g.setColorAt(1, QColor('#3730a3'))
    path = QPainterPath()
    path.addRoundedRect(QRectF(s * 0.06, s * 0.06, s * 0.88, s * 0.88), s * 0.22, s * 0.22)
    p.fillPath(path, QBrush(g))
    p.setPen(QPen(QColor('white'), s * 0.05, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    left = QPainterPath()
    left.moveTo(s * 0.50, s * 0.34)
    left.cubicTo(s * 0.42, s * 0.28, s * 0.30, s * 0.27, s * 0.22, s * 0.30)
    left.lineTo(s * 0.22, s * 0.70)
    left.cubicTo(s * 0.30, s * 0.67, s * 0.42, s * 0.68, s * 0.50, s * 0.74)
    right = QPainterPath()
    right.moveTo(s * 0.50, s * 0.34)
    right.cubicTo(s * 0.58, s * 0.28, s * 0.70, s * 0.27, s * 0.78, s * 0.30)
    right.lineTo(s * 0.78, s * 0.70)
    right.cubicTo(s * 0.70, s * 0.67, s * 0.58, s * 0.68, s * 0.50, s * 0.74)
    p.drawPath(left)
    p.drawPath(right)
    p.drawLine(int(s * 0.50), int(s * 0.34), int(s * 0.50), int(s * 0.74))
    p.end()
    return pm


def card():
    f = QFrame()
    f.setObjectName('card')
    return f


def label(text='', name=None, wrap=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def button(text, kind=None, tip=None, slot=None):
    b = QPushButton(text)
    if kind:
        b.setProperty('kind', kind)
    if tip:
        b.setToolTip(tip)
    if slot:
        b.clicked.connect(slot)
    b.setCursor(Qt.PointingHandCursor)
    return b


class Banner(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName('banner')
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 10, 10)
        lay.setSpacing(10)
        self.icon = label('', 'h2')
        self.icon.setFixedWidth(20)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = label('', 'h2', wrap=True)
        self.title.setStyleSheet('font-size:14px;')
        self.text = label('', 'sub', wrap=True)
        self.text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.bar = QProgressBar()
        self.bar.setObjectName('thin')
        self.bar.setTextVisible(False)
        self.bar.hide()
        col.addWidget(self.title)
        col.addWidget(self.text)
        col.addWidget(self.bar)
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        lay.addLayout(col, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(6)
        lay.addLayout(self.actions)
        self.close_btn = button('✕', 'ghost', '닫기', self.hide)
        lay.addWidget(self.close_btn, 0, Qt.AlignTop)
        self.hide()

    def show_msg(self, tone, title, text='', actions=(), closable=True):
        self.setProperty('tone', tone)
        repolish(self)
        self.icon.setText({'ok': '✓', 'warn': '!', 'err': '!', 'info': 'i'}.get(tone, ''))
        self.icon.setStyleSheet(f'color:{theme()[tone]}; font-size:16px; font-weight:800;')
        self.title.setText(title)
        self.text.setText(text)
        self.text.setVisible(bool(text))
        while self.actions.count():
            w = self.actions.takeAt(0).widget()
            if w:
                w.deleteLater()
        for t, fn, kind in actions:
            self.actions.addWidget(button(t, kind, slot=fn))
        self.close_btn.setVisible(closable)
        self.bar.hide()
        self.show()


# 위젯 값을 tk 변수처럼 get()/set() 으로 다루는 작은 어댑터 (검사·명령 구성 코드를 그대로 쓰려고)
class LineVar:
    def __init__(self, w):
        self.w = w

    def get(self):
        return self.w.text()

    def set(self, v):
        self.w.setText(str(v))


class SpinVar(LineVar):
    def get(self):
        return self.w.value()

    def set(self, v):
        self.w.setValue(int(v))


class CheckVar(LineVar):
    def get(self):
        return self.w.isChecked()

    def set(self, v):
        self.w.setChecked(bool(v))


class ComboVar(LineVar):
    def get(self):
        return self.w.currentText()

    def set(self, v):
        self.w.setCurrentText(str(v))


class CssModeVar:
    def __init__(self, builtin, custom):
        self.b, self.c = builtin, custom

    def get(self):
        return 'custom' if self.c.isChecked() else 'builtin'

    def set(self, v):
        (self.c if v == 'custom' else self.b).setChecked(True)


def spin(lo, hi, val):
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setValue(val)
    s.setFixedWidth(90)
    return s


class UpdateDialog(QDialog):
    """새 버전 알림. 「지금 업데이트」를 누르면 받아서 확인하고, 바꿔 끼울 보조 스크립트를 띄운다.

    닫힌 뒤 restart 가 참이면 부른 쪽이 프로그램을 끝내야 한다(보조 스크립트가 그것을 기다린다).
    skipped 가 참이면 「이 버전 건너뛰기」를 누른 것이다.
    """

    def __init__(self, parent, release, current, busy=None):
        super().__init__(parent)
        self.setWindowTitle('업데이트')
        self.setMinimumSize(560, 460)
        self.release = release
        self.busy = busy or (lambda: False)   # 변환 중인지 (변환 중에는 프로그램을 닫지 않는다)
        self.target = update.install_target()
        self.asset = update.pick_asset(release)
        self.restart = False
        self.skipped = False
        self.stop = threading.Event()
        self.q = queue.Queue()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)

        notes = QTextBrowser()
        notes.setOpenExternalLinks(True)
        notes.setMarkdown(release.notes or '릴리스 노트가 없습니다.')
        self.note = label(self.how(), 'sub', wrap=True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        self.btn_skip = button('이 버전 건너뛰기', slot=self.skip)
        self.btn_later = button('나중에', slot=self.reject)
        if self.installable:
            self.btn_go = button('지금 업데이트', 'primary', slot=self.start)
        else:
            self.btn_go = button('릴리스 페이지 열기', 'primary', slot=self.open_page)
        row = QHBoxLayout()
        row.addWidget(self.btn_skip)
        row.addStretch()
        row.addWidget(self.btn_later)
        row.addWidget(self.btn_go)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        lay.addWidget(label(f'EPUB 변환기 {release.version} 이 나왔습니다', 'h1'))
        lay.addWidget(label(f'지금 버전 {current}   →   새 버전 {release.version}', 'sub'))
        lay.addWidget(label('릴리스 노트', 'section'))
        lay.addWidget(notes, 1)
        lay.addWidget(self.note)
        lay.addWidget(self.bar)
        lay.addLayout(row)

    @property
    def installable(self):
        return self.target is not None and self.asset is not None

    def how(self):
        if self.installable:
            return '「지금 업데이트」를 누르면 새 버전을 받은 뒤, 프로그램을 닫고 바꿔서 다시 엽니다.'
        if not update.is_frozen():
            return '소스로 실행 중이어서 자동으로 바꾸지 않습니다. 릴리스 페이지에서 받거나 저장소를 pull 해서 올리세요.'
        if self.asset is None:
            return '이 릴리스에는 이 컴퓨터에 맞는 파일이 없습니다. 릴리스 페이지에서 확인하세요.'
        return ('프로그램이 있는 위치에 쓸 수 없어 자동으로 바꾸지 못합니다. 릴리스 페이지에서 직접 받으세요. '
                '(macOS 는 앱을 응용 프로그램 폴더로 옮긴 뒤 다시 열면 자동으로 바꿀 수 있습니다.)')

    def open_page(self):
        QDesktopServices.openUrl(QUrl(self.release.page))
        self.accept()

    def skip(self):
        self.skipped = True
        self.reject()

    def set_busy(self, on):
        self.bar.setVisible(on)
        self.btn_go.setEnabled(not on)
        self.btn_skip.setEnabled(not on)
        self.btn_later.setText('취소' if on else '나중에')

    def start(self):
        if self.busy():
            QMessageBox.information(self, '업데이트', '변환이 진행 중입니다. 변환이 끝난 뒤 업데이트하세요.')
            return
        self.stop.clear()
        self.set_busy(True)
        self.bar.setRange(0, 0)
        self.note.setText('새 버전을 받는 중…')
        asset, stop, q = self.asset, self.stop, self.q

        def work():
            folder = update.work_dir()
            try:
                path = update.download(asset, folder, lambda done, total: q.put(('progress', done, total)), stop.is_set)
            except update.UpdateError as e:
                shutil.rmtree(folder, ignore_errors=True)
                q.put(('fail', str(e)))
                return
            if stop.is_set():   # 다 받은 뒤에 취소한 경우
                shutil.rmtree(folder, ignore_errors=True)
                return
            q.put(('done', path))
        threading.Thread(target=work, daemon=True).start()
        self.timer.start(100)

    def poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if self.stop.is_set():
                    continue   # 취소한 뒤에 온 알림은 버린다
                if msg[0] == 'progress':
                    _, done, total = msg
                    if total:
                        self.bar.setRange(0, 100)
                        self.bar.setValue(int(done * 100 / total))
                    self.note.setText(f'새 버전을 받는 중…  {done / 1e6:.1f} MB' + (f' / {total / 1e6:.1f} MB' if total else ''))
                elif msg[0] == 'done':
                    self.timer.stop()
                    try:
                        update.start_install(self.target, msg[1])
                    except OSError as e:
                        shutil.rmtree(msg[1].parent, ignore_errors=True)
                        self.failed(f'업데이트를 시작하지 못했습니다.\n{e}')
                        return
                    self.restart = True
                    self.accept()
                    return
                else:
                    self.timer.stop()
                    self.failed(msg[1])
                    return
        except queue.Empty:
            pass

    def failed(self, message):
        self.set_busy(False)
        self.note.setText(self.how())
        QMessageBox.warning(self, '업데이트', message)

    def reject(self):
        self.stop.set()   # 받는 중이면 멈춘다. 받던 파일은 받는 쪽에서 지운다
        self.timer.stop()
        super().reject()


class App(QMainWindow):
    def __init__(self, opts=None):
        super().__init__()
        self.opts = opts
        self.exit_code = 1
        self.result = {'status': 'closed'}
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(QIcon(make_icon_pixmap(256)))
        self.setAcceptDrops(True)
        self.settings = QSettings('hossam', 'txt2epub')

        self.pandoc_exe = None
        self.pandoc_ver = None
        self.proc = None
        self.worker = None
        self.cancelled = False
        self.msgq = queue.Queue()
        self.tmpdir = None
        self.phase = 'idle'      # idle / pandoc / verify
        self.t0 = 0.0
        self.expected = 1.0
        self.in_size = 0
        self.fonts = []   # [{'name':..., 'path': Path, 'builtin': bool}]
        self.installing = False
        self.update_checking = False

        self.build_ui()
        self.reset_fonts()
        self.check_builtin_resources()
        QTimer.singleShot(100, self.check_pandoc)
        self.poller = QTimer(self)
        self.poller.timeout.connect(self.poll_queue)
        self.poller.start(100)
        self.ticker = QTimer(self)
        self.ticker.timeout.connect(self.tick)
        if opts and (opts.input or opts.output or opts.cover is not None or opts.meta or opts.auto):
            QTimer.singleShot(200, self.apply_cli)
        elif not (opts and (opts.result_json or opts.close_on_done)):
            # 명령줄 작업 없이 연 경우에만 지난 업데이트의 실패를 알리고 새 버전을 확인한다
            # (명령줄로 변환을 맡긴 쪽이 기다리는 동안 알림 창이 끼어들지 않게)
            QTimer.singleShot(0, self.show_update_error)
            if self.settings.value('update_check', True, type=bool):
                QTimer.singleShot(2000, lambda: self.check_update(manual=False))

    # ---------------- UI 구성
    def build_ui(self):
        root = QWidget()
        root.setObjectName('root')
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(12)

        top = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(make_icon_pixmap(64).scaled(34, 34, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        top.addWidget(icon)
        tcol = QVBoxLayout()
        tcol.setSpacing(0)
        tcol.addWidget(label('EPUB 변환기', 'h1'))
        tcol.addWidget(label('Markdown·TXT 원고를 내장 글꼴·스타일을 담은 전자책(EPUB)으로 만듭니다', 'sub'))
        top.addLayout(tcol)
        top.addStretch()
        self.chip = label('pandoc 확인 중…', 'chip')
        top.addWidget(self.chip)
        menu_btn = button('도구', 'ghost')
        menu_btn.setMenu(self.build_menu())
        top.addWidget(menu_btn)
        lay.addLayout(top)

        self.pandoc_banner = Banner()
        lay.addWidget(self.pandoc_banner)
        self.result_banner = Banner()
        lay.addWidget(self.result_banner)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)
        split.addWidget(self.book_card())
        rcard = card()
        rl = QVBoxLayout(rcard)
        rl.setContentsMargins(12, 6, 10, 10)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.scrolled(self.tab_files()), '파일')
        self.tabs.addTab(self.scrolled(self.tab_meta()), '메타데이터')
        self.tabs.addTab(self.scrolled(self.tab_options()), '변환 옵션')
        self.tabs.addTab(self.scrolled(self.tab_style()), '스타일·글꼴')
        self.tabs.addTab(self.tab_log(), '기록')
        rl.addWidget(self.tabs)
        split.addWidget(rcard)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([330, 820])
        lay.addWidget(split, 1)

        bcard = card()
        bl = QHBoxLayout(bcard)
        bl.setContentsMargins(16, 12, 14, 12)
        bl.setSpacing(14)
        pcol = QVBoxLayout()
        pcol.setSpacing(6)
        self.v_progress = label('대기 중', 'sub')
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        pcol.addWidget(self.v_progress)
        pcol.addWidget(self.progress)
        bl.addLayout(pcol, 1)
        bl.addWidget(button('결과 폴더 열기', 'ghost', slot=self.open_out_dir))
        self.btn_cancel = button('취소', 'danger', slot=self.cancel)
        self.btn_cancel.setEnabled(False)
        bl.addWidget(self.btn_cancel)
        self.btn_run = button('변환 시작', 'primary', slot=self.start)
        self.btn_run.setMinimumWidth(150)
        bl.addWidget(self.btn_run)
        lay.addWidget(bcard)

        geo = self.settings.value('geometry')
        if geo:
            self.restoreGeometry(geo)
        else:
            self.resize(1200, 800)
        self.setMinimumSize(980, 660)

    def scrolled(self, w):
        s = QScrollArea()
        s.setWidgetResizable(True)
        s.setWidget(w)
        return s

    def build_menu(self):
        m = QMenu(self)
        m.addAction('명령어 미리보기', self.preview_cmd)
        m.addAction('배치 파일로 저장…', self.save_bat)
        m.addAction('배치 파일 불러오기…', self.load_bat)
        m.addAction('내장 CSS 내보내기…', self.export_css)
        m.addSeparator()
        m.addAction('변환 옵션을 기본값으로', self.reset_defaults)
        m.addSeparator()
        m.addAction('pandoc 다시 확인', self.check_pandoc)
        m.addAction('pandoc 직접 지정…', self.pick_pandoc)
        m.addAction('pandoc 최신판 받기', self.auto_install)
        m.addSeparator()
        m.addAction(f'업데이트 확인 (지금 {__version__})', lambda: self.check_update(manual=True))
        auto = QAction('시작할 때 업데이트 확인', m)
        auto.setCheckable(True)
        auto.setChecked(self.settings.value('update_check', True, type=bool))
        auto.toggled.connect(lambda on: self.settings.setValue('update_check', on))
        m.addAction(auto)
        m.addSeparator()
        tm = m.addMenu('화면 테마')
        for text, key in (('시스템 설정 따름', 'system'), ('밝게', 'light'), ('어둡게', 'dark')):
            a = QAction(text, tm)
            a.triggered.connect(lambda _=False, k=key: self.set_theme(k))
            tm.addAction(a)
        return m

    def set_theme(self, key):
        self.settings.setValue('theme', key)
        apply_theme(QApplication.instance(), key)
        self.update_cover_info()

    def book_card(self):
        c = card()
        c.setMinimumWidth(300)
        c.setMaximumWidth(420)
        v = QVBoxLayout(c)
        v.setContentsMargins(18, 18, 18, 18)
        v.setSpacing(10)
        self.cover_view = QLabel('커버 이미지를\n이곳으로 끌어다 놓으세요')
        self.cover_view.setObjectName('cover')
        self.cover_view.setAlignment(Qt.AlignCenter)
        self.cover_view.setFixedSize(220, 320)
        v.addWidget(self.cover_view, 0, Qt.AlignHCenter)
        self.lbl_cover = label('', 'hint', wrap=True)
        self.lbl_cover.setAlignment(Qt.AlignCenter)
        v.addWidget(self.lbl_cover)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button('커버 고르기', slot=self.pick_cover))
        row.addWidget(button('비우기', 'ghost', slot=lambda: self.v_cover.set('')))
        row.addStretch()
        v.addLayout(row)
        v.addSpacing(6)
        self.book_title = label('원고를 고르세요', 'book', wrap=True)
        self.book_title.setAlignment(Qt.AlignCenter)
        self.book_author = label('md·txt 파일을 이 창으로 끌어다 놓아도 됩니다', 'sub', wrap=True)
        self.book_author.setAlignment(Qt.AlignCenter)
        v.addWidget(self.book_title)
        v.addWidget(self.book_author)
        v.addStretch()
        return c

    def path_row(self, grid, r, text, browse, placeholder='', extra=None):
        grid.addWidget(label(text, 'sub'), r, 0)
        e = QLineEdit()
        e.setPlaceholderText(placeholder)
        e.setClearButtonEnabled(True)
        grid.addWidget(e, r, 1)
        grid.addWidget(button('찾아보기', slot=browse), r, 2)
        if extra:
            grid.addWidget(extra, r, 3)
        return e

    def tab_files(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 8, 8)
        v.setSpacing(12)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(10)
        g.setColumnStretch(1, 1)
        self.e_input = self.path_row(g, 0, '원고 (md·txt)', self.pick_input, '변환할 원고 파일')
        self.e_output = self.path_row(g, 1, '저장할 EPUB', self.pick_output, '비우면 원고와 같은 폴더에 만듦')
        self.e_cover = self.path_row(g, 2, '커버 이미지', self.pick_cover, '없으면 커버 없이 만듦')
        self.v_input, self.v_output, self.v_cover = LineVar(self.e_input), LineVar(self.e_output), LineVar(self.e_cover)
        self.e_cover.textChanged.connect(lambda *_: self.update_cover_info())
        self.e_input.editingFinished.connect(self.on_input_typed)
        v.addLayout(g)
        v.addWidget(label('txt 를 고르면 변환할 때 제목 구조(# 권 / ## 장 / ### 회차)를 붙인 md 를 같은 폴더에 먼저 만듭니다.\n'
                          'md 앞머리(YAML)에 제목·작가가 있으면 메타데이터와 저장 이름을 자동으로 채웁니다.', 'hint', wrap=True))
        v.addStretch()
        return w

    def tab_meta(self):
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(4, 10, 8, 8)
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(10)
        g.setColumnStretch(1, 1)
        self.v_meta = {}
        for r, (k, text) in enumerate(META_FIELDS):
            g.addWidget(label(text, 'sub'), r, 0)
            e = QLineEdit(BAT_DEFAULTS['meta'].get(k, ''))
            e.setClearButtonEnabled(True)
            g.addWidget(e, r, 1)
            self.v_meta[k] = LineVar(e)
            if k in ('title', 'author'):
                e.textChanged.connect(lambda *_: self.update_book())
        g.addWidget(label('빈 칸은 pandoc 에 넘기지 않습니다. 날짜는 YYYY 또는 YYYY-MM-DD, 언어는 ko-KR 처럼 씁니다.', 'hint', wrap=True),
                    len(META_FIELDS), 0, 1, 2)
        g.setRowStretch(len(META_FIELDS) + 1, 1)
        return w

    def tab_options(self):
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(4, 10, 8, 8)
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(10)
        g.setColumnStretch(2, 1)
        e_from = QLineEdit(BAT_DEFAULTS['from'])
        c_to = QComboBox()
        c_to.addItems(['epub3', 'epub2'])
        s_toc, s_shift, s_split = spin(1, 6, BAT_DEFAULTS['toc_depth']), spin(-5, 5, RECOMMENDED['shift']), spin(1, 6, RECOMMENDED['split_level'])
        e_res = QLineEdit(BAT_DEFAULTS['resource_path'])
        e_res.setFixedWidth(200)
        rows = [
            ('입력 형식 (--from)', e_from, ''),
            ('출력 형식 (--to)', c_to, ''),
            ('목차 깊이 (--toc-depth)', s_toc, '제목 수준 이동이 -1일 때: 2 = md 2~3수준(권·장), 3 = 회차까지'),
            ('제목 수준 이동 (권장 -1)', s_shift, '-1 = md 1수준 제목(도서명)은 책 제목으로만 쓰고 목차에서 뺌'),
            ('파일 분할 수준 (권장 3)', s_split, '이동 뒤 수준 기준. 3 = 회차마다 나눠 큰 책도 뷰어가 빨리 엶'),
            ('리소스 경로', e_res, '원고 폴더 기준'),
        ]
        for r, (text, wid, hint) in enumerate(rows):
            g.addWidget(label(text, 'sub'), r, 0)
            if wid is e_from:
                g.addWidget(wid, r, 1, 1, 2)
            else:
                g.addWidget(wid, r, 1)
                g.addWidget(label(hint, 'hint', wrap=True), r, 2)
        r = len(rows)
        cb_toc = QCheckBox('본문 앞에 목차 페이지 넣기 (권장)')
        cb_title = QCheckBox('제목 페이지 만들기')
        cb_fix = QCheckBox('CSS 의 글꼴 경로를 EPUB 안 경로(../fonts/)로 자동 보정 (권장)')
        cb_verbose = QCheckBox('자세한 기록 (--verbose)')
        for i, cb in enumerate((cb_toc, cb_title, cb_fix, cb_verbose)):
            g.addWidget(cb, r + i, 0, 1, 3)
        r += 4
        e_extra = QLineEdit()
        e_extra.setPlaceholderText('pandoc 에 그대로 덧붙일 인자 (보통 비워 둠)')
        g.addWidget(label('추가 인자', 'sub'), r, 0)
        g.addWidget(e_extra, r, 1, 1, 2)
        g.addWidget(button('기본값으로 되돌리기', 'ghost', slot=self.reset_defaults), r + 1, 0, 1, 2, Qt.AlignLeft)
        g.setRowStretch(r + 2, 1)
        self.v_from, self.v_to, self.v_toc_depth = LineVar(e_from), ComboVar(c_to), SpinVar(s_toc)
        self.v_shift, self.v_split, self.v_resource = SpinVar(s_shift), SpinVar(s_split), LineVar(e_res)
        self.v_toc_page, self.v_title_page, self.v_fix_urls = CheckVar(cb_toc), CheckVar(cb_title), CheckVar(cb_fix)
        self.v_verbose, self.v_extra = CheckVar(cb_verbose), LineVar(e_extra)
        self.v_toc_page.set(RECOMMENDED['toc_page'])
        self.v_title_page.set(RECOMMENDED['title_page'])
        self.v_fix_urls.set(RECOMMENDED['fix_font_urls'])
        self.v_verbose.set(BAT_DEFAULTS['verbose'])
        return w

    def tab_style(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 8, 8)
        v.setSpacing(10)
        v.addWidget(label('스타일시트 (CSS)', 'section'))
        rb_b = QRadioButton('내장 style.css (권장)')
        rb_c = QRadioButton('직접 고른 CSS')
        grp = QButtonGroup(w)
        grp.addButton(rb_b)
        grp.addButton(rb_c)
        rb_b.setChecked(True)
        self.v_css_mode = CssModeVar(rb_b, rb_c)
        v.addWidget(rb_b)
        row = QHBoxLayout()
        row.addWidget(rb_c)
        e_css = QLineEdit()
        e_css.setPlaceholderText('CSS 파일')
        self.v_css_custom = LineVar(e_css)
        row.addWidget(e_css, 1)
        row.addWidget(button('찾아보기', slot=self.pick_css))
        v.addLayout(row)
        v.addWidget(button('내장 CSS 내보내기', 'ghost', slot=self.export_css), 0, Qt.AlignLeft)
        v.addSpacing(6)
        v.addWidget(label('담을 글꼴 (기본: 내장 글꼴 4종)', 'section'))
        frow = QHBoxLayout()
        self.font_list = QListWidget()
        self.font_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.font_list.setMinimumHeight(150)
        frow.addWidget(self.font_list, 1)
        bcol = QVBoxLayout()
        bcol.addWidget(button('글꼴 추가', slot=self.add_fonts))
        bcol.addWidget(button('고른 글꼴 빼기', slot=self.remove_fonts))
        bcol.addWidget(button('기본값 복원', 'ghost', slot=self.reset_fonts))
        bcol.addStretch()
        frow.addLayout(bcol)
        v.addLayout(frow)
        v.addWidget(label('글꼴 파일(otf·ttf·woff·woff2)을 이 창으로 끌어다 놓아도 추가됩니다.', 'hint'))
        v.addStretch()
        return w

    def tab_log(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 8, 0, 0)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        f = QFont('Menlo' if IS_MAC else 'Consolas')
        f.setStyleHint(QFont.Monospace)
        f.setPointSize(11 if IS_MAC else 9)
        self.log.setFont(f)
        v.addWidget(self.log, 1)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button('지우기', 'ghost', slot=self.log.clear))
        v.addLayout(row)
        return w

    # ---------------- 책 카드
    def update_book(self):
        t = self.v_meta['title'].get().strip()
        a = self.v_meta['author'].get().strip()
        self.book_title.setText(t or ('원고를 고르세요' if not self.v_input.get() else Path(self.v_input.get()).stem))
        self.book_author.setText(a or ('md·txt 파일을 이 창으로 끌어다 놓아도 됩니다' if not self.v_input.get() else '작가 미상'))

    # ---------------- 로그
    def write_log(self, text, tag=None):
        t = theme()
        color = {'err': t['err'], 'warn': t['warn'], 'ok': t['ok'], 'dim': t['faint']}.get(tag, t['text'])
        esc = text.rstrip('\n').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('\n', '<br>')
        self.log.append(f'<span style="color:{color}; white-space:pre-wrap;">{esc}</span>')

    def warn_box(self, title, msg):
        self.write_log(f'[경고] {msg}', 'warn')
        QMessageBox.warning(self, title, msg)

    def error_box(self, title, msg):
        self.write_log(f'[오류] {msg}', 'err')
        QMessageBox.critical(self, title, msg)

    def ask(self, title, msg):
        self.write_log(f'[확인] {msg}', 'warn')
        if QMessageBox.question(self, title, msg) != QMessageBox.Yes:
            raise UserAbort()

    def on_unhandled(self, exc, val, tb):
        detail = ''.join(traceback.format_exception(exc, val, tb))
        self.write_log(detail, 'err')
        QMessageBox.critical(self, '예상하지 못한 오류', f'{exc.__name__}: {val}\n\n자세한 내용은 기록 탭을 확인하세요.')

    # ---------------- 업데이트
    def check_update(self, manual=True):
        """새 버전이 나왔는지 백그라운드에서 확인한다.

        시작할 때의 자동 확인(manual=False)은 새 버전이 있을 때만 창을 띄우고, 그 밖에는 조용히 넘어간다.
        """
        if self.update_checking:
            return
        self.update_checking = True
        skipped = str(self.settings.value('update_skipped', '') or '')

        def work():
            try:
                self.msgq.put(('update', update.find_update(__version__, skipped, manual), manual, ''))
            except Exception as e:   # 확인에 실패해도 프로그램 사용에는 지장이 없어야 한다
                self.msgq.put(('update', None, manual, str(e) or type(e).__name__))
        threading.Thread(target=work, daemon=True).start()

    def update_checked(self, release, manual, error):
        self.update_checking = False
        if release is None:
            if error:
                self.write_log(f'새 버전을 확인하지 못했습니다: {error}', 'dim')
            if manual and error:
                QMessageBox.warning(self, '업데이트 확인', f'새 버전을 확인하지 못했습니다.\n{error}')
            elif manual:
                QMessageBox.information(self, '업데이트 확인', f'지금 쓰는 {__version__} 이 가장 새 버전입니다.')
            return
        d = UpdateDialog(self, release, __version__, busy=lambda: bool(self.worker and self.worker.is_alive()))
        d.exec()
        if d.skipped:
            self.settings.setValue('update_skipped', release.version)
        if d.restart:
            self.close()   # 보조 스크립트가 이 프로그램이 끝나기를 기다린다

    def show_update_error(self):
        """지난 업데이트가 실패해 원래 버전으로 다시 열린 경우 그 이유를 알린다."""
        error = update.take_error()
        if error:
            self.warn_box('업데이트 실패', f'업데이트하지 못해 원래 버전({__version__})으로 다시 열었습니다.\n\n{error}')

    # ---------------- pandoc 확인
    def set_chip(self, text, tone):
        self.chip.setText(text)
        self.chip.setProperty('tone', tone)
        repolish(self.chip)

    def pandoc_missing(self, title, detail):
        acts = [('자동 설치', self.auto_install, 'primary'),
                ('설치 페이지 열기', lambda: webbrowser.open(PANDOC_INSTALL_URL), None)]
        if self.find_local_installer():
            acts.append(('폴더의 설치 파일 실행', self.run_local_installer, None))
        acts += [('직접 지정', self.pick_pandoc, None), ('다시 확인', self.check_pandoc, None)]
        self.pandoc_banner.show_msg('warn', title, detail, acts)

    def check_pandoc(self, custom=None):
        if custom is False:  # 버튼 신호가 넘기는 checked 값
            custom = None
        exe = find_pandoc(custom or (str(self.pandoc_exe) if self.pandoc_exe else None))
        if not exe:
            self.pandoc_exe = None
            self.set_chip('pandoc 없음', 'err')
            where = 'PATH, %LOCALAPPDATA%\\Pandoc, Program Files\\Pandoc' if IS_WIN else 'PATH, /opt/homebrew/bin, /usr/local/bin'
            self.write_log(f'pandoc을 찾지 못했습니다. {where}, {PANDOC_DIR} 를 확인했습니다.', 'err')
            self.pandoc_missing('pandoc 이 없어 변환할 수 없습니다',
                                f"'자동 설치'를 누르면 pandoc 공식 최신판을 {PANDOC_DIR} 에 받습니다 (관리자 권한 필요 없음).")
            return
        try:
            ver, vs = pandoc_version(exe)
        except subprocess.TimeoutExpired:
            self.pandoc_exe = None
            self.set_chip('pandoc 응답 없음', 'err')
            self.write_log(f'{exe} --version 이 20초 안에 응답하지 않았습니다.', 'err')
            self.pandoc_missing('pandoc 이 응답하지 않습니다', f'{exe}')
            return
        except (OSError, RuntimeError) as e:
            self.pandoc_exe = None
            self.set_chip('pandoc 실행 실패', 'err')
            self.write_log(f'{exe} 실행 실패: {e}', 'err')
            self.pandoc_missing('pandoc 을 실행하지 못했습니다', str(e))
            return
        self.pandoc_exe, self.pandoc_ver = exe, ver
        if ver < (2, 0):
            self.set_chip(f'pandoc {vs} · 너무 오래됨', 'warn')
            self.pandoc_missing(f'pandoc {vs} 는 너무 오래된 버전입니다', '2.0 이상(권장 3.x)이 필요합니다. 자동 설치로 최신판을 받을 수 있습니다.')
        else:
            self.set_chip(f'pandoc {vs}', 'ok')
            if not self.installing:
                self.pandoc_banner.hide()
        self.chip.setToolTip(str(exe))
        self.write_log(f'pandoc {vs} 확인: {exe}', 'ok')

    def auto_install(self):
        if self.installing:
            return
        self.installing = True
        self.pandoc_banner.show_msg('info', 'pandoc 최신판을 받는 중입니다', '잠시만 기다려 주세요', closable=False)
        self.pandoc_banner.bar.show()
        self.pandoc_banner.bar.setRange(0, 0)

        def work():
            try:
                exe = install_pandoc(lambda t, p: self.msgq.put(('dl', t, p)))
                self.msgq.put(('dl_done', True, str(exe)))
            except Exception as e:
                self.msgq.put(('dl_done', False, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def find_local_installer(self):
        dirs = [Path(sys.executable).parent, Path.cwd()]
        if self.v_input.get():
            dirs.insert(0, Path(self.v_input.get()).parent)
        for d in dirs:
            try:
                found = sorted(d.glob(INSTALLER_GLOB))
            except OSError:
                continue
            if found:
                return found[-1]
        return None

    def run_local_installer(self):
        msi = self.find_local_installer()
        if not msi:
            self.error_box('설치 파일 없음', f'폴더에서 pandoc 설치 파일({INSTALLER_GLOB})을 찾지 못했습니다.')
            return
        try:
            open_path(msi)
            self.write_log(f'설치 프로그램 실행: {msi}. 설치를 마친 뒤 [다시 확인]을 누르세요.')
        except OSError as e:
            self.error_box('실행 실패', f'설치 파일을 실행하지 못했습니다:\n{e}')

    def pick_pandoc(self):
        p, _ = QFileDialog.getOpenFileName(self, 'pandoc 실행 파일 선택', '',
                                           'pandoc (pandoc.exe);;실행 파일 (*.exe)' if IS_WIN else '모든 파일 (*)')
        if p:
            self.check_pandoc(p)

    # ---------------- 리소스
    def check_builtin_resources(self):
        missing = [n for n in ['style.css'] + BAT_DEFAULTS['fonts'] if not (RES_DIR / n).is_file()]
        if missing:
            QTimer.singleShot(300, lambda: self.warn_box(
                '내장 리소스 누락', '프로그램에 내장된 파일이 없습니다: ' + ', '.join(missing) + '\n사용자 지정 CSS/폰트를 지정하세요.'))

    def reset_fonts(self):
        self.fonts = [{'name': n, 'path': RES_DIR / n, 'builtin': True} for n in BAT_DEFAULTS['fonts']]
        self.refresh_fonts()

    def refresh_fonts(self):
        self.font_list.clear()
        for ft in self.fonts:
            tag = '내장' if ft['builtin'] else '직접 추가'
            self.font_list.addItem(f'{ft["name"]}    · {tag}' + ('' if ft['builtin'] else f'  ({ft["path"]})'))

    def add_fonts(self, paths=None):
        if not paths:
            paths, _ = QFileDialog.getOpenFileNames(self, '글꼴 파일 선택', '', '글꼴 (*.otf *.ttf *.woff *.woff2);;모든 파일 (*)')
        for p in paths:
            p = Path(p)
            if p.suffix.lower() not in FONT_EXTS:
                self.warn_box('폰트 형식', f'{p.name}: 지원하지 않는 형식입니다 (otf/ttf/woff/woff2만 가능).')
                continue
            try:
                if not font_signature_ok(p):
                    self.warn_box('폰트 파일 손상', f'{p.name}: 폰트 파일 형식이 아닌 것 같습니다. 추가하지 않았습니다.')
                    continue
            except OSError as e:
                self.warn_box('폰트 읽기 실패', f'{p.name}: {e}')
                continue
            same = [ft for ft in self.fonts if ft['name'].lower() == p.name.lower()]
            if same:
                if QMessageBox.question(self, '같은 이름의 폰트', f'{p.name} 이(가) 이미 목록에 있습니다. 새 파일로 교체할까요?') != QMessageBox.Yes:
                    continue
                self.fonts.remove(same[0])
            self.fonts.append({'name': p.name, 'path': p, 'builtin': False})
        self.refresh_fonts()

    def remove_fonts(self):
        sel = sorted(i.row() for i in self.font_list.selectedIndexes())
        if not sel:
            QMessageBox.information(self, '폰트 제거', '뺄 글꼴을 목록에서 고르세요.')
            return
        for i in reversed(sel):
            del self.fonts[i]
        self.refresh_fonts()

    def export_css(self):
        src = RES_DIR / 'style.css'
        if not src.is_file():
            self.error_box('내보내기 실패', '내장 style.css가 없습니다.')
            return
        p, _ = QFileDialog.getSaveFileName(self, '내장 CSS 저장', 'style.css', 'CSS (*.css)')
        if p:
            try:
                shutil.copyfile(src, p)
                self.write_log(f'내장 CSS를 저장했습니다: {p}', 'ok')
            except OSError as e:
                self.error_box('내보내기 실패', str(e))

    # ---------------- 파일 선택
    def pick_input(self):
        p, _ = QFileDialog.getOpenFileName(self, '원고 파일', self.v_input.get(), 'Markdown·텍스트 (*.md *.markdown *.txt);;모든 파일 (*)')
        if p:
            self.set_input(p)

    def on_input_typed(self):
        p = self.v_input.get().strip()
        if p and Path(p).is_file() and p != getattr(self, '_last_input', None):
            self.set_input(p)

    def set_input(self, p):
        self._last_input = p
        self.v_input.set(p)
        src = Path(p)
        self.v_output.set(str(src.with_suffix('.epub')))
        for name in ('cover.png', 'cover.jpg', 'cover.jpeg'):
            if (src.parent / name).is_file():
                self.v_cover.set(str(src.parent / name))
                break
        if src.suffix.lower() in ('.md', '.markdown'):
            self.load_meta_from_md(src)
        elif src.suffix.lower() == '.txt':
            self.load_meta_from_txt(src)
            md = src.with_suffix('.md')
            if md.is_file():
                self.write_log(f'같은 이름의 md 파일이 있습니다: {md.name} — 변환 시 덮어쓸지 묻습니다.', 'warn')
        self.update_book()
        self.result_banner.hide()

    def load_meta_from_md(self, path):
        try:
            text, _ = decode_head(path, 200_000)
        except (OSError, CheckError) as e:
            self.warn_box('메타데이터 읽기 실패', f'{path.name}: {e}')
            return
        meta = read_yaml_meta(text)
        if not meta:
            self.write_log('md 파일에 YAML 메타데이터가 없어 메타데이터 탭의 값을 그대로 사용합니다.', 'dim')
            return
        for k, _ in META_FIELDS:
            if k == 'lang':
                self.v_meta[k].set(meta.get('lang', meta.get('language', self.v_meta[k].get())))
            else:
                self.v_meta[k].set(meta.get(k, ''))
        self.write_log(f'md 파일의 메타데이터를 불러왔습니다: {", ".join(meta)}', 'ok')
        name = epub_filename(self.v_meta['title'].get(), self.v_meta['author'].get())
        if name:
            self.v_output.set(str(path.parent / name))

    def load_meta_from_txt(self, path):
        # 앞서 고른 원고의 정보가 섞이지 않도록 txt 기준으로 초기화
        try:
            text, _ = decode_head(path, 4096)
        except (OSError, CheckError) as e:
            self.warn_box('파일 읽기 실패', f'{path.name}: {e}')
            return
        first = text.splitlines()[0].strip() if text.strip() else ''
        title = first.lstrip('#').strip() if first.startswith('#') else path.stem
        for k, _ in META_FIELDS:
            self.v_meta[k].set('')
        self.v_meta['title'].set(title)
        self.v_meta['lang'].set('ko-KR')
        self.write_log(f'txt의 첫 줄에서 제목을 "{title}"(으)로 채웠습니다. 메타데이터 탭에서 작가·출판사 등을 확인하세요.', 'warn')

    def pick_output(self):
        init = Path(self.v_output.get() or self.v_input.get() or 'book.epub')
        p, _ = QFileDialog.getSaveFileName(self, '저장할 EPUB', str(init.with_suffix('.epub')), 'EPUB (*.epub)')
        if p:
            self.v_output.set(p)

    def pick_cover(self):
        p, _ = QFileDialog.getOpenFileName(self, '커버 이미지', str(Path(self.v_input.get()).parent) if self.v_input.get() else '',
                                           '이미지 (*.png *.jpg *.jpeg *.gif *.webp);;모든 파일 (*)')
        if p:
            self.v_cover.set(p)

    def pick_css(self):
        p, _ = QFileDialog.getOpenFileName(self, 'CSS 파일', '', 'CSS (*.css);;모든 파일 (*)')
        if p:
            self.v_css_custom.set(p)
            self.v_css_mode.set('custom')

    def update_cover_info(self):
        p = self.v_cover.get().strip()
        self.cover_view.setPixmap(QPixmap())
        if not p:
            self.lbl_cover.setText('커버 없음')
            self.cover_view.setText('커버 이미지를\n이곳으로 끌어다 놓으세요')
            return
        path = self.resolve(p)
        if not path.is_file():
            self.lbl_cover.setText('⚠ 파일이 없습니다')
            self.cover_view.setText('파일 없음')
            return
        try:
            w, h, kind = image_size(path)
        except OSError as e:
            self.lbl_cover.setText(f'⚠ 읽기 실패: {e}')
            return
        size = f'{w}×{h}px' if w else '크기 알 수 없음'
        self.lbl_cover.setText(f'{kind or "알 수 없는 형식"} · {size} · {path.stat().st_size // 1024:,} KB')
        img = QImage(str(path))
        if not img.isNull():
            pm = QPixmap.fromImage(img).scaled(self.cover_view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.cover_view.setText('')
            self.cover_view.setPixmap(pm)
        else:
            self.cover_view.setText('미리 볼 수 없는 이미지')

    def resolve(self, p):
        """상대 경로는 입력 파일 폴더 기준으로 해석."""
        p = Path(p)
        if not p.is_absolute() and self.v_input.get():
            p = Path(self.v_input.get()).parent / p
        return p

    def open_out_dir(self):
        out = self.v_output.get().strip()
        d = Path(out).parent if out else None
        if not d or not d.is_dir():
            self.error_box('폴더 없음', '출력 폴더가 지정되지 않았거나 존재하지 않습니다.')
            return
        try:
            open_path(d)
        except OSError as e:
            self.error_box('폴더 열기 실패', str(e))

    # ---------------- 끌어다 놓기
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        fonts = []
        for u in e.mimeData().urls():
            p = Path(u.toLocalFile())
            ext = p.suffix.lower()
            if ext in INPUT_EXTS:
                self.set_input(str(p))
            elif ext in COVER_EXTS:
                self.v_cover.set(str(p))
            elif ext == '.css':
                self.v_css_custom.set(str(p))
                self.v_css_mode.set('custom')
            elif ext in FONT_EXTS:
                fonts.append(str(p))
            elif ext in ('.bat', '.cmd'):
                self.load_bat(str(p))
            else:
                self.write_log(f'알 수 없는 파일이라 무시했습니다: {p.name}', 'warn')
        if fonts:
            self.add_fonts(fonts)

    # ---------------- 기본값/배치 파일
    def reset_defaults(self):
        self.v_from.set(BAT_DEFAULTS['from'])
        self.v_to.set(BAT_DEFAULTS['to'])
        self.v_toc_depth.set(BAT_DEFAULTS['toc_depth'])
        self.v_resource.set(BAT_DEFAULTS['resource_path'])
        self.v_verbose.set(BAT_DEFAULTS['verbose'])
        self.v_split.set(RECOMMENDED['split_level'])
        self.v_shift.set(RECOMMENDED['shift'])
        self.v_toc_page.set(RECOMMENDED['toc_page'])
        self.v_title_page.set(RECOMMENDED['title_page'])
        self.v_fix_urls.set(RECOMMENDED['fix_font_urls'])
        self.v_extra.set('')
        self.v_css_mode.set('builtin')
        self.reset_fonts()
        self.write_log('변환 옵션을 배치 파일 기본값(+권장 설정)으로 되돌렸습니다.', 'ok')

    def load_bat(self, p=None):
        if not p:
            p, _ = QFileDialog.getOpenFileName(self, '배치 파일', '', '배치 파일 (*.bat *.cmd);;모든 파일 (*)')
        if not p:
            return
        try:
            text, enc = decode_text(Path(p).read_bytes())
            res = parse_bat(text)
        except (OSError, CheckError, ValueError) as e:
            self.error_box('배치 파일 읽기 실패', f'{Path(p).name}: {e}')
            return
        base = Path(p).parent
        for key, var in (('from', self.v_from), ('to', self.v_to), ('resource_path', self.v_resource)):
            if key in res:
                var.set(res[key])
        if 'toc_depth' in res:
            self.v_toc_depth.set(res['toc_depth'])
        self.v_verbose.set(res.get('verbose', False))
        if 'input' in res:
            self.v_input.set(str(base / res['input']))
        if 'output' in res:
            self.v_output.set(str(base / res['output']))
        if 'cover' in res:
            self.v_cover.set(str(base / res['cover']))
        if 'css' in res:
            css = base / res['css']
            if css.is_file():
                self.v_css_custom.set(str(css))
                self.v_css_mode.set('custom')
            else:
                self.write_log(f'배치 파일의 CSS({res["css"]})가 없어 내장 CSS를 사용합니다.', 'warn')
        if res['fonts']:
            fonts = []
            for n in res['fonts']:
                fp = base / n
                if fp.is_file():
                    fonts.append({'name': fp.name, 'path': fp, 'builtin': False})
                elif (RES_DIR / Path(n).name).is_file():
                    fonts.append({'name': Path(n).name, 'path': RES_DIR / Path(n).name, 'builtin': True})
                else:
                    self.write_log(f'배치 파일의 폰트를 찾지 못해 제외했습니다: {n}', 'warn')
            self.fonts = fonts
            self.refresh_fonts()
        for k, _ in META_FIELDS:
            self.v_meta[k].set(res['meta'].get(k, ''))
        self.write_log(f'배치 파일을 불러왔습니다 ({enc}): {p}', 'ok')

    # ---------------- 명령 구성
    def css_source(self):
        if self.v_css_mode.get() == 'custom':
            p = self.v_css_custom.get().strip()
            if not p:
                raise CheckError('사용자 지정 CSS가 선택되었지만 파일이 지정되지 않았습니다.')
            return self.resolve(p)
        return RES_DIR / 'style.css'

    def build_cmd(self, input_path, output_path, css_path):
        exe = str(self.pandoc_exe) if self.pandoc_exe else 'pandoc'
        cmd = [exe, f'--from={self.v_from.get().strip()}', f'--to={self.v_to.get()}',
               str(input_path), f'--output={output_path}',
               f'--toc-depth={self.v_toc_depth.get()}']
        if self.v_shift.get():
            cmd.append(f'--shift-heading-level-by={self.v_shift.get()}')
        split = self.v_split.get()
        if self.pandoc_ver and self.pandoc_ver < (3, 0):
            cmd.append(f'--epub-chapter-level={split}')
        else:
            cmd.append(f'--split-level={split}')
        if self.v_toc_page.get():
            cmd.append('--toc')
        if not self.v_title_page.get():
            cmd.append('--epub-title-page=false')
        cmd.append(f'--css={css_path}')
        cover = self.v_cover.get().strip()
        if cover:
            cmd.append(f'--epub-cover-image={self.resolve(cover)}')
        for ft in self.fonts:
            cmd.append(f'--epub-embed-font={glob_escape(ft["path"])}')
        if self.v_resource.get().strip():
            cmd.append(f'--resource-path={self.v_resource.get().strip()}')
        for k, _ in META_FIELDS:
            v = self.v_meta[k].get().strip()
            if v:
                cmd.append(f'--metadata={k}={v}')
        if self.v_verbose.get():
            cmd.append('--verbose')
        extra = self.v_extra.get().strip()
        if extra:
            try:
                cmd += shlex.split(extra, posix=False)
            except ValueError as e:
                raise CheckError(f'추가 인자를 해석할 수 없습니다: {e}')
        return cmd

    def preview_cmd(self):
        try:
            inp = self.v_input.get().strip() or '<입력>'
            if inp.lower().endswith('.txt'):
                inp = str(Path(inp).with_suffix('.md'))
            cmd = self.build_cmd(inp, self.v_output.get().strip() or '<출력>', self.css_source())
        except CheckError as e:
            self.error_box('명령어 생성 실패', str(e))
            return
        self.write_log('명령어 미리보기:\n' + subprocess.list2cmdline(cmd), 'dim')

    def save_bat(self):
        try:
            inp = self.v_input.get().strip()
            if not inp:
                raise CheckError('입력 파일을 먼저 지정하세요.')
            if inp.lower().endswith('.txt'):
                inp = str(Path(inp).with_suffix('.md'))
            css = self.css_source()
            cmd = self.build_cmd(inp, self.v_output.get().strip() or str(Path(inp).with_suffix('.epub')), css)
        except CheckError as e:
            self.error_box('배치 파일 저장 실패', str(e))
            return
        if any(ft['builtin'] for ft in self.fonts) or self.v_css_mode.get() == 'builtin':
            self.warn_box('내장 리소스', '내장 CSS/폰트는 프로그램 실행 중에만 존재하는 임시 경로입니다.\n'
                          '배치 파일에는 입력 파일 폴더의 같은 이름 파일을 쓰도록 기록합니다.')
            builtin = {f'--css={RES_DIR / "style.css"}': '--css=style.css'}
            builtin.update({f'--epub-embed-font={glob_escape(ft["path"])}': f'--epub-embed-font={ft["name"]}'
                            for ft in self.fonts if ft['builtin']})
            cmd = [builtin.get(a, a) for a in cmd]
        p, _ = QFileDialog.getSaveFileName(self, '배치 파일 저장', str(Path(inp).parent / 'pandoc-works-new.bat'),
                                           '배치 파일 (*.bat)')
        if not p:
            return
        lines = ['@echo off', 'chcp 65001 >nul', 'cls', 'echo 파일 변환중...', '']
        lines.append(' ^\n  '.join(subprocess.list2cmdline([a]) for a in cmd))
        lines += ['', 'echo 변환 완료', 'pause', '']
        try:
            Path(p).write_text('\r\n'.join(lines), encoding='utf-8')
            self.write_log(f'배치 파일을 저장했습니다: {p}', 'ok')
        except OSError as e:
            self.error_box('배치 파일 저장 실패', str(e))

    # ---------------- 사전 검사
    def prepare(self):
        """모든 입력을 검사하고 (cmd, 출력 경로, 작업 폴더)를 돌려준다."""
        if not self.pandoc_exe:
            raise CheckError('pandoc이 설치되어 있지 않습니다. 상단의 [pandoc 설치 페이지 열기]로 설치한 뒤 [다시 확인]을 누르세요.')
        if self.pandoc_ver < (2, 0):
            raise CheckError('pandoc 버전이 너무 오래되었습니다. 2.0 이상(권장 3.x)을 설치하세요.')
        if not self.pandoc_exe.is_file():
            raise CheckError(f'pandoc 실행 파일이 사라졌습니다: {self.pandoc_exe}\n[다시 확인]을 누르세요.')

        # 입력
        inp = self.v_input.get().strip()
        if not inp:
            raise CheckError('입력 파일을 지정하세요.')
        src = Path(inp)
        if not src.exists():
            raise CheckError(f'입력 파일이 없습니다:\n{src}')
        if src.is_dir():
            raise CheckError('입력으로 폴더가 지정되었습니다. 파일을 선택하세요.')
        if src.suffix.lower() not in INPUT_EXTS:
            self.ask('입력 형식', f'{src.suffix} 파일은 md/txt가 아닙니다. 그래도 Markdown으로 변환할까요?')
        try:
            data = src.read_bytes()
        except PermissionError:
            raise CheckError(f'입력 파일을 읽을 권한이 없습니다:\n{src}')
        except OSError as e:
            raise CheckError(f'입력 파일을 읽을 수 없습니다: {e}')
        if not data.strip():
            raise CheckError('입력 파일이 비어 있습니다.')
        text, enc = decode_text(data)

        if src.suffix.lower() == '.txt':
            src = self.convert_txt(src, text)
        else:
            if enc != 'utf-8-sig':  # utf-8-sig는 BOM 없는 UTF-8도 포함
                # pandoc은 UTF-8만 읽으므로 임시 UTF-8 사본으로 변환
                self.write_log(f'입력 파일 인코딩이 {enc}입니다. UTF-8 임시 사본으로 변환해 사용합니다.', 'warn')
                self._src_override = self.tmp() / src.name
                self._src_override.write_text(text, encoding='utf-8')
            if not re.search(r'^#{1,6}\s+\S', text, re.M):
                self.ask('제목 없음', 'md 파일에 Markdown 제목(# …)이 하나도 없습니다.\nEPUB 목차가 비게 됩니다. 계속할까요?')
            h1 = len(re.findall(r'^#\s+\S', text, re.M))
            if self.v_shift.get() < 0 and h1 > 1:
                self.ask('1수준 제목', f'md에 1수준 제목(# …)이 {h1}개 있습니다. 제목 수준 이동(-1)을 쓰면 첫 번째만 도서명이 되고\n'
                         '나머지는 일반 문단으로 바뀝니다. 계속할까요?')
            elif self.v_shift.get() < 0 and h1 == 0:
                self.write_log('md에 1수준 제목(도서명)이 없습니다. 제목 수준 이동(-1)을 쓰면 2수준 제목이 1수준이 됩니다.', 'warn')
        workdir = src.parent

        # 출력
        out = self.v_output.get().strip()
        if not out:
            out = str(src.with_suffix('.epub'))
            self.v_output.set(out)
        dst = Path(out)
        if dst.suffix.lower() != '.epub':
            dst = dst.with_suffix(dst.suffix + '.epub') if dst.suffix else dst.with_suffix('.epub')
            self.v_output.set(str(dst))
            self.write_log(f'출력 파일 확장자를 .epub으로 맞췄습니다: {dst.name}', 'warn')
        if not dst.is_absolute():
            dst = workdir / dst
        if dst.resolve() == Path(self.v_input.get()).resolve():
            raise CheckError('출력 파일이 입력 파일과 같습니다.')
        if not dst.parent.exists():
            self.ask('폴더 없음', f'출력 폴더가 없습니다. 만들까요?\n{dst.parent}')
            try:
                dst.parent.mkdir(parents=True)
            except OSError as e:
                raise CheckError(f'출력 폴더를 만들 수 없습니다: {e}')
        if len(str(dst)) >= 255:
            self.ask('경로 길이', '출력 경로가 너무 깁니다(255자 이상). 일부 프로그램에서 열리지 않을 수 있습니다. 계속할까요?')
        if dst.exists():
            if dst.is_dir():
                raise CheckError('출력 경로가 폴더입니다.')
            self.ask('덮어쓰기', f'출력 파일이 이미 있습니다. 덮어쓸까요?\n{dst}')
            try:
                with open(dst, 'r+b'):
                    pass
            except PermissionError:
                raise CheckError('출력 파일이 다른 프로그램(전자책 뷰어 등)에서 열려 있거나 읽기 전용입니다.\n닫은 뒤 다시 시도하세요.')
        try:
            probe = dst.parent / f'.write_test_{os.getpid()}'
            probe.write_bytes(b'')
            probe.unlink()
        except OSError:
            raise CheckError(f'출력 폴더에 쓸 권한이 없습니다:\n{dst.parent}')

        # 커버
        cover = self.v_cover.get().strip()
        if cover:
            cp = self.resolve(cover)
            if not cp.is_file():
                self.ask('커버 없음', f'커버 이미지가 없습니다:\n{cp}\n커버 없이 계속할까요?')
                self.v_cover.set('')
            else:
                if cp.suffix.lower() not in COVER_EXTS:
                    raise CheckError(f'커버 이미지 형식({cp.suffix})을 지원하지 않습니다. png/jpg/gif/webp를 사용하세요.')
                try:
                    w, h, kind = image_size(cp)
                except OSError as e:
                    raise CheckError(f'커버 이미지를 읽을 수 없습니다: {e}')
                if kind is None:
                    raise CheckError('커버 이미지 파일이 손상되었거나 이미지가 아닙니다.')
                ext_kind = {'.jpg': 'jpeg', '.jpeg': 'jpeg'}.get(cp.suffix.lower(), cp.suffix.lower()[1:])
                if ext_kind != kind:
                    self.write_log(f'커버 이미지 확장자({cp.suffix})와 실제 형식({kind})이 다릅니다. 일부 뷰어에서 표시되지 않을 수 있습니다.', 'warn')
                if kind == 'webp':
                    self.write_log('WebP 커버는 오래된 전자책 뷰어에서 표시되지 않을 수 있습니다.', 'warn')
                if h and h < 1000:
                    self.write_log(f'커버 해상도가 낮습니다({w}×{h}). 1600px 이상을 권장합니다.', 'warn')
        else:
            self.write_log('커버 이미지 없이 변환합니다.', 'dim')

        # CSS
        css_src = self.css_source()
        if not css_src.is_file():
            raise CheckError(f'CSS 파일이 없습니다:\n{css_src}')
        try:
            css_text, _ = decode_text(css_src.read_bytes())
        except OSError as e:
            raise CheckError(f'CSS 파일을 읽을 수 없습니다: {e}')
        css_path = self.prepare_css(css_text, css_src)

        # 폰트
        if not self.fonts:
            self.write_log('임베드할 폰트가 없습니다. 뷰어 기본 폰트로 표시됩니다.', 'warn')
        names = set()
        total = 0
        for ft in self.fonts:
            p = ft['path']
            if not p.is_file():
                raise CheckError(f'폰트 파일이 없습니다:\n{p}')
            if ft['name'].lower() in names:
                raise CheckError(f'같은 이름의 폰트가 두 번 들어 있습니다: {ft["name"]}\nEPUB 안에서 이름이 겹칩니다.')
            names.add(ft['name'].lower())
            if not font_signature_ok(p):
                raise CheckError(f'폰트 파일이 손상되었거나 폰트가 아닙니다: {p.name}')
            total += p.stat().st_size
            if ft['name'] not in css_text:
                self.write_log(f'CSS에서 {ft["name"]}을(를) 사용하지 않습니다. 임베드되지만 적용되지 않습니다.', 'warn')
        for ref in re.findall(r'url\(\s*["\']?([^)"\']+\.(?:otf|ttf|woff2?))', css_text, re.I):
            if Path(ref).name.lower() not in names:
                self.write_log(f'CSS가 참조하는 폰트 {Path(ref).name}이(가) 임베드 목록에 없습니다.', 'warn')
        if total > 30 * 1024 * 1024:
            self.write_log(f'임베드 폰트 합계가 {total / 1048576:.1f}MB입니다. EPUB 용량이 커집니다.', 'warn')

        # 메타데이터
        meta = {k: self.v_meta[k].get().strip() for k, _ in META_FIELDS}
        if not meta['title']:
            self.ask('제목 없음', '메타데이터 제목이 비어 있습니다. 계속할까요?')
        if meta['date'] and not re.fullmatch(r'\d{4}(-\d{2}(-\d{2})?)?', meta['date']):
            self.ask('날짜 형식', f'날짜 "{meta["date"]}"가 YYYY 또는 YYYY-MM-DD 형식이 아닙니다.\nEPUB 검사에서 오류가 날 수 있습니다. 계속할까요?')
        if meta['lang'] and not re.fullmatch(r'[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*', meta['lang']):
            self.ask('언어 코드', f'언어 "{meta["lang"]}"가 올바른 언어 코드(ko-KR 등)가 아닙니다. 계속할까요?')
        isbn = re.sub(r'[^0-9Xx]', '', meta['identifier'])
        if meta['identifier'].upper().startswith('ISBN') and not isbn13_valid(isbn):
            self.ask('ISBN', f'식별자 "{meta["identifier"]}"는 올바른 ISBN-13이 아닙니다. 계속할까요?')

        # 옵션
        for label, var, lo, hi in (('목차 깊이', self.v_toc_depth, 1, 6), ('파일 분할 수준', self.v_split, 1, 6),
                                   ('제목 수준 이동', self.v_shift, -5, 5)):
            v = var.get()
            if not lo <= v <= hi:
                raise CheckError(f'{label}은(는) {lo}~{hi} 사이여야 합니다.')
        if self.v_shift.get() and self.pandoc_ver < (2, 8):
            raise CheckError('제목 수준 이동(--shift-heading-level-by)은 pandoc 2.8 이상에서만 됩니다. pandoc을 업데이트하세요.')
        if not self.v_from.get().strip():
            raise CheckError('입력 형식(--from)이 비어 있습니다.')
        if re.search(r'(^|\s)(-o|--output)', self.v_extra.get()):
            raise CheckError('추가 인자에 출력 옵션(-o/--output)을 넣지 마세요. 출력 파일 칸을 사용하세요.')

        # 디스크 공간
        need = len(data) * 2 + total + 50 * 1024 * 1024
        try:
            free = shutil.disk_usage(dst.parent).free
            if free < need:
                raise CheckError(f'디스크 공간이 부족합니다 (남은 공간 {free / 1048576:.0f}MB, 필요 약 {need / 1048576:.0f}MB).')
        except OSError:
            pass

        pandoc_input = getattr(self, '_src_override', None) or src
        cmd = self.build_cmd(pandoc_input, dst, css_path)
        return cmd, dst, workdir

    def tmp(self):
        if not self.tmpdir:
            try:
                self.tmpdir = Path(tempfile.mkdtemp(prefix='epubgui_'))
            except OSError as e:
                raise CheckError(f'임시 폴더를 만들 수 없습니다: {e}')
        return self.tmpdir

    def prepare_css(self, css_text, css_src):
        if not self.v_fix_urls.get():
            return css_src
        names = {ft['name'].lower() for ft in self.fonts}
        count = 0

        def fix(m):
            nonlocal count
            q, ref = m.group(1), m.group(2)
            if Path(ref).name.lower() in names and not ref.startswith('../fonts/'):
                count += 1
                return f'url({q}../fonts/{Path(ref).name}{q})'
            return m.group(0)
        fixed = re.sub(r'url\(\s*(["\']?)([^)"\']+\.(?:otf|ttf|woff2?))\1\s*\)', fix, css_text, flags=re.I)
        if not count:
            return css_src
        out = self.tmp() / 'style.css'
        out.write_text(fixed, encoding='utf-8')
        self.write_log(f'CSS 폰트 경로 {count}곳을 ../fonts/ 로 보정했습니다 (원본 CSS는 바꾸지 않음).', 'warn')
        return out

    def convert_txt(self, src, text):
        md = src.with_suffix('.md')
        if md.exists():
            self.ask('md 덮어쓰기', f'txt에서 만든 md 파일을 저장할 위치에 같은 이름의 파일이 있습니다. 덮어쓸까요?\n{md}')
        meta = {k: self.v_meta[k].get().strip() for k, _ in META_FIELDS}
        content, rep = txt2md.convert(text.splitlines(), meta['title'] or src.stem, meta['author'],
                                      meta['publisher'], meta['date'], meta['rights'])
        if rep['episodes'] == 0:
            self.ask('제목 구조 없음', 'txt에서 권/장/회차 제목을 하나도 찾지 못했습니다.\n목차 없는 EPUB이 만들어집니다. 계속할까요?')
        try:
            md.write_text(content, encoding='utf-8', newline='\n')
        except OSError as e:
            raise CheckError(f'md 파일을 저장할 수 없습니다: {e}')
        self.write_log(f'txt → md 변환: {md.name} (권 {rep["volumes"]}, 장 {rep["chapters"]}, 회차 {rep["episodes"]}, '
                       f'깨진 줄 제거 {rep["removed_broken"]})', 'ok')
        return md

    # ---------------- 실행
    def start(self):
        if self.worker and self.worker.is_alive():
            QMessageBox.information(self, '변환 중', '이미 변환이 진행 중입니다.')
            return
        self._src_override = None
        self.write_log('─' * 60, 'dim')
        self.set_progress(0, '사전 검사 중…')
        self.result_banner.hide()
        QApplication.processEvents()
        try:
            cmd, dst, workdir = self.prepare()
        except UserAbort:
            self.set_progress(0, '취소됨')
            self.write_log('사용자가 변환을 취소했습니다.', 'dim')
            self.record_result('aborted', message='사전 확인 단계에서 사용자가 취소')
            return
        except CheckError as e:
            self.set_progress(0, '변환할 수 없음')
            self.record_result('fail', message=str(e))
            self.error_box('변환할 수 없습니다', str(e))
            return
        self.write_log('실행: ' + subprocess.list2cmdline(cmd), 'dim')
        self.cancelled = False
        try:
            self.in_size = Path(cmd[3]).stat().st_size
        except OSError:
            self.in_size = 0
        self.expected = max(2.0, self.in_size / DEFAULT_RATE)
        self.t0 = time.monotonic()
        self.set_progress(5, 'pandoc 변환 시작')
        self.set_running(True)
        self.worker = threading.Thread(target=self.run_pandoc, args=(cmd, dst, workdir, self.v_verbose.get()),
                                       daemon=True)
        self.worker.start()

    def run_pandoc(self, cmd, dst, workdir, verbose):
        q = self.msgq
        partial = dst.with_name(dst.stem + '.tmp-epubgui.epub')
        cmd = [a.replace(f'--output={dst}', f'--output={partial}') for a in cmd]
        warnings = 0
        lines = []
        t_start = time.monotonic()
        try:
            self.proc = subprocess.Popen(cmd, cwd=str(workdir), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         creationflags=CREATE_NO_WINDOW)
        except OSError as e:
            q.put(('fail', f'pandoc을 실행할 수 없습니다: {e}', ''))
            return
        for raw in self.proc.stdout:
            line = raw.decode('utf-8', 'replace').rstrip()
            lines.append(line)
            if line.startswith('[WARNING]'):
                warnings += 1
                q.put(('log', line, 'warn'))
            elif verbose:
                q.put(('log', line, 'dim'))
        rc = self.proc.wait()
        self.proc = None
        if rc == 0 and not self.cancelled:
            q.put(('phase', time.monotonic() - t_start))
        if self.cancelled:
            self.remove_quiet(partial)
            q.put(('cancelled',))
            return
        if rc != 0:
            self.remove_quiet(partial)
            q.put(('fail', self.explain_failure(rc, lines), '\n'.join(lines[-30:])))
            return
        try:
            if not partial.is_file() or partial.stat().st_size == 0:
                raise CheckError('pandoc이 정상 종료했지만 출력 파일이 만들어지지 않았습니다.')
            with zipfile.ZipFile(partial) as z:
                bad = z.testzip()
                if bad:
                    raise CheckError(f'만들어진 EPUB이 손상되었습니다: {bad}')
                names = z.namelist()
                nav = next((n for n in names if n.endswith('nav.xhtml')), None)
                nav_text = z.read(nav).decode('utf-8', 'replace') if nav else ''
                toc_part = nav_text.split('epub:type="toc"', 1)[-1].split('</nav>', 1)[0]
                toc = toc_part.count('<li')
                fonts = sum(1 for n in names if n.lower().endswith(tuple(FONT_EXTS)))
            os.replace(partial, dst)
        except PermissionError:
            self.remove_quiet(partial)
            q.put(('fail', '출력 파일을 쓸 수 없습니다. 다른 프로그램에서 열려 있는지 확인하세요.', ''))
            return
        except (CheckError, zipfile.BadZipFile, OSError) as e:
            self.remove_quiet(partial)
            q.put(('fail', str(e), ''))
            return
        q.put(('done', dst, warnings, toc, fonts))

    @staticmethod
    def remove_quiet(p):
        try:
            p.unlink()
        except OSError:
            pass

    @staticmethod
    def explain_failure(rc, lines):
        text = '\n'.join(lines)
        hints = [
            (r'Unknown option|unrecognized option', '알 수 없는 옵션이 있습니다. pandoc 버전 또는 추가 인자를 확인하세요.'),
            (r'Unknown (input|output) format|Unknown extension', '입력/출력 형식 이름이 잘못되었습니다. --from 값을 확인하세요.'),
            (r'(does not exist|No such file)', '지정한 파일(커버/폰트/CSS/이미지) 중 없는 것이 있습니다.'),
            (r'(permission denied|Permission denied|resource busy)', '파일 접근이 거부되었습니다. 출력 파일이 열려 있거나 권한이 없습니다.'),
            (r'Could not fetch resource|Could not find image', '본문에 연결된 이미지/리소스를 찾을 수 없습니다. 리소스 경로를 확인하세요.'),
            (r'YAML parse exception|Error parsing YAML', 'md 앞머리 YAML 메타데이터 문법이 잘못되었습니다.'),
            (r'invalid byte sequence|Cannot decode', '입력 파일이 UTF-8이 아닙니다.'),
            (r'out of memory|heap exhausted', '메모리가 부족합니다. 파일을 나누어 변환해 보세요.'),
        ]
        for pat, msg in hints:
            if re.search(pat, text, re.I):
                return f'pandoc 변환 실패 (종료 코드 {rc}): {msg}'
        return f'pandoc 변환 실패 (종료 코드 {rc}). 로그를 확인하세요.'

    def poll_queue(self):
        try:
            while True:
                msg = self.msgq.get_nowait()
                kind = msg[0]
                if kind == 'log':
                    self.write_log(msg[1], msg[2])
                elif kind == 'phase':
                    self.phase = 'verify'
                    self.set_progress(92, '결과 EPUB 검사 중…')
                elif kind == 'done':
                    _, dst, warns, toc, fonts = msg
                    self.set_running(False)
                    took = time.monotonic() - self.t0
                    self.set_progress(100, f'완료 · {took:.0f}초')
                    size = dst.stat().st_size / 1048576
                    self.write_log(f'완료: {dst} ({size:.1f}MB, 목차 항목 {toc}개, 폰트 {fonts}개, 경고 {warns}건)', 'ok')
                    self.record_result('done', output=str(dst), size_mb=round(size, 1), toc_items=toc,
                                       fonts=fonts, warnings=warns)
                    note = f' · 경고 {warns}건 (기록 탭 참고)' if warns else ''
                    self.result_banner.show_msg(
                        'ok' if not warns else 'warn', f'EPUB 을 만들었습니다 · {dst.name}',
                        f'크기 {size:.1f}MB · 목차 {toc}항목 · 글꼴 {fonts}개 · {took:.0f}초{note}\n{dst.parent}',
                        [('EPUB 열기', lambda d=dst: open_path(d), None), ('폴더 열기', lambda d=dst: open_path(d.parent), 'primary')])
                    QApplication.alert(self)
                    if self.opts and self.opts.close_on_done:
                        QTimer.singleShot(1500, self.close)
                elif kind == 'fail':
                    self.set_running(False)
                    self.set_progress(0, '실패')
                    if msg[2]:
                        self.write_log(msg[2], 'err')
                    self.record_result('fail', message=msg[1])
                    self.result_banner.show_msg('err', '변환하지 못했습니다', msg[1] + '\n자세한 내용은 기록 탭에 있습니다.')
                    self.error_box('변환 실패', msg[1])
                elif kind == 'cancelled':
                    self.set_running(False)
                    self.set_progress(0, '취소됨')
                    self.write_log('변환을 취소했습니다. 만들던 파일은 삭제했습니다.', 'warn')
                    self.record_result('cancelled', message='변환 중 사용자가 취소')
                elif kind == 'update':
                    # 알림 창은 이 반복문 밖에서 띄운다 (창이 떠 있는 동안에도 다른 알림을 처리하도록)
                    QTimer.singleShot(0, lambda m=msg: self.update_checked(*m[1:]))
                elif kind == 'dl':
                    self.pandoc_banner.text.setText(msg[1])
                    self.pandoc_banner.text.show()
                    self.pandoc_banner.bar.setRange(0, 100)
                    self.pandoc_banner.bar.setValue(msg[2])
                elif kind == 'dl_done':
                    self.installing = False
                    if msg[1]:
                        self.pandoc_banner.show_msg('ok', 'pandoc 을 받았습니다', msg[2])
                        self.check_pandoc(msg[2])
                    else:
                        self.pandoc_banner.show_msg('err', 'pandoc 을 받지 못했습니다', msg[2],
                                                    [('다시 시도', self.auto_install, 'primary'),
                                                     ('설치 페이지 열기', lambda: webbrowser.open(PANDOC_INSTALL_URL), None)])
                        self.write_log(f'pandoc 자동 설치 실패: {msg[2]}', 'err')
        except queue.Empty:
            pass

    def set_running(self, running):
        self.btn_run.setEnabled(not running)
        self.btn_run.setText('변환 중…' if running else '변환 시작')
        self.btn_cancel.setEnabled(running)
        self.phase = 'pandoc' if running else 'idle'
        if running:
            self.ticker.start(200)
        else:
            self.ticker.stop()

    def set_progress(self, pct, text):
        self.progress.setValue(int(pct * 10))
        self.v_progress.setText(text)

    def tick(self):
        """pandoc 실행 중 진행률(5~90%)을 경과 시간 ÷ 예상 시간으로 갱신한다."""
        if self.phase != 'pandoc':
            return
        e = time.monotonic() - self.t0
        frac = e / self.expected
        if frac < 1:
            pct = 5 + 85 * frac
            self.set_progress(pct, f'pandoc 변환 중 {pct:.0f}% · 경과 {e:.0f}초 / 예상 약 {self.expected:.0f}초')
        else:
            self.set_progress(89, f'pandoc 변환 중 · 경과 {e:.0f}초 (예상보다 오래 걸리고 있습니다)')

    def cancel(self):
        if self.proc and self.proc.poll() is None:
            self.cancelled = True
            try:
                self.proc.kill()
            except OSError as e:
                self.write_log(f'pandoc 종료 실패: {e}', 'err')


    # ---------------- 명령줄 연동
    def apply_cli(self):
        o = self.opts
        if o.input:
            src = Path(o.input)
            if not src.is_file():
                self.record_result('fail', message=f'입력 파일 없음: {src}')
                self.error_box('입력 파일 없음', f'명령줄로 받은 입력 파일이 없습니다:\n{src}')
                return
            self.set_input(str(src))
        if o.output:
            self.v_output.set(o.output)
        if o.cover is not None:
            self.v_cover.set(o.cover)
        for kv in o.meta or []:
            k, sep, v = kv.partition('=')
            if not sep or k not in self.v_meta:
                self.write_log(f'알 수 없는 메타데이터 인자를 무시했습니다: {kv}', 'warn')
                continue
            self.v_meta[k].set(v)
        self.update_book()
        if o.auto:
            self.write_log('자동 모드: 기본값으로 변환을 시작합니다.', 'ok')
            QTimer.singleShot(300, self.start)

    def record_result(self, status, **info):
        self.result = {'status': status, **info}
        self.exit_code = 0 if status == 'done' else 1
        if self.opts and self.opts.result_json:
            try:
                Path(self.opts.result_json).write_text(json.dumps(self.result, ensure_ascii=False, indent=2),
                                                       encoding='utf-8')
            except OSError as e:
                self.write_log(f'결과 JSON을 저장하지 못했습니다: {e}', 'err')

    def closeEvent(self, e):
        if self.worker and self.worker.is_alive():
            if QMessageBox.question(self, '종료', '변환이 진행 중입니다. 중단하고 종료할까요?') != QMessageBox.Yes:
                e.ignore()
                return
            self.cancel()
            self.worker.join(timeout=10)  # 만들던 파일을 지울 시간을 줌
        if self.tmpdir:
            shutil.rmtree(self.tmpdir, ignore_errors=True)
        self.settings.setValue('geometry', self.saveGeometry())
        e.accept()


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog='txt2epub', description=APP_TITLE)
    ap.add_argument('--check', action='store_true', help='pandoc 확인만 하고 종료')
    ap.add_argument('--input')
    ap.add_argument('--output')
    ap.add_argument('--cover', help='커버 이미지 (빈 문자열이면 커버 없이)')
    ap.add_argument('--meta', action='append', metavar='KEY=VALUE',
                    help='메타데이터 (title/author/publisher/date/lang/description/rights/identifier)')
    ap.add_argument('--auto', action='store_true')
    ap.add_argument('--close-on-done', action='store_true')
    ap.add_argument('--result-json')
    ap.add_argument('--selftest', nargs='?', const='', metavar='결과파일', help='화면 없이 창·변환을 점검 (빌드 확인용)')
    ap.add_argument('--make-icon', metavar='PNG', help='앱 아이콘 png 만들기 (빌드용)')
    return ap.parse_args(argv)


def check_only():
    exe = find_pandoc()
    if not exe:
        where = 'PATH, %LOCALAPPDATA%\\Pandoc, Program Files\\Pandoc' if IS_WIN else 'PATH, /opt/homebrew/bin, /usr/local/bin'
        print(f'pandoc 없음: {where}, {PANDOC_DIR} 에서 찾지 못함. GUI 의 [자동 설치] 또는 {PANDOC_INSTALL_URL}')
        return 1
    try:
        ver, vs = pandoc_version(exe)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
        print(f'pandoc 실행 실패: {exe}: {e}')
        return 1
    missing = [n for n in ['style.css'] + BAT_DEFAULTS['fonts'] if not (RES_DIR / n).is_file()]
    print(f'pandoc {vs}: {exe}')
    print('내장 리소스: ' + ('정상' if not missing else '누락 ' + ', '.join(missing)))
    if ver < (2, 8):
        print('pandoc 2.8 이상이 필요합니다 (--shift-heading-level-by).')
    return 0 if ver >= (2, 8) and not missing else 1


def selftest(out):
    """빌드한 앱 점검: 창 만들기, txt→md, (pandoc 이 있으면) 작은 원고를 실제로 EPUB 으로 변환"""
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    lines, ok = [], True
    work = Path(tempfile.mkdtemp(prefix='epub_selftest_'))
    try:
        app = QApplication(sys.argv[:1])
        apply_theme(app, 'light')
        md = work / '시험.md'
        md.write_text('---\ntitle: 시험 도서\nauthor: 호쌤\nlang: ko-KR\ndate: 2026\n---\n\n# 시험 도서\n\n## 1권\n\n### 1장\n\n'
                      '#### 1화\n\n본문 첫 문단입니다.\n\n#### 2화\n\n둘째 문단입니다.\n', encoding='utf-8')
        img = QImage(1600, 2400, QImage.Format_RGB32)
        img.fill(QColor('#4f46e5'))
        img.save(str(work / 'cover.png'))
        content, rep = txt2md.convert(['1권', '1장', '1화', '본문'], '시험', '', '', '', '')
        lines.append(f'txt2md: 회차 {rep["episodes"]}')
        res = work / 'result.json'
        w = App(parse_args(['--input', str(md), '--result-json', str(res), '--auto']))
        w.show()
        end = time.time() + 120
        while time.time() < end and w.result.get('status') == 'closed':
            app.processEvents()
            time.sleep(0.05)
            if not w.pandoc_exe and time.time() > end - 115:
                break
        if w.pandoc_exe:
            lines.append(f'convert: {w.result}')
            ok = (w.result.get('status') == 'done' and (work / '시험 도서ㅣ호쌤.epub').is_file()
                  and w.result.get('fonts') == len(BAT_DEFAULTS['fonts']))   # 내장 글꼴이 모두 담겼는지
        else:
            lines.append('convert: pandoc 없음 · 변환 시험 생략')
        lines.append(f'resources: {sorted(p.name for p in RES_DIR.iterdir())}')
        try:   # 실제 릴리스를 읽어 본다. 네트워크가 없어 실패해도 점검 결과에는 영향이 없다
            rel = update.fetch_latest()
            lines.append(f'update: 최신 릴리스 {rel.version if rel else "없음"} · 지금 {__version__}')
        except update.UpdateError as e:
            lines.append(f'update: 확인 실패 ({str(e).splitlines()[0]}) · 지금 {__version__}')
        w.close()
    except Exception:
        ok = False
        lines.append(traceback.format_exc())
    finally:
        shutil.rmtree(work, ignore_errors=True)
    lines.append('SELFTEST OK' if ok else 'SELFTEST FAIL')
    text = '\n'.join(lines)
    if out:
        Path(out).write_text(text, encoding='utf-8')
    try:
        sys.__stdout__.write(text + '\n')
    except Exception:
        pass
    return 0 if ok else 1


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8')
        except (AttributeError, ValueError):
            pass
    args = parse_args(argv)
    if args.check:
        return check_only()
    if args.make_icon:
        QApplication(sys.argv[:1])
        make_icon_pixmap(1024).save(args.make_icon)
        return 0
    if args.selftest is not None:
        return selftest(args.selftest or None)
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_TITLE)
    app.setStyle('Fusion')
    app.setWindowIcon(QIcon(make_icon_pixmap(256)))
    settings = QSettings('hossam', 'txt2epub')
    apply_theme(app, settings.value('theme', 'system'))
    QGuiApplication.styleHints().colorSchemeChanged.connect(
        lambda _: settings.value('theme', 'system') == 'system' and apply_theme(app, 'system'))
    w = App(args)
    sys.excepthook = lambda *exc: w.on_unhandled(*exc)
    w.show()
    w.raise_()
    w.activateWindow()  # 터미널에서 실행 파일로 띄워도 창이 앞으로 나오게
    app.exec()
    return w.exit_code
