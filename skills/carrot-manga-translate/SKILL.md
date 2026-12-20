---
name: carrot-manga-translate
description: >-
  당근(Carrot) MCP를 통해 만화 챕터의 초벌 번역을 처음부터 끝까지 수행할 때 사용한다.
  매 화마다 독립된 새 컨텍스트의 챕터 전담 서브에이전트(Neon)를 띄워 이전 화 컨텍스트 누적을 원천 차단하고,
  그 안에서 데이터 수집·OCR 실행과 배치 저장·폴링은 경량 모델(Gemini Hydrogen) 서브에이전트에 위임한다.
  사용자가 "당근 번역해줘", "만화 번역", "초벌 번역", "OCR 후 번역", "젬마 대신 번역" 등을 요청할 때 활성화한다.
---

# Carrot Manga Translation (화별 격리 Neon 워커 + Hydrogen 수집/저장)

당근(`carrot`) MCP에 올라간 만화 챕터를 로컬 1차 번역(Gemma 등) 없이 **안티그래비티가 직접 번역**하고, 등장인물·용어집(`work_context`)과 작품/챕터 제목까지 한 번에 정리하는 워크플로우다.

- **메인 채팅 (리모컨)**: 사용자 지시 접수, 대상 확인, 화별 워커 호출 및 최종 요약 보고만 담당 (대사 원문·크롭 이미지가 메인 채팅에 쌓이지 않음).
- **챕터 전담 워커 (`carrot-translate-worker` — `Gemini Neon (Medium)` 또는 `inherit`)**: 화마다 **새 컨텍스트로 1회성 호출**되어 번역·용어집·제목 설계를 전담.
- **하위 MCP 에이전트 (`carrot-fetcher` / `carrot-applier` — `Gemini Hydrogen (Low)`)**: OCR 워크플로우 실행, MCP 데이터 수집, 배치 저장·폴링 전담.

---

## 0단계: 메인 채팅 사전 확인 및 워커 실행 (메인)

1. 대상 작품/챕터나 번역 방향이 불명확하면 워커를 띄우기 전에 `ask_question`으로 짧게 확인한다.
   - 대상 챕터 / 페이지 범위
   - 기존 번역문이 있는 블록 처리 (빈 블록만 번역 vs 전체 덮어쓰기)
   - 번역 톤 (원문 개그·캐릭터성 극대화 vs 담백한 구어체)
2. `define_subagent`로 `carrot-translate-worker`를 정의한다 (이미 존재하면 그대로 사용).
   - `EnableMCPTools: true`
   - `EnableSubagentTools: true` (하위 `Hydrogen` 서브에이전트 호출용)
   - `EnableWriteTools: false`
3. **화별 새 컨텍스트 격리 규칙 (핵심)**:
   - 번역할 챕터마다 기존 워커에 `send_message`로 이어 붙이지 말고, **반드시 `invoke_subagent`로 새 워커를 띄운다.** (이렇게 해야 이전 화의 대사·이미지 컨텍스트가 0인 상태에서 시작한다.)
   - `Model`: 메인 채팅이 Neon이면 `"inherit"`, 메인이 경량 모델이면 `"Gemini Neon (Medium)"` (복잡한 화는 `"Gemini Neon (High)"`).
   - 여러 화를 한꺼번에 요청받은 경우, 당근 MCP 충돌(`editor_busy`, `revision_conflict`)을 막기 위해 **반드시 1화 완료 후 다음 화 워커를 순차 실행**한다.
4. 워커에게 아래 **1~3단계 절차**와 대상 작품/챕터·사용자 지시사항을 전달하고 완료를 기다린다.
5. 워커로부터 **3~5줄 핵심 요약**만 돌려받아 사용자에게 최종 보고한다.

---

## 1단계 (워커 내부): 로컬 OCR 실행 및 데이터 수집 (`carrot-fetcher` — Hydrogen)

워커(`Neon`)가 수십 페이지의 원본 JSON과 폴링 턴을 소비하지 않도록 **Hydrogen 서브에이전트**에 전담시킨다.

1. `define_subagent`로 `carrot-fetcher`를 정의한다 (`EnableMCPTools: true`, `EnableWriteTools: false`).
2. `invoke_subagent`로 **`Model: "Gemini Hydrogen (Low)"`**를 지정해 호출한다.
3. `carrot-fetcher` 지시 사항:
   - 당근 MCP(`ServerName: "carrot"`) 규칙 준수: **독립 읽기 호출은 동시에 최대 4개 이하**로 유지.
   - `carrot_list_works` → `carrot_list_chapters` → `carrot_get_chapter`로 대상 챕터와 페이지 목록(`pageId`, `revision`, `blockCount`, `status`) 조회.
   - **OCR 미완료 페이지 처리**: 아직 OCR 블록이 없는 페이지(`blockCount === 0` 및 `status === "idle"`)가 있으면, **반드시 최대 50페이지 단위(50페이지 이하는 1번, 초과는 50페이지씩 묶음 — 절대 10페이지씩 잘게 쪼개지 말 것, 모델 로딩 오버헤드 방지)**로 당근 로컬 OCR 워크플로우를 실행한다.
     1. `carrot_prepare_workflow`: `stages: [{ kind: "ocr", allowAssetDownloads: true }]`, `maxPageAttempts`: 대상 페이지 수 × 2 (최소 10, 최대 500), `maxTranslationRequests: 0`, 새 UUID `requestId`.
     2. `carrot_run_workflow` (`id`, `version`, `retryFailed: false`, 새 UUID `requestId`).
     3. `carrot_get_workflow` 폴링으로 완료까지 대기 후 `carrot_get_chapter` 재조회해 최신 `revision` 확보.
   - `carrot_get_work_context`로 현재 `characters`, `glossary`, `rules`, `contextRevision` 조회.
   - 블록이 1개 이상인 모든 페이지를 `carrot_get_page_blocks`로 조회(0블록 페이지 제외).
   - **불필요한 스타일·좌표 메타데이터를 모두 제거**하고 아래 **압축 결과**만 반환:
     - OCR 워크플로우 실행 여부 및 처리 페이지 수
     - `workId`, 현재 작품 `workTitle`, 전체 챕터 목록(`chapterId`, `title`)
     - 대상 `chapterId`, 현재 챕터 `title`, `contextRevision`, 기존 `characters`, `glossary`, `rules`
     - 페이지별: `페이지명 | pageId | revision`
     - 블록별: `blockId | sourceText | translatedText` (비어있으면 `(empty)`)
     - **OCR 오인식 의심 목록**: 깨진 일본어, 비정상 기호, 문맥 불일치 의심 블록만 `pageId`, `blockId`, 원본 픽셀 크롭 좌표(`x, y, w, h`, `bbox` normalized_1000을 `width`/`height`로 환산 후 여백 추가) 표로 정리.

---

## 2단계 (워커 내부): OCR 확인 & 일괄 번역 + 용어집·제목 설계 (`Neon`)

1. **OCR 의심 구간 확인**: `carrot-fetcher`가 플래그한 블록 중 **문맥상 진짜 오인식·누락·효과음 확인이 꼭 필요한 핵심 블록(최대 4곳)만 엄선**해 `carrot_get_page_crop` (`rect: { x, y, w, h }`)으로 확인한다.
   - **토큰 절감 규칙**: 크롭 호출을 여러 턴에 쪼개지 말고 **반드시 1턴에 병렬(최대 4개 동시 호출)로 한꺼번에** 확인한 뒤 바로 번역안을 작성한다(추가 크롭 턴 반복 금지).
2. **효과음 참고**: 필요 시 사용자 로컬 효과음 사전(`glossary/sfx-glossary.json`)을 참고한다.
3. 챕터 전체 스토리를 파악한 뒤 한 번에 아래 3가지를 설계한다.
   - **① 전체 블록 번역안**:
     - 기본적으로 `(empty)` 블록 및 기존 로컬 번역 거부 문구(`번역 제공 불가`/`번역 제외`/`번역 생략`)를 모두 번역하고, 기존 번역문이 있는 앞부분도 어색한 오역·말투 불일치가 있으면 함께 다듬는다.
     - 대사, 나레이션, 표지/간판/라벨, 효과음까지 빠짐없이 번역한다.
     - 캐릭터별 말투와 호칭 일관성 유지, 직역투 배제, 말풍선 오버플로 방지를 위한 간결한 구어체 유지.
   - **② 등장인물·용어집(`work_context`) 등록/갱신안**:
     - 처음 번역하는 작품이거나 새 인물·고유명사·반복 호칭이 등장하면 `carrot_preview_context_edit` 형식에 맞춰 추가/수정안을 작성한다 (`character`의 `customSpeechStyle`, `glossary`의 `source`/`target`/`category`).
     - 기존 항목과 중복되지 않게 기존 `entryId`를 확인하고 필요한 분만 작성한다.
   - **③ 작품(만화) 이름 & 각 화(챕터) 제목 정리안**:
     - **각 화(챕터) 제목**: 외국어·파일명 원문이거나 어색하면 자연스러운 한국어 제목으로 번역.
     - **작품(만화) 이름**: `group:...`, `artist:...`, 외국어 원문 등이면 **`[작가명] 만화이름`** 형식으로 정리.
       - **작가명**: 영문(로마자) 표기 (`group:`/`artist:` 제거, 일본어 작가명은 로마자 음역).
       - **단편(챕터 1개)**: `[작가명] 챕터제목`
       - **장편/시리즈(챕터 2개 이상)**: `[작가명] 작품 전체에 어울리는 시리즈명`
     - 이미 깔끔하게 정리되어 있으면 변경하지 않는다.

---

## 3단계 (워커 내부): 컨텍스트 저장 → 번역 배치 적용 → 제목 변경 (`carrot-applier` — Hydrogen)

1. `define_subagent`로 `carrot-applier`를 정의한다 (`EnableMCPTools: true`, `EnableWriteTools: false`).
2. 컨텍스트 변경안, 번역안(**최대 25페이지 단위 청크**), 제목 변경안을 `invoke_subagent` (`Model: "Gemini Hydrogen (Low)"`)에 전달한다.
3. `carrot-applier` 지시 사항 (**순서 준수**):
   - **3-1. `work_context` 먼저 적용** (변경안이 있는 경우):
     - `carrot_preview_context_edit` → `carrot_apply_context_proposal` (`proposalId`, `selectedChangeIds`, 새 UUID `requestId`)로 저장하고 **최신 `contextRevision`** 확보.
   - **3-2. 번역 배치 적용** (최대 25페이지 청크 순차 실행):
     - 각 청크마다 `carrot_preview_translation_batch` (`allowEmpty: false`, **최신 `contextRevision`** 및 각 페이지 `revision` 포함) → `canApply: true`, `excludedChanges: 0` 확인 → 새 UUID `requestId`로 `carrot_apply_translation_batch` → `carrot_get_translation_batch` (`limit: 1, offset: 0`) 폴링으로 `completed`까지 대기.
   - **3-3. 작품/챕터 제목 변경** (변경안이 있는 경우, **순차 실행**):
     - `rename-work` (`preview → apply`) 완료 후 `rename-chapter` (`preview → apply`).
   - `carrot_render_page_preview` 오버플로 이미지 검증은 생략한다 (당근 앱의 자동 서식·말풍선 배치·자동 검수 단계에서 처리).
4. 워커는 메인 채팅으로 **아래 압축 요약만** 반환한다 (전체 대사 원문은 반환하지 않는다):
   - OCR 실행 페이지 수, 번역 저장 페이지/블록 수
   - OCR 크롭 교정·말투 핵심 포인트 2~3개
   - 등록/갱신된 캐릭터·용어집 및 작품/챕터 제목 변경 내역

---

## 4단계 (메인 채팅): 최종 보고 및 당근 UI 마무리 안내

- 워커가 반환한 요약을 사용자에게 간결하게 전달한다.
- 당근 **실행 순서**에서 `1. 블록 검출`, `2. 원문 읽기·OCR`, `4. 번역`은 체크 해제하고 **`6. 자동 서식` · `8. 원문 제거` · `9. 말풍선·줄 배치` · `10. 자동 검수`**만 실행하면 마무리됨을 안내한다.
