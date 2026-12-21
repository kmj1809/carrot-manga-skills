---
name: carrot-manga-sfx
description: >-
  당근(Carrot) MCP를 통해 만화 챕터의 효과음(SFX) 후보(자동 FX + 수동 추가 영역)를
  매 화마다 독립된 새 컨텍스트의 단일 Helium Low 워커가 로컬 OCR(carrot_run_selection_ocr)로
  0이미지토큰 추출·번역하고, 사용자 표 확인 후 같은 워커에서 이어서 블록 생성(materialize) 및
  FLUX(flux-klein) 원문 제거까지 일관되게 완결한다.
  사용자가 "효과음 번역해줘", "SFX 번역", "효과음 처리", "효과음 플럭스로 지워줘" 등을 요청할 때 활성화한다.
---

# Carrot Manga SFX Translation & FLUX Erasure (개수 무관 단일 통일 루트)

대사(`6·8(LAMA)·9·10`) 작업이 끝난 뒤, **효과음 후보(`FX*` + 수동 `manual-*`)만 분리해** 개수와 무관하게 항상 동일한 절차로 번역·블록화·`flux-klein` 원문 제거를 수행한다.
*(아래의 모든 페이지 수 기준은 전체 페이지가 아니라 **실제로 처리할 효과음이 들어 있는 페이지 수** 기준이다.)*

- **메인 채팅 (리모컨)**: 로컬 파이썬 추출(0토큰), 워커 호출, 사용자 표 확인 중계(1회), 완료 후 워커 `kill` 및 효과음 사전 추가 제안만 담당.
- **전담 워커 (`carrot-sfx-worker` — `Gemini Helium (Low)`)**:
  - **효과음 페이지 50페이지 이하**: 워커 **딱 1개**가 OCR → 번역표 보고(대기) → `send_message` 재개 → `materialize` → `flux-klein` 원문 제거까지 한 컨텍스트에서 완결하고 `kill`.
  - **효과음 페이지 51페이지 이상 (초대형 장편)**: 워커 1번이 전체 OCR·번역표 확인(딱 1회) + 첫 50페이지(`materialize` + `flux-klein`)를 끝내고 `kill`, 이후 남은 구간만 **효과음 50페이지 단위**로 새 워커(`Helium Low`)에게 확정 번역 목록만 넘겨 `materialize` + `flux-klein`을 순차 완결하고 즉시 `kill`한다. (컨텍스트 $N^2$ 폭증 방지)

---

## 0단계 (메인 채팅): 로컬 0토큰 후보 추출 및 워커 실행

1. 대상 챕터가 불명확하면 후보 목록 조회 (**0토큰**):
   ```powershell
   python "%USERPROFILE%\.gemini\config\skills\carrot-manga-sfx\extract_sfx.py" --list
   ```
2. 대상 챕터의 미처리 효과음 후보(`auto` + `manualRegions`, 기존 대사 중복 자동 제외)와 원본 픽셀 좌표를 scratch JSON으로 추출 (**0토큰**):
   ```powershell
   python "%USERPROFILE%\.gemini\config\skills\carrot-manga-sfx\extract_sfx.py" --chapter <chapterId> --out "<scratch>/sfx_<chapterId>.json"
   ```
3. `define_subagent`로 `carrot-sfx-worker`를 정의한다 (이미 존재하면 그대로 사용).
   - `EnableMCPTools: true`
   - `EnableSubagentTools: false`
   - `EnableWriteTools: false`
4. **화별 새 컨텍스트 격리 규칙**:
   - 작업할 챕터마다 기존 워커를 재사용하지 말고 **반드시 `invoke_subagent`로 새 `carrot-sfx-worker`를 띄운다.**
   - `Model`: 기본 **`"Gemini Helium (Low)"`** (필요 시 `"Gemini Helium (Medium)"`).
   - 워커에게 추출 JSON 경로(`<scratch>/sfx_<chapterId>.json`)와 아래 **1~2단계 절차**를 전달한다.

---

## 1단계 (워커 내부): 로컬 OCR 일괄 실행 (`carrot_run_selection_ocr`, 이미지 토큰 0)

1. 추출된 `<scratch>/sfx_<chapterId>.json`을 `read_file`로 읽는다.
2. `carrot_get_work_context`와 `carrot_get_chapter` (`limit: 100`, 100페이지 초과 시 페이지네이션)로 최신 `contextRevision` 및 효과음 대상 페이지들의 `revision`을 확보한다.
3. 효과음 후보들을 **최대 효과음 20페이지 / 100개 타깃** 청크로 묶어 `carrot_run_selection_ocr` (`allowAssetDownloads: true`, `targets: [{ kind: "region", regionId, sourceRect }]`)을 순차 호출한다.
   - 로컬 번역 LLM은 실행되지 않고 순수 로컬 OCR만 돌아가며, `8. 원문 제거` 후에도 원본 이미지에서 읽는다.
4. 각 청크마다 `carrot_get_job` 폴링으로 완료 확인 후 `carrot_get_selection_analysis`로 OCR 텍스트를 조회한다.
5. **OCR 빈칸·심한 깨짐 보완**:
   - OCR 결과가 비어 있거나 명백히 깨진 극소수 후보만 **1턴 병렬 `carrot_get_page_crop`**으로 확인한다 (전부 깔끔히 읽혔으면 0장 생략).

---

## 2단계 (워커 내부 → 메인 채팅): 번역표 보고 및 사용자 승인 게이트 (1회)

1. 워커는 로컬 효과음 사전(`glossary/sfx-glossary.json`)과 작품 문맥을 기준으로 모든 효과음을 번역한다.
2. **당근에 반영하거나 FLUX를 돌리기 전**, 워커는 아래 형식의 **확인 표**를 메인 채팅으로 반환하고 대기한다:
   - `페이지 | 후보 ID | 원문 | 번역안 | 사전 일치/비고`
3. 메인 채팅은 표를 사용자에게 보여주며 **“승인 전 당근 `설정 → 이미지 · 원문 제거` 모델을 `FLUX Klein`으로 맞춰주세요”** 안내와 함께 승인·수정·제외 의견을 받는다.

---

## 3단계: 블록화(`materialize`) + `flux-klein` 원문 제거 (효과음 50페이지 단위)

1. **워커 이어받기 / 초대형 화 분할**:
   - 사용자 승인 후 **새 워커를 띄우지 말고** 기존 `carrot-sfx-worker`에 `send_message`로 최종 확정 목록을 전달해 **첫 최대 50개 효과음 페이지**를 실행시킨다.
   - 확정 대상이 **효과음 51페이지 이상**이면, 워커 1번이 첫 50페이지를 마치고 `kill`된 뒤 남은 구간을 **효과음 50페이지 단위**로 새 `carrot-sfx-worker` (`Gemini Helium (Low)`)에 확정 번역 목록만 전달해 순차 완결하고 즉시 `kill`한다.
2. **워커 실행 순서 (기존 LAMA 말풍선 100% 보존)**:
   - **3-1. 블록화 (`materialize` 바로 실행 — `review: include` 생략)**:
     - 먼저 대상 페이지들에 `carrot_get_sound_effects` (`offset: 0, limit: 25`)를 호출해 각 페이지의 최신 `revision`과 **`reviewRevision`**을 확보한다.
     - 대기(`pending`) 상태인 `FX*`/`manual-*` 후보는 별도 `review: include` 없이 **곧바로 `carrot_prepare_sound_effect_batch` (`revision`, `reviewRevision`, `contextRevision`, `command: { kind: "materialize", entries: [{ regionId, sourceText, translatedText, allowOverlap }] }`) → `carrot_apply_sound_effect_batch` → `carrot_get_sound_effect_batch` (`offset: 0, limit: 10`)**로 블록화한다. (`allowOverlap`은 추출 JSON의 값을 그대로 사용)
     - *GPU를 쓰지 않으므로 서로 다른 페이지 5~10페이지씩 병렬 호출해 턴 수를 최소화한다.*
     - `materialize` 완료 응답에서 **새로 생성된 효과음 `blockId` 목록과 갱신된 페이지 `revision`**을 기록해 둔다.
   - **3-2. 새로 생성된 효과음 블록만 `flux-klein` 원문 제거 (페이지 일괄 · 순차 실행 엄수)**:
     - 모든 효과음 페이지에 3-1단계에서 **갱신된 최신 `revision`**으로 **`carrot_preview_image_edit` (`command: { kind: "erase-blocks", blockIds: [<해당 페이지 새 효과음 blockId 전부, 최대 100개>], expectedEngine: "flux-klein", allowAssetDownloads: true, protectedAreas: [] }`) → `carrot_apply_image_edit`**를 사용해 **한 페이지 효과음을 딱 1호출에 일괄 제거**한다.
     - 만약 당근 전역 설정 엔진이 `flux-klein`이 아니어서 엔진 불일치 오류가 나면, **1블록씩 개별 호출로 폴백하지 말고 즉시 중단**해 메인 채팅을 통해 사용자에게 `설정 → 원문 제거`를 **`FLUX Klein`으로 변경 요청**하고 대기한다. 사용자가 변경을 알리면 `send_message`로 같은 워커를 재개해 `erase-blocks`로 이어서 처리한다.
     - **중요**: 당근 로컬 GPU는 병렬·예약 큐가 없으므로(`jobs.active` 거부), **원문 제거 실행은 반드시 1페이지씩 완료(`carrot_get_image_edit`, `offset: 0, limit: 1`)를 확인한 뒤 다음 페이지로 순차 실행**한다. (FLUX는 30초 VRAM 캐시가 유지되어 2번째 페이지부터 재로딩 없이 즉시 실행된다.) 페이지 전체 `8. 원문 제거`는 기존 LAMA 기록을 리셋하므로 절대 쓰지 않는다.
3. 워커는 반영된 효과음 블록 수, `flux-klein` 성공/실패 건수, 번역한 효과음 목록(`원문 → 번역`, 중복 제외)만 압축 요약해 메인 채팅에 반환한다.

---

## 4단계 (메인 채팅): 워커 정리, 최종 보고 및 효과음 사전 갱신 제안

1. 완료된 `carrot-sfx-worker`를 반드시 `manage_subagents(kill)`로 정리한다.
2. 워커가 보고한 효과음 목록을 로컬 파이썬으로 `glossary/sfx-glossary.json`과 대조(0토큰)해 **사전에 없는 신규 망가용 효과음만** 표로 제안하고, 사용자 승인 후 직접 반영한다.
3. 최종 결과를 사용자에게 간결히 전달한다.
