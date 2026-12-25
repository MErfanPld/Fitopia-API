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
