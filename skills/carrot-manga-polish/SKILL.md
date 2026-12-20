---
name: carrot-manga-polish
description: >-
  당근(Carrot) MCP를 통해 만화 번역 대사의 캐릭터 말투, 오역, 직역, 오타를 일괄 교정할 때 사용한다.
  데이터 수집과 배치 적용·폴링은 경량 모델(Gemini Hydrogen) 서브에이전트에 위임하고,
  메인 모델(Gemini Neon)은 압축된 텍스트만 보고 번역·말투 교정에 집중해 토큰과 쿼터를 절약한다.
  사용자가 "당근 번역 교정", "말투 수정", "대사 다듬기", "만화 검수" 등을 요청할 때 활성화한다.
---

# Carrot Manga Translation Polish (Hydrogen 수집 + Neon 교정)

당근(`migrated-settings_carrot`) MCP에 저장된 만화 챕터의 대사를 **저비용·고품질**로 일괄 교정하는 워크플로우다.

- **권장 메인 모델**: `Gemini 4 Neon (Medium)` (복잡한 화는 `High`)
- **서브에이전트 모델**: `Gemini Hydrogen (Low)` (MCP 읽기·수집 및 배치 적용·폴링 전담)

---

## 사전 확인

1. 당근 MCP 호출 전 인증이 필요하면 `list_plugin_accounts`로 상태를 확인하고, 로그인이 필요할 때만 `<plugin-card catalog-id="migrated-settings"></plugin-card>`를 안내 후 중단한다.
2. 작품에 챕터가 여러 개이거나 교정 범위·말투 방향이 불명확하면, 수집 전 `ask_question`으로 다음을 짧게 확인한다.
   - 대상 챕터/페이지 범위
   - 말투 방향 (원문 개그·캐릭터성 살리기 vs 무난한 반말 통일 등)
   - 오역·직역·오타 동시 교정 및 당근 바로 저장 여부

---

## 1단계: 데이터 수집 (`carrot-fetcher` — Hydrogen)

메인 모델이 수십 페이지의 원본 JSON을 직접 읽지 않도록, **Hydrogen 서브에이전트**에 수집을 위임한다.

1. `define_subagent`로 `carrot-fetcher`를 정의한다.
   - `EnableMCPTools: true`
   - `EnableWriteTools: false`
2. `invoke_subagent`로 **`Model: "Gemini Hydrogen (Low)"`**를 지정해 호출한다.
3. 서브에이전트 지시 사항:
   - 당근 MCP 규칙 준수: **독립 읽기 호출은 동시에 최대 4개 이하**로 유지.
   - `carrot_list_works` → `carrot_list_chapters` → `carrot_get_chapter`로 대상 챕터와 페이지 목록 조회.
   - `carrot_get_work_context`로 `overview`, `characters`, `glossary`와 `contextRevision` 조회.
   - 블록이 1개 이상인 모든 페이지를 `carrot_get_page_blocks`로 조회(0블록 페이지 제외).
   - **불필요한 스타일·좌표 메타데이터를 모두 제거**하고 아래 형식의 **압축 결과**만 반환:
     - `workId`, 현재 작품 `workTitle`, 해당 작품의 전체 챕터 수 및 목록(`chapterId`, `title`)
     - 대상 `chapterId`, 현재 챕터 `title`, `contextRevision`, `characters`, `glossary`
     - 페이지별: `페이지명 | pageId | revision`
     - 블록별: `blockId | sourceText | translatedText`
     - **OCR 오인식 의심 목록**: 깨진 일본어, 문맥과 맞지 않는 단어, 누락 의심 블록에 대해서만 `pageId`, `blockId`, 원본 픽셀 크롭 좌표(`x, y, w, h`, `bbox`의 normalized_1000을 `width`/`height`로 환산 후 약간의 여백 추가)를 별도 표로 정리.

---

## 2단계: OCR 의심 구간 확인 & 교정안 작성 (메인 Neon)

1. `carrot-fetcher`가 플래그한 OCR 의심 블록(및 메인이 읽다 발견한 의심 블록)에 대해서만 `carrot_get_page_crop`으로 **해당 말풍선만 작게 크롭**해 원본 텍스트를 확인한다. (전체 페이지 이미지를 불필요하게 대량 로드하지 않는다.)
2. `characters`와 `glossary`를 기준으로 전체 챕터의 교정안을 작성한다.
   - **작품(만화) 이름 & 각 화(챕터) 제목 번역·교정**:
     - **각 화(챕터) 제목**: 현재 챕터 `title`이 일본어·영어·파일명 원문 그대로이거나 번역투가 어색하면, 용어집 및 표지/본문 톤에 맞춰 자연스러운 한국어 제목으로 교정한다. (이미 자연스러운 한국어 제목이면 유지)
     - **작품(만화) 이름**: 현재 `workTitle`이 `group:...`, `artist:...`, 외국어 원문, 파일명 등이거나 형식이 정리되지 않은 경우 **`[작가명] 만화이름`** 형식으로 정리한다.
       - **작가명 표기**: 영문(로마자) 표기를 사용한다 (`group:` / `artist:` 접두사 제거, 일본어 작가명인 경우 로마자 음역. 예: `group:yokomatsu_hirame` → `[yokomatsu_hirame]`, `小桜クマネコ` → `[Kozakura Kumaneko]`).
       - **단편(챕터 1개)**: `[작가명] 챕터제목` (각 화 제목과 동일하게)
       - **장편/시리즈(챕터 2개 이상)**: `[작가명] 작품 전체에 어울리는 시리즈명` (각 화 제목의 공통 키워드·주제를 살려 생성)
       - 이미 `[작가명] 만화이름` 형식으로 깔끔하게 정리되어 있으면 유지한다.
   - **캐릭터 말투 통일**: 화자별 어조(까칠한 반말, 능글 반말, 존댓말 개그/억지 존댓말 등)와 호칭 일관성 유지.
   - **번역투·오역·오타 교정**: 직역투 제거, 화자 오역·어순 뒤집힘·문맥 오역·오타 수정.
   - **말풍선 분량 유지**: 기존 번역문 길이를 크게 넘겨 오버플로가 나지 않도록 간결한 구어체 유지.
   - **최소 변경 원칙**: 이미 자연스러운 대사는 불필요하게 건드리지 않는다.

---

## 3단계: 배치 적용 및 레이아웃 검증 (`carrot-applier` — Hydrogen)

적용·폴링 반복 턴을 메인 Neon이 소비하지 않도록 **Hydrogen 서브에이전트**에 배치 저장을 위임한다.

1. `define_subagent`로 `carrot-applier`를 정의한다.
   - `EnableMCPTools: true`
   - `EnableWriteTools: false`
2. 교정안을 **최대 25페이지 단위 청크**로 나누어 `invoke_subagent` (`Model: "Gemini Hydrogen (Low)"`)에 전달한다.
3. 서브에이전트 지시 사항:
   - 각 청크마다 `carrot_preview_translation_batch` (`allowEmpty: false`, `contextRevision` 및 각 페이지 `revision` 포함) 호출.
   - `canApply: true`와 `excludedChanges: 0` 확인 후, **새로운 UUID `requestId`**로 `carrot_apply_translation_batch` 호출.
   - `carrot_get_translation_batch`를 **`limit: 1, offset: 0`**으로 폴링해 출력 크기를 최소화하며 `status: "completed"`까지 대기.
   - 수정 블록이 많은 대표 페이지 2~3곳을 `carrot_render_page_preview` (`includeLayout: true`)로 확인해 `overflow: true` 여부만 보고.
   - 작품 이름 변경안이 있으면 `carrot_preview_library_change` (`intent: { kind: "rename-work", workId, title }`) → 새 UUID `requestId`로 `carrot_apply_library_change`를 호출해 반영한다.
   - 각 화(챕터) 제목 변경안이 있으면 `carrot_preview_library_change` (`intent: { kind: "rename-chapter", workId, chapterId, title }`)로 `snapshot`과 `planFingerprint`를 확인한 뒤, 새 UUID `requestId`로 `carrot_apply_library_change`를 호출해 챕터 제목을 반영한다. (작품 이름과 챕터 제목을 모두 바꿀 때는 순차적으로 각각 preview → apply 실행)
   - 최종 결과(청크별 `batchId`, 저장된 페이지/블록 수, 작품/챕터 제목 변경 여부, 실패·충돌·오버플로 여부)만 간결히 반환.

---

## 4단계: 최종 보고 (메인 Neon)

- 총 수정 페이지 수와 저장된 블록 수, 작품·챕터 제목 변경 내역(변경 시), 오버플로 검증 결과를 간략히 보고한다.
- 주요 변경 사항을 **① 캐릭터 말투 교정 ② OCR·문맥 오역 교정 ③ 용어·오타 정리**로 묶어 핵심 예시만 요약한다.
- 여러 화를 연속 작업할 경우, 다음 화로 넘어가기 전에 새 대화를 열거나 `/compact`로 컨텍스트를 정리하도록 안내할 수 있다.
