# Fitopia Workspace UI

The platform admin (`/panel/`) now uses a shared light/dark design system with
a compact navigation shell. Existing routes, Django forms, permissions, model
relationships, transactions, CSRF, confirmation actions, and API responses
are unchanged. There are no new packages or migrations.

- The sidebar expands its current category by default. Search temporarily
  reveals matching links across categories; clearing restores the previous
  open groups. The logout POST remains visible in the footer.
- Dashboard: four operational KPIs, chart with theme-aware colors and RTL
  numerals, compact quick-actions menu, and tabs for recent activity.
- Lists: shared tables, search, empty states, responsive stacked rows, and
  secondary actions under a native disclosure (existing forms are moved, not
  duplicated). Destructive requests retain the existing confirmation flow.
- Long forms display one section at a time; "نمایش همه" restores the full
  view. All original controls remain submitted together. Server-side errors
  select the first invalid section. The gym editor keeps the seven existing
  sections and both gender schedules, and exposes previous/next and all
  sections. Without JavaScript, the original form fields remain visible.
- Django technical admin (`/admin/`) retains native CRUD, model and forms,
 they share the Fitopia palette and locally hosted Vazirmatn font.

## Verification

Run the standard Django suite plus `python manage.py test platform_admin.test_workspace_ui`.
For browser QA use an isolated database, never production membership records.
Check 390, 768 and 1440 widths in light and dark. Verify navigation search,
keyboard Escape, chart series and theme updates, form section switching and
FormData, multiple gym schedules, dynamic rows, media upload and confirmation.

Deployment from the reviewed branch uses existing requirements and
`collectstatic` plus restarting the API service. No schema migration is
required for the UI changes themselves. Do not copy test fixtures or screenshots
to production.

## CRUD, filtering, and bulk operations

All 20 existing management directories use allowlisted server-side search,
filters and/or sorting. The gym directory retains its existing advanced
gender/rate filters. Search is applied before pagination, with 20–100 records
per page. The bulk toolbar selects only the current page or explicitly checked
records, not every record in the database; it shows the count and requests
confirmation. Every action is POST with CSRF, platform-staff checks, an
explicit resource/action allowlist, at most 100 unique IDs, prevalidation and
row locking in a transaction. An invalid or protected selection aborts the
entire batch. Bulk mutations are logged with actor, model and ID.

Content, users, facilities/categories/sports, gyms, coaches, plans, slider,
blog, landing and moderation actions retain or gain create/read/update/delete
where appropriate. Related operational or financial data prevents destructive
deletion; admin accounts cannot be changed in bulk. Financial data and used
entry tokens are never manually fabricated or deleted. Existing subscription
cancel/expire and token expiration domain workflows are used. Support and
partnership records retain status transitions, not fabricated customer messages.
The read-only histories page filters athlete/coach payments, visits, gym
payouts and settlements and coach subscriptions. Coach access can be explicitly
granted by an admin without recording a bank payment; only unexpired admin
grants can be ended in bulk (not paid subscriptions). Coach plan renewals
are serialized using a user row lock. No new schema migration is required.
