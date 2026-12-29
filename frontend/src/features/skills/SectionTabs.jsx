import { Link } from 'react-router-dom';

const TABS = [{ id: 'connectors', label: 'Connectors', to: '/integrations' }, { id: 'skills', label: 'Skills', to: '/integrations?tab=skills' }];

export default function SectionTabs({ active }) {
  return (
    <nav aria-label="Integrations sections" className="mb-6 flex gap-1 border-b border-border">
      {TABS.map((tab) => (
        <Link key={tab.id} to={tab.to} replace aria-current={tab.id === active ? 'page' : undefined}
          className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${tab.id === active ? 'border-primary text-text-primary' : 'border-transparent text-text-secondary hover:text-text-primary'}`}>
          {tab.label}
        </Link>
      ))}
    </nav>
  );
}
