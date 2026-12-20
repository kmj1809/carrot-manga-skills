---
name: carrot-manga-translate
description: >-
  당근(Carrot) MCP를 통해 만화 챕터의 초벌 번역을 처음부터 끝까지 수행할 때 사용한다.
  OCR이 안 된 페이지는 당근 로컬 OCR 워크플로우로 먼저 실행하고, 데이터 수집과 배치 저장·폴링은
  경량 모델(Gemini Hydrogen) 서브에이전트에 위임하며, 메인 모델(Gemini Neon)은 챕터 전체 문맥을 보고
  일괄 번역·등장인물/용어집(work_context) 자동 등록·작품/챕터 제목 정리에 집중한다.
  사용자가 "당근 번역해줘", "만화 번역", "초벌 번역", "OCR 후 번역", "젬마 대신 번역" 등을 요청할 때 활성화한다.
---

# Carrot Manga Translation (로컬 OCR + Hydrogen 수집/저장 + Neon 일괄 번역)

당근(`carrot`) MCP에 올라간 만화 챕터를 로컬 1차 번역(Gemma 등) 없이 **안티그래비티가 직접 번역**하고, 등장인물·용어집(`work_context`)과 작품/챕터 제목까지 한 번에 정리하는 워크플로우다.

- **권장 메인 모델**: `Gemini 4 Neon (Medium)` (대사가 많거나 복잡한 화는 `High`)
- **서브에이전트 모델**: `Gemini Hydrogen (Low)` (OCR 워크플로우 실행, MCP 데이터 수집, 배치 저장·폴링 전담)

---

## 사전 확인

1. 당근 MCP(`ServerName: "carrot"`) 연결 상태를 확인하고, 인증 만료(`oauth2: "invalid_target"` 등)가 발생하면 사용자에게 MCP 재연결을 안내한 뒤 중단한다.
2. 작품에 챕터가 여러 개이거나 번역 범위·방향이 불명확하면, 시작 전 `ask_question`으로 다음을 짧게 확인한다.
   - 대상 챕터 / 페이지 범위
   - 이미 번역문이 들어있는 블록이 있을 때: 빈 블록만 번역할지, 전체를 새로 번역해 덮어쓸지
   - 번역 톤 (원문 개그·캐릭터성 극대화 vs 자연스럽고 담백한 구어체 등)

---

## 1단계: 로컬 OCR 실행(필요 시) 및 데이터 수집 (`carrot-fetcher` — Hydrogen)

메인 모델이 수십 페이지의 원본 JSON과 폴링 턴을 소비하지 않도록 **Hydrogen 서브에이전트**에 전담시킨다.

1. `define_subagent`로 `carrot-fetcher`를 정의한다 (`EnableMCPTools: true`, `EnableWriteTools: false`).
2. `invoke_subagent`로 **`Model: "Gemini Hydrogen (Low)"`**를 지정해 호출한다.
3. 서브에이전트 지시 사항:
   - 당근 MCP 규칙 준수: **독립 읽기 호출은 동시에 최대 4개 이하**로 유지.
   - `carrot_list_works` → `carrot_list_chapters` → `carrot_get_chapter`로 대상 챕터와 페이지 목록(`pageId`, `revision`, `blockCount`, `status`) 조회.
   - **OCR 미완료 페이지 처리**: `blockCount === 0`이거나 `status === "idle"`인 페이지(표지·속표지 포함)가 있으면, **최대 50페이지 단위**로 아래 순서대로 당근 로컬 OCR을 실행한다.
     1. `carrot_prepare_workflow`:
        - `stages: [{ kind: "ocr", allowAssetDownloads: true }]`
        - `chapters: [{ chapterId, pages: [{ pageId, revision }, ...] }]`
        - `maxPageAttempts`: 대상 페이지 수 × 2 (최소 10, 최대 500)
        - `maxTranslationRequests: 0`
        - 새 UUID `requestId`
     2. `carrot_run_workflow` (`id`, `version`, `retryFailed: false`, 새 UUID `requestId`).
     3. `carrot_get_workflow` 폴링으로 완료(`completed` 등 종료 상태)까지 대기.
     4. 완료 후 `carrot_get_chapter`를 다시 호출해 최신 페이지 `revision`을 확보.
   - `carrot_get_work_context`로 현재 `characters`, `glossary`, `rules`, `contextRevision` 조회.
   - 블록이 1개 이상인 모든 페이지를 `carrot_get_page_blocks`로 조회(0블록 페이지 제외).
   - **불필요한 스타일·좌표 메타데이터를 모두 제거**하고 아래 형식의 **압축 결과**만 반환:
     - OCR 워크플로우 실행 여부 및 처리된 페이지 수
     - `workId`, 현재 작품 `workTitle`, 해당 작품의 전체 챕터 목록(`chapterId`, `title`)
     - 대상 `chapterId`, 현재 챕터 `title`, `contextRevision`, 기존 `characters`, `glossary`, `rules`
     - 페이지별: `페이지명 | pageId | revision`
     - 블록별: `blockId | sourceText | translatedText` (번역문이 비어있으면 `(empty)`)
     - **OCR 오인식 의심 목록**: 깨진 일본어, 비정상 기호, 누락·오인식 의심 블록에 대해서만 `pageId`, `blockId`, 원본 픽셀 크롭 좌표(`x, y, w, h`, `bbox`의 normalized_1000을 `width`/`height`로 환산 후 약간의 여백 추가)를 별도 표로 정리.

---

## 2단계: OCR 확인 & 일괄 번역 + 용어집·제목 설계 (메인 Neon)

1. **OCR 의심 구간 확인**: `carrot-fetcher`가 플래그한 블록(및 읽다 발견한 의심 블록)에 대해서만 `carrot_get_page_crop`으로 **해당 말풍선만 작게 크롭**해 원문을 확인한다. (전체 페이지 이미지를 대량 로드하지 않는다.)
2. **효과음 참고**: 필요 시 사용자 로컬 효과음 사전(`glossary/sfx-glossary.json`)을 참고해 효과음 표기 일관성을 맞춘다.
3. 챕터 전체 스토리를 파악한 뒤, 한 번의 패스로 아래 3가지를 설계한다.
   - **① 전체 블록 번역안**:
     - 기본적으로 `(empty)` 블록을 모두 번역한다(사용자가 전체 재번역을 요청한 경우 기존 번역문 포함).
     - 대사, 나레이션, 표지/간판/라벨, 효과음까지 빠짐없이 번역한다.
     - 캐릭터별 말투(까칠한 반말, 능글 반말, 존댓말, 억지 존댓말 개그 등)와 호칭을 일관되게 유지한다.
     - 직역투를 피하고 자연스러운 한국어 구어체를 사용하되, 말풍선 오버플로가 나지 않도록 간결한 분량을 유지한다.
   - **② 등장인물·용어집(`work_context`) 등록/갱신안**:
     - 처음 번역하는 작품이거나 새 인물·고유명사·반복 호칭이 등장하면 `carrot_preview_context_edit` 형식에 맞춰 추가/수정안을 작성한다.
     - `entity: "character"`: `displayName`, `sourceNames`, `targetName`, `aliases`, `speechStyle`, `customSpeechStyle`(구체적 말투·호칭 규칙), `note`.
     - `entity: "glossary"`: `source`, `target`, `category`(`character`/`alias`/`place`/`term`/`sfx`/`honorific`/`other`), `aliases`, `note`.
     - 기존 항목과 중복되지 않게 기존 `entryId`를 확인하고, 수정이 필요한 기존 항목만 `entryId`를 지정한다.
   - **③ 작품(만화) 이름 & 각 화(챕터) 제목 정리안**:
     - **각 화(챕터) 제목**: 일본어·영어·파일명 원문이거나 어색한 경우 자연스러운 한국어 제목으로 번역한다.
     - **작품(만화) 이름**: `group:...`, `artist:...`, 외국어 원문, 파일명 등이면 **`[작가명] 만화이름`** 형식으로 정리한다.
       - **작가명**: 영문(로마자) 표기 (`group:`/`artist:` 제거, 일본어 작가명은 로마자 음역. 예: `小桜クマネコ` → `[Kozakura Kumaneko]`).
       - **단편(챕터 1개)**: `[작가명] 챕터제목`
       - **장편/시리즈(챕터 2개 이상)**: `[작가명] 작품 전체에 어울리는 시리즈명`
     - 이미 깔끔하게 정리되어 있으면 변경하지 않는다.

---

## 3단계: 컨텍스트 저장 → 번역 배치 적용 → 제목 변경 (`carrot-applier` — Hydrogen)

저장·폴링 반복 턴을 메인 Neon이 소비하지 않도록 **Hydrogen 서브에이전트**에 위임한다.

1. `define_subagent`로 `carrot-applier`를 정의한다 (`EnableMCPTools: true`, `EnableWriteTools: false`).
2. 컨텍스트 변경안, 번역안(**최대 25페이지 단위 청크**), 제목 변경안을 `invoke_subagent` (`Model: "Gemini Hydrogen (Low)"`)에 전달한다.
3. 서브에이전트 지시 사항 (**실행 순서 준수**):
   - **3-1. `work_context` 먼저 적용** (변경안이 있는 경우):
     - `carrot_preview_context_edit` (`chapterId`, 현재 `contextRevision`, `changes`, 새 UUID `requestId`) 호출.
     - 결과를 확인한 뒤 `carrot_apply_context_proposal` (`proposalId`, `selectedChangeIds`, 새 UUID `requestId`)로 저장하고, 갱신된 **최신 `contextRevision`**을 확보한다. (컨텍스트를 먼저 저장해야 이후 번역 배치에서 `revision_conflict`가 발생하지 않는다.)
   - **3-2. 번역 배치 적용** (최대 25페이지 청크 순차 실행):
     - 각 청크마다 `carrot_preview_translation_batch` (`allowEmpty: false`, **최신 `contextRevision`** 및 각 페이지 `revision` 포함) 호출.
     - `canApply: true`와 `excludedChanges: 0` 확인 후, **새로운 UUID `requestId`**로 `carrot_apply_translation_batch` 호출.
     - `carrot_get_translation_batch`를 **`limit: 1, offset: 0`**으로 폴링해 `status: "completed"`까지 대기.
   - **3-3. 작품/챕터 제목 변경** (변경안이 있는 경우, **순차 실행**):
     - 작품 이름 변경: `carrot_preview_library_change` (`intent: { kind: "rename-work", workId, title }`) → 새 UUID `requestId`로 `carrot_apply_library_change`.
     - 챕터 제목 변경: `carrot_preview_library_change` (`intent: { kind: "rename-chapter", workId, chapterId, title }`) → 새 UUID `requestId`로 `carrot_apply_library_change`.
   - **3-4. 대표 페이지 레이아웃 확인**:
     - 대사가 많은 대표 페이지 2~3곳을 `carrot_render_page_preview` (`includeLayout: true`)로 확인해 `overflow: true` 여부만 보고.
   - 최종 결과(저장된 컨텍스트 항목 수, 청크별 `batchId`·페이지/블록 수, 작품/챕터 제목 변경 여부, 실패·충돌·오버플로 여부)만 간결히 반환.

---

## 4단계: 최종 보고 및 마무리 안내 (메인 Neon)

- 아래 항목을 간결하게 요약 보고한다.
  - 로컬 OCR 실행 페이지 수 (실행한 경우)
  - 번역 저장된 총 페이지 수 / 블록 수 및 오버플로 검증 결과
  - 새로 등록·갱신된 등장인물(말투 규칙) 및 용어집 요약
  - 작품 이름 및 챕터 제목 변경 내역 (변경한 경우)
- 마지막에 당근 UI 마무리 단계를 안내한다:
  - 당근 **실행 순서**에서 `1. 블록 검출`, `2. 원문 읽기·OCR`, `4. 번역`은 이미 완료되었으므로 체크 해제하고, **`6. 자동 서식` → `8. 원문 제거` → `9. 말풍선·줄 배치` → `10. 자동 검수`**만 실행하면 최종 식자가 마무리된다.
  - 여러 화를 연속 번역할 경우, 다음 화로 넘어가기 전에 새 대화를 열거나 `/compact`로 컨텍스트를 정리하도록 안내할 수 있다.
