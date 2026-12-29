import React, { useCallback, useEffect, useState } from 'react';
import Button from '../../../components/Button';
import Card from '../../../components/Card';
import { apiGetUsage } from '../../../services/auth.api';
import { usageRows } from '../../../utils/usage';

/** What this account has used against its limits, measured by the server. */
export default function UsageCard() {
  const [usage, setUsage] = useState(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      setUsage(await apiGetUsage());
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (error) {
    return (
      <Card className="flex flex-wrap items-center justify-between gap-4 p-6">
        <p role="alert" className="text-sm text-text-secondary">Your usage could not be loaded. {error}</p>
        <Button variant="secondary" onClick={load}>Try again</Button>
      </Card>
    );
  }

  if (!usage) return <div role="status" aria-label="Loading usage" className="skeleton-shimmer h-64 rounded-2xl" />;

  return (
    <Card className="divide-y divide-border-subtle p-0">
      {usageRows(usage).map(({ label, used, limit, share, note }) => (
        <div key={label} className="p-6">
          <div className="flex items-baseline justify-between gap-4">
            <h2 className="text-[15px]">{label}</h2>
            <p className="text-[13px] text-text-muted">{note}</p>
          </div>
          <p className="mt-3 font-display text-3xl font-medium tabular-nums tracking-tight">
            {used}<span className="ml-2 font-sans text-sm font-normal tracking-normal text-text-muted">{limit}</span>
          </p>
          {share !== null && (
            <div role="progressbar" aria-label={label} aria-valuenow={Math.round(share * 100)} aria-valuemin={0} aria-valuemax={100} className="usage-track" data-tone={share >= 0.9 ? 'high' : undefined}>
              <span style={{ width: `${share * 100}%` }} />
            </div>
          )}
        </div>
      ))}
    </Card>
  );
}
