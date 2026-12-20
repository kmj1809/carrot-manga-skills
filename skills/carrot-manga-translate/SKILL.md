---
name: carrot-manga-translate
description: >-
  당근(Carrot) MCP를 통해 만화 챕터의 초벌 번역을 처음부터 끝까지 수행할 때 사용한다.
  로컬 파이썬 스크립트로 chapter.json에서 원문·용어집·크롭 좌표를 0토큰으로 추출하고,
  매 화마다 독립된 새 컨텍스트의 Neon Medium 워커가 핵심 크롭 확인과 초벌 번역·용어집 설계를 수행한다.
  (저장 대상이 100페이지 이상(배치 4회 이상)인 초대형 화만 배치 저장·폴링을 Hydrogen Applier에 위임한다.)
  사용자가 "당근 번역해줘", "만화 번역", "초벌 번역", "OCR 후 번역", "젬마 대신 번역" 등을 요청할 때 활성화한다.
---

# Carrot Manga Full Translation (로컬 0토큰 추출 + 화별 Neon Medium 워커)

로컬 LLM(Gemma 등) 대신 안티그래비티가 **초벌 번역 + 등장인물·용어집 등록 + 작품/챕터 제목 정리**까지 한 번에 끝내는 워크플로우다.

- **메인 채팅 (리모컨)**: 로컬 파이썬 스크립트로 대상 조회 및 원문 추출(0토큰), 화별 워커 호출, 완료 후 워커 정리 및 최종 요약 보고만 담당.
- **챕터 전담 워커 (`carrot-translate-worker` — `Gemini Neon (Medium)`)**: 화마다 **새 컨텍스트로 1회성 호출**되어 OCR 크롭 확인·전체 초벌 번역·용어집/제목 설계를 전담.
- **조건부 보조 에이전트 (`Gemini Hydrogen (Low)`)**:
  - **저장 대상 99페이지 이하 (배치 1~3회)**: 보조 에이전트 없이 워커가 직접 저장하고 종료(서브에이전트 1개 완결).
  - **저장 대상 100페이지 이상 (배치 4회 이상)**: 배치 저장·폴링 노가다만 `carrot-applier` (`Gemini Hydrogen (Low)`)에 위임.

---

## 0단계: 메인 채팅 로컬 추출 및 워커 실행 (메인)

1. 로컬 파이썬 추출기로 작품·챕터 목록과 OCR 상태(`blocks`, `emptySrc`, `emptyTr`) 확인 (**MCP 호출 0회, 토큰 0**):
   ```powershell
   python "%USERPROFILE%\.gemini\config\skills\carrot-manga-polish\extract_chapter.py" --list
   ```
2. 대상 챕터가 불명확하면 `ask_question`으로 짧게 확인한다.
3. 만약 대상 챕터의 `blocks=0`이거나 `emptySrc`가 대부분이면(아직 당근 앱에서 블록 검출·OCR을 안 돌린 상태):
   - 사용자에게 당근 앱에서 `1. 블록 검출 + 2. OCR`을 먼저 돌릴지, 아니면 MCP OCR 워크플로우(50페이지 단위 일괄)로 진행할지 안내한다.
4. OCR이 완료된 상태라면 로컬 파이썬 스크립트로 원문·용어집·픽셀 크롭 좌표를 scratch 파일로 추출한다 (**0토큰**):
   ```powershell
   python "%USERPROFILE%\.gemini\config\skills\carrot-manga-polish\extract_chapter.py" --chapter <chapterId> --out "<scratch>/translate_<chapterId>.md"
   ```
5. `define_subagent`로 `carrot-translate-worker`를 정의한다 (이미 존재하면 그대로 사용).
   - `EnableMCPTools: true`
   - `EnableSubagentTools: true` (100페이지 이상 배치 저장 시 `carrot-applier` 호출용)
   - `EnableWriteTools: false`
6. **화별 새 컨텍스트 격리 규칙**:
   - 번역할 챕터마다 기존 워커를 재사용하지 말고 **반드시 `invoke_subagent`로 새 워커를 띄운다.**
   - `Model`: 기본 **`"Gemini Neon (Medium)"`** (매우 길거나 복잡한 화는 `"Gemini Neon (High)"`).
   - 같은 시리즈의 여러 화는 **1화 완료 → 워커 `kill` → 다음 화 순차 실행**한다. (서로 다른 작품은 최대 2개까지 병렬 가능)

---

## 1단계 (워커 내부): 추출 파일 읽기 & 1턴 병렬 크롭 확인 (`Neon Medium`)

1. 추출된 `<scratch>/translate_<chapterId>.md`를 `read_file`로 한 번에 읽는다. (`Hydrogen Fetcher`를 별도로 띄우지 않는다.)
   - *(만약 일부 페이지만 OCR이 비어 있다면, 워커가 `carrot_prepare_workflow` (`stages: [{ kind: "ocr", allowAssetDownloads: true }]`, **한 번에 최대 50페이지 일괄 — 10페이지 이하 소규모 분할 절대 금지**) → `carrot_run_workflow` 완료 후 해당 페이지만 `carrot_get_page_blocks`로 읽는다.)*
2. **OCR 의심 구간 1턴 병렬 확인 (토큰 절감 핵심)**:
   - 문맥상 진짜 오인식·누락·효과음 확인이 꼭 필요한 **핵심 블록 최대 4곳만 엄선**한다.
   - 크롭 호출을 여러 턴에 쪼개지 말고 **반드시 1턴에 병렬(`carrot_get_page_crop`, `rect: { x, y, w, h }`)로 한꺼번에** 확인한다 (추가 크롭 턴 반복 금지).
   - 같은 턴에 `carrot_get_work_context`와 `carrot_get_chapter`를 호출해 최신 `contextRevision` 및 각 페이지 `revision`을 확보한다.
3. 만약 당근 MCP 인증 오류(`oauth2: invalid_target` 등)나 도구 미노출이 발생하면 즉시 중단하고 부모에게 인증 만료를 보고한다.

---

## 2단계 (워커 내부): 일괄 번역 + 용어집·제목 설계 (`Neon Medium`)

1. 필요 시 로컬 효과음 사전(`glossary/sfx-glossary.json`, `뷰웃`/`븃` 유지, `ビュルブッ` → `뷰릇`) 기준을 준수한다.
2. 챕터 전체 스토리를 파악한 뒤 한 번에 아래 3가지를 설계한다:
   - **① 전체 블록 번역안**:
     - `(empty)` 블록 및 기존 로컬 번역 거부 문구(`번역 제공 불가`/`번역 제외`/`번역 생략`)를 모두 번역하고, 기존 번역문이 있는 부분도 어색한 오역·말투 불일치가 있으면 함께 다듬는다.
     - 대사, 나레이션, 표지/간판/라벨, 효과음까지 빠짐없이 번역.
     - 캐릭터별 말투·호칭 일관성 유지, 직역투 배제, 말풍선 오버플로 방지를 위한 간결한 구어체 유지.
   - **② 등장인물·용어집(`work_context`) 등록/갱신안**:
     - 처음 번역하는 작품이거나 새 인물·고유명사·반복 호칭이 등장하면 `carrot_preview_context_edit` 형식에 맞춰 추가/수정안을 작성한다 (`character`의 `customSpeechStyle`, `glossary`의 `source`/`target`/`category`).
   - **③ 작품(만화) 이름 & 각 화(챕터) 제목 정리안**:
     - **각 화 제목**: 외국어·파일명 원문이거나 어색하면 자연스러운 한국어 제목으로 번역.
     - **작품 이름**: `group:...`, `artist:...`, 외국어 원문 등이면 **`[작가명] 만화이름`** 형식(영문 로마자 작가명, 단편=챕터제목, 시리즈=어울리는 시리즈명). 이미 깔끔하면 유지.

---

## 3단계 (워커 내부): 컨텍스트 저장 → 번역 배치 적용 → 제목 변경

1. **저장 경로 분기 (서브에이전트 최소화)**:
   - **번역 저장 99페이지 이하 (배치 1~3회)**: **`carrot-applier`를 띄우지 않고 워커가 직접** 아래 순서를 실행한다.
   - **번역 저장 100페이지 이상 (배치 4회 이상)**: `define_subagent`로 `carrot-applier` (`EnableMCPTools: true`, `EnableWriteTools: false`)를 정의하고 `Model: "Gemini Hydrogen (Low)"`로 호출해 아래 순서를 위임한다. 완료 후 `manage_subagents(kill_all)`로 정리.
2. **적용 순서 (엄수)**:
   - **3-1. `work_context` 먼저 적용** (변경안이 있는 경우):
     - `carrot_preview_context_edit` → `carrot_apply_context_proposal` (`proposalId`, `selectedChangeIds`, 새 UUID `requestId`)로 저장하고 **최신 `contextRevision`** 확보.
   - **3-2. 번역 배치 적용** (최대 25페이지 청크 순차 실행):
     - 각 청크마다 `carrot_preview_translation_batch` (`allowEmpty: false`, **최신 `contextRevision`** 및 각 페이지 `revision` 포함) → `canApply: true`, `excludedChanges: 0` 확인 → 새 UUID `requestId`로 `carrot_apply_translation_batch` → `carrot_get_translation_batch` (`limit: 1, offset: 0`) 폴링으로 `completed`까지 대기.
   - **3-3. 작품/챕터 제목 변경** (변경안이 있는 경우, 순차 실행):
     - `rename-work` (`preview → apply`) 완료 후 `rename-chapter` (`preview → apply`).
   - `carrot_render_page_preview` 오버플로 이미지 검증은 생략한다 (당근 앱의 자동 서식·말풍선 배치·자동 검수 단계에서 처리).
3. 워커는 메인 채팅으로 **아래 압축 요약만** 반환한다 (전체 대사 원문 반환 금지):
   - 번역 저장 페이지/블록 수
   - OCR 크롭 교정·말투 핵심 포인트 2~3개
   - 등록/갱신된 캐릭터·용어집 및 작품/챕터 제목 변경 내역
   - **이번 화에서 번역한 효과음 목록 (`원문 → 번역` 형식, 중복 제외)**

---

## 4단계 (메인 채팅): 워커 정리, 최종 보고 및 효과음 사전 갱신 제안

- 완료된 워커는 반드시 `manage_subagents(kill)`로 정리한다.
- 워커가 보고한 효과음 목록을 로컬 파이썬으로 `glossary/sfx-glossary.json`과 대조(0토큰)해 **사전에 없는 신규 효과음만 표로 정리**하여 사용자에게 추가 여부를 물어본다. (자동 추가 금지 — 반드시 사용자 검수/승인 후 메인 채팅에서 직접 `glossary/sfx-glossary.json`에 반영)
- 워커 요약을 사용자에게 간결히 전달하고, 당근 **실행 순서**에서 `1. 블록 검출`, `2. OCR`, `4. 번역`은 체크 해제하고 **`6. 자동 서식` · `8. 원문 제거` · `9. 말풍선·줄 배치` · `10. 자동 검수`**만 실행하면 마무리됨을 안내한다.
