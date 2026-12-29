import { Download, FolderOpen } from 'lucide-react';
import DesktopFolder from './DesktopFolder';
import { downloadUrl, isDesktop } from '../../desktop/desktop';

// Shown until a folder is connected. Folders live on a person's computer, so only
// the desktop app connects one; the web says where to get it.

export default function ConnectFolder({ sessionId }) {
  return isDesktop() ? <DesktopFolder sessionId={sessionId} /> : <GetDesktopApp />;
}

function GetDesktopApp() {
  const installer = downloadUrl();
  return (
    <section aria-label="Work on a folder" className="mx-auto w-full max-w-md px-4 pt-10 pb-4 flex flex-col items-center gap-3 text-center text-xs">
      <span className="flex h-11 w-11 items-center justify-center rounded-full bg-surface-muted"><FolderOpen size={20} aria-hidden="true" /></span>
      <h3 className="text-base font-semibold">Work on a folder in the desktop app</h3>
      <p className="text-text-secondary">
        The agent works on folders on your computer through the Nova Code desktop app. Cloud runs for the web aren't available yet.
      </p>
      {installer && (
        <a href={installer} download className="h-9 rounded-full bg-primary px-5 text-white font-semibold flex items-center gap-1.5">
          <Download size={14} aria-hidden="true" /> Download for Windows
        </a>
      )}
    </section>
  );
}
