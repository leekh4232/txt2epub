"""PyInstaller 가 묶을 때 쓰는 시작 파일. 평소에는 `python -m txt2epub` 로 실행한다."""
from txt2epub.__main__ import main

raise SystemExit(main())
