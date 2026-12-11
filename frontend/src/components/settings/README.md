# Administration and settings

The Settings page separates browser preferences from read-only
organization and infrastructure metadata.

- The browser stores only the validated display preference object under
  `sentinelai-x.display-preferences.v1`. The preference schema excludes
  credentials, session identifiers, authorization claims, and server data.
  When browser storage is unavailable, settings can apply for the
  current tab and the UI reports that they were not persisted.
- The shell theme switch and Settings use the same store. Reduced motion
  honors the system setting and can be enabled independently. Compact
  spacing applies to shared data tables. Filtering the notification
  center does not silence session notices or delete hidden notices.
- Changing dashboard defaults applies the corresponding active setting
  immediately. The UTC date range is calculated when preferences are
  loaded, changed, or restored. Existing dashboard overrides stay
  active until changed, reloaded, or reset as applicable. The Research
  Laboratory uses its saved starting filter before any page-level override.
- Settings tracks edits separately from applied preferences. It warns
  before following a same-origin page link or unloading the document.
  Authentication redirects remain authoritative. Cancel discards the
  draft, and reset requires confirmation.
- Organization selection uses the verified session service. Profile
  claims, session timestamps, and authorized Gateway `/settings`,
  `/models`, and `/policies` data are display-only. Model references
  cannot establish inference readiness or promotion state.

The frontend version comes from its package manifest. Environment and
integration metadata use deliberately selected build labels and boolean
flags. Settings keeps the shared infrastructure health section and does
not expose service credentials or administrative mutations.
