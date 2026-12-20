---
name: carrot-manga-polish
description: >-
  당근(Carrot) MCP를 통해 만화 번역 대사의 캐릭터 말투, 오역, 직역, 오타를 일괄 교정할 때 사용한다.
  로컬 파이썬 스크립트로 chapter.json에서 대사·용어집·크롭 좌표를 0토큰으로 추출하고,
  매 화마다 독립된 새 컨텍스트의 단일 Neon Low 워커가 핵심 크롭 확인과 교정·저장을 수행한다.
  (수정 대상이 100페이지 이상(배치 4회 이상)인 초대형 화만 저장·폴링을 Hydrogen Applier에 위임한다.)
  사용자가 "당근 번역 교정", "말투 수정", "대사 다듬기", "만화 검수" 등을 요청할 때 활성화한다.
---

# Carrot Manga Translation Polish (로컬 0토큰 추출 + 화별 단일 Neon Low 워커)

당근(`carrot`)에 저장된 만화 챕터의 대사를 **초저비용·고품질**로 일괄 교정하는 워크플로우다.

- **메인 채팅 (리모컨)**: 로컬 파이썬 스크립트로 대상 조회 및 대사 추출(0토큰), 화별 워커 호출, 완료 후 워커 정리 및 최종 요약 보고만 담당.
- **챕터 전담 워커 (`carrot-polish-worker` — `Gemini Neon (Low)`)**: 화마다 **새 컨텍스트로 1회성 호출**되어 OCR 크롭 확인·교정·제목 정리를 전담.
- **조건부 저장 에이전트 (`carrot-applier` — `Gemini Hydrogen (Low)`)**: **수정 페이지가 100페이지 이상(배치 4회 이상)일 때만** 저장·폴링 위임. 99페이지 이하는 워커가 직접 저장하고 종료한다(서브에이전트 1개로 완결).

---

## 0단계: 메인 채팅 로컬 추출 및 워커 실행 (메인)

1. 로컬 파이썬 추출기로 작품·챕터 목록 확인 (**MCP 호출 0회, 토큰 0**):
   ```powershell
   python "%USERPROFILE%\.gemini\config\skills\carrot-manga-polish\extract_chapter.py" --list
   ```
2. 대상 챕터가 불명확하면 `ask_question`으로 짧게 확인한다.
3. 대상 챕터의 대사·캐릭터·용어집·원본 픽셀 크롭 좌표를 scratch 파일로 추출한다:
   ```powershell
   python "%USERPROFILE%\.gemini\config\skills\carrot-manga-polish\extract_chapter.py" --chapter <chapterId> --out "<scratch>/polish_<chapterId>.md"
   ```
4. `define_subagent`로 `carrot-polish-worker`를 정의한다 (이미 존재하면 그대로 사용).
   - `EnableMCPTools: true`
   - `EnableSubagentTools: true` (100페이지 이상일 때만 `carrot-applier` 호출용)
   - `EnableWriteTools: false`
5. **화별 새 컨텍스트 격리 규칙**:
   - 교정할 챕터마다 기존 워커를 재사용하지 말고 **반드시 `invoke_subagent`로 새 워커를 띄운다.**
   - `Model`: 기본 **`"Gemini Neon (Low)"`** (초고난도 화만 `"Gemini Neon (Medium)"`).
   - 같은 시리즈의 여러 화는 **1화 완료 → 워커 `kill` → 다음 화 순차 실행**한다. (서로 다른 작품은 최대 2개까지 병렬 가능)
6. 워커에게 추출 파일 경로(`<scratch>/polish_<chapterId>.md`)와 아래 **1~2단계 절차**를 전달한다.

---

## 1단계 (워커 내부): 추출 파일 읽기 & 1턴 병렬 크롭 확인 (`Neon Low`)

1. 추출된 `<scratch>/polish_<chapterId>.md`를 `read_file`로 한 번에 읽는다. (전체 대사, 캐릭터·용어집, 블록별 픽셀 크롭 좌표 `rect(x,y,w,h)`가 모두 들어 있으므로 `carrot_get_page_blocks` 전체 조회나 `Hydrogen Fetcher`를 쓰지 않는다.)
2. **OCR 의심 구간 1턴 병렬 확인 (토큰 절감 핵심)**:
   - 깨진 글자·루비 뭉개짐·문맥 불일치 등 **진짜 이상한 블록만 0~4곳** 엄선한다 (전부 자연스러우면 0장 생략, 텍스트만으로 명백한 오타·직역은 크롭 금지).
   - 크롭이 필요할 때는 여러 턴에 쪼개지 말고 **반드시 1턴에 병렬(`carrot_get_page_crop`, `rect: { x, y, w, h }`)로 한꺼번에** 확인한다 (추가 크롭 턴 반복 금지).
   - 같은 턴에 `carrot_get_work_context`를 함께 호출해 최신 `contextRevision`을 확보한다. (수정 대상 페이지들의 최신 `revision`도 `carrot_get_chapter` 또는 해당 페이지만 `carrot_get_page_blocks`로 최소 조회한다.)
3. 만약 당근 MCP 인증 오류(`oauth2: invalid_target` 등)나 도구 미노출이 발생하면 즉시 중단하고 부모에게 인증 만료를 보고한다.

---

## 2단계 (워커 내부): 교정안 작성 및 배치 적용

1. `characters`, `glossary`, 효과음 사전 기준(`뷰웃`/`븃` 유지, `ビュルブッ` → `뷰릇`)을 바탕으로 교정안을 작성한다.
   - **작품(만화) 이름 & 각 화(챕터) 제목**:
     - **각 화 제목**: 외국어·파일명 원문이거나 어색하면 자연스러운 한국어로 교정.
     - **작품 이름**: `group:...`, `artist:...`, 외국어 원문 등이면 **`[작가명] 만화이름`** 형식(영문 로마자 작가명, 단편=챕터제목, 시리즈=어울리는 시리즈명). 이미 정리되어 있으면 유지.
   - **캐릭터 말투 통일 · 오역/직역/오타 교정 · 말풍선 분량 유지 · 최소 변경 원칙**.
2. **저장 경로 분기 (서브에이전트 최소화)**:
   - **수정 페이지 99페이지 이하 (대부분의 화 — 배치 1~3회)**:
     - **`carrot-applier`를 띄우지 않고 워커가 직접 25페이지 단위 청크로 저장**한다:
       1. 각 청크마다 `carrot_preview_translation_batch` (`allowEmpty: false`, `contextRevision` 및 수정 페이지 `revision` 포함) → `canApply: true`, `excludedChanges: 0` 확인.
       2. 새 UUID `requestId`로 `carrot_apply_translation_batch` 호출.
       3. `carrot_get_translation_batch` (`limit: 1, offset: 0`) 폴링으로 `status: "completed"` 확인.
       4. 제목 변경안이 있으면 `carrot_preview_library_change` → 새 UUID로 `carrot_apply_library_change` 순차 실행(`rename-work` → `rename-chapter`).
   - **수정 페이지 100페이지 이상 (초대형 화 — 배치 4회 이상)**:
     - `define_subagent`로 `carrot-applier` (`EnableMCPTools: true`, `EnableWriteTools: false`)를 정의하고 `Model: "Gemini Hydrogen (Low)"`로 호출해 25페이지 청크 단위 저장·폴링·제목 변경을 위임한다. 완료 후 `manage_subagents(kill_all)`로 정리.
3. `carrot_render_page_preview` 오버플로 이미지 검증은 생략한다 (당근 앱의 자동 검수 및 육안 확인으로 대체).
4. 워커는 메인 채팅으로 **아래 압축 요약만** 반환한다 (전체 대사 원문 반환 금지):
   - 총 수정 페이지/블록 수, 작품·챕터 제목 변경 여부
   - 주요 변경 사항 핵심 예시 (① 캐릭터 말투 ② OCR·문맥 오역 ③ 용어·오타)
   - **이번 화에서 다루거나 수정한 효과음 목록 (`원문 → 번역` 형식, 중복 제외)**

---

## 3단계 (메인 채팅): 워커 정리, 최종 보고 및 효과음 사전 갱신 제안

- 완료된 워커는 반드시 `manage_subagents(kill)`로 정리한다.
- 워커가 보고한 효과음 목록을 로컬 파이썬으로 `glossary/sfx-glossary.json`과 대조(0토큰)해 **사전에 없는 신규 효과음만 표로 정리**하여 사용자에게 추가 여부를 물어본다. (자동 추가 금지 — 반드시 사용자 검수/승인 후 메인 채팅에서 직접 `glossary/sfx-glossary.json`에 반영)
- 워커가 반환한 요약을 사용자에게 간결히 전달한다.
