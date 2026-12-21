# Changelog

초기 스킬 설계부터 실제 작업·토큰 사용량 감사(audit)를 거치며 단계적으로 최적화한 전체 변경 이력입니다.

---

## v1.7 — 당근 MCP 스키마·원본 소스 대조 감사 기반 버그 수정 및 배치 최적화
- **`extract_sfx.py` 당근 원본(`soundEffectReview.ts`) 로직 1:1 정합화**:
  - SFX 창에서 제외한 `dismissedRegionIds` 필터링 추가 및 사용자가 수정한 `regionOverrides[].bbox` 좌표 반영.
  - 사용자 수정/수동 추가(`regionOverrides`, `manualRegions`) 영역이 기존 대사 박스와 겹쳐도 누락되지 않도록 보존하고, `materialize`에 필요한 `allowOverlap` 플래그를 자동 계산해 출력 (`--works-dir` CLI 옵션 추가).
- **`carrot-manga-sfx` MCP 호출 절반 축소 및 스키마 오류 수정**:
  - 대기(`pending`) 상태 효과음 후보에 불필요했던 `review: include` 단계를 제거하고 곧바로 `materialize`를 실행하도록 단순화.
  - `carrot_get_sound_effects`에서 `reviewRevision` 확보, `materialize` 후 갱신된 최신 `revision` 전달, `carrot_apply_image_edit` 완료 폴링 도구를 `carrot_get_image_edit`로 교정.
- **전체 스킬 배치·조회 턴 절감**:
  - `carrot-manga-translate`, `carrot-manga-polish`의 번역 배치 청크 크기를 `25페이지` → **`50페이지 (최대 1,000블록)`**로 상향(배치 턴 수 50% 절감).
  - 3개 스킬 모두 `carrot_get_chapter`에 `limit: 100` 명시, `carrot-manga-polish`에 공용 효과음 사전 경로 표기 통일.

## v1.6 — `Gemini Helium` 전면 전환, 단일 워커 단순화 & `carrot-manga-sfx` 신설
- **`Gemini Helium` 전면 전환 & `Hydrogen` 제거**:
  - `carrot-manga-translate` 및 `carrot-manga-polish`의 기본 워커를 **`Gemini Helium (Medium)` 단일 워커**로 통일해 쿼터 소모를 크게 절감하고, 중복 MCP 스키마 로딩을 유발하던 100p+ Applier 분기를 제거해 구조를 단순화.
- **`carrot-manga-sfx` 효과음 전용 스킬 및 `extract_sfx.py` 신설**:
  - 자동 `FX*` 후보 + 수동 `manualRegions`를 0토큰으로 추출(기존 대사 블록 중복 자동 제외).
  - `carrot_run_selection_ocr`로 느린 로컬 번역 LLM 없이 순수 로컬 OCR만 효과음 20페이지/100개씩 일괄 실행(이미지 토큰 0), OCR 실패 칸만 1턴 크롭 보완.
  - 개수 무관 일관된 단일 루트: 사용자 표 확인(1회) 후 `send_message`로 같은 `Helium (Low)` 워커에서 `materialize`(병렬) 및 `flux-klein` 원문 제거(순차) 완결.
  - `carrot_preview_image_edit(erase-blocks)`로 한 페이지 최대 100블록을 1호출로 일괄 제거(기존 LAMA 배경 100% 보존, 엔진 설정이 `flux-klein`이 아니면 1블록 폴백 없이 사용자에게 설정 변경 안내 후 재개), 효과음 51페이지 이상 초대형 화는 50페이지 단위 워커 분할로 $N^2$ 컨텍스트 폭증 방지.
- **경로 익명화 및 워크플로우 개선**:
  - 로컬 `extract_chapter.py`도 `Path.home()` 기반으로 통일.
  - 권장 작업 동선을 **말풍선 LAMA(`2+8` 선행) / 효과음 FLUX(`carrot-manga-sfx` 후행)** 분리 구조로 정리.

## v1.5 — 출력 포맷 초압축 & 크롭 0~4곳 최적화
- **`extract_chapter.py` 출력 다이어트**:
  - 초벌 번역 시 매 블록 반복되던 `| TR: (empty)`, `SRC:`, `rect()`, 백틱을 제거하고 `blockId | x,y,w,h | src [=> tr]` 포맷으로 압축 (정보 손실 0%, 워커 입력 문자 수 약 15~20% 절감).
- **크롭 이미지 규칙 정교화**:
  - 기존 `"최대 4곳"`에서 `"깨진 글자·루비 뭉개짐·문맥 불일치 등 진짜 이상한 블록만 0~4곳 (OCR이 자연스러우면 0장 생략)"`으로 명시해 불필요한 이미지 토큰 소모 방지.
- **불필요한 리마인더 텍스트 제거**: 품질 가드레일은 모두 유지하면서 중복 안내 문구 정리.

## v1.4 — 공용 효과음 사전(50개) & 사후 검수 반영 플로우 추가
- **`glossary/sfx-glossary.json` 추가**: 히라가나/카타카나 변형(`aliases`)이 포함된 범용 만화 효과음 50개 정리.
- **신규 효과음 검수 루프 도입**:
  - 워커가 최종 요약에 해당 화에서 번역한 효과음 목록(`원문 → 번역`)을 포함.
  - 메인 채팅이 로컬 파이썬(0토큰)으로 기존 사전과 대조해 신규 후보만 표로 제안하고, 사용자 승인 후에만 사전에 반영.

## v1.3 — `Hydrogen Applier` 위임 기준을 100페이지 이상(배치 4회+)으로 상향
- **원인**: MCP 도구 스키마가 약 170개인 환경에서 소·중형 화(20~80p)에 저장용 서브에이전트를 따로 띄우면 콜드 스타트 입력 토큰이 오히려 적자 발생.
- **개선**: 99페이지 이하(배치 1~3회)는 단일 Neon 워커가 직접 저장·종료하고, 100페이지 이상(배치 4회+) 초대형 화만 `Hydrogen (Low)` Applier에 위임하도록 조정.

## v1.2 — 로컬 0토큰 추출기(`extract_chapter.py`) 도입 & `Hydrogen Fetcher` 제거
- **`extract_chapter.py` 신규 작성**:
  - Carrot 라이브러리의 `work.json`, `style-guide.json`, `chapter.json`을 로컬에서 직접 읽어 `--list`(전체 현황) 및 `--chapter`(상세 대사·용어집·원본 픽셀 크롭 좌표) 추출.
  - 기존 `Hydrogen Fetcher` 서브에이전트와 수십 회의 `carrot_get_page_blocks` MCP 호출을 완전히 대체(**0토큰**).

## v1.1 — 실측 토큰 감사 기반 대규모 경량화
- **실측 문제 발견**: 19페이지 2개 화 교정에 멀티턴 순차 크롭 + 3단 서브에이전트 + 프리뷰 렌더링이 겹치며 과도한 토큰 소모 확인.
- **개선**:
  - 검수(`carrot-manga-polish`) 기본 워커 모델을 `Gemini Neon (Medium)` → **`Gemini Neon (Low)`**로 전환.
  - 크롭 이미지 확인을 여러 턴에 쪼개지 않고 **단일 턴 병렬 호출**로 강제.
  - `carrot_render_page_preview` 기반 오버플로 이미지 검증 제거(당근 앱의 자동 서식·자동 검수로 대체).

## v1.0 — 화별 새 컨텍스트 격리 & 대용량 OCR 배치 규칙
- **화별 독립 워커 아키텍처 도입**:
  - 메인 채팅은 리모컨 역할만 하고, 매 화마다 새 컨텍스트의 워커(`carrot-polish-worker` / `carrot-translate-worker`)를 호출해 완료 즉시 `kill`.
  - 같은 시리즈는 순차 실행(용어집·말투 연속성 보장), 서로 다른 작품은 최대 2개 병렬 허용.
- **OCR 배치 크기 최적화**: 모델 재로딩 오버헤드를 막기 위해 10페이지 이하 소규모 분할 OCR 금지, 최대 50페이지 일괄 실행 규칙 추가.

## v0.2 — `carrot-manga-translate` 초벌 번역 스킬 추가
- 로컬 LLM 대신 Antigravity가 OCR 직후부터 **전체 초벌 번역 + 등장인물/용어집(`work_context`) 자동 등록 + 작품/챕터 제목 정리**까지 일괄 처리하는 스킬 신설.

## v0.1 — `carrot-manga-polish` 초기 버전 작성
- 당근 MCP 연동 기반 만화 대사 교정 스킬 최초 설계 (`Hydrogen` 수집/적용 + `Neon` 교정 분리 구조).
- 작품명(`[EnglishAuthor] KoreanTitle`) 및 챕터명 한국어 번역/정리 규칙 추가.
