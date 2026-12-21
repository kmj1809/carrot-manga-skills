# Carrot Manga Skills (Antigravity + CarrotMangaTranslator MCP)

[CarrotMangaTranslator](https://github.com/ucx0204/CarrotMangaTranslator) MCP와 Google Antigravity를 연동해 **최소 토큰·고품질**로 만화 초벌 번역, 대사 검수/교정, 효과음(SFX) 번역 및 FLUX 원문 제거를 수행하는 스킬 모음입니다.

## 구성 파일

```text
carrot-manga-skills/
├── skills/
│   ├── carrot-manga-polish/
│   │   ├── SKILL.md            # 만화 번역 검수·말투 교정 스킬 (Helium Medium 단일 워커)
│   │   └── extract_chapter.py  # 로컬 0토큰 chapter.json 추출기 (픽셀 크롭 좌표 포함)
│   ├── carrot-manga-translate/
│   │   └── SKILL.md            # 만화 초벌 번역·용어집·제목 정리 스킬 (Helium Medium 단일 워커)
│   └── carrot-manga-sfx/
│       ├── SKILL.md            # 효과음(SFX) 전용 번역 + FLUX 개별 원문 제거 스킬 (Helium Low 단일 워커)
│       └── extract_sfx.py      # 로컬 0토큰 효과음 후보 추출기 & OCR 실패 보완 시트 생성기
├── glossary/
│   └── sfx-glossary.json       # 공용 만화 효과음 사전 (50개 항목, 히라가나/카타카나 변형 포함)
├── CHANGELOG.md                # 초기 설계부터 최적화까지 전체 변경 이력
└── README.md
```

## 핵심 아키텍처 (토큰 최적화 구조)

1. **로컬 0토큰 데이터 추출 (`extract_chapter.py`, `extract_sfx.py`)**
   - Carrot의 `work.json`, `style-guide.json`, `chapter.json`을 로컬 디스크에서 직접 읽어 **MCP 호출 0회 · 0토큰**으로 챕터 원문/번역/용어집, 픽셀 크롭 좌표, 효과음 후보 좌표를 추출합니다.
2. **화별 독립 단일 `Gemini Helium (Medium)` 워커**
   - 매 화마다 새 서브에이전트 워커(`Helium Medium`)를 1회성으로 호출해 컨텍스트 누적과 말투 오염을 방지하고, 별도 Applier 서브에이전트 없이 단일 워커로 저장까지 완결한 뒤 즉시 정리(`kill`)합니다.
3. **1턴 병렬 크롭 확인 (`0~4곳`)**
   - 루비 뭉개짐·깨진 글자·문맥 불일치 등 진짜 의심되는 블록만 **0~4곳** 엄선해 **1턴에 병렬**로 크롭 확인합니다. (OCR이 깔끔하면 0장 생략)
4. **효과음(SFX) 전용 0이미지토큰 OCR + `FLUX` 개별 제거 (`carrot-manga-sfx`)**
   - `carrot_run_selection_ocr`로 로컬 번역 LLM 없이 순수 로컬 OCR만 효과음 20페이지/100개씩 일괄 실행하고, OCR 실패 칸만 1턴 크롭으로 보완합니다.
   - 개수에 따른 분기 없이 항상 동일한 루트로 동작합니다: 사용자 표 확인(1회, 당근 원문 제거 설정 `FLUX Klein` 확인) 후 `send_message`로 같은 `Helium (Low)` 워커에서 `materialize` 및 `carrot_preview_image_edit(erase-blocks)` 페이지 일괄 원문 제거(최대 100블록/1호출)까지 완결합니다. 엔진 설정 불일치 시 1블록 폴백 대신 사용자에게 설정 변경을 안내합니다. (효과음 51페이지 이상 초대형 화만 50페이지 단위 워커 분할)
5. **효과음 사전 검수 루프**
   - 번역한 효과음 목록을 `glossary/sfx-glossary.json`과 로컬 파이썬(0토큰)으로 대조해 신규 후보만 제안하고, 사용자 승인 후 사전에 반영합니다.

## 권장 작업 동선 (CarrotMangaTranslator + Antigravity)

```text
[1단계] 당근 앱: 1. 블록 검출 → 누락 대사 박스 추가 / 오인식 삭제
   ↓
[2단계] 당근 앱: 2. 원문 읽기(OCR) + 8. 원문 제거(LAMA) 한 방에 실행 (말풍선 초고속 처리)
   ↓
[3단계] Antigravity: `carrot-manga-translate` 실행 (대사 초벌 번역 + 용어집·제목 정리)
   ↓
[4단계] 당근 앱: 6. 자동 서식 + 9. 말풍선·줄 배치 + 10. 자동 검수 실행
   ↓
[5단계] 당근 앱 SFX 창에서 효과음 후보 정리 → Antigravity `carrot-manga-sfx` 실행 (표 확인 → 반영 + FLUX 개별 원문 제거)
   ↓
[6단계] 최종 육안 검수 (말풍선 줄바꿈·효과음 배치 보정 후 출력)
```

## 설치 방법

1. `skills/carrot-manga-polish`, `skills/carrot-manga-translate`, `skills/carrot-manga-sfx` 폴더를 Antigravity 글로벌 스킬 경로(`%USERPROFILE%\.gemini\config\skills\`)로 복사합니다.
2. `extract_chapter.py`와 `extract_sfx.py`는 기본적으로 `%LOCALAPPDATA%\Programs\carrot-manga-translator\data\library\works` 경로를 참조합니다. 경로가 다르면 환경변수 `CARROT_WORKS_DIR`로 지정할 수 있습니다.
3. Antigravity에 Carrot MCP 서버(`carrot`)를 연결한 뒤, 채팅에서 `"만화 번역해줘"`, `"당근 번역 교정해줘"`, `"효과음 번역해줘"`로 실행합니다.
