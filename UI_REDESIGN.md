# ChequeCheck V2 — Frontend Redesign

This document records what changed in the frontend redesign, why each decision was made, what the backend does and
does not support, and how to run and verify the result.

**Scope:** frontend only (`frontend/`), plus one optional helper script (`scripts/ui_preview_server.py`).
No backend file, endpoint, schema, permission, pipeline stage or test was changed. All 325 backend tests still pass.

---

## 1. How to run it

### 1.1 Full system (real models), as before

Nothing changed in the start-up procedure:

```powershell
# one-time
powershell -ExecutionPolicy Bypass -File scripts\make_env.ps1      # .env with secrets + the 5 passwords
cd frontend; npm ci; npm run build; cd ..

# every time
powershell -ExecutionPolicy Bypass -File scripts\start_all.ps1     # mock bank :8001 + API/UI :8000
# open http://127.0.0.1:8000/   (log in as uploader / reviewer / checker / bank_admin / auditor; passwords are in .env)
powershell -ExecutionPolicy Bypass -File scripts\stop_all.ps1
```

FastAPI serves the built frontend from `frontend/dist`, so **rebuild after any frontend change**
(`cd frontend; npm run build`).

### 1.2 Frontend development with hot reload

```powershell
# terminal 1: start the backend (start_all.ps1, or the preview server below)
# terminal 2:
cd frontend
npm run dev        # http://localhost:5173 — Vite proxies /auth, /cheques, /review-queue, /checker-queue, /health, /audit to :8000
```

If you use the preview server (port 8765) with `npm run dev`, change `const api` in `frontend/vite.config.ts`
to `http://127.0.0.1:8765` for that session.

### 1.3 UI preview without the ML models (new, optional)

`scripts/ui_preview_server.py` starts the **real** FastAPI app, orchestrator, rules engine, review service,
audit chain and mock bank, but with a **fake extractor** that cycles through four canned readings
(all confident → approved; uncertain amount in words; words ≠ figures; uncertain payee). It starts in a few
seconds and uses its own throwaway database and image store; it never touches `data/app.db`.

```powershell
cd frontend; npm run build; cd ..
venv\Scripts\python scripts\ui_preview_server.py data\ui_preview
# open http://127.0.0.1:8765/  — users: uploader, reviewer, checker, bank_admin, auditor; password "pw-<username>"
```

Upload any reasonably textured image (a real cheque photo works) a few times to populate every status.
Delete `data\ui_preview` to start fresh. Use it only for UI work and demos of the interface: the readings are fake.

### 1.4 Checks

```powershell
cd frontend
npx tsc -p tsconfig.json --noEmit   # type check
npm run build                       # tsc -b + vite build
cd ..
venv\Scripts\python -m pytest -q    # backend suite (325 passed)
```

---

## 2. Decisions to review

These are the places where the requested design and the existing backend did not match. In each case the
backend was left unchanged and the UI was built around what really exists.

| # | Topic | What the backend does | What the UI does |
|---|---|---|---|
| 1 | **"Receiver" role** | Has no `receiver` role. The five roles are `uploader, reviewer, checker, bank_admin, auditor`. The reviewer is the maker in maker-checker. | **Receiver** is a display label for `reviewer` (sidebar, menus, dashboards). Usernames, the JWT, `PERMISSIONS` and every server check are unchanged. Settings shows both names. |
| 2 | **Checker "reject"** | `POST /cheques/{id}/check` accepts only `approve` or `reject`. `reject` **returns the proposal to the review queue** (stage `IN_REVIEW`); it does not reject the cheque. | Two checker actions: **Approve proposal** and **Return to receiver**. To reject a cheque, the receiver proposes *Rejected* and the checker approves it. The panel explains this. A third "reject" button would not match the backend. |
| 3 | **Bank Admin account management** | The main API has no endpoints to list or edit accounts, cheque books, stop payments, Positive Pay or signatures. The mock bank (:8001) is a separate, unauthenticated, per-account, read-only service. | No management screens. **Account checks** (`#/accounts`) shows the real AC-01…AC-06, SG-01 and TM-02 outcomes for every paying-bank cheque, plus mock-bank reachability, with a note on the limitation. The browser never calls the mock bank directly. |
| 4 | **Uploader "My submissions"** | `GET /cheques` is not filtered by submitter and does not return `uploaded_by`. Every role with `read` sees all cheques. | Labelled **Submissions**, with a notice that it shows recent cheques from all uploaders. Per-user filtering needs a backend change. |
| 5 | **Auditor decision replay** | `POST /cheques/{id}/replay` requires `admin`; the auditor gets 403. | The auditor sees a disabled **Re-run & compare** button whose tooltip explains the restriction. Bank Admin can run it; the result dialog says the replay used the **current** models, not the historical environment. |
| 6 | **Notifications page / Assigned to me / Average review time / Priority** | No notification store, assignment, timing or priority fields exist. | Not built. Notifications are in-app toasts and inline messages. Queues are ordered oldest first, as the backend returns them. |
| 7 | **Model registry** | `models/registry.json` is not exposed by the API. Each decision records its `versions`. | **System & models** shows `GET /health` component readiness, audit-chain status, and the versions recorded on the latest decision. |
| 8 | **Dashboard numbers** | `GET /cheques` returns only id, created_at, mode, stage and final_outcome (max 200). The system decision, amount and payee come only from `GET /cheques/{id}`. | Dashboards fetch the list, then resolve details for the newest N cheques (6 requests at a time, cached per stage). Each dashboard says which cheques the numbers cover ("Computed from the 5 most recent cheques…"). No numbers are invented. |
| 9 | **Global audit log fields** | `GET /audit` omits `payload` and `prev_hash`. `GET /cheques/{id}/audit` includes them. | The event drawer fetches the per-cheque audit to show the full payload and previous hash. Chain verification is the server's `verify_chain()` result; the browser does not recompute hashes. |

---

## 3. What changed, by area

### 3.1 Design system (`src/index.css`)

- **Tokens.** Every colour is a CSS variable (`--cc-*`), defined once per theme. `@theme inline` maps the
  variables to Tailwind utilities (`bg-surface`, `text-fg-muted`, `border-line`, `bg-accent-soft`,
  `text-success`, …), so no component hard-codes theme colours.
- **Dark theme (black & navy):** background `#080B12`, secondary background `#0D1422`, surface `#111C2E`,
  elevated surface `#17243A`, accent `#477DEB` / `#244B86`, text `#F1F5FC` / `#9AA9BE`, border `#25344B`.
- **Light theme (white & green):** background `#F7FAF8`, secondary background `#EEF4EF`, surface `#FFFFFF`,
  accent `#188653` / `#246B4A`, text `#17251D` / muted green-grey, border `#DFE9E1`.
- Status colours (success / warning / danger / info / neutral / violet) are defined separately for each theme
  and always appear with an icon and a text label, never colour alone.
- Component classes (`.btn-*`, `.card`, `.input`, `.dt` tables, `.skeleton`, `.dropzone`) live in
  `@layer components`, so Tailwind utilities can still override them.
- Typography: Inter, with tabular numerals for amounts, IDs, dates and metrics. Page titles are 26–28 px.
- Radii: 6 px for small controls, 8–9 px for buttons, 12 px for cards, 16 px for dialogs.

### 3.2 Themes (`src/context/ThemeContext.tsx`, `index.html`)

- Modes are Light, Dark and System. The preference is stored in `localStorage` under `chequecheck.theme`.
- An inline script in `index.html` applies the theme before first paint, so the wrong theme never flashes.
- Changing theme cross-fades colours for about 300 ms. This is skipped when reduced motion is on.
- Switch themes with the sun/moon toggle in the top bar, the user menu, or Settings (which has swatch previews).

### 3.3 Motion

The app uses `motion` (Motion for React), which was already a dependency, plus CSS. No new libraries were added.

| Element | Behaviour |
|---|---|
| Ambient background | Three blurred radial "orbs" drifting on 38–54 s cycles, a masked dot grid, and a 48 s light sweep. Transform-only, so it is cheap to render. Blue in dark mode, pale green in light mode. |
| Page transitions | Fade plus 10 px slide, about 220 ms ease-out. Keyed on the path only, so changing a filter does not replay the transition. |
| Sidebar | Animated width when collapsing (preference is saved), a shared-layout active indicator, and tooltips on icons when collapsed. Below 1024 px it becomes an accessible drawer. |
| Buttons | Hover: lift of 1 px and a glow on primary buttons. Press: `scale(0.98)`. Visible focus ring. Loading: spinner and text, size preserved, repeat clicks blocked. Disabled: dimmed with a not-allowed cursor. |
| Cards | Only clickable cards lift (2 px) and highlight their border. |
| Other | Dropdown, modal and drawer entrances; toasts that slide in and can be dismissed; animated tab and segmented-control indicators; accordions; upload drag state (marching border, icon lift, "Release to upload"); copy-to-clipboard check mark; shimmer skeletons; confidence bars that animate in. |
| Reduced motion | `MotionConfig reducedMotion="user"` plus a CSS media query switch off ambient movement, lifts, shimmer and long transitions. Status feedback stays. |

### 3.4 Application shell (`src/components/layout/`)

- **Sidebar:** logo, role-specific grouped navigation, active indicator, and a user block.
- **Top bar:** breadcrumbs, a live system-health pill (`GET /health` every 45 s; links to System & models),
  the theme toggle, and a user menu with name, role, settings, theme choice and sign out.
- Skip-to-content link, a `<main>` landmark, and an `aria-current` marker on the active item.
- The session ends automatically when the JWT expires. Any 401 response returns to the login screen with a
  "Session ended" message.

### 3.5 Shared components

| Folder | Components |
|---|---|
| `components/common/` | `Button` (variants, sizes, loading), `IconButton` (always labelled, with tooltip), `Card`, `Badge`, `TextInput` / `SelectInput` / `TextArea` (labels, hints, errors, `aria-invalid`), `Segmented`, `Tabs`, `Skeleton`, `EmptyState`, `InlineAlert`, `Tooltip`, `CopyButton`, `KeyValue`; `Modal`, `ConfirmDialog`, `Drawer`, `Menu` (focus trap, Escape to close, focus restored on close, arrow-key menus) |
| `components/display/` | `DataTable` (sortable columns, pagination, sticky header, loading / empty / error states, keyboard-selectable rows, columns hidden by breakpoint), `SearchInput` (press `/` to focus), `FilterChips`, `StatCard`, `StatusBadge` / `DecisionBadge` / `FieldStateBadge` / `CheckOutcomeBadge`, `StackedBar` / `BarList`, `AuditBits`, `chequeColumns` |
| `components/cheque/` | `ChequeImageViewer`, `FieldPanel` (`ExtractedFieldCard`, `ConfidenceIndicator`, `ProvenancePanel`), `ValidationFindings`, `DecisionPanel` and `RiskBand`, `ProcessingTimeline`, `UploadPanel`, `ReplayDialog` |
| `components/review/` | `CorrectionEditor`, `CheckerApprovalPanel` and `OriginalVsCorrected`, `ReviewHistory` |

> The folder is `components/display/`, not `components/data/`. The repo's root `.gitignore` ignores every `data/`
> directory. That keeps such a folder out of git, and Tailwind v4 (which honours `.gitignore`) also skipped its
> classes.

### 3.6 Role dashboards (`src/pages/dashboards/`)

The role comes from the session returned by `POST /auth/login`. There is no role selector in the browser.

| Role | Dashboard content |
|---|---|
| **Uploader** | Greeting; cards for total submitted, processing, approved, needs review and rejected/on hold; a large drag-and-drop upload panel; a recent-submissions table. |
| **Receiver** (`reviewer`) | Cards for awaiting review, returned for revision, incoming today, awaiting checker and human-finalised; a review-queue preview showing *why* each cheque needs review; a "why cheques need review" bar breakdown — click a bar to open the queue filtered to that reason. |
| **Checker** | Cards for pending approvals, pending rejections, checked today, returned to receivers and checked in total; a warning if any queued proposal was made by you; a queue preview highlighting rejection proposals and marking "You". |
| **Bank Admin** | Cards for cheques, awaiting review, awaiting checker, paying-bank cheques, processing and failed; a status distribution; component health plus audit-chain status; account-check failure counts; recent audit activity. |
| **Auditor** | Read-only banner; cards for totals by outcome, human review rate and audit-chain status; outcome distribution; a count of cheques where the human final outcome differs from the system decision; latest audit events. |

### 3.7 Pages and routes (hash routing, `src/lib/router.ts`)

| Route | Page | Who sees it in the UI* |
|---|---|---|
| `#/` | Role dashboard | all |
| `#/upload` | Upload cheque | uploader, bank_admin |
| `#/cheques?view=…` | Cheque list (views: processing, attention, returned, awaiting, checked, final, rejected), with search and mode filter | all |
| `#/cheque/{id}?run=n` | Cheque detail and review / checker workspace | all |
| `#/review?cat=…` | Review queue with reason filters | reviewer, bank_admin |
| `#/checker` | Checker queue | checker, bank_admin |
| `#/audit` · `#/audit/{id}` | Global audit log · per-cheque forensic timeline | auditor, bank_admin |
| `#/accounts` | Account checks | bank_admin |
| `#/system` | System & models / model registry | bank_admin, auditor |
| `#/settings` | Profile & settings | all |

\* Hiding a page is only a convenience. Every API call is still authorised by the server. A role opening a URL it
cannot use sees a "Not available for your role" page, and the server returns 403 anyway (checked in §5).

### 3.8 The cheque detail page (`src/pages/ChequePage.tsx`)

- **Header:** cheque ID (short form, plus the full ID with a copy button), status, mode, submission time,
  run selector (original / receiver corrections / re-runs), Audit trail link, Re-run & compare (Bank Admin),
  and Download report (`GET /cheques/{id}/report.pdf`, with a loading state).
- **Processing timeline:** RECEIVED → QUALITY_OK → PREPROCESSED → DETECTED → EXTRACTED → VALIDATED → DECIDED,
  then IN_REVIEW / REVIEWED / CHECKED when they occur. It is built **only** from SSE stage events; a stage is
  marked complete only when its event has arrived. Horizontal on desktop, vertical on mobile.
- **Decision panel:** system decision, or the human final outcome alongside the original system decision; the
  deciding rule in plain words plus its ID and precedence step; reasons; return reasons; release date; the
  pending proposal. It always ends with the not-verified disclaimer ("No issue detected does not mean the
  cheque is authentic").
- **Risk:** the low / medium / high band, labelled **"Uncalibrated risk assessment"**, with its reasons. There is
  no numeric score.
- **Recorded versions:** pipeline, rules, detector and threshold versions for that decision.
- **Image viewer:** zoom by buttons, Ctrl/⌘ + scroll or the `+` / `-` keys; pan by drag (mouse, touch or pen) or
  arrow keys; fullscreen; overlays on/off; labelled boxes in original-image coordinates. Box styles: solid =
  confident; dashed = uncertain, not read, or template-fallback region. Clicking a box selects and expands
  that field card.
- **Extracted fields:** value (account numbers masked), state badge, confidence bar. "No model score" is shown
  when confidence is null, never 100%, and human-entered values show "Entered by receiver". Expanding a card
  shows the crop preview, the human correction (original value struck through, who changed it and why),
  model IDs, raw output, top candidates, processing steps and notes.
- **Validation findings:** grouped into image quality, extraction consistency, instrument rules, account
  checks, signature checks, and tampering & behaviour. Each check shows its plain-English name, rule ID, a
  plain-language explanation, the backend reason, outcome, required/optional and hard-rule flag. **Not checked
  uses a dashed neutral badge and the text "this is NOT a pass".** Failed and not-checked groups open by
  default.
- **Layout:** three panels at ≥1760 px; two columns (image + fields on the left, action panel on the right)
  between 1100 and 1760 px; tabs below 1100 px. Each panel is rendered once, so form state is never duplicated.

### 3.9 Receiver (maker) workflow — `CorrectionEditor`

1. Fields that are not confident open for correction automatically; any other field can be opened.
2. Every correction needs a reason. Inputs are checked against the same formats the server enforces
   (amount in rupees, converted to integer paise with BigInt maths; `YYYY-MM-DD`; 9–18-digit account;
   IFSC pattern; 6-digit cheque number). Amounts show a live preview in ₹.
3. Choose a proposed decision (Approved / Rejected / On hold) and give a reason.
4. A confirmation dialog shows every change as before → after, plus the consequence.
5. On success, a completion screen shows the proposal, the system decision after corrections, and the final
   outcome or "sent to checker". On error, every input is kept and the server's message is shown inline.
6. Leaving the page with unsaved edits asks for confirmation (hash navigation and browser unload).

### 3.10 Checker workflow — `CheckerApprovalPanel`

- Shows the original system decision → the receiver's proposal → the system decision recomputed on the
  corrected values; the receiver's explanation with name and time; an **original-vs-corrected** table; and the
  full review history.
- **Maker-checker:** if the logged-in user proposed this cheque, a red notice appears and both actions are
  disabled. The server also refuses (409, confirmed in testing).
- Both actions require a reason and a confirmation dialog that states the consequence. Finalising cannot be
  undone from the interface.
- High-value amounts (≥ ₹1,00,000, the server's `checker_amount_limit_paise`) are highlighted in the queue.

### 3.11 Upload workflow — `UploadPanel`

Drop or browse → type and size checked before upload (PNG / JPG / JPEG / PDF, ≤ 10 MB) → preview with remove
and rotate → mode (Presenting / Paying bank, the two modes the backend accepts) → **real upload progress**
(XHR bytes sent) → live pipeline over SSE, using the `events_token` returned by `POST /cheques` → completion
screen with the cheque reference and a copy button. The page **never navigates automatically**; you choose
"View results".

SSE handling (`hooks/useChequeEvents.ts`): de-duplicates the history the server replays on reconnect; fetches a
fresh token (`POST /auth/events-token`) and reconnects with backoff up to 4 times; reports
Live / Reconnecting / Unavailable; stops at `done`.

### 3.12 Audit workflow

- **Audit log:** up to 1000 newest events, filterable by date range, actor, action, event type, and search by
  cheque ID / event number / hash. Sortable and paginated. Clicking an event opens a drawer with all fields,
  current and previous hash (with copy buttons), server chain status, a warning for rows after a break, and the
  pretty-printed payload.
- **Cheque audit timeline:** chronological, colour-and-icon coded (human vs system, broken rows), filterable
  (human actions / stages / system decisions), with expandable payloads and hashes.
- Every auditor page carries a persistent read-only banner. The auditor is offered no action that changes data.

---

## 4. Golden rules — where they are applied

**Shneiderman's eight golden rules**

| Rule | Where it shows up |
|---|---|
| 1. Consistency | One token set, one `Button` / `Badge` / `DataTable` / dialog implementation; the same action looks the same for every role; all wording comes from `format.ts`. |
| 2. Universal usability | Responsive from 390 px to wide screens; drawer navigation on small screens; tabbed workspace on tablet and phone; keyboard operation throughout; buttons are at least 32 px tall. |
| 3. Informative feedback | Toasts for upload, received, processing complete, review submitted, checker action, report downloaded and errors; live SSE timeline; health pill; loading and disabled states on every button. |
| 4. Closure | Upload → processing → completion screen; review → corrections → confirmation → completion; checker → examination → confirmation → finalised or returned screen. |
| 5. Error prevention | File checks before upload; format checks on corrections; required reasons; confirmations for consequential actions; repeat clicks blocked; maker-checker notice with actions disabled; unsaved-changes guard. |
| 6. Easy reversal | Undo / Cancel per correction; dialogs cancellable (Escape or the Cancel button); inputs kept after server errors; checker can return items. Final outcomes and audit events are not reversible, which matches the backend. |
| 7. Internal locus of control | No automatic navigation or submission; filters, sorting, zoom, theme, sidebar and panels are user-controlled; refreshes never clear what you typed. |
| 8. Short-term memory load | Cheque ID on every detail page and dialog; breadcrumbs; proposal and corrections shown next to the originals for the checker; rule names in plain words with the ID beside them; review reasons visible in the queues. |

**Mandel's three golden rules**

| Rule | Where it shows up |
|---|---|
| Place users in control | User-chosen theme, filters, sorting, zoom/pan/fullscreen, collapsible sidebar and sections, cancellable flows, you decide when to open results. |
| Reduce memory load | Context kept on screen: cheque ID, current stage, proposal, original vs corrected, deciding rule explained, helpful empty states, meaningful navigation labels. |
| Make the interface consistent | Shared shell and component library across all five roles; consistent status badges (icon + text), tables, dialogs, notifications and motion. |

---

## 5. Verification performed

1. **Type check and build:** `tsc --noEmit` reports no errors; `npm run build` succeeds. Pages are lazy-loaded
   (largest page chunk: cheque page, about 56 kB).
2. **Backend regression:** the full `pytest` suite passes — **325 passed**.
3. **Endpoint flow test** against an isolated server (the setup now in `scripts/ui_preview_server.py`),
   exercising every call the UI makes — all passed:
   - login for all 5 roles; a wrong password returns 401
   - upload in both modes
   - SSE: full stage sequence with the upload token; `events-token` for another role; a bad token returns 401
   - list, image and PDF report
   - review queue → receiver proposal with a correction → checker queue shows the maker's name
   - review history includes the corrections
   - `bank_admin` checking their own proposal is refused (409, "different user")
   - checker return → item back in the review queue → re-proposal → checker approve → final outcome recorded
   - per-cheque and global audit; chain verified
   - health
   - replay diff with the "current models" note
   - server refusals that match what the UI hides: uploader → review queue 403; reviewer → checker queue 403;
     checker → audit 403; auditor → replay 403; auditor → check 403
4. **Visual check in headless Chrome:** every role's pages captured in both themes at 1440–1600 px, plus login
   and mobile (390 px) captures of the dashboard, navigation drawer and review workspace. **No console errors
   or uncaught exceptions** across all pages.

Not verified automatically: the real ML pipeline end-to-end through the browser (it needs the models loaded),
screen-reader behaviour beyond semantic markup and ARIA, and browsers other than Chromium.

---

## 6. Known limitations and suggested next steps

These need **backend** work (deliberately not done, to keep the security model and API unchanged):

- Return `uploaded_by` in `GET /cheques` and filter it for uploaders → a true "My submissions" view and
  per-user restriction.
- Read-only, admin-protected proxy endpoints for mock-bank accounts, stop payments, Positive Pay and signature
  metadata → real Bank Admin management screens.
- A server-side summary endpoint (counts by outcome, review timings) → dashboards that don't need detail calls
  and could show average review or check times.
- Expose `models/registry.json` → a full model-registry page.
- Optionally allow `auditor` to run replays, if that is intended.

Frontend notes:

- Dashboards resolve details for the newest 40–120 cheques. With very large databases, a summary endpoint would
  be more efficient.
- The fake preview server's readings are canned; use `start_all.ps1` for any demonstration of model accuracy.

---

## 7. File map

```
frontend/
  index.html                    no-flash theme script, favicon
  src/
    main.tsx  App.tsx           providers; routing, auth, session expiry, permission guard, page transitions
    api.ts                      typed client (real schemas), session + JWT expiry, friendly errors, XHR upload progress
    format.ts                   ALL wording: labels, rule names, status derivation, plain-language explanations
    index.css                   design tokens (both themes), ambient background, component layer, reduced motion
    context/                    ThemeContext, ToastContext
    lib/                        router (hash, query, unsaved-changes guard), roles (navigation per role)
    hooks/                      useAsync/useDebounced/useBlobUrl, useChequeEvents (SSE), useChequeSummaries, useMedia
    components/common/          buttons, inputs, cards, badges, tabs, tooltip, modal/confirm/drawer/menu
    components/display/         DataTable, filters, stat cards, status badges, distribution bars, audit bits
    components/layout/          AppShell (sidebar, topbar, drawer, user menu, health), Brand, Page helpers
    components/cheque/          image viewer, fields/provenance, findings, decision/risk, timeline, upload, replay
    components/review/          correction editor, checker panel, review history
    pages/                      Login, Upload, Cheques, Cheque, ReviewQueue, CheckerQueue, AuditLog, ChequeAudit,
                                System, Accounts, Settings, dashboards/{Uploader,Receiver,Checker,Admin,Auditor}
scripts/ui_preview_server.py    optional: real API with a fake extractor for UI work (no models, throwaway DB)
```

Removed (replaced by the files above): `components/ui.tsx`, `ChequeParts.tsx`, `ImageOverlay.tsx`,
`ReviewForm.tsx`, `pages/HomePage.tsx`, `ReviewQueue.tsx`, `CheckerQueue.tsx`, `AuditPage.tsx`. Their behaviour
(overlay, provenance, review and checker forms, replay diff, audit timeline) was carried into the new components.
