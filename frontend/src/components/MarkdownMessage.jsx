import React, { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { AlertTriangle, Download, ImageOff } from 'lucide-react';
import { useTheme } from '../theme';
import { imageSite, loadsWithoutAsking } from '../utils/images';

// Shared markdown renderer for agent chat and Nova chats. Replies are shown in
// full: nothing is clamped or truncated, tables scroll sideways inside the card
// instead of squeezing the column, and emoji are stripped so every reply reads
// the same way regardless of which model wrote it.

// Pictographs, dingbats, flags, variation selectors and joiners.
// Ticks and crosses stay: in a checklist or table they are the answer.
const EMOJI_RE =
  /(?![\u2705\u2713\u2714\u2717\u2718\u274C])[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{2300}-\u{23FF}\u{1F1E6}-\u{1F1FF}\u{FE0E}\u{FE0F}\u{200D}\u{20E3}]/gu;

export function stripEmoji(text) {
  if (!text) return '';
  return String(text)
    .replace(EMOJI_RE, '')
    .replace(/[ \t]+$/gm, '');
}

function AnswerImage({ src, alt, ...props }) {
  const [allowed, setAllowed] = useState(() => loadsWithoutAsking(src));
  if (!src) return null;
  if (!allowed) {
    return (
      <button
        type="button"
        onClick={() => setAllowed(true)}
        className="my-2.5 inline-flex max-w-full items-center gap-2 rounded-xl border border-border bg-surface-subtle px-3.5 py-2.5 text-left text-xs text-text-secondary hover:bg-surface-muted cursor-pointer"
      >
        <ImageOff size={14} aria-hidden="true" className="shrink-0" />
        <span className="min-w-0 break-words">Picture from {imageSite(src)} not loaded{alt ? ` (${alt})` : ''}. Click to load it.</span>
      </button>
    );
  }
  return (
    <span className="group relative my-2.5 inline-block max-w-full overflow-hidden rounded-xl border border-border bg-surface-subtle">
      <img src={src} alt={alt || ''} className="block max-w-full h-auto" {...props} />
      <button
          type="button"
          onClick={() => downloadImageSrc(src, alt)}
          title="Download image"
          aria-label="Download image"
          className="absolute right-2.5 top-2.5 inline-flex items-center gap-1 rounded-lg border border-border bg-surface/90 px-2.5 py-1.5 text-[11px] font-semibold text-text-secondary shadow-xs backdrop-blur-xs hover:bg-surface-muted hover:text-text-primary transition-colors cursor-pointer"
        >
          <Download size={12} />
          <span>Download</span>
      </button>
    </span>
  );
}

let mermaidQueue = Promise.resolve();
let lastMermaidTheme = null;
let mermaidSeq = 0;

function triggerFileDownload(href, filename) {
  const link = document.createElement('a');
  link.href = href;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
}

async function downloadSvgAsPng(containerEl, theme, filename = 'diagram.png') {
  const svgEl = containerEl?.querySelector('svg');
  if (!svgEl) return;

  const cloned = svgEl.cloneNode(true);
  cloned.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  cloned.setAttribute('xmlns:xlink', 'http://www.w3.org/1999/xlink');

  const rect = svgEl.getBoundingClientRect();
  const vb = svgEl.viewBox?.baseVal;
  const width = Math.max(1, Math.round(rect.width || vb?.width || 800));
  const height = Math.max(1, Math.round(rect.height || vb?.height || 600));
  cloned.setAttribute('width', String(width));
  cloned.setAttribute('height', String(height));

  const xml = new XMLSerializer().serializeToString(cloned);
  const dataUrl = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(xml)}`;

  const img = new Image();
  await new Promise((resolve, reject) => {
    img.onload = resolve;
    img.onerror = reject;
    img.src = dataUrl;
  });

  const scale = 2;
  const canvas = document.createElement('canvas');
  canvas.width = width * scale;
  canvas.height = height * scale;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  ctx.fillStyle = theme === 'light' ? '#ffffff' : '#0c0e16';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.scale(scale, scale);
  ctx.drawImage(img, 0, 0, width, height);

  const pngUrl = canvas.toDataURL('image/png');
  triggerFileDownload(pngUrl, filename);
}

async function downloadImageSrc(src, alt = 'image') {
  if (!src) return;
  const baseName = (alt || 'image').replace(/[^a-zA-Z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'image';
  if (src.startsWith('data:')) {
    const extMatch = src.match(/^data:image\/([a-zA-Z0-9+.-]+);/);
    const ext = (extMatch?.[1] || 'png').replace('svg+xml', 'svg').replace('jpeg', 'jpg');
    triggerFileDownload(src, `${baseName}.${ext}`);
    return;
  }
  try {
    const res = await fetch(src);
    if (!res.ok) throw new Error('Fetch failed');
    const blob = await res.blob();
    const ext = (blob.type.split('/')[1] || 'png').replace('svg+xml', 'svg').replace('jpeg', 'jpg');
    const blobUrl = URL.createObjectURL(blob);
    triggerFileDownload(blobUrl, `${baseName}.${ext}`);
    setTimeout(() => URL.revokeObjectURL(blobUrl), 2000);
  } catch {
    triggerFileDownload(src, `${baseName}.png`);
  }
}

const MermaidDiagram = React.memo(function MermaidDiagram({ chart }) {
  const theme = useTheme();
  const [svg, setSvg] = useState('');
  const [failed, setFailed] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const svgContainerRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    setFailed(false);

    const job = mermaidQueue.then(async () => {
      if (cancelled) return;
      const mod = await import('mermaid');
      const mermaid = mod.default || mod;
      const targetTheme = theme === 'light' ? 'default' : 'dark';
      if (lastMermaidTheme !== targetTheme) {
        mermaid.initialize({
          startOnLoad: false,
          theme: targetTheme,
          securityLevel: 'strict',
        });
        lastMermaidTheme = targetTheme;
      }

      const sandbox = document.createElement('div');
      sandbox.style.cssText =
        'position:fixed;left:-99999px;top:-99999px;width:1200px;visibility:hidden;pointer-events:none;';
      document.body.appendChild(sandbox);

      try {
        mermaidSeq += 1;
        const renderId = `mermaid-svg-${mermaidSeq}`;
        const { svg: rendered } = await mermaid.render(renderId, chart, sandbox);
        if (!cancelled) setSvg(rendered);
      } finally {
        sandbox.remove();
      }
    });

    mermaidQueue = job.catch(() => {
      if (!cancelled) setFailed(true);
    });

    return () => {
      cancelled = true;
    };
  }, [chart, theme]);

  if (failed) {
    return <code className="msg-code">{chart}</code>;
  }
  if (!svg) {
    return (
      <div className="my-2.5 rounded-xl border border-border bg-surface-subtle px-4 py-3 text-xs text-text-muted">
        Rendering diagram...
      </div>
    );
  }
  const handleDownload = async () => {
    if (downloading || !svgContainerRef.current) return;
    setDownloading(true);
    try {
      await downloadSvgAsPng(svgContainerRef.current, theme, 'flowchart-diagram.png');
    } catch (err) {
      console.error('Diagram download failed:', err);
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="group relative my-2.5 w-full rounded-xl border border-border bg-surface-subtle p-4">
      <button
        type="button"
        onClick={handleDownload}
        disabled={downloading}
        title="Download diagram as PNG"
        aria-label="Download diagram as PNG"
        className="absolute right-3 top-3 z-10 inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface/90 px-2.5 py-1.5 text-[11px] font-semibold text-text-secondary shadow-xs backdrop-blur-xs hover:bg-surface-muted hover:text-text-primary transition-colors cursor-pointer disabled:opacity-50"
      >
        <Download size={12} />
        <span>{downloading ? 'Saving...' : 'Download PNG'}</span>
      </button>
      <div
        ref={svgContainerRef}
        className="w-full overflow-x-auto pt-2 [&_svg]:block [&_svg]:mx-auto [&_svg]:max-w-full [&_svg]:h-auto"
        dangerouslySetInnerHTML={{ __html: svg }}
      />
    </div>
  );
});

const components = {
  table: ({ node, ...props }) => (
    <div className="msg-table-wrap">
      <table className="msg-table" {...props} />
    </div>
  ),
  th: ({ node, ...props }) => <th {...props} />,
  td: ({ node, ...props }) => <td {...props} />,
  h1: ({ node, ...props }) => <h1 className="msg-h1" {...props} />,
  h2: ({ node, ...props }) => <h2 className="msg-h2" {...props} />,
  h3: ({ node, ...props }) => <h3 className="msg-h3" {...props} />,
  h4: ({ node, ...props }) => <h4 className="msg-h3" {...props} />,
  p: ({ node, ...props }) => <p className="mb-2.5 last:mb-0 leading-[1.65]" {...props} />,
  ul: ({ node, ...props }) => <ul className="list-disc pl-5 mb-2.5 space-y-1 marker:text-primary" {...props} />,
  ol: ({ node, ...props }) => <ol className="list-decimal pl-5 mb-2.5 space-y-1 marker:text-primary marker:font-semibold" {...props} />,
  blockquote: ({ node, ...props }) => <blockquote className="msg-quote" {...props} />,
  hr: () => <hr className="my-4 border-border" />,
  a: ({ node, ...props }) => <a className="text-primary font-semibold hover:underline" target="_blank" rel="noopener noreferrer" {...props} />,
  img: ({ node, ...props }) => <AnswerImage {...props} />,
  pre: ({ node, children, ...props }) => {
    const child = React.Children.toArray(children)[0];
    const cls = child?.props?.className || '';
    const hastCls = node?.children?.[0]?.properties?.className;
    const isMermaid =
      /\blanguage-mermaid\b/i.test(cls) ||
      (Array.isArray(hastCls) && hastCls.some((c) => /\blanguage-mermaid\b/i.test(String(c))));
    if (isMermaid) {
      return <>{children}</>;
    }
    return <pre {...props}>{children}</pre>;
  },
  code: ({ node, inline, className, ...props }) => {
    const raw = String(props.children ?? '');
    if (!inline && /\blanguage-mermaid\b/i.test(className || '')) {
      return <MermaidDiagram chart={raw.replace(/\n$/, '')} />;
    }
    return inline || !/\n/.test(raw)
      ? <code className="bg-surface-muted text-primary px-1.5 py-0.5 rounded-md text-[13px] font-mono border border-border" {...props} />
      : <code className="msg-code" {...props} />;
  },
};

const MarkdownMessage = React.memo(function MarkdownMessage({ content, assistantReply = false }) {
  // Older stored responses omit the Error prefix. Never style user echoes as policy notices.
  const text = typeof content === 'string' ? content.trim() : '';
  const detail = text.replace(/^(?:Error:\s*|### Error\s+)/i, '');
  const security = /^(?:Potential prompt-injection input detected|Security policy blocked this plan|This file contains instruction-override content|I cannot process this request as it contains potential prompt override instructions|Output blocked by content moderation policy)/i.test(detail);
  const scope = /^(?:I can only help with my assigned tasks|I couldn't verify this request against my assigned role|This agent needs a saved mission)/i.test(detail);
  if (assistantReply && (security || scope || detail !== text)) {
    return (
      <div role="alert" className="my-2 flex items-start gap-3 rounded-xl border border-warning/40 border-l-4 border-l-warning bg-warning/10 px-4 py-3 text-text-primary shadow-sm">
        <AlertTriangle aria-hidden="true" size={20} className="mt-0.5 shrink-0 text-warning" />
        <div className="min-w-0">
          <strong className="block text-sm font-semibold">
            {security ? 'Security warning' : scope ? 'Agent scope' : 'Request failed'}
          </strong>
          <p className="mt-1 break-words text-sm leading-6">{detail}</p>
        </div>
      </div>
    );
  }
  return (
    <div className="msg-md">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {stripEmoji(content)}
      </ReactMarkdown>
    </div>
  );
});

export default MarkdownMessage;
