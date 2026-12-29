import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import './index.css';
import { externalWindow, invoke, isDesktop, refreshStore, watchDriverExits } from './desktop/desktop';
import { setRefreshStore } from './services/http';

const render = () => ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);

if (isDesktop()) {
  watchDriverExits();
  window.open = externalWindow((url) => { invoke('open_external', { url }); });
  setRefreshStore(refreshStore).catch(() => {}).finally(render); // a failed read just means signing in again
} else {
  render();
}
