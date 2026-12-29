// Monaco, bundled with the app (nothing fetched from outside) and loaded only when the editor first shows.
// Workers come from the monaco-editor package through Vite's ?worker imports.
import EditorWorker from 'monaco-editor/editor/editor.worker?worker';
import JsonWorker from 'monaco-editor/language/json/json.worker?worker';
import CssWorker from 'monaco-editor/language/css/css.worker?worker';
import HtmlWorker from 'monaco-editor/language/html/html.worker?worker';
import TsWorker from 'monaco-editor/language/typescript/ts.worker?worker';

let loading = null;

export function loadMonaco() {
  if (!loading) {
    globalThis.MonacoEnvironment = {
      getWorker(_id, label) {
        if (label === 'json') return new JsonWorker();
        if (label === 'css' || label === 'scss' || label === 'less') return new CssWorker();
        if (label === 'html' || label === 'handlebars' || label === 'razor') return new HtmlWorker();
        if (label === 'typescript' || label === 'javascript') return new TsWorker();
        return new EditorWorker();
      },
    };
    loading = import('monaco-editor');
  }
  return loading;
}

export const monacoTheme = (theme) => (theme === 'light' ? 'vs' : 'vs-dark');
