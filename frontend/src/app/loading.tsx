export default function ApplicationLoading() {
  return (
    <div className="app-loading-state" role="status" aria-live="polite">
      <span className="app-loading-spinner" aria-hidden="true" />
      <div>
        <strong>Loading application view</strong>
        <span>Preparing organization-scoped workspace content.</span>
      </div>
    </div>
  );
}
