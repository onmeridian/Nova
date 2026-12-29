import { useCallback, useEffect, useState } from 'react';
import { apiGetModels } from '../../services/models.api.js';
import { readChoice, saveChoice, sentModelId } from './modelList.js';

/**
 * The model for one conversation. A choice that has since been removed or blocked is still sent,
 * so the server says so, rather than quietly answering with a different model.
 */
export default function useModelChoice(thread) {
  const [found, setFound] = useState({ models: [], fallback: '' });
  const [stored, setStored] = useState(() => readChoice(thread));

  useEffect(() => {
    let alive = true;
    apiGetModels()
      .then((data) => { if (alive) setFound({ models: data.models || [], fallback: data.defaults?.chat || '' }); })
      .catch(() => {}); // no list (older server): the server picks the model
    return () => { alive = false; };
  }, []);

  useEffect(() => { setStored(readChoice(thread)); }, [thread]);

  const { models, fallback } = found;
  const missing = Boolean(stored && models.length && !models.some((m) => m.id === stored));
  const modelId = sentModelId(models, stored, fallback);

  const choose = useCallback((id) => { saveChoice(thread, id); setStored(id); }, [thread]);
  // A new chat gets its id after the first reply; keep the choice with it.
  const remember = useCallback((newThread) => { if (stored) saveChoice(newThread, stored); }, [stored]);

  return { models, value: missing ? '' : modelId, modelId, choose, remember };
}
