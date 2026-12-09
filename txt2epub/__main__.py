"""시작점: `python -m txt2epub …` 와 빌드한 실행 파일이 함께 쓴다.

첫 인자가 txt2md / merge_txt / check_epub 이면 화면 없이 그 도구를 실행하고(뒤의 인자는 그대로 넘김),
그 밖에는 EPUB 변환기 창을 띄운다. 파이썬이 없는 컴퓨터에서도 실행 파일 하나로 세 도구를 쓸 수 있게 하려는 것이다.
"""
import sys


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] in ('txt2md', 'merge_txt', 'check_epub'):
        from . import check_epub, merge_txt, txt2md
        tool = {'txt2md': txt2md, 'merge_txt': merge_txt, 'check_epub': check_epub}[argv[0]]
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding='utf-8')
            except (AttributeError, ValueError):
                pass
        sys.argv = [argv[0]] + argv[1:]
        return tool.main()
    from .app import main as gui_main
    return gui_main(argv)


if __name__ == '__main__':
    sys.exit(main())
