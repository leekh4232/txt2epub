"""변환이 끝난 EPUB 을 열어 결과물을 점검한다 (표준 라이브러리만 씀)

사용법: python check_epub.py <책.epub> [--title 제목] [--author 작가] [--toc 목차 항목 수] [--cover]

점검 항목
- zip 구조: mimetype 이 맨 앞·무압축, container.xml → OPF
- 메타데이터: 제목·작가·언어·식별자 (--title/--author 를 주면 값이 같은지)
- 커버: --cover 를 주면 커버 이미지가 들어 있고 파일이 있는지
- 목차: nav.xhtml(또는 toc.ncx) 항목 수 (--toc 를 주면 같은지), 링크 대상 파일이 있는지
- 본문: 모든 xhtml 이 XML 로 읽히는지, 그림 src 가 가리키는 파일이 있는지
- 글꼴: 들어 있는 글꼴 목록과 CSS 의 url(...) 이 가리키는 글꼴이 있는지
마지막 줄 `CHECK {json}` 에 문제 목록이 담김. 문제가 없으면 종료 코드 0
"""
import argparse
import json
import posixpath
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

NS = {'opf': 'http://www.idpf.org/2007/opf', 'dc': 'http://purl.org/dc/elements/1.1/',
      'c': 'urn:oasis:names:tc:opendocument:xmlns:container', 'x': 'http://www.w3.org/1999/xhtml',
      'ncx': 'http://www.daisy.org/z3986/2005/ncx/', 'ops': 'http://www.idpf.org/2007/ops'}
FONT_EXT = ('.otf', '.ttf', '.woff', '.woff2')


def norm(base, href):
    return posixpath.normpath(posixpath.join(posixpath.dirname(base), href.split('#')[0]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('epub')
    ap.add_argument('--title')
    ap.add_argument('--author')
    ap.add_argument('--toc', type=int)
    ap.add_argument('--cover', action='store_true')
    a = ap.parse_args()
    problems, info = [], {}
    bad = problems.append
    try:
        z = zipfile.ZipFile(a.epub)
    except (OSError, zipfile.BadZipFile) as e:
        print(f'열리지 않음: {e}')
        print('CHECK ' + json.dumps({'problems': [f'zip 아님: {e}']}, ensure_ascii=False))
        return 1
    names = set(z.namelist())
    first = z.infolist()[0]
    if first.filename != 'mimetype' or first.compress_type != zipfile.ZIP_STORED:
        bad('mimetype 이 맨 앞의 무압축 파일이 아님')
    elif z.read('mimetype').strip() != b'application/epub+zip':
        bad('mimetype 내용이 다름')
    opf_path = ET.fromstring(z.read('META-INF/container.xml')).find('.//c:rootfile', NS).get('full-path')
    opf = ET.fromstring(z.read(opf_path))
    meta = opf.find('opf:metadata', NS)
    dc = lambda tag: [e.text or '' for e in meta.findall(f'dc:{tag}', NS)]  # noqa: E731
    info.update(title=' / '.join(dc('title')), author=' / '.join(dc('creator')), lang=' / '.join(dc('language')))
    for k, name in (('title', '제목'), ('author', '작가'), ('lang', '언어')):
        if not info[k].strip():
            bad(f'{name} 메타데이터 없음')
    if not dc('identifier'):
        bad('식별자 메타데이터 없음')
    if a.title and a.title not in dc('title'):
        bad(f'제목이 다름: {info["title"]!r} (기대 {a.title!r})')
    if a.author and a.author not in dc('creator'):
        bad(f'작가가 다름: {info["author"]!r} (기대 {a.author!r})')

    manifest = {i.get('id'): i for i in opf.find('opf:manifest', NS)}
    href = lambda item: norm(opf_path, item.get('href'))  # noqa: E731
    for item in manifest.values():
        if href(item) not in names:
            bad(f'manifest 의 파일이 없음: {item.get("href")}')
    cover = next((i for i in manifest.values() if 'cover-image' in (i.get('properties') or '')), None)
    if cover is None:
        m = meta.find("opf:meta[@name='cover']", NS)
        cover = manifest.get(m.get('content')) if m is not None else None
    info['cover'] = href(cover) if cover is not None else ''
    if a.cover and not info['cover']:
        bad('커버 이미지가 없음')
    spine = [manifest[r.get('idref')] for r in opf.find('opf:spine', NS) if r.get('idref') in manifest]
    info['spine'] = len(spine)

    nav = next((i for i in manifest.values() if 'nav' in (i.get('properties') or '').split()), None)
    toc_links = []
    if nav is not None:
        root = ET.fromstring(z.read(href(nav)))
        tocnav = next((n for n in root.iter(f'{{{NS["x"]}}}nav') if n.get(f'{{{NS["ops"]}}}type') == 'toc'), None)
        if tocnav is not None:
            toc_links = [(href(nav), e.get('href')) for e in tocnav.iter(f'{{{NS["x"]}}}a')]
    else:
        ncx = next((i for i in manifest.values() if i.get('media-type') == 'application/x-dtbncx+xml'), None)
        if ncx is not None:
            root = ET.fromstring(z.read(href(ncx)))
            toc_links = [(href(ncx), c.get('src')) for c in root.iter(f'{{{NS["ncx"]}}}content')]
    info['toc'] = len(toc_links)
    if not toc_links:
        bad('목차 항목이 없음')
    if a.toc is not None and a.toc != len(toc_links):
        bad(f'목차 항목 {len(toc_links)}개 (기대 {a.toc}개)')
    for base, h in toc_links:
        if h and norm(base, h) not in names:
            bad(f'목차 링크 대상이 없음: {h}')

    for item in manifest.values():
        if item.get('media-type') != 'application/xhtml+xml':
            continue
        p = href(item)
        try:
            root = ET.fromstring(z.read(p))
        except ET.ParseError as e:
            bad(f'{p}: XML 오류 {e}')
            continue
        for img in root.iter(f'{{{NS["x"]}}}img'):
            src = img.get('src') or ''
            if src and not src.startswith('data:') and norm(p, src) not in names:
                bad(f'{p}: 그림 파일이 없음 {src}')

    fonts = sorted(n for n in names if n.lower().endswith(FONT_EXT))
    info['fonts'] = [posixpath.basename(f) for f in fonts]
    for css in (n for n in names if n.endswith('.css')):
        text = z.read(css).decode('utf-8', 'replace')
        for u in re.findall(r'url\(\s*["\']?([^"\')]+)', text):
            if u.lower().endswith(FONT_EXT) and norm(css, u) not in names:
                bad(f'{css}: 글꼴 파일이 없음 {u}')

    print(f'제목 {info["title"]} · 작가 {info["author"]} · 언어 {info["lang"]}')
    print(f'본문 파일 {info["spine"]}개 · 목차 {info["toc"]}항목 · 커버 {info["cover"] or "없음"}')
    print(f'글꼴 {len(fonts)}종: {", ".join(info["fonts"]) or "-"}')
    print(f'문제 {len(problems)}건')
    for p in problems:
        print(f'  ! {p}')
    print('CHECK ' + json.dumps({**info, 'problems': problems}, ensure_ascii=False))
    return 0 if not problems else 1


if __name__ == '__main__':
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8')
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
