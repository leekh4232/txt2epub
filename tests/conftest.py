"""테스트 공통 준비: 화면 없이 돌리고, 사용자의 설정·홈 폴더·네트워크를 건드리지 않게 한다."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from txt2epub import update
from txt2epub.app import find_pandoc

PANDOC = find_pandoc()  # 프로그램과 같은 방법으로 찾는다 (PATH 밖의 Program Files·Homebrew 포함)
needs_pandoc = pytest.mark.skipif(PANDOC is None, reason="pandoc 이 있어야 실제 변환을 해 볼 수 있다")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """업데이트 오류 기록은 임시 폴더에 두고, 테스트가 실제 GitHub 에 닿지 않게 막는다."""
    monkeypatch.setattr(update, "CONFIG_DIR", tmp_path / "config")

    def no_network(req, timeout):
        raise OSError("테스트에서는 네트워크를 쓰지 않는다")

    monkeypatch.setattr(update, "urlopen", no_network)


@pytest.fixture(scope="session")
def qapp(tmp_path_factory):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    # 창 크기·테마·업데이트 설정이 사용자의 실제 설정에 섞이지 않게 임시 ini 파일에 저장한다
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("settings")))
    return QApplication.instance() or QApplication([])
