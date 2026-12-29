import React from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, BarChart3, Bot, Cloud, Cpu, Download, Headphones, MessageSquare, Settings, Shield, ShieldCheck, SlidersHorizontal, TrendingUp } from 'lucide-react';
import Button from '../components/Button';
import NovaCompass from '../components/NovaCompass';
import NovaMark from '../components/NovaMark';
import ProductPreview from '../components/ProductPreview';
import { services, whyChooseUs } from '../data/mockData';
import { useAuth } from '../context/AuthContext';
import { downloadUrl } from '../desktop/desktop';

const installer = downloadUrl();

const iconMap = { Cpu, Settings, Cloud, Shield, TrendingUp, Headphones, BarChart3 };

const steps = [
  { title: 'Describe the job', description: 'Write what the agent should do, in plain language.', icon: MessageSquare },
  { title: 'Review the draft', description: 'Adjust its sub-agents, tools and approval rules before anything is created.', icon: SlidersHorizontal },
  { title: 'Put it to work', description: 'Use it in Nova, add it to Microsoft Teams or publish it on your website.', icon: Bot },
  { title: 'Stay in control', description: 'Follow each step as it runs, and approve sensitive actions yourself.', icon: ShieldCheck },
];

function SectionHeading({ title, description }) {
  return (
    <div className="reveal mb-10 grid gap-4 lg:mb-14 lg:grid-cols-2 lg:items-end">
      <h2 className="max-w-lg text-balance text-3xl leading-[1.05] sm:text-5xl">{title}</h2>
      <p className="max-w-md text-base leading-relaxed text-text-secondary lg:justify-self-end">{description}</p>
    </div>
  );
}

export default function LandingPage() {
  const navigate = useNavigate();
  const { isAuthenticated } = useAuth();
  const start = () => navigate(isAuthenticated ? '/dashboard' : '/login');
  const startLabel = isAuthenticated ? 'Go to overview' : 'Get started';

  return (
    <div className="bg-canvas">
      <section className="overflow-hidden border-b border-border">
        <div className="section-container relative grid items-center gap-10 py-14 lg:min-h-[calc(100vh-64px)] lg:max-h-[860px] lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:py-0">
          <div className="rise-group relative z-10">
            <h1 className="text-[clamp(2.75rem,6.4vw,5.75rem)] leading-[0.95]">
              Set the direction. Agents do the&nbsp;work.
            </h1>
            <p className="mt-7 max-w-md text-lg leading-relaxed text-text-secondary">
              Describe a job and Nova drafts an agent for it. You choose its tools, approve what matters, and follow every step.
            </p>
            <div className="flex-wrap mt-9 flex flex-col gap-3 sm:flex-row">
              <Button size="lg" onClick={start}>{startLabel} <ArrowRight size={16} /></Button>
              <Button size="lg" variant="secondary" onClick={() => navigate('/documentation')}>Read the documentation</Button>
              {installer && (
                <a href={installer} download className="inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-border bg-surface px-5 py-2.5 text-[15px] font-medium text-text-primary transition hover:bg-surface-muted">
                  <Download size={16} aria-hidden="true" /> Download for Windows
                </a>
              )}
            </div>
          </div>
          <NovaCompass className="mx-auto w-full max-w-[340px] lg:-mr-20 lg:w-[calc(100%+5rem)] lg:max-w-[660px]" />
        </div>
      </section>

      <section id="services" className="scroll-mt-16 border-b border-border py-20 lg:py-28">
        <div className="section-container">
          <SectionHeading title="One place to build and run agents" description="From automating one workflow to running agents across departments." />
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {services.map((service) => {
              const Icon = iconMap[service.icon] || Cpu;
              return (
                <article key={service.id} className="reveal panel nova-card flex min-h-[260px] flex-col p-6">
                  <Icon size={22} strokeWidth={1.5} className="mb-auto text-text-secondary" />
                  <h3 className="mt-10 text-lg">{service.title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-text-secondary">{service.description}</p>
                </article>
              );
            })}
          </div>
        </div>
      </section>

      <section className="border-b border-border py-20 lg:py-28">
        <div className="reveal section-container grid items-center gap-12 lg:grid-cols-2 lg:gap-20">
          <div className="max-w-md">
            <h2 className="text-balance text-3xl leading-[1.05] sm:text-5xl">It asks before it acts</h2>
            <p className="mt-5 text-base leading-relaxed text-text-secondary">
              Agents read, compare and draft on their own. Anything that leaves the building, like an email to a vendor, waits for your yes.
            </p>
          </div>
          <ProductPreview />
        </div>
      </section>

      <section id="workflow" className="scroll-mt-16 border-b border-border py-20 lg:py-28">
        <div className="section-container">
          <SectionHeading title="From idea to working agent" description="Four steps, and nothing goes live until you have reviewed it." />
          <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {steps.map((step, index) => (
              <li key={step.title} className="reveal panel nova-card p-6">
                <div className="mb-14 flex items-start justify-between">
                  <span className="font-display text-4xl font-medium leading-none text-text-primary">{index + 1}</span>
                  <step.icon size={18} strokeWidth={1.5} className="text-text-muted" />
                </div>
                <h3 className="text-lg">{step.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-text-secondary">{step.description}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="border-b border-border py-20 lg:py-28">
        <div className="section-container">
          <SectionHeading title="Ready for enterprise" description="Security, scale and support for teams that depend on it." />
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {whyChooseUs.slice(0, 6).map((item) => (
              <article key={item.id} className="reveal panel nova-card p-6">
                <h3 className="text-base">{item.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-text-secondary">{item.description}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="section-container py-20 lg:py-28">
        <div className="reveal flex flex-col items-start justify-between gap-10 rounded-2xl bg-text-primary p-8 text-canvas sm:p-14 lg:flex-row lg:items-end">
          <div>
            <NovaMark size={40} />
            <h2 className="mt-8 max-w-2xl text-balance text-3xl leading-[1.05] !text-canvas sm:text-5xl">Start with one job your team repeats every week</h2>
          </div>
          <button type="button" onClick={start} className="inline-flex shrink-0 cursor-pointer items-center gap-2 rounded-lg bg-canvas px-5 py-2.5 text-[15px] font-medium text-text-primary transition-opacity hover:opacity-85">
            {startLabel} <ArrowRight size={16} />
          </button>
        </div>
      </section>
    </div>
  );
}
