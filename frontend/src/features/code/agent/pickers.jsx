import Menu from './Menu';
import { groupModels } from '../../models/modelList.js';

export const PERMISSIONS = [
  { value: 'ask', label: 'Ask first', hint: 'Approve every edit and command' },
  { value: 'edits', label: 'Accept edits', hint: 'Files change without asking' },
  { value: 'plan', label: 'Plan', hint: 'Read and propose, change nothing' },
  { value: 'auto', label: 'Auto', hint: 'Runs without asking, until a connector is used' },
];

export const EFFORTS = [
  { value: '', label: 'Default effort' },
  { value: 'low', label: 'Low', hint: 'Quickest' },
  { value: 'medium', label: 'Medium' },
  { value: 'high', label: 'High', hint: 'Thinks longest' },
];

export function PermissionMenu({ value, onChange, up }) {
  const risky = value === 'auto' || value === 'edits';
  return <Menu value={value} options={PERMISSIONS} onChange={onChange} label="Permission mode" up={up}
    tone={risky ? 'font-medium text-amber-700 dark:text-amber-400' : ''} />;
}

/** Nova's models, then the person's own. Changing it applies to the next message. */
export function ModelMenu({ models, value, onChange, up }) {
  const options = groupModels(models).flatMap((group) => group.models.map((m) => ({ value: m.id, label: m.label, group: group.title })));
  return <Menu value={value} options={options} onChange={onChange} label="Model" placeholder="Choose a model" up={up} right
    buttonProps={{ 'data-model-picker': '' }} />;
}
