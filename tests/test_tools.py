"""txt2md · merge_txt · check_epub: 모듈로도, `txt2epub <도구>` 명령으로도 같은 일을 한다."""
import json
import subprocess
import sys
import zipfile

import pytest

from txt2epub import txt2md

# 직접 쓴 짧은 원고 (형식 A: N권 / N장 제목(n))
MANUSCRIPT = """1권

1장 첫 만남(1)

비가 그친 아침이었다.

☆ ☆ ☆

골목 끝에서 누군가 손을 흔들었다.

1장 첫 만남(2)

?

우리는 말없이 걸었다.

2권

2장 다시 봄(1)

계절이 한 바퀴 돌았다.
"""


def run(*args):
    """빌드한 실행 파일과 같은 시작점(`python -m txt2epub`)으로 도구를 실행한다."""
    return subprocess.run([sys.executable, "-m", "txt2epub", *map(str, args)], capture_output=True,
                          encoding="utf-8", env={**__import__("os").environ, "PYTHONUTF8": "1"})


# ------------------------------------------------------------ txt2md


def test_convert_builds_heading_structure():
    md, rep = txt2md.convert(MANUSCRIPT.splitlines(), "시험 도서", "호쌤", date="2026-12-10")
    headings = [line for line in md.splitlines() if line.startswith("#")]
    assert headings == ["# 시험 도서", "## 1권", "### 1장 첫 만남", "#### 첫 만남 (1)", "#### 첫 만남 (2)",
                        "## 2권", "### 2장 다시 봄", "#### 다시 봄 (1)"]
    assert (rep["volumes"], rep["chapters"], rep["episodes"], rep["removed_broken"]) == (2, 2, 3, 1)
    assert md.startswith('---\ntitle: "시험 도서"\nauthor: "호쌤"\nlang: ko-KR\ndate: "2026-12-10"\n---\n')
    assert '<p class="scene-break">☆ ☆ ☆</p>' in md


def test_convert_escapes_markdown_in_body():
    md, _ = txt2md.convert(["1장 시험(1)", "*별표*와 [괄호]와 #샵", "1. 숫자로 시작하는 문장"], "책", "")
    assert r"\*별표\*와 \[괄호\]와 \#샵" in md and r"1\. 숫자로 시작하는 문장" in md


def test_txt2md_command_analyze_and_convert(tmp_path):
    src = tmp_path / "원고.txt"
    src.write_text(MANUSCRIPT, encoding="cp949")  # 옛 인코딩 원고도 읽는다
    r = run("txt2md", src, "--analyze")
    assert r.returncode == 0, r.stderr
    assert "인코딩: cp949" in r.stdout and "장 회차: 3개" in r.stdout and "지원하는 제목 패턴입니다" in r.stdout

    r = run("txt2md", src, "--title", "시험 도서", "--author", "호쌤")
    assert r.returncode == 0, r.stderr
    assert "회차 3" in r.stdout
    assert (tmp_path / "원고.md").read_text(encoding="utf-8").count("\n#### ") == 3


def test_txt2md_command_reports_unsupported_pattern(tmp_path):
    src = tmp_path / "원고.txt"
    src.write_text("제목 줄이 없는 글\n\n본문만 있습니다.\n", encoding="utf-8")
    assert run("txt2md", src, "--analyze").returncode == 2


# ------------------------------------------------------------ merge_txt


def test_merge_txt_orders_by_number_and_marks_volumes(tmp_path):
    folder = tmp_path / "시험"
    folder.mkdir()
    for n in (10, 2, 1):
        (folder / f"시험 {n}권.txt").write_text(f"{n}장 제목(1)\n\n{n}권 본문\n", encoding="cp949" if n == 2 else "utf-8")
    r = run("merge_txt", folder, "--mark-volumes", "--dry-run")
    assert r.returncode == 2 and "번호 빠짐: [3, 4, 5, 6, 7, 8, 9]" in r.stdout  # 빠진 번호를 알린다
    assert not (tmp_path / "시험.txt").exists()  # dry-run 은 만들지 않는다

    r = run("merge_txt", folder, "--mark-volumes", "-o", tmp_path / "병합.txt")
    merged = (tmp_path / "병합.txt").read_text(encoding="utf-8-sig")
    lines = [line for line in merged.splitlines() if line.strip()]
    assert lines == ["1권", "1장 제목(1)", "1권 본문", "2권", "2장 제목(1)", "2권 본문", "10권", "10장 제목(1)", "10권 본문"]


# ------------------------------------------------------------ check_epub


def make_epub(path, title="시험 도서", author="호쌤", nav_items=2, break_xml=False):
    """pandoc 없이 만든 아주 작은 EPUB 3."""
    opf = f"""<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="id">urn:uuid:0</dc:identifier><dc:title>{title}</dc:title>
    <dc:creator>{author}</dc:creator><dc:language>ko-KR</dc:language>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="ch1" href="text/ch1.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="ch1"/></spine>
</package>"""
    items = "".join(f'<li><a href="text/ch1.xhtml#s{i}">{i}장</a></li>' for i in range(nav_items))
    nav = ('<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body>'
           f'<nav epub:type="toc"><ol>{items}</ol></nav></body></html>')
    chapter = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>본문</p>' + ("" if break_xml else "</body></html>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles>'
                   '<rootfile full-path="EPUB/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        z.writestr("EPUB/content.opf", opf)
        z.writestr("EPUB/nav.xhtml", nav)
        z.writestr("EPUB/text/ch1.xhtml", chapter)
    return path


def check_line(result):
    last = result.stdout.strip().splitlines()[-1]
    assert last.startswith("CHECK ")
    return json.loads(last[len("CHECK "):])


def test_check_epub_passes_a_sound_book(tmp_path):
    r = run("check_epub", make_epub(tmp_path / "책.epub"), "--title", "시험 도서", "--author", "호쌤", "--toc", "2")
    info = check_line(r)
    assert r.returncode == 0 and info["problems"] == [] and info["toc"] == 2 and info["title"] == "시험 도서"


def test_check_epub_reports_problems(tmp_path):
    r = run("check_epub", make_epub(tmp_path / "책.epub", break_xml=True), "--title", "다른 제목", "--toc", "5", "--cover")
    problems = " / ".join(check_line(r)["problems"])
    assert r.returncode == 1
    for expected in ("제목이 다름", "커버 이미지가 없음", "목차 항목 2개 (기대 5개)", "XML 오류"):
        assert expected in problems

    (tmp_path / "아님.epub").write_text("zip 이 아님")
    assert run("check_epub", tmp_path / "아님.epub").returncode == 1


@pytest.mark.parametrize("tool", ["txt2md", "merge_txt", "check_epub"])
def test_tool_scripts_still_run_on_their_own(tool):
    """`python txt2epub/<도구>.py` 로도 그대로 실행된다 (도움말이 나오면 인자 해석까지 간 것)."""
    script = __import__("pathlib").Path(__file__).parent.parent / "txt2epub" / f"{tool}.py"
    r = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, encoding="utf-8")
    assert r.returncode == 0 and "usage" in r.stdout
