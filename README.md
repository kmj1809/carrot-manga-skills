# Carrot Manga Skills (Antigravity + CarrotMangaTranslator MCP)

[CarrotMangaTranslator](https://github.com/ucx0204/CarrotMangaTranslator) MCP와 Google Antigravity를 연동해 **최소 토큰·고품질**로 만화 초벌 번역 및 대사 검수/교정을 수행하는 스킬 모음입니다.

## 구성 파일

```text
carrot-manga-skills/
├── skills/
│   ├── carrot-manga-polish/
│   │   ├── SKILL.md            # 만화 번역 검수·말투 교정 스킬 (Neon Low 단일 워커)
│   │   └── extract_chapter.py  # 로컬 0토큰 chapter.json 추출기 (픽셀 크롭 좌표 포함)
│   └── carrot-manga-translate/
│       └── SKILL.md            # 만화 초벌 번역·용어집·제목 정리 스킬 (Neon Medium 단일 워커)
├── glossary/
│   └── sfx-glossary.json       # 공용 만화 효과음 사전 (50개 항목, 히라가나/카타카나 변형 포함)
├── CHANGELOG.md                # 초기 설계부터 최적화까지 전체 변경 이력
└── README.md
```

## 핵심 아키텍처 (토큰 최적화 구조)

1. **로컬 0토큰 데이터 추출 (`extract_chapter.py`)**
   - Carrot의 `work.json`, `style-guide.json`, `chapter.json`을 로컬 디스크에서 직접 읽어 **MCP 호출 0회 · 0토큰**으로 챕터 원문/번역/용어집 및 원본 픽셀 크롭 좌표(`x,y,w,h`)를 초압축 포맷(`blockId | x,y,w,h | src [=> tr]`)으로 추출합니다.
2. **화별 독립 새 컨텍스트 워커**
   - 매 화마다 새 서브에이전트 워커(`Neon Low` 검수 / `Neon Medium` 초벌 번역)를 1회성으로 호출해 컨텍스트 누적과 말투 오염을 방지하고, 완료 즉시 정리(`kill`)합니다.
3. **1턴 병렬 크롭 확인 (`0~4곳`)**
   - 루비 뭉개짐·깨진 글자·문맥 불일치 등 진짜 의심되는 블록만 **0~4곳** 엄선해 **1턴에 병렬**로 크롭 확인합니다. (OCR이 깔끔하면 0장 생략)
4. **조건부 배치 저장 위임 (`100페이지 기준`)**
   - **99페이지 이하 (배치 1~3회)**: 서브에이전트 콜드 스타트 비용을 없애기 위해 단일 Neon 워커가 직접 저장하고 종료합니다.
   - **100페이지 이상 (배치 4회 이상)**: 저장·폴링 반복 작업만 경량 `Hydrogen (Low)` Applier에 위임합니다.
5. **효과음 사전 검수 루프**
   - 워커가 번역한 효과음 목록을 메인 채팅에서 `glossary/sfx-glossary.json`과 로컬 파이썬(0토큰)으로 대조해 신규 후보만 제안하고, 사용자 승인 후 사전에 반영합니다.

## 권장 작업 동선 (CarrotMangaTranslator + Antigravity)

```text
[1단계] 당근 앱: 1. 블록 검출 → 누락 박스 추가 / 오인식 삭제 / 그림 침범 박스 축소
   ↓
[2단계] 당근 앱: 2. 원문 읽기·OCR → Antigravity에서 `carrot-manga-translate` 실행
   ↓
[3단계] 당근 앱: 6. 자동 서식 + 8. 원문 제거 + 9. 말풍선·줄 배치 + 10. 자동 검수 한 방에 실행
   ↓
[4단계] 최종 육안 검수 (원문 제거 잔상 + 식자 넘침·크기 확인)
```

## 설치 방법

1. `skills/carrot-manga-polish`와 `skills/carrot-manga-translate` 폴더를 Antigravity 글로벌 스킬 경로(`%USERPROFILE%\.gemini\config\skills\`)로 복사합니다.
2. `extract_chapter.py`는 기본적으로 `%LOCALAPPDATA%\Programs\carrot-manga-translator\data\library\works` 경로를 참조합니다. 경로가 다르면 환경변수 `CARROT_WORKS_DIR` 또는 `--works-dir` 인자로 지정할 수 있습니다.
3. Antigravity에 Carrot MCP 서버(`carrot`)를 연결한 뒤, 채팅에서 `"만화 번역해줘"` 또는 `"당근 번역 교정해줘"`로 실행합니다.
