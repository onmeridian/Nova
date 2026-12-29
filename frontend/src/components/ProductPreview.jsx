import React from 'react';
import { Check, Search, ShieldCheck } from 'lucide-react';
import AgentMark from './AgentMark';

const quotes = [
  ['Northwind', '$41.20', '12 days'],
  ['Contoso', '$43.75', '9 days'],
  ['Fabrikam', '$44.10', '14 days'],
];

/** Illustration for the landing page: an agent run built from the product's own parts. Sample data. */
export default function ProductPreview() {
  return (
    <figure className="panel overflow-hidden shadow-lg" role="img" aria-label="Example: a procurement agent compares three vendor quotes, then asks for approval before sending an email.">
      <div aria-hidden="true">
        <div className="flex items-center gap-3 border-b border-border px-5 py-3.5">
          <AgentMark name="Procurement" size="sm" />
          <span className="text-sm font-medium">Procurement Specialist</span>
          <span className="ml-auto flex items-center gap-1.5 text-xs text-text-muted">
            <span className="h-1.5 w-1.5 rounded-full bg-warning" /> Waiting for you
          </span>
        </div>

        <div className="space-y-4 p-5 text-sm">
          <p className="msg-user ml-auto w-fit max-w-[85%]">Compare quotes for 500 laptops, delivered within 12 days.</p>

          <ul className="space-y-1.5 text-[13px] text-text-secondary">
            <li className="flex items-center gap-2"><Search size={14} className="text-text-muted" /> Read 3 vendor quotes</li>
            <li className="flex items-center gap-2"><Check size={14} className="text-success" /> Checked price and lead time</li>
          </ul>

          <div className="msg-table-wrap">
            <table className="msg-table">
              <thead><tr><th>Vendor</th><th>Unit price</th><th>Lead time</th></tr></thead>
              <tbody>{quotes.map((row) => <tr key={row[0]}>{row.map((cell) => <td key={cell}>{cell}</td>)}</tr>)}</tbody>
            </table>
          </div>

          <div className="rounded-xl border border-border p-4">
            <p className="flex items-center gap-2 font-medium"><ShieldCheck size={16} className="text-warning" /> Send the RFP to Northwind and Contoso?</p>
            <p className="mt-1 text-[13px] text-text-secondary">Emails go out only after you approve.</p>
            <div className="mt-3 flex gap-2">
              <span className="rounded-lg bg-text-primary px-3 py-1.5 text-[13px] font-medium text-canvas">Approve</span>
              <span className="rounded-lg border border-border px-3 py-1.5 text-[13px] font-medium">Reject</span>
            </div>
          </div>
        </div>
      </div>
    </figure>
  );
}
