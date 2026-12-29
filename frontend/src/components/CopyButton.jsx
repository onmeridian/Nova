import React, { useEffect, useRef, useState } from 'react';
import { Check, Copy } from 'lucide-react';

function buildClipboardHtml(rootEl) {
  if (!rootEl) return '';
  const clone = rootEl.cloneNode(true);

  const styleAll = (selector, css) => {
    clone.querySelectorAll(selector).forEach((el) => {
      el.removeAttribute('class');
      el.setAttribute('style', css);
    });
  };

  styleAll('h1', 'margin:16px 0 8px;font-size:20px;font-weight:700;color:#111827;');
  styleAll('h2', 'margin:14px 0 6px;font-size:17px;font-weight:700;color:#111827;');
  styleAll('h3,h4', 'margin:12px 0 6px;font-size:15px;font-weight:600;color:#111827;');
  styleAll('p', 'margin:0 0 10px;line-height:1.6;');
  styleAll('ul,ol', 'margin:0 0 10px;padding-left:22px;');
  styleAll('li', 'margin:0 0 4px;');
  styleAll('table', 'border-collapse:collapse;width:100%;margin:10px 0;font-size:13px;');
  styleAll('th', 'border:1px solid #d1d5db;padding:6px 10px;text-align:left;background:#f3f4f6;font-weight:600;color:#111827;');
  styleAll('td', 'border:1px solid #d1d5db;padding:6px 10px;text-align:left;color:#111827;');
  styleAll('blockquote', 'border-left:3px solid #cbd0d8;padding:6px 12px;margin:8px 0;background:#f9fafb;color:#374151;');

  clone.querySelectorAll('code').forEach((el) => {
    const isBlock = el.classList.contains('msg-code') || el.parentElement?.tagName === 'PRE';
    el.removeAttribute('class');
    el.setAttribute(
      'style',
      isBlock
        ? 'display:block;font-family:Consolas,Menlo,monospace;font-size:13px;background:#f3f4f6;color:#111827;padding:10px 12px;border-radius:6px;white-space:pre-wrap;margin:8px 0;'
        : 'font-family:Consolas,Menlo,monospace;font-size:13px;background:#f3f4f6;color:#111827;padding:1px 5px;border-radius:4px;'
    );
  });

  return `<div style="font-family:Inter,Segoe UI,Arial,sans-serif;font-size:14px;color:#111827;line-height:1.6;">${clone.innerHTML}</div>`;
}

/** Copies a reply (rich HTML + plain Markdown) to the clipboard and confirms briefly. */
export default function CopyButton({ text, containerRef = null, className = '' }) {
  const [copied, setCopied] = useState(false);
  const btnRef = useRef(null);

  useEffect(() => {
    if (!copied) return undefined;
    const timer = setTimeout(() => setCopied(false), 1800);
    return () => clearTimeout(timer);
  }, [copied]);

  const copy = async () => {
    try {
      const targetEl =
        containerRef?.current ||
        btnRef.current?.parentElement?.previousElementSibling?.querySelector('.msg-md') ||
        btnRef.current?.parentElement?.parentElement?.querySelector('.msg-md');
      const html = buildClipboardHtml(targetEl);

      if (html && typeof ClipboardItem !== 'undefined' && navigator.clipboard?.write) {
        await navigator.clipboard.write([
          new ClipboardItem({
            'text/html': new Blob([html], { type: 'text/html' }),
            'text/plain': new Blob([text], { type: 'text/plain' }),
          }),
        ]);
      } else {
        await navigator.clipboard.writeText(text);
      }
      setCopied(true);
    } catch (err) {
      try {
        await navigator.clipboard.writeText(text);
        setCopied(true);
      } catch (fallbackErr) {
        console.error('Copy failed:', err, fallbackErr);
      }
    }
  };

  const Icon = copied ? Check : Copy;

  return (
    <button
      ref={btnRef}
      type="button"
      onClick={copy}
      className={`inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] font-medium text-text-muted hover:text-text-primary hover:bg-surface-muted transition-colors cursor-pointer ${className}`}
      aria-label="Copy reply"
    >
      <Icon size={12} className={copied ? 'text-accent' : ''} />
      <span aria-live="polite">{copied ? 'Copied' : 'Copy'}</span>
    </button>
  );
}
