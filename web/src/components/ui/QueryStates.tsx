export function EmptyState({ message = "No data for this period." }) {
  return (
    <div className="empty-state">
      <p>{message}</p>
      <p>
        To generate sample data locally, run <code>plott-telemetry seed</code>.
      </p>
    </div>
  );
}

export function ErrorBanner({
  message,
  retry,
}: {
  message: string;
  retry: () => void;
}) {
  return (
    <div className="error-banner">
      <p role="alert">{message}</p>
      <button className="control" type="button" onClick={retry}>
        Try again
      </button>
    </div>
  );
}

export function LoadingSkeleton({ message = "Loading analytics…" }) {
  return (
    <div className="loading-skeleton" role="status">
      <span className="sr-only">{message}</span>
      <div aria-hidden="true" />
      <div aria-hidden="true" />
      <div aria-hidden="true" />
    </div>
  );
}
