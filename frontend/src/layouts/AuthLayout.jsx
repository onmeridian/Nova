import React from 'react';
import { AlertCircle, ArrowLeft } from 'lucide-react';
import BrandLockup from '../components/BrandLockup';
import NovaCompass from '../components/NovaCompass';
import ThemeToggle from '../components/ThemeToggle';

/** Error line shown above the submit button on account pages. */
export function AuthError({ children }) {
  if (!children) return null;
  return (
    <div role="alert" className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-[13px] text-red-700">
      <AlertCircle size={16} className="mt-px shrink-0 text-red-600" />
      <span className="min-w-0 break-words">{children}</span>
    </div>
  );
}

/** Frame for sign-in, sign-up and password pages: the compass on the left, the form on the right. */
export default function AuthLayout({ title, description, onBack, backLabel = 'Back', role, footer, children }) {
  return (
    <div className="grid min-h-screen bg-canvas lg:grid-cols-[minmax(0,1.15fr)_minmax(480px,1fr)]">
      <aside className="relative hidden overflow-hidden lg:block">
        <BrandLockup to="/" size="lg" className="relative z-10 m-10" />
        <NovaCompass className="!absolute -bottom-[14%] -left-[16%] w-[min(112%,118vh)]" />
      </aside>

      <main className="flex min-h-screen flex-col bg-surface px-5 py-5 sm:px-10 sm:py-8 lg:border-l lg:border-border lg:px-16">
        <div className="flex items-center justify-between">
          <button
            type="button"
            onClick={onBack}
            aria-label={backLabel}
            className="-ml-2 inline-flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-[13px] font-medium text-text-secondary transition-colors hover:text-text-primary"
          >
            <ArrowLeft size={15} /> Back
          </button>
          <ThemeToggle />
        </div>

        <div key={title} className="rise-group mx-auto flex w-full max-w-[400px] flex-1 flex-col justify-center py-10" role={role}>
          <BrandLockup to="/" size="md" className="mb-12 lg:!hidden" />
          <h1 className="text-balance text-4xl leading-[1.05] sm:text-5xl">{title}</h1>
          {description && <p className="mt-4 text-[15px] leading-relaxed text-text-secondary">{description}</p>}
          <div className="mt-9">{children}</div>
          {footer && <p className="mt-8 border-t border-border pt-6 text-sm text-text-secondary">{footer}</p>}
        </div>
      </main>
    </div>
  );
}
