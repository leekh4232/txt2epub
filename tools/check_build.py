"""빌드한 프로그램(dist/)을 실제로 실행해 점검한다.

사용법: python tools/check_build.py [실행 파일]
  실행 파일을 주지 않으면 dist/ 에서 찾는다 (맥: dist/txt2epub.app, 윈도우: dist/txt2epub.exe).

점검하는 것
- --selftest: 창 만들기, 내장 리소스, (pandoc 이 있으면) 실제 변환, GitHub 릴리스 조회
- --check: 화면 없는 명령이 출력과 종료 코드를 돌려주는지
- txt2md → --auto 변환 → check_epub: 다른 프로그램(스킬 등)이 명령줄로 맡기는 흐름이 실행 파일 하나로 되는지
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANUSCRIPT = "1권\n\n1장 첫 만남(1)\n\n비가 그친 아침이었다.\n\n1장 첫 만남(2)\n\n우리는 말없이 걸었다.\n"


def find_app():
    if sys.platform == "darwin":
        return ROOT / "dist" / "txt2epub.app" / "Contents" / "MacOS" / "txt2epub"
    return ROOT / "dist" / ("txt2epub.exe" if sys.platform == "win32" else "txt2epub")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    app = Path(sys.argv[1]) if len(sys.argv) > 1 else find_app()
    if not app.is_file():
        sys.exit(f"빌드한 실행 파일이 없습니다: {app}")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    failed = []

    def run(*args, timeout=600):
        r = subprocess.run([str(app), *map(str, args)], capture_output=True, env=env, timeout=timeout)
        return r.returncode, r.stdout.decode("utf-8", "replace")

    def check(name, ok, detail=""):
        print(f"[{'통과' if ok else '실패'}] {name}" + (f"\n{detail.rstrip()}" if detail else ""), flush=True)
        if not ok:
            failed.append(name)

    with tempfile.TemporaryDirectory(prefix="txt2epub_check_") as tmp:
        work = Path(tmp)
        out = work / "selftest.txt"
        run("--selftest", out)
        text = out.read_text(encoding="utf-8") if out.exists() else "(결과 파일 없음)"
        check("자체 점검(--selftest)", "SELFTEST OK" in text, text)
        converted = "'status': 'done'" in text
        if not converted:
            print("  (pandoc 이 없어 실제 변환은 점검하지 못했습니다)")

        code, stdout = run("--check")
        check("pandoc·내장 리소스 확인(--check)", "내장 리소스: 정상" in stdout if converted else "pandoc 없음" in stdout,
              f"종료 코드 {code}\n{stdout}")

        txt = work / "원고.txt"
        txt.write_text(MANUSCRIPT, encoding="utf-8")
        code, stdout = run("txt2md", txt, "--title", "시험 도서", "--author", "호쌤")
        md = work / "원고.md"
        check("txt2md 도구", code == 0 and md.is_file() and "회차 2" in stdout, f"종료 코드 {code}\n{stdout}")

        if converted and md.is_file():
            result = work / "결과.json"
            code, _ = run("--input", md, "--cover", "", "--auto", "--close-on-done", "--result-json", result)
            data = json.loads(result.read_text(encoding="utf-8")) if result.exists() else {}
            check("명령줄 자동 변환(--auto --close-on-done --result-json)", code == 0 and data.get("status") == "done",
                  f"종료 코드 {code}\n{json.dumps(data, ensure_ascii=False)}")
            if data.get("output"):
                code, stdout = run("check_epub", data["output"], "--title", "시험 도서", "--author", "호쌤",
                                   "--toc", data["toc_items"])
                check("check_epub 도구", code == 0 and '"problems": []' in stdout, f"종료 코드 {code}\n{stdout}")

    if failed:
        sys.exit("빌드한 프로그램 점검 실패: " + ", ".join(failed))
    print("빌드한 프로그램 점검 통과")


if __name__ == "__main__":
    main()
