import React from 'react';
import { Check } from 'lucide-react';
import Card from '../../../components/Card';
import { setTheme, useTheme } from '../../../theme';

const THEMES = [{ id: 'dark', label: 'Dark' }, { id: 'light', label: 'Light' }];

export default function AppearanceCard() {
  const { theme } = useTheme();
  return (
    <Card className="p-6">
      <h2 id="appearance" className="text-lg">Theme</h2>
      <p className="mt-1 text-sm text-text-secondary">Saved in this browser.</p>
      <div role="group" aria-labelledby="appearance" className="mt-5 grid grid-cols-2 gap-3">
        {THEMES.map(({ id, label }) => (
          <button key={id} type="button" aria-pressed={theme === id} onClick={() => setTheme(id)} className="theme-tile">
            <span aria-hidden="true" className="theme-sketch" data-look={id}><i /><b /><b /><b /></span>
            <span className="flex items-center justify-between px-3.5 py-2.5 text-[13px] font-medium">{label}{theme === id && <Check size={15} />}</span>
          </button>
        ))}
      </div>
    </Card>
  );
}
