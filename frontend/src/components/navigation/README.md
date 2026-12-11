# Application shell

`ApplicationShell` provides the product navigation, responsive sidebar, page context, browser network state, Gateway readiness, organization switch, theme toggle, app notification center, navigation search and session profile controls. It is installed in the root App Router layout. Login, access-denied, workspace identity, component library and the design-system home retain their purpose-built layouts.

## Navigation availability

The map in `navigation-config.ts` is the source for side navigation, active route state, breadcrumbs, global page search and feature status. Dashboard and Threat Monitoring have implemented views. Other requested product areas resolve through the dynamic slug route to an authenticated, clearly identified “Feature page unavailable” state; no sample data or decorative controls are presented as working product features. Unknown slugs use the App Router not-found response.

## Trust boundaries and data sources

- Organization changes call the existing server-managed session provider. The selector is display context; it grants no access.
- Roles and permissions are displayed as identity claims and are explicitly not used as an authorization decision. Backend endpoint authorization remains authoritative.
- Gateway health uses only the existing `/health/ready` read endpoint. Browser online/offline status is a separate indicator and is not presented as backend health.
- Environment text reads the non-secret `NEXT_PUBLIC_APP_ENV` label when configured. Otherwise it displays `Development` for a development build or `Env not set`; runtime environment is never guessed from backend status.
- Global search combines navigation and report templates, the committed research catalog, and bounded queries over authorized Gateway metadata. Simulation search uses the separately verified Twin connection when enabled. Exact ID search uses the collection's primary ID filter. Search cannot cover unpublished knowledge document or completed report collections.
- Notifications are scoped to the current verified session and organization, held in memory, and capped at 50. They come from validated Gateway events or observed state transitions on the selected, authorized Twin run. Notification previews expose fixed text and read state. Detail links perform an authorized read at the destination. No notification API or external delivery is used.
- The shell theme switch applies the shared browser preference. Sidebar collapse is a reversible in-memory layout preference.

## Accessibility and responsive behavior

The shell provides a skip link, landmark navigation, current-page semantics, keyboard search shortcuts (`Ctrl/Cmd+K` or `/` outside editable fields), visible focus, collapsed-navigation labels, a dismissible mobile navigation overlay and reduced-motion handling. At narrow widths the sidebar becomes a controlled drawer and the organization control remains available in the profile menu. Loading and error boundaries use explicit status text and avoid rendering raw error payloads.

## Live event connection

Dashboard, Threat Monitoring and the shell share one connection per verified
session and active organization. Set `NEXT_PUBLIC_EVENTS_WS_PATH` only for a
trusted same-origin proxy that independently authorizes the browser session
and connects to the Gateway's bearer-capable event stream. The client sends
no subprotocol credentials or query tokens and waits for the published
`dashboard.connected` frame before becoming connected.

Frames are schema- and organization-checked. The provider keeps 200 live
events and 1,000 recent IDs for deduplication. Event-driven Gateway
invalidations are coalesced and scoped to the active organization. On
reconnection the provider refreshes the relevant REST collections because
the server does not replay missed events. Temporary closes use bounded
backoff. Policy denial stops automatic retries, and a configured feed can
be retried from the shell. Changing organization or ending the session
stops the socket and drops scoped activity. Reconnection never implies
complete history.
