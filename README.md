# txt2epub

소설 txt 원고의 권·장·회차 제목을 찾아 목차를 만들고, 표지와 글꼴을 담은 EPUB 전자책으로 바꾸는 프로그램입니다. macOS 와 Windows 에서 쓸 수 있습니다. 변환은 내 컴퓨터에서 하고, 원고를 어디에도 올리지 않습니다.

- 소개 페이지: <https://txt2epub.hossam.kr>
- 내려받기: [최신 릴리스](https://github.com/leekh4232/txt2epub/releases/latest)

본인이 권리를 가졌거나 변환이 허용된 원고에만 사용해 주세요.

![txt2epub 창](docs/assets/screen-main.png)

## 내려받기

### macOS

- [txt2epub-macos-arm64.zip](https://github.com/leekh4232/txt2epub/releases/latest/download/txt2epub-macos-arm64.zip)
- Apple Silicon(M1 이후) Mac 전용입니다. 인텔 Mac 에서는 실행되지 않습니다.
- macOS 14.4 이상에서 실행됩니다.

### Windows

- [txt2epub-windows-x64.exe](https://github.com/leekh4232/txt2epub/releases/latest/download/txt2epub-windows-x64.exe)
- Windows 10·11 64비트용입니다. 설치 과정 없이 바로 실행하는 파일 하나입니다.

### pandoc

- 변환에는 [pandoc](https://pandoc.org/) 이 필요합니다. 프로그램에 함께 넣지 않았습니다.
- 컴퓨터에 pandoc 이 없으면 프로그램이 알려 줍니다. 「자동 설치」를 누르면 [pandoc 공식 릴리스](https://github.com/jgm/pandoc/releases)에서 실행 파일을 받아 `~/.config/txt2epub/bin` 에 둡니다. 관리자 권한은 필요 없습니다.
- 직접 설치한 pandoc 이 있으면 그것을 씁니다.

## 설치와 첫 실행

txt2epub 는 유료 개발자 인증서로 서명하지 않았습니다. 그래서 처음 열 때 운영체제가 경고를 띄웁니다. 아래 방법으로 한 번만 넘기면 됩니다.

### macOS

1. 받은 `txt2epub-macos-arm64.zip` 을 더블클릭해 풉니다.
2. `txt2epub.app` 을 「응용 프로그램」 폴더로 옮깁니다. 이 폴더에 두어야 자동 업데이트가 됩니다.
3. 앱을 엽니다. 열 수 없다는 경고가 뜨면 「완료」를 눌러 닫습니다.
4. 「시스템 설정 → 개인정보 보호 및 보안」을 열고 아래쪽의 「그래도 열기」를 누릅니다. 다음부터는 그냥 열립니다.

터미널이 편하면 3·4번 대신 아래 명령을 한 번 실행해도 됩니다.

```sh
xattr -dr com.apple.quarantine /Applications/txt2epub.app
```

### Windows

1. 받은 `txt2epub-windows-x64.exe` 를 원하는 폴더에 둡니다.
2. 파일을 실행합니다. 「Windows의 PC 보호」 창이 뜨면 「추가 정보」를 누릅니다.
3. 「실행」을 누릅니다. 다음부터는 그냥 열립니다.

## 사용 방법

### 화면에서 변환

1. 「파일」 탭에서 원고(md 또는 txt)를 고릅니다. 창으로 끌어다 놓아도 됩니다.
2. 표지 그림을 고릅니다. 원고와 같은 폴더에 `cover.png`·`cover.jpg` 가 있으면 자동으로 잡습니다.
3. 「메타데이터」 탭에서 제목·작가 등을 확인합니다. md 앞머리(YAML)에 적어 둔 값은 자동으로 채웁니다.
4. 「변환 시작」을 누릅니다. 원고 옆에 `도서명ㅣ작가명.epub` 이 만들어집니다.

txt 를 고르면 변환할 때 제목 구조를 붙인 md 파일을 같은 폴더에 먼저 만듭니다. 목차를 고치고 싶으면 그 md 파일을 고쳐서 다시 변환하면 됩니다.

### 원고 제목 형식

txt 원고에서 아래와 같은 제목 줄을 찾아 권·장·회차 제목으로 바꿉니다.

| 형식 | 제목 줄의 예 |
| --- | --- |
| A | `1권`, `1장 첫 만남(1)`, `프롤로그(1)`, `에필로그 : 소제목 (1)` |
| B | `12. 첫 만남 (1)` |
| C | `도서명 1권 (1화)`, `1장 ― 첫 만남 (1)`, `서장 ― 제목` |
| D | `12화. 첫 만남 (1)`, `12화 – 첫 만남(1)` |
| E | `[012] 첫 만남 1.` |

만든 md 는 `# 도서명` → `## 권` → `### 장` → `#### 회차` 구조이고, 전자책 목차에는 권과 장이 들어갑니다. 어떤 형식으로 읽히는지는 `txt2md --analyze` 로 변환 전에 확인할 수 있습니다.

### 글꼴과 스타일

- 기본 스타일은 본문 Noto Serif KR, 제목 Pretendard, 영문 Crimson 입니다. 세 글꼴을 EPUB 안에 담습니다.
- 「스타일·글꼴」 탭에서 스타일시트(CSS)를 다른 파일로 바꾸거나 담을 글꼴을 더하고 뺄 수 있습니다.
- 다른 글꼴을 책에 담을 때는 그 글꼴의 라이선스가 전자책에 담는 것을 허용하는지 확인해 주세요.

## 명령줄

스크립트나 AI 에이전트가 변환을 맡길 수 있게 명령줄 인자를 받습니다. 실행 파일의 위치는 아래와 같습니다.

- macOS: `/Applications/txt2epub.app/Contents/MacOS/txt2epub`
- Windows: 받은 `txt2epub-windows-x64.exe`
- 소스: `python -m txt2epub`

### 변환기

```sh
txt2epub --input 책.md --cover cover.png --auto --close-on-done --result-json 결과.json
```

| 인자 | 하는 일 |
| --- | --- |
| `--input 파일` | 원고(md 또는 txt) |
| `--output 파일` | 저장할 EPUB. 주지 않으면 원고 옆에 `도서명ㅣ작가명.epub` 으로 저장합니다 |
| `--cover 파일` | 표지 그림. 빈 문자열(`""`)을 주면 표지 없이 만듭니다 |
| `--meta KEY=VALUE` | 메타데이터. 여러 번 쓸 수 있습니다. KEY 는 `title` `author` `publisher` `date` `lang` `description` `rights` `identifier` |
| `--auto` | 창이 뜨면 기본값으로 바로 변환을 시작합니다 |
| `--close-on-done` | 변환이 끝나면 창을 닫습니다. 성공하면 종료 코드 0, 실패하면 1 입니다 |
| `--result-json 파일` | 결과를 JSON 으로 저장합니다 |
| `--check` | pandoc 과 내장 리소스만 확인하고 끝냅니다. 정상이면 종료 코드 0 입니다 |
| `--selftest [결과파일]` | 화면 없이 창 만들기와 변환을 점검합니다 |

결과 JSON 은 아래와 같습니다. 실패하면 `status` 가 `fail` 이고 `message` 에 이유가 들어갑니다.

```json
{
  "status": "done",
  "output": "/책/비 그친 아침ㅣ호쌤.epub",
  "size_mb": 7.9,
  "toc_items": 4,
  "fonts": 4,
  "warnings": 0
}
```

`--input` 같은 변환 인자를 주어 실행하면 시작할 때의 업데이트 알림이 끼어들지 않습니다.

Windows 실행 파일은 창 프로그램이라 콘솔에 바로 출력하지 않습니다. 출력은 파일이나 파이프로 받습니다.

```bat
txt2epub-windows-x64.exe --check > check.txt
```

### 원고 도구

첫 인자로 도구 이름을 주면 창을 띄우지 않고 그 도구를 실행합니다. 파이썬이 없는 컴퓨터에서도 실행 파일 하나로 쓸 수 있습니다.

```sh
# txt 원고를 목차 제목이 붙은 md 로 바꿉니다
txt2epub txt2md 원고.txt [출력.md] --title "도서명" --author "작가"
txt2epub txt2md 원고.txt --analyze

# 권마다 나뉜 txt 를 하나로 합칩니다 (UTF-8, CP949, UTF-16 을 알아서 읽습니다)
txt2epub merge_txt 폴더 -o 병합.txt --mark-volumes

# 완성한 EPUB 의 구조·메타데이터·목차·표지·글꼴을 점검합니다
txt2epub check_epub 책.epub --title "도서명" --author "작가" --toc 4 --cover
```

소스에서는 `python txt2epub/txt2md.py …` 처럼 파일을 직접 실행해도 됩니다.

### 소스로 실행

파이썬 3.11 이상이 필요합니다.

```sh
git clone https://github.com/leekh4232/txt2epub.git
cd txt2epub
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m txt2epub
```

## 자동 업데이트

- 프로그램을 시작할 때 이 저장소의 최신 릴리스를 확인합니다. 새 버전이 있으면 릴리스 노트와 함께 알림 창이 뜹니다.
- 「지금 업데이트」를 누르면 새 파일을 받아 크기와 해시(SHA-256)를 확인한 뒤, 프로그램을 닫고 바꿔서 다시 엽니다.
- 「나중에」를 누르면 다음에 다시 알리고, 「이 버전 건너뛰기」를 누르면 그 버전은 다시 알리지 않습니다.
- 「도구」 메뉴의 「업데이트 확인」으로 직접 확인할 수 있습니다. 같은 메뉴에서 「시작할 때 업데이트 확인」을 끌 수 있습니다.
- 인터넷이 안 되거나 확인에 실패해도 변환은 그대로 됩니다.
- 바꾸는 데 실패하면 원래 프로그램으로 되돌리고, 다음에 열 때 이유를 알려 줍니다.
- macOS 에서는 앱이 「응용 프로그램」 폴더처럼 쓸 수 있는 위치에 있어야 바꿀 수 있습니다. 「다운로드」 폴더에서 바로 연 앱은 자동으로 바꾸지 못하고, 알림 창이 릴리스 페이지로 안내합니다.
- 소스로 실행할 때는 알림만 띄우고 자동으로 바꾸지 않습니다.

## 개발

### 테스트

```sh
python -m pytest
```

- 테스트는 사용자의 설정과 네트워크를 건드리지 않습니다.
- pandoc 이 설치되어 있으면 실제 변환까지 확인하고, 없으면 그 테스트만 건너뜁니다.

### 빌드와 배포

```sh
pyinstaller --noconfirm txt2epub.spec
python tools/check_build.py
```

- macOS 에서는 `dist/txt2epub.app`, Windows 에서는 `dist/txt2epub.exe` 가 만들어집니다. 각 OS 의 실행 파일은 그 OS 에서만 만들 수 있습니다.
- `tools/check_build.py` 는 빌드한 프로그램을 실제로 실행해 자체 점검, 명령줄 변환, 원고 도구를 확인합니다.
- 경로에 대괄호(`[`, `]`)가 들어 있는 폴더에서 빌드하면 실행할 때 `No module named '_pyi_rth_utils'` 오류가 납니다. 대괄호가 없는 경로로 복사해 빌드하세요.
- `v` 로 시작하는 태그를 push 하면 GitHub Actions 의 `build` 워크플로가 두 OS 에서 테스트·빌드·점검을 한 뒤 결과를 릴리스에 첨부합니다. Actions 화면에서 수동으로 실행하면 빌드만 확인합니다.
- 자동 업데이트는 릴리스의 태그(`vX.Y.Z`)를 `txt2epub/__init__.py` 의 `__version__` 과 비교하고, 첨부 파일을 `txt2epub-macos-arm64.zip`, `txt2epub-windows-x64.exe` 라는 이름으로 찾습니다. 릴리스를 낼 때는 `__version__` 과 `pyproject.toml` 의 버전을 태그와 같게 올리고, 첨부 파일 이름은 바꾸지 않습니다. 태그와 버전이 다르면 워크플로가 실패합니다.

```sh
git tag v0.1.0
git push origin v0.1.0
```

## 출처와 라이선스

### 글꼴

EPUB 에 담는 글꼴 세 가지를 프로그램에 넣었습니다. 모두 SIL Open Font License 1.1 을 따르며, 라이선스 전문은 `txt2epub/resources` 에 있습니다.

| 글꼴 | 쓰는 곳 | 출처 | 라이선스 전문 |
| --- | --- | --- | --- |
| Noto Serif KR Light | 본문 | [notofonts/noto-cjk](https://github.com/notofonts/noto-cjk) | `NotoSerifKR-LICENSE.txt` |
| Pretendard Medium · Bold | 제목 | [orioncactus/pretendard](https://github.com/orioncactus/pretendard) | `Pretendard-LICENSE.txt` |
| Crimson Roman | 영문 | [skosch/Crimson](https://github.com/skosch/Crimson) | `Crimson-LICENSE.txt` |

### 스타일시트

기본 스타일시트 `txt2epub/resources/style.css` 는 pandoc 의 기본 EPUB 스타일시트(`epub.css`)를 바탕으로 고친 것입니다. 이 파일은 GPL-2.0-or-later 를 따르며 전문은 `txt2epub/resources/style-LICENSE.txt` 에 있습니다.

### pandoc

EPUB 변환은 [pandoc](https://pandoc.org/)(GPL-2.0-or-later)이 합니다. txt2epub 는 pandoc 을 함께 배포하지 않고, 컴퓨터에 설치된 pandoc 을 별도 프로그램으로 실행합니다. 「자동 설치」는 pandoc 공식 릴리스의 파일을 그대로 받습니다.

### Qt for Python

화면은 [Qt for Python(PySide6)](https://doc.qt.io/qtforpython-6/)으로 만들었습니다. PySide6 와 Qt 는 LGPL-3.0 을 따르며, 배포 파일에 그 라이브러리가 함께 들어 있습니다.

### 라이선스

txt2epub 의 소스는 MIT 라이선스를 따릅니다. 자세한 내용은 [LICENSE](LICENSE)에 있습니다. 위에 적은 글꼴과 스타일시트는 각자의 라이선스를 따릅니다.
