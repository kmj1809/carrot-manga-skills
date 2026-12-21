---
name: carrot-manga-sfx
description: >-
  당근(Carrot) MCP를 통해 만화 챕터의 효과음(SFX) 후보(자동 FX + 수동 추가 영역)를
  매 화마다 독립된 새 컨텍스트의 단일 Helium Low 워커가 로컬 OCR(carrot_run_selection_ocr)로
  0이미지토큰 추출·번역하고, 사용자 표 확인 후 같은 워커에서 이어서 블록 생성(materialize) 및
  FLUX(flux-klein) 개별 원문 제거까지 완결한다.
  사용자가 "효과음 번역해줘", "SFX 번역", "효과음 처리", "효과음 플럭스로 지워줘" 등을 요청할 때 활성화한다.
---

# Carrot Manga SFX Translation & FLUX Erasure (화별 단일 Helium Low 워커)

대사(`6·8(LAMA)·9·10`) 작업이 끝난 뒤, **효과음 후보(`FX*` + 수동 `manual-*`)만 분리해** 번역·블록화·`flux-klein` 원문 제거를 수행하는 초저토큰 워크플로우다.

- **메인 채팅 (리모컨)**: 로컬 파이썬 추출(0토큰), 화별 워커 호출, 사용자 표 확인 중계, 완료 후 워커 `kill` 및 효과음 사전 추가 제안만 담당.
- **챕터 전담 단일 워커 (`carrot-sfx-worker` — `Gemini Helium (Low)`)**:
  - 매 화마다 **독립된 새 컨텍스트로 1개만 생성**한다. (별도 `applier` 서브에이전트를 따로 띄우지 않아 MCP 스키마 중복 로딩이 없다.)
  - 1차로 OCR·번역표를 만들어 메인에 보고하고 대기한 뒤, 사용자 승인 결과를 **`send_message`로 같은 워커에 전달**해 `materialize` + `flux-klein` 원문 제거까지 한 번에 완결한다.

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
   - 워커에게 추출 JSON 경로(`<scratch>/sfx_<chapterId>.json`)와 아래 **1~2단계 절차**를 전달한다. (OCR 실패 보완 시트가 필요하면 메인 채팅에 파일 생성을 요청하거나, 워커가 `carrot_get_page_crop` 1턴 병렬로 최소 확인한다.)

---

## 1단계 (워커 내부): 로컬 OCR 일괄 실행 (`carrot_run_selection_ocr`, 이미지 토큰 0)

1. 추출된 `<scratch>/sfx_<chapterId>.json`을 `read_file`로 읽는다.
2. `carrot_get_work_context`와 `carrot_get_chapter_review`로 최신 `contextRevision` 및 후보가 있는 페이지들의 `revision`을 확보한다.
3. 후보들을 **최대 20페이지 / 100개 타깃** 청크로 묶어 `carrot_run_selection_ocr` (`allowAssetDownloads: true`, `targets: [{ kind: "region", regionId, sourceRect }]`)을 호출한다.
   - 로컬 번역 LLM은 실행되지 않고 순수 로컬 OCR만 돌아가며, `8. 원문 제거` 후에도 원본 이미지에서 읽는다.
4. `carrot_get_job` 폴링으로 완료 확인 후 `carrot_get_selection_analysis`로 OCR 텍스트를 조회한다.
5. **OCR 빈칸·심한 깨짐 보완**:
   - OCR 결과가 비어 있거나 명백히 깨진 극소수 후보만 **1턴 병렬 `carrot_get_page_crop`**으로 확인한다 (전부 깔끔히 읽혔으면 0장 생략).

---

## 2단계 (워커 내부 → 메인 채팅): 번역표 보고 및 사용자 승인 게이트

1. 워커는 로컬 효과음 사전(`glossary/sfx-glossary.json`)과 작품 문맥을 기준으로 모든 효과음을 번역한다.
2. **당근에 반영하거나 FLUX를 돌리기 전**, 워커는 아래 형식의 **확인 표**를 메인 채팅으로 반환하고 대기한다:
   - `페이지 | 후보 ID | 원문 | 번역안 | 사전 일치/비고`
   - *(승인 대상이 31개 이상인 대량 화라면, `flux-klein` 개별 제거를 MCP로 돌릴지 당근 앱에서 직접 돌릴지 선택 안내 포함)*
3. 메인 채팅은 표를 사용자에게 보여주고 승인·수정·제외 의견을 받는다.

---

## 3단계 (같은 워커에 `send_message`로 이어서 실행): 블록화(`materialize`) + `flux-klein` 원문 제거

1. 사용자 승인 후 **새 워커를 띄우지 말고**, 기존 `carrot-sfx-worker`의 `conversationId`로 `send_message`를 보내 최종 확정 목록(수정·제외 반영)을 전달한다.
2. 워커는 같은 컨텍스트 안에서 아래를 이어서 완결한다:
   - **3-1. 후보 승인 + 블록화**:
     - 페이지별로 `carrot_prepare_sound_effect_batch` (`review: include` → `apply`, 이어서 `materialize` → `apply`).
     - *서로 다른 페이지는 5~10페이지씩 병렬 호출해 턴 수를 최소화한다.* (`manual-*` 영역은 이미 포함 상태일 수 있으므로 `carrot_get_sound_effects` 확인 후 불필요한 `review` 생략 가능.)
   - **3-2. 효과음 `blockId`만 `flux-klein` 원문 제거** *(사용자가 앱 직접 제거를 선택한 경우 생략)*:
     - 방금 `materialize`로 새로 생성된 `blockId`들만 `carrot_run_page_erasure` (`engine: "local"`, `localModel: "flux-klein"`, `blockId: <newBlockId>`, 최신 `revision`)로 호출하고 `carrot_get_job`으로 완료 확인한다.
     - *로컬 GPU는 1개씩 순차 처리되므로 한 페이지 내 여러 효과음은 순차 호출하며, 기존 LAMA 말풍선은 절대 건드리지 않는다.*
3. 워커는 반영된 효과음 블록 수, `flux-klein` 성공/실패 건수, 번역한 효과음 목록(`원문 → 번역`, 중복 제외)만 압축 요약해 메인 채팅에 반환한다.

---

## 4단계 (메인 채팅): 워커 정리, 최종 보고 및 효과음 사전 갱신 제안

1. 완료된 `carrot-sfx-worker`를 반드시 `manage_subagents(kill)`로 정리한다.
2. 워커가 보고한 효과음 목록을 로컬 파이썬으로 `glossary/sfx-glossary.json`과 대조(0토큰)해 **사전에 없는 신규 망가용 효과음만** 표로 제안하고, 사용자 승인 후 직접 반영한다.
3. 최종 결과를 사용자에게 간결히 전달한다.
