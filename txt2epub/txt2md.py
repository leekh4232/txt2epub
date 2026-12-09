"""웹소설 txt 원고를 pandoc용 Markdown으로 변환한다.

제목 구조:
  # 도서명                            <- 1수준은 도서명 (pandoc --shift-heading-level-by=-1 로 제목이 되어 목차에서 빠짐)
  ## N권 / ## 본편 / ## 에필로그 / ## 작품 소개 / ## 작가의 말
  ### N장 장제목 / ### 장제목 / ### 프롤로그 / ### 에필로그 소제목
  #### 장제목 (n)                     <- 연재 회차 (네이버 시리즈 회차명과 동일한 형식)

지원하는 원고의 회차 줄 형식:
  A. "N장 장제목(n)" + "N권" + "프롤로그(n)" + "에필로그 : 소제목 (n)"   (예: 좀비묵시록 82-08)
  B. "회차번호. 장제목 (n)" / "회차번호. 에필로그 : 소제목 (n)"          (예: 좀비묵시록 화이트아웃)
     권이 없으므로 ## 본편 / ## 에필로그 아래에 장을 둔다. 같은 장인지는 마침표·띄어쓰기를 무시하고
     제목이 같고 (n)이 1씩 이어지는지로 판단한다.
  C. "# 연재순번" + "도서명 K권 (N화)" + "N장 ― 장제목 (n)" / "서장 ― 제목" / "종장 ― 제목"   (예: 역천도)
     "K권 (N화)" 줄에서 권이 바뀔 때 ## K권 을 만들고, 연재 표시 줄(# N, K권 (N화))은 지운다.
     장 이름은 숫자 장("12장")과 한자 숫자 장("일장(一場)")을 모두 받는다.   (예: 파천도)
  D. "N화. 장제목 (n)" / "N화 – 장제목(n)" / "N화. 장제목"              (예: 화산귀환, 고스트 게이트)
  E. "[NNN] 장제목 n." / "[NNN] 장제목"                                  (예: 재벌집 막내아들)
     D·E 는 B 와 같이 ## 본편 / ## 에필로그 → ### 장 → #### 회차 로 만든다. (n)이 없는 회차는 ### 장만 만든다.
  첫 회차 앞에 본문이 있으면 "## 작품 소개"(--intro-title 로 변경) 아래에 둔다.
EPUB 목차는 2~3수준(권·장)으로 만든다: --shift-heading-level-by=-1 --toc-depth=2

사용법: python txt2md.py 입력.txt [출력.md] [--title 제목] [--author 작가] [--publisher 출판사] [--date 날짜] [--rights 저작권]
       python txt2md.py 입력.txt --analyze      # 변환 없이 제목 패턴 진단
"""
import argparse
import re
import sys
from collections import Counter
from pathlib import Path

RE_VOLUME = re.compile(r'^(\d+)권$')
RE_EPISODE = re.compile(r'^(?:(\d+)장\s+)?(.+?)\s*\((\d+)\)$')
RE_EPILOGUE = re.compile(r'^에필로그\s*:\s*(.+?)(?:\s*\((\d+)\))?$')
RE_PROLOGUE = re.compile(r'^프롤로그\s*\((\d+)\)$')
RE_LETTER = re.compile(r'^=\s*(독자님들께 드리는 편지)\s*=$')
RE_NUMBERED = re.compile(r'^(\d+)\.\s*(?:(에필로그)\s*:\s*)?(.+?)\s*\((\d+)\)$')   # 형식 B
RE_LETTER_RULE = re.compile(r'^={10,}$')   # 맨 끝 작가의 말 앞 구분선
RE_SERIAL_NO = re.compile(r'^#\s*\d+$')                                   # 형식 C: 연재 순번 "# 12"
RE_VOL_EPISODE = re.compile(r'^\S.*?\s(\d+)권\s*\((\d+)화\)$')            # 형식 C: "역천도 1권 (1화)"
RE_DASH_CHAPTER = re.compile(
    r'^(서장|종장|외전|\d+장|[일이삼사오육칠팔구십백]+장)(\([^)]*\))?\s*―\s*(.+?)(?:\s*\((\d+)\))?$')   # 형식 C
RE_HWA = re.compile(r'^(\d+)화\s*[.–—:-]\s*(?:(에필로그)\s*:\s*)?(.+?)(?:\s*\((\d+)\))?$')      # 형식 D
RE_HWA_NOSEP = re.compile(r'^(\d+)화\s+(?:(에필로그)\s*:\s*)?(.+?)\s*\((\d+)\)$')   # 형식 D (구분 기호 없음, (n) 필수)
RE_BRACKET = re.compile(r'^\[\s*(\d{2,4})\s*회?\s*\]?\s*(.+?)(?:\s+(\d+))?\.?(?:\s*\[완결\])?$')  # 형식 E
RE_DECOR_RULE = re.compile(r'^[─━]{5,}$')   # 회차 사이 장식선
# 원고 변환 과정에서 기호가 깨져 '?'만 남은 줄, 연재 잔재 문구
RE_BROKEN = re.compile(r'^\?$')
RE_LEFTOVER = re.compile(r'^(\d+화에서 계속|<?『[^』]*\d+권』에서 계속>?|UTF-8)$')
SCENE_BREAK = '☆ ☆ ☆'
SCENE_BREAKS = {SCENE_BREAK, '***', '* * *'}


def is_scene_break(s):
    return s in SCENE_BREAKS or re.fullmatch(r'[*＊#⁂❀☆](\s*[*＊#⁂❀☆])*', s) is not None


def match_serial(s):
    """형식 B·D·E 회차 줄이면 (에필로그 여부, 장제목, 회차 n 또는 None)."""
    # 한글 자판 오타: '(4)' 를 Shift 없이 쳐서 '94)' 가 된 경우 (예: "1246화. 그리고 살기 위해서다!94)")
    if re.match(r'^\d+화', s) and '(' not in s:
        s = re.sub(r'9(\d{1,2})\)$', r'(\1)', s)
    m = RE_NUMBERED.match(s)
    if m and len(s) <= 80:
        return bool(m.group(2)), m.group(3), int(m.group(4))
    m = RE_HWA.match(s) or RE_HWA_NOSEP.match(s)
    if m and len(s) <= 80:
        return bool(m.group(2)), m.group(3), (int(m.group(4)) if m.group(4) else None)
    m = RE_BRACKET.match(s)
    if m and len(s) <= 60:
        return False, m.group(2), (int(m.group(3)) if m.group(3) else None)
    return None


def looks_like_heading(s):
    return bool(match_serial(s) or RE_VOL_EPISODE.match(s) or RE_DASH_CHAPTER.match(s) or RE_SERIAL_NO.match(s)
                or RE_VOLUME.match(s) or RE_PROLOGUE.match(s) or RE_EPILOGUE.match(s)
                or (RE_EPISODE.match(s) and RE_EPISODE.match(s).group(1)))


def chapter_key(title):
    """같은 장 판단용: 끝 문장부호와 띄어쓰기 차이를 무시한다 ('한방.' == '한 방.', '누가 왔다고?' == '누가 왔다고')."""
    return re.sub(r'\s+', '', title.strip().rstrip('.?!…').strip())


def escape_md(line: str) -> str:
    """본문 한 줄을 Markdown 문법으로 해석되지 않도록 이스케이프한다."""
    line = re.sub(r'([\\`*_{}\[\]<>~^$|@&#])', r'\\\1', line)
    # 줄 머리의 목록/인용/구분선 문법
    line = re.sub(r'^(\d+)([.)])(\s)', r'\1\\\2\3', line)
    line = re.sub(r'^([-+])(\s|$)', r'\\\1\2', line)
    line = re.sub(r'^(=+|-+)$', lambda m: ''.join('\\' + c for c in m.group(1)), line)
    return line


def yaml_str(s: str) -> str:
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'


def convert(lines, title, author, publisher='', date='', rights='', intro_title='작품 소개'):
    out = []
    h2_open = [False]   # '##' 를 한 번이라도 냈는지 (첫 회차 앞 본문을 작품 소개로 묶기 위함)
    report = {'volumes': 0, 'chapters': 0, 'episodes': 0, 'removed_broken': 0,
              'removed_leftover': 0, 'removed_markers': 0, 'warnings': []}

    def para(text):
        out.append(text)
        out.append('')

    def heading(level, text):
        if level == 2:
            h2_open[0] = True
        if out and out[-1] != '':
            out.append('')
        out.append('#' * level + ' ' + text)
        out.append('')

    i = 0
    n = len(lines)
    # --- 앞부분: '# 제목' 줄과 작품 소개(첫 '---' 전까지) ---
    synopsis = []
    has_title_line = bool(n and lines[0].lstrip().startswith('#') and not RE_SERIAL_NO.match(lines[0].strip()))
    if has_title_line:
        i = 1
    while i < n and lines[i].strip() != '---':
        synopsis.append(lines[i].strip())
        i += 1
    if i >= n:  # 소개 구분선이 없으면 소개 없이 처음부터 본문
        synopsis, i = [], (1 if has_title_line else 0)
    else:
        i += 1

    desc = ' '.join(s for s in synopsis if s)
    out += ['---', f'title: {yaml_str(title)}', f'author: {yaml_str(author)}',
            'lang: ko-KR']
    for key, val in (('publisher', publisher), ('date', date), ('rights', rights)):
        if val:
            out.append(f'{key}: {yaml_str(val)}')
    if desc:
        out.append(f'description: {yaml_str(desc)}')
    out += ['---', '']
    heading(1, escape_md(title))

    if any(synopsis):
        heading(2, '작품 소개')
        # 소개 문구는 줄바꿈을 살린 line block으로
        block = []
        for s in synopsis + ['']:
            if s:
                block.append('| ' + escape_md(s))
            elif block:
                out.extend(block)
                out.append('')
                block = []

    cur_chapter = None   # (장번호, 장제목)
    last_ep = 0          # 형식 B: 직전 회차의 (n)
    in_main = False      # 형식 B: '## 본편' 출력 여부
    cur_vol = None       # 형식 C: 현재 권
    in_epilogue = False
    in_letter = False
    prev_kind = None     # 직전에 출력한 단락 종류 (scene 중복 방지)

    while i < n:
        raw = lines[i]
        s = raw.strip()
        i += 1
        if not s:
            continue

        if RE_BROKEN.match(s):
            report['removed_broken'] += 1
            continue
        if RE_LEFTOVER.match(s):
            report['removed_leftover'] += 1
            continue

        if not in_letter:
            if RE_SERIAL_NO.match(s):
                report['removed_markers'] += 1
                continue
            m = RE_VOL_EPISODE.match(s)
            if m and len(s) <= 40:
                vol = int(m.group(1))
                if vol != cur_vol:
                    heading(2, f'{vol}권')
                    report['volumes'] += 1
                    cur_vol = vol
                    cur_chapter = None
                report['removed_markers'] += 1
                prev_kind = 'h'
                continue
            if RE_DECOR_RULE.match(s):
                report['removed_markers'] += 1
                continue
            m = RE_DASH_CHAPTER.match(s)
            if m and len(s) <= 60:
                kind, name, no = m.group(1) + (m.group(2) or ''), m.group(3).strip(), m.group(4)
                key = ('C', kind, name)
                if cur_chapter != key:
                    heading(3, escape_md(f'{kind} {name}'))
                    cur_chapter = key
                    report['chapters'] += 1
                if no:
                    heading(4, f'{escape_md(name)} ({int(no)})')
                report['episodes'] += 1
                prev_kind = 'h'
                continue

            m = match_serial(s)
            if m:
                is_epi, name, ep_no = m[0], m[1].strip().rstrip('.').strip(), m[2]
                if is_epi and not in_epilogue:
                    heading(2, '에필로그')
                    in_epilogue = True
                    report['volumes'] += 1
                elif not is_epi and not in_main and not in_epilogue:
                    heading(2, '본편')
                    in_main = True
                    report['volumes'] += 1
                key = ('E' if is_epi else 'B', chapter_key(name))
                if (cur_chapter is None or cur_chapter[:2] != key or ep_no is None
                        or last_ep is None or ep_no != last_ep + 1):
                    heading(3, escape_md(name))
                    cur_chapter = key + (name,)
                    report['chapters'] += 1
                if ep_no is not None:
                    heading(4, f'{escape_md(cur_chapter[2])} ({ep_no})')
                last_ep = ep_no
                report['episodes'] += 1
                prev_kind = 'h'
                continue

            if RE_LETTER_RULE.match(s):
                j = i
                while j < n and not lines[j].strip():
                    j += 1
                if j < n and looks_like_heading(lines[j].strip()):
                    report['removed_markers'] += 1   # 회차 앞 구분선
                    continue
                heading(2, '작가의 말')
                in_letter = True
                continue

            m = RE_VOLUME.match(s)
            if m:
                heading(2, f'{int(m.group(1))}권')
                report['volumes'] += 1
                cur_chapter = None
                prev_kind = 'h'
                continue

            m = RE_PROLOGUE.match(s)
            if m:
                if cur_chapter != ('P', '프롤로그'):
                    heading(3, '프롤로그')
                    cur_chapter = ('P', '프롤로그')
                    report['chapters'] += 1
                heading(4, f'프롤로그 ({int(m.group(1))})')
                report['episodes'] += 1
                prev_kind = 'h'
                continue

            m = RE_EPILOGUE.match(s)
            if m:
                name, no = m.group(1).strip(), m.group(2)
                if not in_epilogue:
                    heading(2, '에필로그')
                    in_epilogue = True
                    report['volumes'] += 1
                if cur_chapter != ('E', name):
                    heading(3, escape_md(name))
                    cur_chapter = ('E', name)
                    report['chapters'] += 1
                if no:
                    heading(4, f'{escape_md(name)} ({int(no)})')
                report['episodes'] += 1
                prev_kind = 'h'
                continue

            m = RE_EPISODE.match(s)
            if m and m.group(1) and len(s) <= 60:
                ch_no, ch_title, ep_no = int(m.group(1)), m.group(2).strip(), int(m.group(3))
                if cur_chapter != (ch_no, ch_title):
                    heading(3, f'{ch_no}장 {escape_md(ch_title)}')
                    cur_chapter = (ch_no, ch_title)
                    report['chapters'] += 1
                heading(4, f'{escape_md(ch_title)} ({ep_no})')
                report['episodes'] += 1
                prev_kind = 'h'
                continue

            m = RE_LETTER.match(s)
            if m:
                heading(2, '작가의 말')
                para(f'**{m.group(1)}**')
                in_letter = True
                continue

        if not h2_open[0]:
            heading(2, intro_title)
            prev_kind = 'h'
        if is_scene_break(s):
            if prev_kind not in ('scene', 'h'):
                mark = re.sub(r'\s+', ' ', s)
                para(f'<p class="scene-break">{mark}</p>')
                prev_kind = 'scene'
            continue

        para(escape_md(s))
        prev_kind = 'p'

    if report['episodes'] == 0:
        report['warnings'].append('회차 제목을 하나도 찾지 못했습니다. 원고 형식을 확인하세요.')
    return '\n'.join(out).rstrip() + '\n', report


def read_text(path):
    data = Path(path).read_bytes()
    for enc in ('utf-8-sig', 'cp949', 'utf-16'):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    sys.exit('인코딩을 판별할 수 없습니다 (UTF-8/CP949/UTF-16 모두 실패).')


def analyze(lines):
    """변환 전에 원고의 제목 패턴을 진단한다. 패턴이 맞지 않는 원고를 미리 걸러내기 위함."""
    found = {'권': [], '장 회차': [], '번호 회차(형식 B)': [], '대시 장(형식 C)': [], '권·화 표시(형식 C)': [],
             'N화 회차(형식 D)': [], '[NNN] 회차(형식 E)': [], '프롤로그': [], '에필로그': [], '작가의 말': []}
    serial = 0
    other = Counter()
    for no, raw in enumerate(lines, 1):
        s = raw.strip()
        if not s:
            continue
        m = RE_EPISODE.match(s)
        if RE_SERIAL_NO.match(s):
            serial += 1
        elif RE_VOL_EPISODE.match(s) and len(s) <= 40:
            found['권·화 표시(형식 C)'].append((no, s))
        elif RE_DASH_CHAPTER.match(s) and len(s) <= 60:
            found['대시 장(형식 C)'].append((no, s))
        elif RE_NUMBERED.match(s) and len(s) <= 80:
            found['번호 회차(형식 B)'].append((no, s))
        elif (RE_HWA.match(s) or RE_HWA_NOSEP.match(s)) and len(s) <= 80:
            found['N화 회차(형식 D)'].append((no, s))
        elif RE_BRACKET.match(s) and len(s) <= 60:
            found['[NNN] 회차(형식 E)'].append((no, s))
        elif RE_VOLUME.match(s):
            found['권'].append((no, s))
        elif RE_PROLOGUE.match(s):
            found['프롤로그'].append((no, s))
        elif RE_EPILOGUE.match(s):
            found['에필로그'].append((no, s))
        elif m and m.group(1) and len(s) <= 60:
            found['장 회차'].append((no, s))
        elif RE_LETTER.match(s) or RE_LETTER_RULE.match(s):
            found['작가의 말'].append((no, s))
        elif len(s) <= 30 and not is_scene_break(s) and not re.search(r'[.!?…"“”\'’‘」』)~―\-]$', s) and not RE_BROKEN.match(s):
            other[s] += 1
    first = next((l.strip() for l in lines if l.strip()), '')
    print(f'첫 줄: {first}')
    print(f'작품 소개 구분선(---): {"있음" if any(l.strip() == "---" for l in lines[:60]) else "없음"}')
    for k, v in found.items():
        sample = ', '.join(f'{n}행 "{t}"' for n, t in (v[:2] + v[-1:] if len(v) > 3 else v))
        print(f'{k}: {len(v)}개' + (f'  예) {sample}' if v else ''))
    print(f'연재 순번 줄(# N): {serial}개')
    print(f'깨진 줄(?만 있는 줄): {sum(1 for l in lines if RE_BROKEN.match(l.strip()))}개')
    print(f'장면 구분(☆ ☆ ☆, ***, * * * 등): {sum(1 for l in lines if is_scene_break(l.strip()))}개')
    print('패턴에 안 맞는 짧은 줄 (제목일 가능성, 빈도순 상위 25):')
    for t, c in other.most_common(25):
        print(f'  {c:>4}  {t}')
    ok = bool(found['장 회차'] or found['프롤로그'] or found['번호 회차(형식 B)'] or found['대시 장(형식 C)']
              or found['N화 회차(형식 D)'] or found['[NNN] 회차(형식 E)'])
    print('판정: ' + ('지원하는 제목 패턴입니다.' if ok else
                    '회차 제목 패턴(“N장 제목(n)” 또는 “회차번호. 제목 (n)”)을 찾지 못했습니다. 위 짧은 줄 목록으로 실제 제목 형식을 확인하세요.'))
    return 0 if ok else 2


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8')
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description='txt 원고를 pandoc용 Markdown으로 변환')
    ap.add_argument('input')
    ap.add_argument('output', nargs='?')
    ap.add_argument('--analyze', action='store_true', help='변환하지 않고 제목 패턴만 진단')
    ap.add_argument('--title', help='도서명 (기본: 첫 줄의 "# 제목", 없으면 파일 이름)')
    ap.add_argument('--author', default='')
    ap.add_argument('--publisher', default='')
    ap.add_argument('--date', default='')
    ap.add_argument('--rights', default='')
    ap.add_argument('--intro-title', default='작품 소개', help='첫 회차 앞 본문을 묶을 ## 제목')
    a = ap.parse_args()

    src = Path(a.input)
    if not src.is_file():
        sys.exit(f'입력 파일이 없습니다: {src}')
    text, enc = read_text(src)
    lines = text.splitlines()
    if a.analyze:
        print(f'인코딩: {enc}, {len(lines):,}줄')
        sys.exit(analyze(lines))

    title = a.title
    if not title:
        first = lines[0].strip() if lines else ''
        title = first.lstrip('#').strip() if first.startswith('#') else src.stem
    md, rep = convert(lines, title, a.author, a.publisher, a.date, a.rights, a.intro_title)
    dst = Path(a.output) if a.output else src.with_suffix('.md')
    dst.write_text(md, encoding='utf-8', newline='\n')
    print(f'{dst}: 도서명 "{title}", 2수준(권·본편·에필로그) {rep["volumes"]}, 장 {rep["chapters"]}, 회차 {rep["episodes"]}, '
          f'깨진 줄 제거 {rep["removed_broken"]}, 잔재 문구 제거 {rep["removed_leftover"]}, '
          f'연재 표시 줄 제거 {rep["removed_markers"]}')
    for w in rep['warnings']:
        print('경고:', w)
    sys.exit(0 if rep['episodes'] else 2)


if __name__ == '__main__':
    main()
