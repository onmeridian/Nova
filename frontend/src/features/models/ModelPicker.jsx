import React from 'react';
import Menu from '../code/agent/Menu.jsx';
import { groupModels } from './modelList.js';

/** A compact model menu, grouped "Nova" / "Your keys". Changing it applies to the next message. */
export default function ModelPicker({ models, value, onChange, disabled = false, className = '', up = true }) {
  if (!models.length) return null;
  const options = groupModels(models).flatMap((group) => group.models.map((m) => ({ value: m.id, label: m.label, group: group.title })));
  return (
    <div className={`min-w-0 ${className}`}>
      <Menu value={value} options={options} onChange={onChange} label="Model" placeholder="Choose a model" up={up} right
        buttonProps={{ disabled, 'data-model-picker': '', title: 'Model for your next message' }} />
    </div>
  );
}
