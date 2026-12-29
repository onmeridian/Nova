import React, { useState } from 'react';
import { Plus } from 'lucide-react';
import AgentMark from '../components/AgentMark';
import Badge from '../components/Badge';
import Button from '../components/Button';
import EmptyState from '../components/EmptyState';
import FilterChip from '../components/FilterChip';
import { Input, Select, Textarea } from '../components/FormInputs';
import PageHeader from '../components/PageHeader';
import SegmentedControl from '../components/SegmentedControl';
import NovaCompass from '../components/NovaCompass';
import NovaMark from '../components/NovaMark';
import StatCard from '../components/StatCard';
import ThemeToggle from '../components/ThemeToggle';

const colours = [
  ['Nova', [['nova', 'Star, card line'], ['primary', 'Selection, focus, live'], ['core', 'Compass core only']]],
  ['Surfaces', [['canvas', 'Page'], ['surface', 'Panels'], ['surface-muted', 'Hover, inset'], ['border', 'Lines']]],
  ['Text', [['text-primary', 'Headings, body'], ['text-secondary', 'Supporting'], ['text-muted', 'Metadata']]],
  ['Status', [['success', 'Done, connected'], ['warning', 'Needs attention'], ['danger', 'Error, delete']]],
];
const type = [
  ['Page title', 'font-display text-3xl font-medium tracking-[-0.035em]', '30 / 500'],
  ['Section title', 'text-base font-semibold', '16 / 600'],
  ['Body', 'text-sm', '14 / 400'],
  ['Supporting', 'text-[13px] text-text-secondary', '13 / 400'],
  ['Metadata', 'text-xs text-text-muted', '12 / 400'],
];

function Section({ title, note, children }) {
  return (
    <section className="grid gap-4 border-t border-border py-8 lg:grid-cols-[220px_minmax(0,1fr)]">
      <div>
        <h2 className="text-base">{title}</h2>
        <p className="mt-1 text-[13px] text-text-secondary">{note}</p>
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

/** Live reference for the design system. Registered in development builds only. */
export default function DesignSystem() {
  const [view, setView] = useState('chat');
  const [filter, setFilter] = useState('All');

  return (
    <div className="min-h-screen bg-canvas">
      <div className="page px-6 py-10">
        <PageHeader title="Nova design system" description="Tokens and components as they render in the app. Rules are in docs/DESIGN_SYSTEM.md." actions={<ThemeToggle />} />

        <Section title="Mark" note="The compass star is Nova's own. Long points violet, short points ink.">
          <div className="panel flex items-center gap-10 p-8"><NovaMark size={64} /><NovaMark size={28} /><NovaMark size={16} /><NovaMark size={28} working /><NovaCompass className="ml-auto w-48" /></div>
        </Section>

        <Section title="Colour" note="Black, white and grey do the work. Violet is a signal: where you are, what is live.">
          <div className="space-y-5">
            {colours.map(([group, items]) => (
              <div key={group}>
                <p className="mb-2 text-[13px] text-text-muted">{group}</p>
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  {items.map(([name, use]) => (
                    <div key={name} className="panel overflow-hidden">
                      <div className="h-14 border-b border-border" style={{ background: `var(--color-${name})` }} />
                      <div className="p-3">
                        <p className="text-[13px] font-medium">{name}</p>
                        <p className="text-xs text-text-muted">{use}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </Section>

        <Section title="Type" note="Space Grotesk for headings and numbers, Inter for reading. Sentence case.">
          <div className="panel divide-y divide-border-subtle">
            {type.map(([name, cls, spec]) => (
              <div key={name} className="flex items-baseline justify-between gap-4 px-5 py-3">
                <span className={cls}>{name}</span>
                <span className="text-xs tabular-nums text-text-muted">{spec}</span>
              </div>
            ))}
          </div>
        </Section>

        <Section title="Buttons" note="Primary is ink, not violet. One per view.">
          <div className="flex flex-wrap items-center gap-3">
            <Button><Plus size={16} /> New agent</Button>
            <Button variant="secondary">Cancel</Button>
            <Button variant="ghost">Skip</Button>
            <Button variant="danger">Delete</Button>
            <Button disabled>Disabled</Button>
            <Button size="sm" variant="secondary">Small</Button>
          </div>
        </Section>

        <Section title="Labels and choices" note="Badges show state. Chips filter. Segments switch views.">
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <Badge>Finance</Badge><Badge variant="primary">New</Badge><Badge variant="success">Connected</Badge><Badge variant="warning">Needs approval</Badge><Badge variant="danger">Failed</Badge>
              {['Procurement Specialist', 'IT Helpdesk', 'Contract Reviewer', 'Sales Insights'].map((n) => <AgentMark key={n} name={n} />)}
            </div>
            <div className="flex flex-wrap gap-2">{['All', 'Finance', 'Legal'].map((f) => <FilterChip key={f} active={filter === f} onClick={() => setFilter(f)}>{f}</FilterChip>)}</div>
            <SegmentedControl label="Example view" value={view} onChange={setView} options={[{ value: 'chat', label: 'Chat' }, { value: 'flow', label: 'Workflow' }]} />
          </div>
        </Section>

        <Section title="Forms" note="Label above the field, always visible.">
          <div className="grid gap-4 sm:grid-cols-2">
            <Input id="ds-name" label="Name" placeholder="Procurement Specialist" />
            <Select id="ds-area" label="Area" options={[{ value: 'f', label: 'Finance' }, { value: 'l', label: 'Legal' }]} />
            <Textarea id="ds-job" label="What should it do?" rows={3} className="sm:col-span-2" />
          </div>
        </Section>

        <Section title="Data" note="Numbers stay neutral. Show measured values only.">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{[['Agents', 7], ['Sub-agents', 12], ['Tools in use', 9], ['Connected to Teams', 2]].map(([label, value]) => <StatCard key={label} label={label} value={value} />)}</div>
        </Section>

        <Section title="Empty state" note="Say what is missing and offer the next step.">
          <EmptyState className="panel" title="No agents yet" description="Describe a job in plain language and Nova will draft an agent for you to review." action={<Button>New agent</Button>} />
        </Section>
      </div>
    </div>
  );
}
