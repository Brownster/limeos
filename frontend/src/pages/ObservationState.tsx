/**
 * What a page shows while the shared overview is loading, failed, unreadable
 * or not permitted, and the header control every observation-backed page uses.
 */
import { useOverview } from "../app/overview-data";
import { OverviewDecodeError } from "../app/overview-decoder";
import { RefreshControl, StateMessage } from "../ui/primitives";

export function OverviewRefresh() {
  const { updatedAt, live, refreshing, refresh, now, denied } = useOverview();
  if (denied) return null;
  return <RefreshControl updatedAt={updatedAt} live={live} refreshing={refreshing} onRefresh={refresh} now={now} />;
}

function Unreadable({ field, compact = false }: { field: string; compact?: boolean }) {
  return (
    <StateMessage kind="error" compact={compact} title="Host observations couldn't be read">
      <p>The host answered in a shape this version of LimeOS doesn't understand, so nothing from that answer is shown.{compact ? " Showing the last observation that could be read." : ""}</p>
      <details className="state-support">
        <summary>Details for support</summary>
        <p>Overview decoding failed at <code>{field}</code></p>
      </details>
    </StateMessage>
  );
}

/** Null when an observation is available; otherwise loading, refused, unreadable or friendly error. */
export function OverviewPending() {
  const { value, error, invalid, denied, refresh } = useOverview();
  if (denied) {
    return (
      <StateMessage kind="unavailable" title="Host observations aren't available to your account">
        The host refused this account access to its observations, so nothing is read or shown. If you should have access, ask an administrator, then sign in again.
      </StateMessage>
    );
  }
  if (value) {
    // Keep showing the last good observation; say that it is no longer current.
    if (error instanceof OverviewDecodeError) return <Unreadable field={error.field} compact />;
    if (error) return <StateMessage kind="error" compact error={error} subject="The latest observation" onRetry={refresh}>
      Showing the last observation received. It may be out of date.
    </StateMessage>;
    if (invalid) return <Unreadable field={invalid} compact />;
    return null;
  }
  if (error instanceof OverviewDecodeError) return <Unreadable field={error.field} />;
  if (invalid) return <Unreadable field={invalid} />;
  if (error) return <StateMessage kind="error" error={error} subject="Host observations" onRetry={refresh} />;
  return <StateMessage kind="loading" title="Loading host observations…">Reading the latest from your host.</StateMessage>;
}
