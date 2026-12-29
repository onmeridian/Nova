import { useEffect, useRef, useState } from 'react';
import { Plus, Trash2, Upload } from 'lucide-react';
import Button from '../../components/Button';
import Card from '../../components/Card';
import PageHeader from '../../components/PageHeader';
import SectionTabs from './SectionTabs';
import { deleteSkill, listSkills, saveSkill } from './api';
import { readSkillFile } from './parse';

const BLANK = { id: '', name: '', description: '', instructions: '', enabled: true };
const FIELD = 'w-full rounded-lg border border-border bg-canvas px-3 py-2 text-sm text-text-primary';

export default function SkillsPanel() {
  const [skills, setSkills] = useState(null);
  const [library, setLibrary] = useState([]);
  const [form, setForm] = useState(null);
  const [removing, setRemoving] = useState('');
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const file = useRef(null);

  const load = () => listSkills().then((found) => { setSkills(found.skills); setLibrary(found.library); }).catch((e) => { setSkills([]); setProblem(e.message); });
  useEffect(() => { load(); }, []);

  const act = async (work) => {
    setBusy(true);
    setProblem('');
    try {
      await work();
      await load();
      return true;
    } catch (e) {
      setProblem(e.message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const submit = async (e) => {
    e.preventDefault();
    const { id, ...values } = form;
    if (await act(() => saveSkill(id, values))) setForm(null);
  };

  // A pasted or uploaded SKILL.md fills the whole form from its header.
  const take = (text) => {
    const read = readSkillFile(text);
    setForm((f) => ({ ...f, name: read.name || f.name, description: read.description || f.description, instructions: read.instructions }));
  };

  return (
    <div className="page">
      <PageHeader title="Skills" description="Instructions the coding agent follows when a task calls for them, or when you type /name."
        actions={<Button onClick={() => { setForm(BLANK); setProblem(''); }}><Plus size={15} /> Add skill</Button>} />
      <SectionTabs active="skills" />
      {problem && <p role="alert" className="mb-4 text-sm text-red-600">{problem}</p>}

      {form && (
        <Card className="mb-6 p-5">
          <form onSubmit={submit} className="space-y-3">
            <label className="block text-xs font-medium text-text-secondary">Name
              <input className={FIELD} value={form.name} maxLength={64} required placeholder="review-code" onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </label>
            <label className="block text-xs font-medium text-text-secondary">When to use it
              <input className={FIELD} value={form.description} maxLength={1024} required placeholder="Review code our way" onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
            <label className="block text-xs font-medium text-text-secondary">Instructions (you can paste a whole SKILL.md)
              <textarea className={`${FIELD} min-h-48 font-mono`} value={form.instructions} required
                onChange={(e) => (e.target.value.startsWith('---') && /\n---/.test(e.target.value) ? take(e.target.value) : setForm({ ...form, instructions: e.target.value }))} />
            </label>
            <input ref={file} type="file" accept=".md" hidden onChange={async (e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) take(await f.text()); }} />
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={busy}>Save</Button>
              <Button type="button" variant="secondary" onClick={() => setForm(null)}>Cancel</Button>
              <Button type="button" variant="secondary" onClick={() => file.current?.click()}><Upload size={15} /> Upload SKILL.md</Button>
            </div>
          </form>
        </Card>
      )}

      {skills === null && <p className="text-sm text-text-muted">Loading…</p>}
      {skills?.length === 0 && !form && (
        <p className="text-sm text-text-secondary">No skills yet. Add one here, or keep them in a project as .claude/skills/&lt;name&gt;/SKILL.md.</p>
      )}
      <ul className="space-y-3">
        {skills?.map((skill) => (
          <li key={skill.id}>
            <Card className="flex flex-wrap items-center gap-3 p-4">
              <div className="min-w-0 flex-1">
                <p className="truncate font-mono text-sm font-semibold text-text-primary">/{skill.name}</p>
                <p className="truncate text-xs text-text-secondary">{skill.description}</p>
              </div>
              <button type="button" role="switch" aria-checked={skill.enabled} aria-label={`Use ${skill.name}`} disabled={busy}
                onClick={() => act(() => saveSkill(skill.id, { name: skill.name, description: skill.description, instructions: skill.instructions, enabled: !skill.enabled }))}
                className={`flex h-5 w-9 items-center rounded-full p-0.5 ${skill.enabled ? 'justify-end bg-primary' : 'justify-start border border-border bg-surface-muted'}`}>
                <span className="h-4 w-4 rounded-full bg-white shadow" />
              </button>
              <Button variant="secondary" onClick={() => { setForm(skill); setProblem(''); }}>Edit</Button>
              {removing === skill.id ? (
                <Button variant="secondary" disabled={busy} onClick={() => act(() => deleteSkill(skill.id)).then(() => setRemoving(''))}>Delete for good?</Button>
              ) : (
                <Button variant="secondary" onClick={() => setRemoving(skill.id)} aria-label={`Delete ${skill.name}`}><Trash2 size={15} /></Button>
              )}
            </Card>
          </li>
        ))}
      </ul>

      {library.length > 0 && (
        <section className="mt-10" aria-labelledby="library-heading">
          <h2 id="library-heading" className="text-sm font-semibold text-text-primary">Built into Nova ({library.length})</h2>
          <p className="mb-4 text-xs text-text-secondary">Available in every session. A skill of yours with the same name replaces one.</p>
          {[...new Set(library.map((s) => s.group))].map((group) => (
            <div key={group} className="mb-5">
              <h3 className="mb-2 text-xs font-medium text-text-muted">{group}</h3>
              <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {library.filter((s) => s.group === group).map((skill) => (
                  <li key={skill.name} className="min-w-0 rounded-lg border border-border bg-surface p-3">
                    <p className="truncate font-mono text-xs font-semibold text-text-primary">/{skill.name}</p>
                    <p className="text-xs text-text-secondary">{skill.description}</p>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
