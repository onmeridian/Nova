import React from 'react';
import { useSearchParams } from 'react-router-dom';
import { Cpu, Gauge, Palette, Shield, User } from 'lucide-react';
import PageHeader from '../components/PageHeader';
import ModelsCard from '../features/models/ModelsCard';
import AppearanceCard from '../features/settings/components/AppearanceCard';
import PrivacyControlCard from '../features/settings/components/PrivacyControlCard';
import ProfileCard from '../features/settings/components/ProfileCard';
import SessionsCard from '../features/settings/components/SessionsCard';
import UsageCard from '../features/settings/components/UsageCard';

const SECTIONS = [
  { id: 'account', label: 'Profile', icon: User, cards: [ProfileCard] },
  { id: 'appearance', label: 'Appearance', icon: Palette, cards: [AppearanceCard] },
  { id: 'models', label: 'Models', icon: Cpu, cards: [ModelsCard] },
  { id: 'usage', label: 'Usage', icon: Gauge, cards: [UsageCard] },
  { id: 'security', label: 'Security', icon: Shield, cards: [PrivacyControlCard, SessionsCard] },
];

export default function Settings() {
  const [searchParams, setSearchParams] = useSearchParams();
  const section = SECTIONS.find(({ id }) => id === searchParams.get('tab')) || SECTIONS[0];

  return (
    <div className="page max-w-5xl">
      <PageHeader title="Settings" description="Your profile, limits and how your account is protected." />
      <div className="grid items-start gap-6 lg:grid-cols-[200px_minmax(0,1fr)] lg:gap-10">
        <nav aria-label="Settings sections" className="flex gap-1 overflow-x-auto lg:flex-col">
          {SECTIONS.map(({ id, label, icon: Icon }) => (
            <button key={id} type="button" onClick={() => setSearchParams({ tab: id })} aria-current={section.id === id ? 'page' : undefined} data-active={section.id === id} className="side-link w-full shrink-0 max-lg:w-auto">
              <Icon size={16} /> {label}
            </button>
          ))}
        </nav>
        <div key={section.id} className="rise-group min-w-0 space-y-3">
          {section.cards.map((SettingsCard, i) => <SettingsCard key={i} />)}
        </div>
      </div>
    </div>
  );
}
