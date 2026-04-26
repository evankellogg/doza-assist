---
title: "Phase A — Headless Foundation for Final Cut Integration"
status: active
created: 2026-04-26
updated: 2026-04-26
owner: doza-assist
---

## 1) Problem Frame

Current UI and behavior are tightly coupled in `templates/project.html` (large inline script + direct DOM mutation + cross-tab global state).
This coupling slows feature work, makes regression risk high, and blocks clean reuse of Doza logic in future shells (React UI, native macOS shell, or Final Cut-adjacent extension workflows).

Phase A goal: create a **headless-friendly boundary** without changing user-visible behavior.

## 2) Phase A Objective

Refactor Doza into:

1. **Core application services** (story/clip/chat/label orchestration) independent of templating concerns.
2. **Stable API contracts** for UI-facing operations.
3. **Thin web layer** (`app.py` routes + template hydration) that delegates behavior.

Outcome: same product behavior, lower coupling, clear foundation for plugin-oriented architecture.

## 3) In Scope

- Extract domain/application logic currently embedded in `templates/project.html` + `app.py` route handlers into service modules.
- Define explicit request/response schema contracts for key features.
- Introduce server-side API shape that a non-Jinja client can consume.
- Keep FCPXML pipeline behavior unchanged (regression firewall).

## 4) Out of Scope (Phase B+)

- Migrating UI to React/Vue.
- Building native Final Cut plugin shell.
- Replacing Flask.
- Major UX redesign.

## 5) Success Criteria

- All existing tests pass.
- New contract tests validate extracted endpoints/services.
- No behavior regressions for: transcript interaction, clip library, chat flow, story builder, and FCPXML export.
- `app.py` route handlers become orchestration-only (thin controller style).

## 6) Architecture Decisions

1. **Keep Flask runtime and packaging model** in Phase A (no installer/DMG churn).
2. **Service-first extraction** under repo modules (no framework rewrite first).
3. **Contract-first API hardening** for features currently tied to template globals.
4. **Preserve existing FCPXML generation path** (`fcpxml_export.py` + `exporters/fcpxml.py`) and treat as stable core.

## 7) Implementation Units

### Unit A1 — API Contract Layer

**Goal**: introduce typed/validated payload boundary for UI-facing operations.

**Files**

- `app.py`
- `model_config.py` (if reused for schema constants)
- `preferences.py` (contract touchpoints as needed)
- `doza_assist/api_contracts.py` (new)

**Changes**

- Define payload models (plain dataclass/TypedDict or Pydantic-style if dependency approved) for:
  - labels CRUD payloads
  - story build payloads
  - chat request/response payloads
  - export request payloads
- Centralize response envelope conventions (`ok`, `error`, `data`).

**Tests**

- `tests/test_api_contracts.py` (new)
- Extend:
  - `tests/test_chat_prompt_structure.py`
  - `tests/test_story_builder.py`

**Acceptance checks**

- Invalid payloads fail consistently with explicit error messages.
- Existing successful requests remain unchanged in behavior.

---

### Unit A2 — Service Extraction from Route Handlers

**Goal**: move non-trivial business logic out of `app.py` routes into services.

**Files**

- `app.py`
- `doza_assist/services/` (new package)
  - `doza_assist/services/chat_service.py`
  - `doza_assist/services/clips_service.py`
  - `doza_assist/services/story_service.py`
  - `doza_assist/services/project_service.py`

**Changes**

- Route handlers only:
  1. parse request,
  2. call service,
  3. map result to response.
- Keep file I/O and metadata persistence logic behind service functions.

**Tests**

- `tests/test_services_chat.py` (new)
- `tests/test_services_story.py` (new)
- `tests/test_services_clips.py` (new)
- Extend existing endpoint tests to assert delegation behavior.

**Acceptance checks**

- Service functions are callable without template rendering context.
- Route complexity drops (measurable by line count/branch count).

---

### Unit A3 — UI State Hydration Boundary

**Goal**: reduce server-template coupling by formalizing page bootstrap state.

**Files**

- `templates/project.html`
- `app.py`
- `static/` (add bootstrap helper if needed)
  - `static/project_bootstrap.js` (new, optional)

**Changes**

- Move ad-hoc globals into one serialized `PROJECT_BOOTSTRAP` payload.
- Keep legacy global aliases temporarily for compatibility.
- Document schema used by UI for future React/native client parity.

**Tests**

- `tests/test_project_bootstrap_payload.py` (new)
- Extend:
  - `tests/test_chat_history.py`
  - `tests/test_analysis_normalize.py`

**Acceptance checks**

- `project.html` loads from a single canonical bootstrap object.
- Backward compatibility preserved for existing inline handlers in Phase A.

---

### Unit A4 — FCPXML Boundary Stabilization (No behavior change)

**Goal**: lock in export/ingest behavior while surrounding layers are refactored.

**Files**

- `fcpxml_export.py`
- `exporters/fcpxml.py`
- `doza_assist/fcpxml/parser.py`
- `doza_assist/fcpxml/writer.py`

**Changes**

- No functional rewrite.
- Add explicit regression fixtures + golden output checks to guarantee parity.

**Tests**

- Extend:
  - `tests/test_fcpxml.py`
  - `tests/test_fcpxml_writer.py`
  - `tests/test_fcpxml_ingest.py`
  - `tests/test_fcpxml_timeline_audio.py`

**Acceptance checks**

- Export output remains structurally equivalent for known fixtures.
- Ingest/round-trip behavior unchanged.

## 8) Sequencing

1. **A4 first**: lock the regression firewall for FCPXML behavior.
2. **A1**: codify payload contracts so extraction has stable boundaries.
3. **A2**: extract services from route handlers.
4. **A3**: formalize UI bootstrap payload and reduce coupling.
5. Full test pass and manual smoke checks.

## 9) Risks and Mitigations

- **Risk**: hidden behavior in inline JS assumptions.
  - **Mitigation**: compatibility aliases + bootstrap contract tests.

- **Risk**: route extraction breaks persistence semantics.
  - **Mitigation**: characterize current behavior with tests before refactor.

- **Risk**: FCPXML regressions while touching adjacent logic.
  - **Mitigation**: run FCPXML golden fixtures on every Phase A change.

## 10) Verification Matrix

### Automated

- Run targeted suites:
  - chat-related tests
  - story-builder tests
  - FCPXML test group
  - new service and contract tests
- Final full `tests/` run.

### Manual smoke

- Create/open project, transcribe sample, label clips, run chat clip extraction, build story, export FCPXML, re-import into Final Cut.

## 11) Exit Criteria for Phase A

Phase A is complete when:

- service layer exists and is used by route handlers,
- payload contracts are explicit and tested,
- `project.html` uses canonical bootstrap payload,
- FCPXML behavior is regression-guarded,
- no user-visible feature regressions.

## 12) Phase B Preview (Not included here)

- Optional React UI migration against the stable API/bootstrap contract.
- Native shell exploration for Final Cut workflow integration.
