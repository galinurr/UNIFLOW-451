# UniFlow UI redesign

A full visual redesign of the web interface: purple soft-UI design system, new logo, a student dashboard,
reworked Profile settings and Documents pages, and the same look applied to every student, staff,
admin and public page. **The backend, database, API endpoints, authentication and role permissions are
unchanged.** The only Python change is one new page route (`/dashboard`) that renders a template.

## Design system

| Token | Value | Use |
|---|---|---|
| Primary | `#8954D8` | sidebar, primary buttons, links, progress |
| Light purple | `#F0E8FF` | selected rows, chips, icon tiles |
| Background | `#F8F7FC` | page background |
| Cards | `#FFFFFF` | panels and tables |
| Text | `#29243A` | headings and body |
| Secondary text | `#88839A` | captions and meta (`#5F596F` for longer descriptions, for readability) |
| Ink | `#3B2470` | active nav item text, text on light purple |

- **Typeface:** Onest (Google Fonts) — chosen because UniFlow handles Russian, Kazakh and English
  documents; Onest covers Cyrillic including Kazakh letters. Tabular figures for numbers.
- **Radii:** 6 px tags · 8 px buttons and inputs · 12 px cards · 16–18 px banner and sidebar.
- **Icons:** one inline-SVG line icon set (`templates/_ui.html`), no icon font or new dependency.
- Dark mode (automatic, as before) is kept; brand surfaces keep their colours in both themes.
- Responsive: sidebar becomes a slide-in drawer under 960 px; tables and grids reflow on phones.
- Respects `prefers-reduced-motion`; visible keyboard focus everywhere.

## Logo

`static/img/logo-mark.svg` (also `favicon.svg`) and `static/img/logo-full.svg`: a document page with a
folded corner, and inside it a "U" whose right arm ends in a node — the document flowing through
UniFlow. On the purple sidebar the tile becomes translucent so the white page carries the mark.

## Dashboard (`/dashboard`, students and applicants)

- Welcome banner with the user's first name, a short description, **Upload document** and **Find a form**.
- At-a-glance strip, all from real data (`GET /api/profile`):
  total documents (+ how many need review), and requests **Pending** (submitted / in review / needs info),
  **Approved**, **Rejected**. Documents themselves are never approved or rejected in UniFlow — requests
  are — so the figures are labelled that way rather than inventing document approval counts.
- Recent documents, latest requests, profile completion, quick actions and latest notifications
  (`GET /api/notifications`).
- After login students land on the dashboard; staff and admins are redirected to Incoming requests
  exactly as before (the same `student_page` guard as `/app`). `/app` is still the documents page.

## Modified and added files

**Python**
- `uniflow/pages.py` — added the `/dashboard` page route (same guards and onboarding redirect as `/app`).

**Templates**
- `_ui.html` *(new)* — icon set, logo macro, role label and profile-completion helpers.
- `_art.html` *(new)* — the document illustration used on the dashboard and auth pages.
- `base.html` — new head (font, favicon, theme colour), public header/footer, shared logout handler.
- `app_base.html` — new shell: purple sidebar grouped by role, top bar with search, notification bell,
  user chip, mobile drawer. Role-based items are unchanged (staff never see student sections).
- `auth_base.html` *(new)* — split layout for login, registration and email confirmation.
- `dashboard.html` *(new)*.
- `index.html` — My documents: upload area, search, status and document-type filters, side detail panel.
- `profile.html` — Profile settings: Personal / Academic / Security sections, Edit · Save · Cancel,
  completion indicator.
- `checklist.html`, `search.html`, `requests.html`, `history.html`, `notifications.html` — new page headers
  and layout; all element IDs used by the scripts are unchanged.
- `inbox.html`, `incoming.html`, `staff.html`, `students.html`, `student_detail.html`, `student_new.html`,
  `workflows.html`, `workflow_edit.html`, `analytics.html` — staff/admin pages in the new system;
  forms, tokens and field names unchanged.
- `landing.html`, `login.html`, `register.html`, `verify.html`, `welcome.html` — public pages.

**Static**
- `style.css` — rewritten around the design tokens above.
- `dashboard.js` *(new)* — loads dashboard figures from the existing APIs.
- `script.js` — document status / type filters (client-side, over the user's own list), side detail panel
  with close button, actions moved to the top of the detail, `#upload` anchor highlight.
- `profile.js` — view / edit mode with Cancel restoring saved values, completion indicator,
  document and request counts. Same `PATCH /api/profile` and `POST /api/profile/password` calls.
- `auth.js` — after login go to `/dashboard` (staff are redirected on to their inbox by the server).
- `checklist.js`, `forms.js`, `search.js`, `requests.js`, `history.js` — button labels without emoji,
  SVG result icons, sentence-case headings. No logic changes.
- `img/logo-mark.svg`, `img/logo-full.svg`, `img/favicon.svg` *(new)*.

## Checklist goal icons

The goal cards and the open checklist's title use Lucide icons (inline SVG, ISC licence) instead of the
emoji stored in `checklist_data.py`: admission → GraduationCap, academic leave → CalendarDays,
dormitory → Building2, transfer → ArrowLeftRight, military → Award, discount → BadgePercent
(unknown goals fall back to FileText). 26 px on cards, 24 px in the title, stroke 1.8, colour `#A78BFA`.
The mapping is `GOAL_ICON` in `static/checklist.js`. The emoji in the data are no longer displayed.

## Moved, not removed

- The profile page's "Recent documents" and "My requests" lists now live on the dashboard
  (with document and request counts kept in the profile summary).
- The fake browser-window bar around the workspace was removed.

## Not added, on purpose

- **Profile photo upload** — there is no upload endpoint or column for it, so the avatar shows the
  user's initial instead of a button that would do nothing.
