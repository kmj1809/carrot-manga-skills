---
name: carrot-manga-polish
description: >-
  당근(Carrot) MCP를 통해 만화 번역 대사의 캐릭터 말투, 오역, 직역, 오타를 일괄 교정할 때 사용한다.
  매 화마다 독립된 새 컨텍스트의 챕터 전담 서브에이전트(Neon)를 띄워 이전 화 컨텍스트 누적을 원천 차단하고,
  그 안에서 데이터 수집과 배치 적용·폴링은 경량 모델(Gemini Hydrogen) 서브에이전트에 위임한다.
  사용자가 "당근 번역 교정", "말투 수정", "대사 다듬기", "만화 검수" 등을 요청할 때 활성화한다.
---

# Carrot Manga Translation Polish (화별 격리 Neon 워커 + Hydrogen 수집/저장)

당근(`carrot`) MCP에 저장된 만화 챕터의 대사를 **저비용·고품질**로 일괄 교정하는 워크플로우다.

- **메인 채팅 (리모컨)**: 사용자 지시 접수, 대상 확인, 화별 워커 호출 및 최종 요약 보고만 담당 (대사 원문·크롭 이미지가 메인 채팅에 쌓이지 않음).
- **챕터 전담 워커 (`carrot-polish-worker` — `Gemini Neon (Low)`)**: 화마다 **새 컨텍스트로 1회성 호출**되어 교정·제목 정리를 전담.
- **하위 MCP 에이전트 (`carrot-fetcher` / `carrot-applier` — `Gemini Hydrogen (Low)`)**: MCP 데이터 수집, 배치 적용·폴링 전담.

---

## 0단계: 메인 채팅 사전 확인 및 워커 실행 (메인)

1. 당근 MCP(`ServerName: "carrot"`) 연결에 문제가 있으면 사용자에게 재연결을 안내한 뒤 중단한다.
2. 작품에 챕터가 여러 개이거나 교정 범위·말투 방향이 불명확하면, 워커를 띄우기 전 `ask_question`으로 짧게 확인한다.
   - 대상 챕터/페이지 범위
   - 말투 방향 (원문 개그·캐릭터성 살리기 vs 무난한 반말 통일 등)
   - 오역·직역·오타 동시 교정 및 당근 바로 저장 여부
3. `define_subagent`로 `carrot-polish-worker`를 정의한다 (이미 존재하면 그대로 사용).
   - `EnableMCPTools: true`
   - `EnableSubagentTools: true` (하위 `Hydrogen` 서브에이전트 호출용)
   - `EnableWriteTools: false`
4. **화별 새 컨텍스트 격리 규칙 (핵심)**:
   - 교정할 챕터마다 기존 워커에 `send_message`로 이어 붙이지 말고, **반드시 `invoke_subagent`로 새 워커를 띄운다.**
   - `Model`: 기본 **`"Gemini Neon (Low)"`** (이미 번역된 대사 검수는 Low로 충분하며 추론 출력 토큰을 크게 절감. 초고난도 화만 `"Gemini Neon (Medium)"` 사용).
   - 여러 화를 한꺼번에 요청받은 경우, 당근 MCP 충돌을 막기 위해 **반드시 1화 완료 후 다음 화 워커를 순차 실행**한다.
5. 워커에게 아래 **1~3단계 절차**와 대상 작품/챕터·사용자 지시사항을 전달하고, **핵심 결과 요약(3~5줄)**만 돌려받아 사용자에게 보고한다.

---

## 1단계 (워커 내부): 데이터 수집 (`carrot-fetcher` — Hydrogen)

1. `define_subagent`로 `carrot-fetcher`를 정의한다 (`EnableMCPTools: true`, `EnableWriteTools: false`).
2. `invoke_subagent`로 **`Model: "Gemini Hydrogen (Low)"`**를 지정해 호출한다.
3. `carrot-fetcher` 지시 사항:
   - 당근 MCP(`ServerName: "carrot"`) 규칙 준수: **독립 읽기 호출은 동시에 최대 4개 이하**로 유지.
   - `carrot_list_works` → `carrot_list_chapters` → `carrot_get_chapter`로 대상 챕터와 페이지 목록 조회.
   - `carrot_get_work_context`로 `overview`, `characters`, `glossary`와 `contextRevision` 조회.
   - 블록이 1개 이상인 모든 페이지를 `carrot_get_page_blocks`로 조회(0블록 페이지 제외).
   - **불필요한 스타일·좌표 메타데이터를 모두 제거**하고 아래 **압축 결과**만 반환:
     - `workId`, 현재 작품 `workTitle`, 해당 작품의 전체 챕터 목록(`chapterId`, `title`)
     - 대상 `chapterId`, 현재 챕터 `title`, `contextRevision`, `characters`, `glossary`
     - 페이지별: `페이지명 | pageId | revision`
     - 블록별: `blockId | sourceText | translatedText`
     - **OCR 오인식 의심 목록**: 깨진 일본어, 문맥과 맞지 않는 단어, 누락 의심 블록에 대해서만 `pageId`, `blockId`, 원본 픽셀 크롭 좌표(`x, y, w, h`, `bbox` normalized_1000을 `width`/`height`로 환산 후 여백 추가)를 별도 표로 정리.

---

## 2단계 (워커 내부): OCR 의심 구간 확인 & 교정안 작성 (`Neon`)

1. `carrot-fetcher`가 플래그한 OCR 의심 블록 중 **문맥상 진짜 오인식·누락·효과음 확인이 꼭 필요한 핵심 블록(최대 3~4곳)만 엄선**해 `carrot_get_page_crop` (`rect: { x, y, w, h }`)으로 확인한다.
   - **토큰 절감 핵심 규칙**: 크롭 호출을 여러 턴에 쪼개지 말고 **반드시 1턴에 병렬(최대 4개 동시 호출)로 한꺼번에** 확인하고, 이미지를 본 직후 바로 전체 교정안을 작성한다(추가 크롭 턴 반복 금지). 텍스트만으로 명백한 오타·직역은 크롭하지 않는다.
2. `characters`와 `glossary`를 기준으로 전체 챕터의 교정안을 작성한다.
   - **작품(만화) 이름 & 각 화(챕터) 제목 번역·교정**:
     - **각 화(챕터) 제목**: 일본어·영어·파일명 원문 그대로이거나 번역투가 어색하면 자연스러운 한국어 제목으로 교정.
     - **작품(만화) 이름**: `group:...`, `artist:...`, 외국어 원문, 파일명 등이면 **`[작가명] 만화이름`** 형식으로 정리.
       - **작가명 표기**: 영문(로마자) 표기 (`group:`/`artist:` 제거, 일본어 작가명은 로마자 음역).
       - **단편(챕터 1개)**: `[작가명] 챕터제목`
       - **장편/시리즈(챕터 2개 이상)**: `[작가명] 작품 전체에 어울리는 시리즈명`
     - 이미 `[작가명] 만화이름` 형식으로 깔끔하게 정리되어 있으면 유지한다.
   - **캐릭터 말투 통일**: 화자별 어조와 호칭 일관성 유지.
   - **번역투·오역·오타 교정**: 직역투 제거, 화자 오역·어순 뒤집힘·문맥 오역·오타 수정.
   - **말풍선 분량 유지**: 기존 번역문 길이를 크게 넘겨 오버플로가 나지 않도록 간결한 구어체 유지.
   - **최소 변경 원칙**: 이미 자연스러운 대사는 불필요하게 건드리지 않는다.

---

## 3단계 (워커 내부): 배치 적용 및 레이아웃 검증 (`carrot-applier` — Hydrogen)

1. `define_subagent`로 `carrot-applier`를 정의한다 (`EnableMCPTools: true`, `EnableWriteTools: false`).
2. 교정안을 **최대 25페이지 단위 청크**로 나누어 `invoke_subagent` (`Model: "Gemini Hydrogen (Low)"`)에 전달한다.
3. `carrot-applier` 지시 사항:
   - 각 청크마다 `carrot_preview_translation_batch` (`allowEmpty: false`, `contextRevision` 및 각 페이지 `revision` 포함) 호출.
   - `canApply: true`와 `excludedChanges: 0` 확인 후, **새로운 UUID `requestId`**로 `carrot_apply_translation_batch` 호출.
   - `carrot_get_translation_batch`를 **`limit: 1, offset: 0`**으로 폴링해 `status: "completed"`까지 대기.
   - `carrot_render_page_preview` 오버플로 이미지 검증은 생략한다 (당근 앱의 자동 검수 및 육안 확인으로 대체하여 불필요한 이미지·턴 토큰 절감).
   - 작품 이름·챕터 제목 변경안이 있으면 `carrot_preview_library_change` → 새 UUID `requestId`로 `carrot_apply_library_change`를 **순차 실행**(`rename-work` → `rename-chapter`).
4. 워커는 메인 채팅으로 **아래 압축 요약만** 반환한다 (전체 대사 원문은 반환하지 않는다):
   - 총 수정 페이지/블록 수, 작품·챕터 제목 변경 내역
   - 주요 변경 사항 핵심 예시 (① 캐릭터 말투 ② OCR·문맥 오역 ③ 용어·오타)

---

## 4단계 (메인 채팅): 최종 보고

- 워커가 반환한 요약을 사용자에게 간결히 전달한다.
- 메인 채팅은 요약만 쌓이므로 **새 채팅을 매번 열지 않고도** 다음 화 교정을 바로 이어서 요청할 수 있다.
