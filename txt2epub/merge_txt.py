"""여러 txt 로 나뉜 한 권의 도서를 하나의 UTF-8 txt 로 병합한다.

- 파일은 이름의 숫자 기준 자연 정렬 (비뢰도 1권, 2권, …, 10권)
- 파일마다 인코딩(UTF-8/CP949/UTF-16)을 판별해 UTF-8 로 통일, 줄바꿈은 \\n
- --mark-volumes: 파일 이름의 번호로 각 파일 앞에 "N권" 줄을 넣는다 (txt2md 가 "## N권" 으로 변환).
  파일 첫머리 몇 줄에 이미 "N권" 단독 줄이 있으면 넣지 않는다.
- 원본 파일은 건드리지 않는다.

사용법:
  python merge_txt.py <폴더 또는 txt 여러 개> [-o 병합.txt] [--mark-volumes] [--dry-run]
종료 코드: 0 정상, 2 번호 빠짐·중복 등 확인 필요 (병합 파일은 --dry-run 이 아니면 그래도 만든다)
"""
import argparse
import re
import sys
from pathlib import Path

RE_VOLUME_LINE = re.compile(r'^(\d+)권$')


def natural_key(p):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', p.name)]


def file_number(p):
    """파일 이름의 권 번호. 'N권' 우선, 없으면 마지막 숫자."""
    m = re.search(r'(\d+)\s*권', p.stem)
    if m:
        return int(m.group(1))
    nums = re.findall(r'\d+', p.stem)
    return int(nums[-1]) if nums else None


def decode(data):
    for enc in ('utf-8-sig', 'cp949', 'utf-16'):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return None, None


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8')
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description='분할된 txt 원고 병합')
    ap.add_argument('inputs', nargs='+', help='폴더 하나 또는 txt 파일 여러 개')
    ap.add_argument('-o', '--output', help='병합 결과 (기본: <폴더 이름>.txt, 폴더 옆)')
    ap.add_argument('--mark-volumes', action='store_true', help='파일 앞에 "N권" 줄 삽입')
    ap.add_argument('--dry-run', action='store_true', help='병합하지 않고 목록·검사 결과만 출력')
    a = ap.parse_args()

    if len(a.inputs) == 1 and Path(a.inputs[0]).is_dir():
        folder = Path(a.inputs[0])
        files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == '.txt'), key=natural_key)
        default_out = folder.parent / f'{folder.name}.txt'
    else:
        files = [Path(x) for x in a.inputs]
        missing = [str(p) for p in files if not p.is_file()]
        if missing:
            sys.exit('파일이 없습니다: ' + ', '.join(missing))
        files.sort(key=natural_key)
        default_out = files[0].parent / f'{files[0].parent.name}.txt'
    if len(files) < 2:
        sys.exit('병합할 txt 가 2개 이상이어야 합니다.')
    out = Path(a.output) if a.output else default_out
    if out.resolve() in {p.resolve() for p in files}:
        sys.exit('출력 파일이 입력 파일 중 하나와 같습니다.')

    problems = []
    nums = [file_number(p) for p in files]
    if a.mark_volumes and None in nums:
        problems.append('번호가 없는 파일: ' + ', '.join(p.name for p, n in zip(files, nums) if n is None))
    known = [n for n in nums if n is not None]
    dup = sorted({n for n in known if known.count(n) > 1})
    if dup:
        problems.append(f'번호 중복: {dup}')
    if known:
        gaps = sorted(set(range(min(known), max(known) + 1)) - set(known))
        if gaps:
            problems.append(f'번호 빠짐: {gaps}')

    parts, encs = [], {}
    print(f'{"순서":>4}  {"번호":>4}  {"인코딩":<9} {"줄 수":>7}  파일')
    for i, (p, n) in enumerate(zip(files, nums), 1):
        text, enc = decode(p.read_bytes())
        if text is None:
            problems.append(f'인코딩 판별 실패: {p.name}')
            print(f'{i:>4}  {str(n):>4}  {"?":<9} {"-":>7}  {p.name}')
            continue
        encs[enc] = encs.get(enc, 0) + 1
        lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
        print(f'{i:>4}  {str(n):>4}  {enc:<9} {len(lines):>7}  {p.name}')
        if a.mark_volumes and n is not None:
            head = [l.strip() for l in lines if l.strip()][:5]
            if not any(RE_VOLUME_LINE.match(h) for h in head):
                lines = [f'{n}권', ''] + lines
        parts.append('\n'.join(lines).strip('\n'))

    print(f'파일 {len(files)}개, 인코딩 {encs}')
    for pr in problems:
        print('확인 필요:', pr)
    if a.dry_run:
        sys.exit(2 if problems else 0)
    out.write_text('\n\n\n'.join(parts) + '\n', encoding='utf-8-sig')
    print(f'병합: {out} ({out.stat().st_size:,} bytes)' + (' — "N권" 줄 삽입' if a.mark_volumes else ''))
    sys.exit(2 if problems else 0)


if __name__ == '__main__':
    main()
