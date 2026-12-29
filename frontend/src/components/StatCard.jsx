import React from 'react';
import CountUp from './CountUp';

/** One measured number. Use in a grid of two to four. */
export default function StatCard({ label, value, icon: Icon, loading = false }) {
  return (
    <div className="panel nova-card flex min-h-[132px] flex-col justify-between p-5">
      <div className="flex items-center justify-between text-text-muted">
        <span className="text-[13px] text-text-secondary">{label}</span>
        {Icon && <Icon size={16} />}
      </div>
      {loading ? <span className="skeleton-shimmer h-10 w-14 rounded-md" /> : <span className="font-display text-4xl font-medium tabular-nums tracking-tight"><CountUp value={value} /></span>}
    </div>
  );
}
