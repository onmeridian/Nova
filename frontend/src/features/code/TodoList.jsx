import { CheckCircle2, Circle, Loader2 } from 'lucide-react';

// The agent's to-do list for one turn.

const MARK = {
  done: [CheckCircle2, 'text-emerald-600', 'Done'],
  in_progress: [Loader2, 'text-primary animate-spin', 'In progress'],
  pending: [Circle, 'text-text-muted', 'Pending'],
};

export default function TodoList({ items, running = false }) {
  if (!items?.length) return null;
  return (
    <div className="py-1 text-xs">
      <p className="mb-1 font-semibold text-text-secondary">To-do · {items.filter((t) => t.status === 'done').length}/{items.length}</p>
      <ul className="flex max-h-40 flex-col gap-1 overflow-y-auto">
        {items.map((todo, i) => {
          // A finished or stopped turn has nothing in progress any more.
          const [Icon, tone, label] = MARK[todo.status === 'in_progress' && !running ? 'pending' : todo.status];
          return (
            <li key={i} className="flex items-start gap-1.5">
              <Icon size={12} aria-label={label} className={`mt-0.5 shrink-0 ${tone}`} />
              <span className={todo.status === 'done' ? 'text-text-muted line-through' : 'text-text-primary'}>{todo.text}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
