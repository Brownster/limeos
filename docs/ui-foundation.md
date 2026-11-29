# UI foundation

The web UI's shell, look and pages follow the previous app (pi-health), as
architecture decision A06 intended: Overview, Containers, Stacks, Storage and
Alerts in one app shell. This is the one current guide to how it is built and
how to change it.

## Dependencies: none added

The UI keeps React and React DOM as its only runtime dependencies. Tailwind,
lucide-react and react-router were considered and left out:

- **Styling.** The existing feature components are styled by semantic class
  names (`.job-row`, `.container-logs`, `.schedules-table`), and tests select
  by those names. Adding Tailwind would have meant two styling systems side by
  side. Plain CSS on design tokens (below) gives the previous app's look and
  keeps one system.
- **Icons.** About twenty icons, drawn on lucide's 24 px grid as inline SVG in
  `src/ui/icons.tsx` (ISC notice kept there). lucide-react would add a
  dependency for that.
- **Routing.** Five pages and two sub-pages. `src/app/router.tsx` (history
  API, about 40 lines) and `src/app/routes.ts` (the table and path parsing,
  unit tested) cover them, plus aliases and unknown paths.
- **Result.** `npm audit` stays clean, nothing new to pin, CSP unchanged. The
  bundle went from 265 KB JS / 8 KB CSS (79 / 2.4 KB gzip) before the shell
  to 388 KB / 61 KB (115 / 11 KB gzip) with all five pages. The previous app
  shipped 718 KB of JS.

Add a dependency only for something we cannot reasonably write and test
ourselves. Pin it to an exact version and say why in the commit.

## Files

| Path | What |
| --- | --- |
| `src/ui/tokens.css` | Colour, type and spacing tokens; base element styles (buttons, inputs, focus, reduced motion) |
| `src/ui/primitives.tsx` + `.css` | Card, CardTitle, Badge, StatusBadge, MetricBar, PageHeader, RefreshControl, StateMessage, Stat, `.segmented` |
| `src/ui/icons.tsx` | `<Icon name="…" />` |
| `src/ui/copy.tsx` | `CopyValue` / `CopyButton`: an ID, digest or path as selectable code with a copy button |
| `src/ui/parts.css` | `.summary-band` (a strip of labelled figures), `button.compact` (quiet secondary action, still 44 px), `details.card-disclosure` (a quiet disclosure inside a card) |
| `src/ui/format.ts` | Percent, °C, bytes, durations, clock and age. Unknown is always the word "Unknown", never 0 |
| `src/ui/error-copy.ts` | `describeError(error, subject)` returns friendly copy and keeps the server reference |
| `src/app/routes.ts` | The route table, aliases, `parseRoute`, nav entries by role, document titles |
| `src/app/router.tsx` | `usePathname`, `navigate`, `<Link>`, `subscribe` (every navigation, query-only ones too) |
| `src/app/links.ts` | `containerHref`, `stackHref`, `stackAnchor`: the only place cross-page links are spelled |
| `src/app/Shell.tsx` + `shell.css` | Sidebar, top bar, drawer, account and sign-out |
| `src/app/overview-data.tsx` | `OverviewProvider` / `useOverview()`: the one observation stream |
| `src/app/live-status.ts` | Whether the observations are live, polling, reconnecting or offline |
| `src/pages/*` | One file per page; `Pages.tsx` maps route to page |
| `src/overview/*` | Overview model (thresholds, health, counts), parts, history charts |
| `src/containers/*` | Containers page: `container-model.ts` (filters, the one "needs attention" rule, grouping, images, URL state), `ContainerList` (table from 1280 px, cards below), `ContainerDetail` (drawer), `LifecycleDialog`, `LogsDialog`, `OperationsList`, `use-container-jobs.ts`, `containers.css` |
| `src/stacks/*` | Stacks page: `stack-model.ts` (status, member names, jobs on cards), `StackCard.tsx`, `stacks.css` |
| `src/storage/*` | Storage page: `storage-model.ts` (disk tree, summary, inventory facts), `inventory-client.ts`, `StorageView.tsx`, `storage.css`; `StorageMounts` |
| `src/ObservationView.tsx` | `SourceList` and `HistoryTable` (the Overview's sources and history numbers) |
| `src/style.css` | The older feature components (alerts, schedules, policy, resolution, mounts), on tokens |

## Tokens

Use the semantic names and never a literal colour (`grep` for `#` and `rgb(`
in what you touch: there should be none outside `tokens.css`).

- Surfaces: `--bg`, `--sidebar`, `--surface` (cards), `--surface-2` (hover,
  table heads), `--surface-3`, `--overlay`.
- Lines: `--border`, `--border-strong`, `--border-hover`, `--divider`.
- Text: `--text`, `--text-muted`, `--dim`. `--dim` is the quietest colour
  that still meets 4.5:1 on every surface. `--dim-decor` is for marks only,
  never text.
- Brand: `--accent` (lime), `--accent-hover`, `--accent-fg`, `--accent-soft`,
  `--accent-line`.
- Status: `--success`, `--warning`, `--danger`, `--info`, each with a
  `-soft` fill. `--warning-line`, `--danger-line` and the `-hover` variants
  are for bordered buttons.
- Type: `--font-sans` and `--font-mono` (IBM Plex when installed; no
  webfonts). The scale runs `--text-2xs` 10 px (axes), `--text-xs` 11 px
  (labels, badges), `--text-sm` 13, `--text-md` 14 (body), `--text-lg` 16
  (card titles), `--text-xl` 20 (metric values) to `--text-2xl` 22 (page
  titles). Titles, labels and numbers are mono; prose is sans.
- Shape: `--radius-sm`/`--radius`/`--radius-lg`, `--gap`, `--touch` (44 px:
  the minimum height for anything you can press), `--shadow`.

Tone classes: `tone-text-{tone}`, `tone-bg-{tone}`, and `.ui-badge.tone-{tone}`,
where tone is `neutral | accent | success | warning | danger | info`.

## Primitives

- `PageHeader title description status actions`: every page starts with one.
  Its `<h1>` takes focus after navigation (`data-page-title`).
- `Card` / `CardTitle`: a bordered surface. `.panel` is the same surface for
  feature components that bring their own headings.
- `Badge` / `StatusBadge`: the label is the meaning; the colour and dot are
  cues. Never use a badge with colour alone.
- `MetricBar value tone label valueText`: a 0–100 bar (`role=progressbar`).
  An unknown value draws a hatched empty track and announces "Unknown".
- `RefreshControl`: the live state ("Live", "Updating every 30 s",
  "Reconnecting", "Offline"), "Updated HH:MM:SS" and a refresh button. Use
  `<OverviewRefresh />` on pages backed by the overview.
- `StateMessage kind=loading|empty|error|unavailable`: one way to say
  "loading", "nothing here", "couldn't read" and "not set up". Pass `error`
  and `subject` for friendly copy, `onRetry` for a retry button. The server's
  message, code and reference stay under "Details for support". Do not show
  `message · code · reference` as a headline.
- `.segmented` with `aria-pressed` buttons: range and filter switches.

## Routing

`routes.ts` holds every route: `/`, `/containers`, `/stacks`, `/storage`,
`/alerts`, `/alerts/schedules`, `/alerts/policy`. Trailing and repeated
slashes and case are normalised. The previous app's paths redirect: `/system`,
`/disks`, `/pools`, `/mounts` and a few others. Anything else shows "Page not
found" with links. Caddy serves `index.html` for every non-file path
(`try_files {path} /index.html`), so every route survives reload and deep
links. A signed-out deep link shows the sign-in page and then that page.

### Adding a page

1. Add a `RouteDef` to `routes` in `src/app/routes.ts`. Give it `nav` if it
   belongs in the sidebar, `section` for the sidebar entry it highlights, and
   `manageOnly` if it only edits.
2. Write `src/pages/YourPage.tsx` taking `PageProps` (`session`, `expired`,
   `reauthenticate`). Start with `<PageHeader>`. Put feature components in a
   `<div className="panel">`.
3. Add it to the switch in `src/pages/Pages.tsx`.
4. Add the path to the routes test in `tests/ui-foundation.test.mjs`, and to
   `PAGES` in `tests/frontend/shell.py` if it is in the sidebar.

Link with `<Link to="/path">`, which keeps ctrl- and middle-click behaviour.
Navigate in code with `navigate("/path")`.

### Cross-page links

Spell them only with `src/app/links.ts`:

- **One container:** `containerHref(name)` = `/containers?container=<name>`,
  which opens the Containers page with that container's detail drawer.
  Stack-card members, standalone and unattributed containers on Stacks, the
  Overview's "Needs attention" rows and its banner issues use it.
  `?search=` (an earlier spelling) is read as the filter `q=`.
- **One stack:** `stackHref(project)` = `/stacks#stack-<Compose project>`. The
  Stacks page scrolls to and focuses that card once it is drawn; the shell
  leaves focus alone when a navigation has a `#part`. The Containers group
  headings and the drawer's stack field use it.
- The Containers page keeps its view in the query (`filter`, `q`, `group`,
  `sort`, `container`) with `replaceState`, and re-reads it on Back/Forward
  and on any in-app link to `/containers?…` while it is open.
- `tests/frontend/integration.py` clicks each of these links and checks
  where it lands. Add a case when you add a link.

## Sharing the overview data

`OverviewProvider` (mounted once in `main.tsx`) owns the only
`/api/v1/observations/stream` EventSource and the 30 s `GET /overview`
fallback. A session may hold only two streams, so **never open another stream
or add a poll for overview data.** Call `useOverview()` instead:

```ts
const { value, error, live, updatedAt, refresh, refreshKey, now } = useOverview();
```

- `value` is the last good `Overview` (null until the first one arrives).
  `error` is the last failed read; it clears on the next success. When both
  are set, show the value and say it may be out of date
  (`<OverviewPending />` does this).
- `refresh()` re-reads now and bumps `refreshKey`. Use `refreshKey` as an
  effect dependency to re-read your page's own data on a manual refresh.
- `now` ticks every 5 s with no network, for ages and freshness checks.
- The stream ends every 25 s by design. `live-status.ts` keeps "Live" for
  20 s after the last snapshot, so the rotation never shows "Reconnecting".
  The fallback poll is skipped while the stream delivers. A stream the
  browser gave up on is retried at most once per 30 s.

Derive page facts from `value` with pure functions in a `*-model.ts` that
node tests import directly (see `src/overview/overview-model.ts`). A model may
import another pure model with an explicit `.ts` specifier (tsconfig allows
it, node strip-types needs it). Rules already there:

- **"Healthy" is earned.** A stale, unavailable or missing source (host,
  storage, pools and docker are always expected), a source warning that
  marks a gap (shown as written; informational ones such as "<device> is
  mounted at N paths" are shown on Storage instead, `informationalWarning`),
  an old observation, missing host metrics or a truncated
  Engine list (the reader keeps 64 containers; `engineTruncation`) make the
  summary partial and say why. Thresholds and container issues are judged
  only on current readings.
- **Stale is last known.** A value whose source is stale or unavailable is
  shown with its age and a neutral tone, never a status colour: metric
  cards, Storage's root filesystem, Containers' header and pills, Overview
  workloads. Use `sourceReading` (overview-model) or `dockerSource`.
- **No claim from absence.** With a truncated or stale container list, no
  rule may rest on a container not being listed (no stopped-beside-running
  note, no "stack only partly running").
- **"Needs attention" is defined once**, in `containers/container-model.ts`
  `attentionReason`, from the container's own reported state so every page
  and role agrees: failing healthcheck, restarting or dead, reported
  missing. A stop is not attention. "Stopped while the rest of its stack
  runs" is a quieter note (`stoppedNote`, `STOPPED_EXPLANATION`) on the row,
  drawer and stack card that raises no banner, because the host reports
  neither who stopped a container nor its exit code. A principal's stuck
  operation shows on its row and in Recent container operations. Counts:
  running; stopped = exited or created; attention (may overlap running);
  other (paused…). Do not write another rule.
- **Recreated containers.** The observer keeps a container it no longer sees
  as "missing"; when Compose recreates a service the old record sits beside
  the new one of the same name in the same project (or both standalone).
  `withoutSuperseded` drops such records from lists, counts, the health
  summary and the observer's stack grouping; a missing container with no
  successor in its own project stays.
- **fstab.** The storage reader (`crates/executor-storage/src/fstab.rs`)
  identifies an entry by filesystem UUID or by the device number of a
  `/dev/NAME` source. An identified entry is "missing" when no device has
  that UUID or number; another filesystem mounted at its mount point does
  not answer for it. The reader reports a swap entry at `/`, so an entry at
  `/` is shown as "/ (or a swap entry)". Entries with neither are allowed
  only for protected mount points (`/`, `/boot`, `/efi` and below) and
  non-local types (proc, tmpfs, network); a local filesystem it can't
  identify fails the whole inventory. Those are listed quietly as "not
  checked against disks": neither present nor missing.
- **Read errors.** `describeError` tells "couldn't reach the host" (no
  answer) from "came back in a form this page can't read" (a strict decoder
  refused it, or the body wasn't JSON), keeping the decoder's message for
  support. History for another range than asked is such an error.
- unknown values stay "Unknown".

Data the overview does not carry (stacks inventory, jobs, alerts, mounts,
storage inventory, a container's mounts) is read by its feature only while
its page (or drawer) is mounted, once per visit and again on the page's
refresh. Polling is allowed only while an operation is in flight and the
tab is visible: container and stack jobs every 2 s, mount jobs every 3 s,
log auto-refresh only when the viewer turns it on; returning to the tab
reads once. When a container job settles, the Containers page re-reads the
overview once (`refresh()`), no timer. The drawer's storage-mounts read
(it inspects every container) is reused for a minute and aborted when the
drawer closes or changes; logs reads are keyed by container and line
count. Alerts sub-pages mount on demand, as the old toggle buttons did.
`integration.py` walks every page and caps the reads (one stream, one
overview GET, each page's reads once).

**Overview data is decoded strictly** (`app/overview-decoder.ts`, GET and
every snapshot): a wrong shape is said with its field and the last good
observation stays. A 403 stops the stream and the poll for the session
(`denied`). Every page renders inside `PageErrorBoundary` (keyed by route),
so a page that throws keeps the shell usable and shows a reference.

**Approve flows** keep their state per target: a retained (interrupted)
request belongs to one container and action and is resumed, never replanned;
dialogs cannot be dismissed while a request is in flight; a definite 4xx
refusal is never offered as a retry (`requestInterrupted`). A list sorted by
a changing figure holds its order while the pointer or focus is in it or a
dialog is open (`stableOrder`).

## Roles

`canManage` (operator, administrator) shows container and stack lifecycle
controls (row action, actions menu, drawer actions, whole-stack actions),
container and stack jobs, schedules and policy. `isAdmin` shows
StorageMounts (storage_manage), a container's storage mounts in the drawer,
the needs-attention job listing and resolution. Viewers get no editing
controls and no reads for them, and no error banners for what they may not
see; `integration.py` checks a viewer and an operator on every page. The
server still enforces every grant; the UI only hides what would be refused.

## Conventions

- **CSP** (`packaging/Caddyfile.cutover.example`): `default-src 'self';
  script-src 'self'; style-src 'self'`. No inline `<script>` or `<style>`, no
  CDN, no `data:` images. JSX inline SVG and React `style={{}}` are fine.
  `tests/frontend/shell.py` serves the build with this header and fails on
  console errors.
- **Mutations** stay plan → approve → queue in their controllers; pages only
  mount them.
- **Strict decoders**: every client decodes its responses, the overview,
  stream snapshot and history included. Every stack inventory bound is the
  core's (`crates/domain/src/deployment/discovery.rs`, cited in
  `stack-inventory-client.ts`): 8 stacks, 16 declared services, 64 Engine
  containers in all (members plus omitted); counts, outside projects and
  their services are bounded only through those. 16 is also the cap of one
  whole-stack action, never of the inventory. Container and stack job lists
  are still cast (follow-up).
- **Accessibility**: one `<h1>` per page; native `<dialog>` with
  `containFocus` for modals (the drawer uses the same); `aria-pressed` on
  toggles; `aria-current="page"` on the current link; captions on tables;
  `role=alert` only for errors that need attention now (`StateMessage
  kind=error`), `role=status` otherwise; 44 px targets; colour never the only
  signal; `prefers-reduced-motion` respected globally. Charts are
  decorative drawings (aria-hidden); the accessible path is each chart's
  summary table and "Show the numbers". Colour tokens are checked by
  `tests/tokens-contrast.test.mjs` (4.5:1 text, 3:1 marks): keep it green.
- **Small screens**: no horizontal page scroll at 390 px. Wide tables scroll
  inside `.table-wrap` (give them `tabIndex=0`, `role=region` and a label),
  or become cards (Containers below 1280 px, stack and disk cards always).
  The shell's sidebar appears from 980 px.
- **Buttons**: the plain `button` is the one primary action of a view
  (Sign in, Approve and …, Save health settings). Refresh, paging, Check
  again and other secondary actions are `quiet compact`. Lifecycle actions
  use the tone of what they do (start success, stop danger, restart
  warning).
- **Status words**: Docker's own container states stay lowercase and as
  reported (`running`, `exited`, `created`); LimeOS's own summaries are
  sentence case (`Partly running`, `Mounted`, `Needs attention`). "Needs
  attention" is the one phrase for the attention rule above.

## Test selectors

- Select by role and accessible name first (`get_by_role("link",
  name="Containers")`), then by visible text, then by the stable classes
  that tests already use: `.account`, `.job-row`, `.container-logs`,
  `.schedules-table`, `section[aria-labelledby="stack-management-heading"]`.
- Labels other suites rely on: "Approve and restart", "Restart", "Refresh
  stacks", "Manage alert policy" (now a link on the Overview), "Save health
  settings", "Sign in", "Sign out"; headings "Stacks and services", "Recent
  container operations", "Welcome home." (sign-in) and each page's `<h1>`.
- Containers rows: the primary action is a button named "Restart" or
  "Start"; "Start", "Stop" and "Restart" are also `menuitem`s in the menu
  button "More actions for <name>" (unavailable items are `aria-disabled`
  and say why); "Logs" is a button; the name is a link that opens the
  detail drawer (`?container=<name>`). Job rows keep `.job-row` and the
  state word. `tests/frontend/containers_fixture.py` extends the household
  fixture with jobs, logs and container mounts.
- If you change a label, role or class a test uses, update the test in the
  same commit and say so in the message.
- The node tests transpile some components and rewrite their relative
  imports by exact string (`tests/helpers/*.mjs`). Adding an import to
  `StorageMounts.tsx`, `HealthHistory.tsx` or `ObservationView.tsx` needs
  the matching helper updated. Prefer importing
  primitives from new page components. `tests/helpers/modules.mjs` instead
  follows relative imports itself (with named stubs for the network and
  dialogs); the stack helper uses it, so `StackManagement.tsx`,
  `StackActions.tsx` and `src/stacks/*` can import freely. Pure `*-model.ts`
  files with only type imports are imported by node tests directly.
- **Never evaluate JavaScript in the page from a browser test.** The UI's CSP
  has no `'unsafe-eval'`, and Playwright 1.62 runs `page.evaluate`,
  `locator.evaluate`, `evaluate_all`, `evaluate_handle`, `wait_for_function`,
  `all_inner_texts` and `all_text_contents` by calling `eval` in the page, so
  they fail in a browser that enforces the CSP (CI's Chrome does; some local
  builds let it through).
  Use locators and `expect` instead: `expect(el).to_be_focused()`,
  `page.locator("dialog :focus")`, `bounding_box()`, `to_have_class`, or
  polling from Python. `tests/frontend/browser_checks.py` has `fits_viewport`
  (no horizontal overflow, read over DevTools), `focus_within`, `is_focused`,
  `texts`, `until` (poll a Python predicate), `small_targets` (44 px),
  `scrolls_horizontally` and `cdp_value` (for the rare probe only JavaScript
  can answer). Call `forbid_page_eval(page)` on every new page: it makes any
  stray page evaluation fail locally too.
- Tests write screenshots and results to `--output` or a temporary directory,
  never into tracked `docs/rewrite-evidence/` unless asked (`restart.py
  --evidence`).
- Browser fixtures must serve `index.html` for non-file paths, as Caddy does.
  `tests/frontend/household_fixture.py` is a ready household host (CPU,
  memory, temperature, disks, containers, stacks, alerts) for new browser
  tests and screenshots. Its stack inventory names the same containers as
  its overview, it answers whole-stack plan/approve/queue and job progress,
  and `/storage/inventory`; `stacks_mode`, `storage_inventory`,
  `job_state` and `job_receipt` switch the states the tests need. More
  modes: `stale_docker`, `stale_host`, `docker_warnings` (e.g. the 64 cap),
  `history_lag`, `overview_status` (401/403), `overview_patch` (malformed),
  `stream_mode` ("serve" a real time-compressed SSE stream, or a refusal
  status), `next_session` (sign in as another principal). It records every
  mutating call with its CSRF header in `mutations`, and `intercept(method,
  path, "hold" | "lose" | ("refuse", status, code))` holds, loses or refuses
  the next matching request (`release()` answers held ones).
- The stream: `tests/frontend/sse_server.py` is a real local SSE server
  framed like the core (several `event: snapshot` / `id:` / `data:` events
  per connection, one every few seconds, no `retry:`, server close after
  25 s), with a time-compressed variant. `stream.py` routes the page's
  stream request to it. Each connection's TLS handshake runs in its own
  thread, so a connection that never speaks holds up nothing else.
- Timing: assert intervals from timestamps the fixture records (e.g.
  `log_times` beside `log_calls`), and hold a state until the awaited event
  has happened (with a generous cap), never for a fixed time that a slow
  runner can overrun. `history_answer` makes the fixture answer history
  wrongly (another range, a malformed body).
- Real data, locally only: `tests/frontend/recorded.py --recorded FILE
  --screens DIR` renders every page against a recorded payload file (GETs
  from it, mutations refused). Recordings of a real host are private: keep
  them and their screenshots outside the repository.

## Running

```sh
cd frontend && npm ci --ignore-scripts && npm test && npm run build && npm audit --audit-level=high
python3 tests/frontend/restart.py            # --output DIR, or --evidence to rewrite docs/rewrite-evidence/p03
python3 tests/frontend/stacks.py --output /tmp/stacks
python3 tests/frontend/shell.py --output /tmp/shell --screens /tmp/shell-screens
python3 tests/frontend/containers.py --output /tmp/containers --screens /tmp/containers-screens
python3 tests/frontend/stack_cards.py --output /tmp/stack-cards --screens /tmp/stack-screens
python3 tests/frontend/storage_page.py --output /tmp/storage --screens /tmp/storage-screens
python3 tests/frontend/integration.py --output /tmp/integration --screens /tmp/integration-screens
python3 tests/frontend/stream.py --output /tmp/stream
```

`integration.py` and `stream.py` accept `--only PART` for local runs.

All of them run in CI (Playwright 1.62) except the three health tests below.

`health_history.py`, `health_policy.py` and `schedules.py` also need a
`.cache/b1-*-qualification/frontend-build.json` manifest for the build under
test.

## Known follow-ups (frontend)

- The privileged-VM browser guests (`tests/privileged_vm/p04_*_browser_guest.py`)
  now drive the shell (`PAGE_TITLE`, `follow` and `alerts_section` in
  `p04_automation_browser_guest.py`) but have not been run in a VM since.
- Container and stack job lists have no strict decoder yet (the real host
  had none to check them against).
- A same-page link to a `#stack-…` you are already on now notifies the
  page (router `navigate`), but no such link exists in the UI yet, so that
  repeat is untested in the browser.
- The open design decisions below, and an Alerts redesign.
- `MediaActivityPanel`, `NetworkGroups`, `ToolsStatus` and `ResolutionPanel`'s
  wider views exist but are not mounted on any page.
- Alerts (history, schedules, policy) and the mount form keep their older
  internals on the new tokens; they are the next candidates for a redesign.
- IBM Plex is used only when installed. Self-hosted WOFF2 files would be
  allowed by the CSP (`font-src` falls back to `'self'`), at roughly 100–200 KB.

## Open design decisions

Not decided silently; each needs the owner's or a designer's call.

1. **Refresh on Stacks.** Overview, Containers and Storage show the shared
   "Live / Updated HH:MM:SS" control in the page header; Stacks has its own
   "Refresh stacks" inside the panel and the reading time in its summary
   band, because its data is the stack inventory, not the overview. One
   pattern (a page-level control that refreshes the page's own source, or
   the shared one plus a separate inventory time) should be chosen.
2. **Stacks heading.** The page title "Stacks" is followed by the h2
   "Stacks and services" (a test and VM label). Dropping the h2 would need
   those suites changed.
3. **Status case.** Docker words stay lowercase (`exited`) beside LimeOS's
   sentence-case summaries (`Partly running`). The alternative is to
   translate Docker states (`Stopped`, `Created`) everywhere, losing the
   exact Docker word people search for.
4. **"Stopped" vs "exited".** Filters and counts say "stopped" (exited or
   created; paused is "other", restarting/dead/missing are attention); pills
   say Docker's word. Keep, or show "stopped" in pills with the Docker word
   in the drawer.
8. **Attention and a stuck operation.** A principal's own operation that
   needs intervention shows on its row and in Recent container operations
   but is not counted as "needs attention", so every page and role agrees
   (the Overview has no jobs). Counting it would need the job state in the
   overview, or accepting that pages disagree for its owner.
9. **The stopped-beside-running note.** Shown quietly on rows and cards,
   never a banner. If the backend reported exit codes or who stopped a
   container (backend item 7), an unexpected exit could become attention.
5. **Breakpoints.** The sidebar appears at 980 px but the Containers table
   only at 1280 px, so 980–1280 px shows cards beside the sidebar. A table
   with fewer columns in that band is the alternative.
6. **Overview depth.** The Overview lists up to five containers that need
   attention and links the rest; whether it should also show stack cards or
   storage fullness at a glance is open (blocked partly on backend items 2
   and 6).
7. **Alerts redesign.** History, schedules and policy work but read as
   forms and tables; the previous app had no direct equivalent to copy.

## Needs backend work

Consolidated from the shell, Containers, and Stacks/Storage work, and from
rendering a real host.

0. **Superseded and unresolved records.** The observer keeps a recreated
   container's old record as "missing" indefinitely, and the storage
   inventory reports PARTUUID/LABEL fstab entries with neither UUID nor
   device (allowed only for protected mount points and non-local types).
   The UI works around both; the backend could drop superseded container
   records, resolve PARTUUID/LABEL so a missing root or boot disk mounted
   that way can be checked, and report swap entries as swap rather than at
   `/`.


1. **Alerts on the Overview.** The overview carries no alert state, so the
   home page cannot list active alerts without a second read of
   `/automation/alerts`. An open-incident summary in `Overview` (count, worst
   severity, newest few) would allow it at no extra load.
2. **Host capacity.** `HostMetrics` has percentages only. The previous app
   showed memory and disk used/total, swap, and a load figure people could
   judge against the core count. Needed: memory used/total bytes, root disk
   used/total bytes, swap used/total, CPU count, and hostname, model and OS
   for the header.
3. **Application launcher.** The previous home page's main feature was the
   grid of apps with "open" links (Jellyfin, Sonarr…). Containers carry no
   published ports or web URLs, so it cannot be rebuilt. Published ports, or
   a configured URL per app, are needed.
4. **Storage helper state.** The mount catalog answers a generic 503
   `unavailable` both when the storage helper is not installed or enabled and
   when it is briefly down. The UI explains rather than alarms, but cannot
   tell the two apart. A distinct code or a capability flag is needed.
5. **Capabilities in the session.** The UI infers what to show from the
   role, but grants can be narrower (scheduling needs a separate enablement).
   A list of permitted operations in `SessionView` would let pages hide
   exactly what will be refused.
6. **Storage fullness.** `Resource.size_bytes` is capacity only. Used or free
   bytes per partition and pool are needed for storage bars; today only the
   root filesystem has one (from `HostMetrics.disk_percent`). Pools carry no
   size at all, and no branch list. Disk model, bus, temperature and SMART
   health (the previous app's disk cards) are not observed.
7. **Container detail.** Start time or uptime, restart count and the exit
   code are not in `Resource`. The drawer reads the start time from the
   storage-dependency read (administrators only); without the exit code a
   stopped stack member beside running ones is the only evidence of an
   unexpected exit (the attention rule says so). The overview also carries
   at most 64 containers (the Engine reader's bound; beyond it the docker
   source says how many were left out).
8. **Stream rotation.** An explicit end event (or `retry:` and a final
   comment) before the planned 25 s close would let clients tell rotation
   from failure without a timing heuristic.
9. **Stack status.** `degraded` covers both "some members stopped" and "a
   member unhealthy". Per-stack running/total counts in the overview would
   let the Overview say which without reading the stacks inventory. (The
   Stacks page now derives it from the inventory, and from the overview's
   containers when the inventory can't be read.)
10. **Stack reader state.** When the stack reader is not running (after a
    reboot it does not start by itself) the inventory answers both sources
    `unavailable`, the same as a reader that is running but not yet
    permitted to read. The Stacks page says "isn't running" and how to start
    it; a reader status field would let it be exact.
11. **Stack logs and edits.** The previous stack cards had logs, pull,
    edit Compose, backups and delete. None has an API here (by design so
    far); only whole-stack start, stop and restart are offered.
