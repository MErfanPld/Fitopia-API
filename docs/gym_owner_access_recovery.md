# Gym panel: account recovery and access grants

**Deploy migrations with the code**, including users 0005, accounts 0003 and
gym_panel 0012 onwards. Legacy access/refresh tokens retain credential version
zero; only accounts completing password recovery are immediately invalidated.
Do not enable test OTP or test SMS settings in production.

## Password recovery

- POST `/api/gym-panel/auth/password/forgot/` with `{"phone_number":"09..." }`.
- Response: `detail`, `code_length`, `expires_in`, `resend_after`. Format-invalid
  requests return 400; valid known/unknown/inactive/unavailable delivery/cooldown
  responses remain intentionally generic. Use the existing SMS provider's
  configured password-reset pattern if available. If no SMS arrives, the user
  can resend after the advertised cooldown or contact support.
- POST `/api/gym-panel/auth/password/reset/` with `phone_number`, `otp_code`,
  `new_password`, `confirm_password`. Successful reset returns 200, no login
  tokens. Sign in again through the normal club login endpoint. The dedicated
  code cannot be used for registration, athlete login, or athlete password reset.
  It is bound to the account + credential version, one-time, expires and has a
  maximum attempt count. Passwords and raw codes are never returned or stored
  in this flow. Inactive/no-current-grant accounts and platform admins cannot
  use this dedicated flow.
- Recovery revokes previous JWT access/refresh tokens, outstanding refresh
  sessions and WebSocket tickets. Open sockets close before sending their next
  protected event or responding to ping. HTTP requests verify credential version
  on every authenticated request.

## Employee configuration

- `GET /api/gym-panel/gyms/` and gym login payload include `permissions`
  (legacy explicit codes), `effective_permissions`, `use_role_defaults`,
  `unit_scoped` and `sport_unit_ids` for each currently valid gym grant.
- `GET /api/gym-panel/gyms/{gym}/employees/` lists staff for permitted unscoped
  viewers. A missing start/end date is unbounded; provided dates are inclusive
  and evaluated in club local time. Employee create defaults to staff, not owner.
- `GET /api/gym-panel/gyms/{gym}/employees/{staff}/permissions/` returns
  `codes`, `effective_permissions`, `use_role_defaults` and
  `available_permissions` (array of `{code,label}`).
- PUT same endpoint with `{"codes":["attendance.view"],"use_role_defaults":false}`
  sets exactly that list. `{"codes":[],"use_role_defaults":false}` means no
  grants. `{"codes":[],"use_role_defaults":true}` restores role defaults.
  Unknown or duplicate codes are invalid. Do not infer defaults when
  `effective_permissions` is present and empty.
- Owner sees all units and has all permissions. Only owner may assign
  `sport_unit_ids` on employee POST/PATCH; each must be active, same gym and
  distinct. Configure units before enabling explicit unit mode. Scoped nonowners
  cannot use unfiltered legacy customer, employee, attendance, finance, course
  or coaching paths. Dedicated scope-aware admissions/reports are independently
  limited by assigned unit and permission code.
- A nonowner with employee-management permission cannot grant a privilege it
  lacks or edit a more privileged target. Owners cannot modify their own grant.
  Removing an employee grant deactivates it; other gyms, account and audit
  history are preserved. Re-enable explicitly from the employee editor.
- Fitopia token-generated customers/visits are read from the dedicated minimal
  visit endpoints. Manual customer lists, CRUD, sessions, enrollment and
  attendance exclude token-derived records. Existing manual operational or
  financial history prevents hard deletion; use manual member deactivation.

## Testing

Run the Django suites with synthetic accounts, isolated test database and a
mock SMS sender or the development-test OTP fixture. Never point tests at a
production SMS sender, financial gateway or customer database.
