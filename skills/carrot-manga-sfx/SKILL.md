---
name: carrot-manga-sfx
description: >-
  당근(Carrot) MCP를 통해 만화 챕터의 효과음(SFX) 후보(자동 FX + 수동 추가 영역)를
  로컬 OCR(carrot_run_selection_ocr)로 0이미지토큰 추출하고, 효과음 사전 기준으로 번역한 뒤
  사용자 표 확인을 거쳐 효과음 블록 생성(materialize) 및 FLUX(flux-klein) 개별 원문 제거까지 수행한다.
  사용자가 "효과음 번역해줘", "SFX 번역", "효과음 처리", "효과음 플럭스로 지워줘" 등을 요청할 때 활성화한다.
---

# Carrot Manga SFX Translation & FLUX Erasure (0이미지토큰 OCR + 표 확인 후 반영)

대사(`6·8(LAMA)·9·10`) 작업이 끝난 뒤, **효과음 후보(`FX*` + 수동 `manual-*`)만 분리해** 번역·블록화·`flux-klein` 원문 제거를 수행하는 초저토큰 워크플로우다.

- **1~3단계 (추출 · 로컬 OCR · 번역표 작성)**: 현재 에이전트가 직접 수행.
- **사용자 확인 게이트 (필수)**: 당근에 반영하거나 FLUX를 돌리기 전, 반드시 **`페이지 | 후보 ID | 원문 | 번역안`** 표를 보여주고 사용자 승인(수정·제외 반영)을 받는다.
- **4~5단계 (반영 · FLUX 원문 제거 — 컨텍스트·개수 기준 분기)**:
  - **새 채팅(짧은 컨텍스트) & 승인 대상 30개 이하**: 별도 서브에이전트 없이 **직접 실행**한다. (당근 MCP ~170개 스키마 재로딩 방지)
  - **이미 대화가 길어진 채팅이거나 승인 대상 31개 이상**: 매 턴 긴 대화 히스토리 재전송·폴링 누적을 막기 위해 `carrot-sfx-applier` (`Gemini Helium (Low)`) 1회성 워커로 격리 실행(완료 즉시 `kill`)한다. *(31개 이상 대량 화는 `materialize`만 끝내고 원문 제거를 당근 앱에서 일괄 실행할지도 사용자에게 선택권을 준다.)*

---

## 1단계: 로컬 파이썬 0토큰 후보 추출

1. 대상 챕터가 불명확하면 후보 목록 조회:
   ```powershell
   python "%USERPROFILE%\.gemini\config\skills\carrot-manga-sfx\extract_sfx.py" --list
   ```
2. 대상 챕터의 미처리 효과음 후보(`auto` + `manualRegions`, 기존 대사 중복 자동 제외)와 원본 픽셀 좌표를 scratch JSON으로 추출 (**0토큰**):
   ```powershell
   python "%USERPROFILE%\.gemini\config\skills\carrot-manga-sfx\extract_sfx.py" --chapter <chapterId> --out "<scratch>/sfx_<chapterId>.json"
   ```

---

## 2단계: 로컬 OCR 일괄 실행 (`carrot_run_selection_ocr`, 이미지 토큰 0)

1. `carrot_get_work_context`와 `carrot_get_chapter_review`로 최신 `contextRevision` 및 후보가 있는 페이지들의 `revision`을 확보한다.
2. 추출된 후보들을 **최대 20페이지 / 100개 타깃** 청크로 묶어 `carrot_run_selection_ocr` (`allowAssetDownloads: true`, `targets: [{ kind: "region", regionId, sourceRect }]`)을 호출한다.
   - 로컬 번역 모델(LLM)은 실행되지 않고 순수 로컬 OCR만 돌아가며, 이미 `8. 원문 제거`가 끝난 뒤에도 원본 이미지에서 읽는다.
3. `carrot_get_job` 폴링으로 완료 확인 후 `carrot_get_selection_analysis`로 OCR 텍스트를 조회한다.
4. **OCR 빈칸·심한 깨짐 보완 (최소 이미지 원칙)**:
   - OCR 결과가 비어 있거나 명백히 깨진 후보만 골라 `--sheet` 옵션으로 **라벨 붙은 모음 시트 1장**을 생성해 `read_file`로 판독한다:
     ```powershell
     python "%USERPROFILE%\.gemini\config\skills\carrot-manga-sfx\extract_sfx.py" --chapter <chapterId> --sheet "<scratch>/sfx_fallback.png" --only "05.png:FX001,19.png:FX002"
     ```
   - 모든 후보가 OCR로 깔끔히 읽혔다면 이미지 생성을 생략한다 (0장).

---

## 3단계: 번역표 작성 및 사용자 승인 대기

1. 로컬 효과음 사전(`glossary/sfx-glossary.json`)과 해당 화의 작품 문맥을 기준으로 모든 효과음을 번역한다.
2. 사용자에게 아래 형식의 **확인 표**를 제시하고, 수정·제외할 항목이 있는지 물어본다 (승인 전 반영/제거 절대 금지):
   - `페이지 | 후보 ID | 원문 | 번역안 | 사전 일치/비고`
   - *(만약 승인 대상이 30개 초과인 대량 화라면, `FLUX` 개별 제거를 MCP로 돌릴지 당근 앱에서 직접 돌릴지도 함께 확인한다.)*

---

## 4단계 (승인 후): 블록화(`materialize`) + `flux-klein` 원문 제거

1. **실행 경로 분기**:
   - **새 채팅(짧은 컨텍스트) & 30개 이하**: 서브에이전트 없이 현재 에이전트가 아래 4-1, 4-2를 **직접 실행**한다.
   - **이미 대화가 긴 채팅이거나 31개 이상**: `define_subagent`로 `carrot-sfx-applier` (`EnableMCPTools: true`, `EnableWriteTools: false`)를 정의(기존 있으면 재사용)하고 `Model: "Gemini Helium (Low)"`로 1회성 격리 실행한다. 완료 후 반드시 `manage_subagents(kill)`로 정리한다.
2. **적용 순서**:
   - **4-1. 후보 승인 + 블록화**:
     - 페이지별로 `carrot_prepare_sound_effect_batch` (`command: { kind: "review", decisions: [{ regionId, action: "include" }], additions: [] }` → `apply`, 이어서 `command: { kind: "materialize", entries: [{ regionId, sourceText, translatedText, allowOverlap: false }] }` → `apply`).
     - *서로 다른 페이지는 병렬 호출(한 번에 5~10페이지씩)해 턴 수를 최소화한다.* (단, 같은 페이지의 `review` → `materialize`는 최신 `revision`/`reviewRevision`으로 순차 실행. `manual-*` 영역은 이미 포함 상태일 수 있으므로 `carrot_get_sound_effects` 또는 `materialize` 응답에 따라 불필요한 `review` 생략 가능.)
   - **4-2. 효과음 `blockId`만 `flux-klein` 원문 제거**:
     - 방금 `materialize`로 새로 생성된 `blockId`들만 `carrot_run_page_erasure` (`engine: "local"`, `localModel: "flux-klein"`, `blockId: <newBlockId>`, 최신 `revision`)로 호출하고 `carrot_get_job`으로 완료 확인한다.
     - *주의: 로컬 GPU는 1개씩 순차 처리되므로 한 페이지 내 여러 효과음은 순차 호출하며, 기존 LAMA 말풍선은 절대 건드리지 않는다.*

---

## 5단계: 결과 보고 및 효과음 사전 갱신 제안

1. 반영된 효과음 블록 수와 `flux-klein` 원문 제거 성공/실패 건수를 간결히 보고한다.
2. 이번 화에서 번역한 효과음을 로컬 파이썬으로 `glossary/sfx-glossary.json`과 대조(0토큰)해 **사전에 없는 신규 망가용 효과음만** 표로 제안하고, 사용자 승인 후 직접 반영한다.
