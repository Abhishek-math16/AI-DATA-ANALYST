import { type MouseEvent, useEffect, useRef, useState } from 'react';
import {
  ArrowRight, BarChart3, ChevronLeft, CirclePlay, FileSpreadsheet, Lightbulb,
  MapPin, Moon, Sun, TrendingUp, X,
} from 'lucide-react';
import BrandMark from './BrandMark';
import './LandingPage.css';

const TOUR_STORAGE_KEY = 'aba_public_tour_seen';

const tourSteps = [
  {
    title: 'Start with a spreadsheet',
    description: 'Add a CSV or Excel file from your business. This tour uses a sample sales file, so you can look around before signing in.',
  },
  {
    title: 'Ask the question on your mind',
    description: 'The sample asks which region led sales. You can follow up about another region, a product, or a change over time.',
  },
  {
    title: 'Review the evidence and share',
    description: 'Check the figures behind the answer, see what they mean for your decision, and export a report for your team.',
  },
];

const regionSales = [
  { label: 'North', sales: 52 },
  { label: 'West', sales: 34 },
  { label: 'South', sales: 26 },
  { label: 'East', sales: 16 },
];

const useCases = [
  { icon: BarChart3, title: 'Review sales performance', question: 'Which products drove the most sales?', detail: 'Compare results across products, territories, and sales channels before the weekly review.' },
  { icon: MapPin, title: 'Investigate a change', question: 'Where did sales fall last month?', detail: 'Break a headline number down by time or segment to see where a change is concentrated.' },
  { icon: TrendingUp, title: 'Plan for the next cycle', question: 'What could sales look like next quarter?', detail: 'Use the history you have to explore a forecast and review its assumptions before making a plan.' },
];

function isFirstVisit() {
  try { return localStorage.getItem(TOUR_STORAGE_KEY) !== 'seen'; }
  catch { return true; }
}

function SampleAnalysis({ highlightedStep }: { highlightedStep: number | null }) {
  return (
    <figure className="landing-sample" aria-labelledby="landing-sample-caption">
      <figcaption id="landing-sample-caption" className="landing-sample-caption">
        <span><BarChart3 size={17} /> Sales performance</span>
        <span className="landing-sample-tag">Sample analysis</span>
      </figcaption>
      <div className={`landing-sample-source${highlightedStep === 0 ? ' is-highlighted' : ''}`}>
        <span><FileSpreadsheet size={16} /> Regional sales.xlsx</span>
        <span>Monthly review</span>
      </div>
      <div className={`landing-sample-question${highlightedStep === 1 ? ' is-highlighted' : ''}`}>
        <span>Business question</span>
        <p>Which region led sales this month?</p>
      </div>
      <div className={`landing-sample-result${highlightedStep === 2 ? ' is-highlighted' : ''}`}>
        <div className="landing-chart-heading">
          <h2>Sales by region</h2>
          <span><strong>$128k</strong> total sales</span>
        </div>
        <ul className="landing-sample-bars" aria-label="Sales by region in thousands of dollars">
          {regionSales.map(({ label, sales }) => (
            <li key={label}>
              <span>{label}</span>
              <div aria-hidden="true"><i style={{ width: `${sales / regionSales[0].sales * 100}%` }} /></div>
              <strong>${sales}k</strong>
            </li>
          ))}
        </ul>
        <p className="landing-sample-insight"><Lightbulb size={16} /><span><strong>North led at $52k.</strong> Check which products drove the result before adjusting stock.</span></p>
      </div>
    </figure>
  );
}

interface LandingPageProps {
  onSignIn: () => void;
  themeMode: 'light' | 'dark';
  onToggleTheme: () => void;
}

export default function LandingPage({ onSignIn, themeMode, onToggleTheme }: LandingPageProps) {
  const [tourOpen, setTourOpen] = useState(isFirstVisit);
  const [step, setStep] = useState(0);
  const tourHeadingRef = useRef<HTMLHeadingElement>(null);
  const tourTriggerRef = useRef<HTMLButtonElement>(null);
  const returnFocusRef = useRef<HTMLButtonElement | null>(null);
  const focusTourRef = useRef(false);
  const lastStep = step === tourSteps.length - 1;

  useEffect(() => {
    if (tourOpen && focusTourRef.current) {
      focusTourRef.current = false;
      tourHeadingRef.current?.focus({ preventScroll: true });
      tourHeadingRef.current?.scrollIntoView({ block: 'nearest' });
    }
  }, [tourOpen]);

  const openTour = (event: MouseEvent<HTMLButtonElement>) => {
    returnFocusRef.current = event.currentTarget;
    setStep(0);
    if (tourOpen) {
      tourHeadingRef.current?.focus({ preventScroll: true });
      tourHeadingRef.current?.scrollIntoView({ block: 'nearest' });
    } else {
      focusTourRef.current = true;
      setTourOpen(true);
    }
  };

  const closeTour = () => {
    setTourOpen(false);
    try { localStorage.setItem(TOUR_STORAGE_KEY, 'seen'); }
    catch { /* The tour still works when browser storage is unavailable. */ }
    (returnFocusRef.current ?? tourTriggerRef.current)?.focus();
  };

  return (
    <div className="public-landing" id="top">
      <a className="landing-skip" href="#landing-main">Skip to content</a>
      <header className="landing-header">
        <div className="landing-container landing-nav">
          <a className="landing-brand" href="#top"><BrandMark /><span>AI Data Analyst</span></a>
          <nav className="landing-nav-links" aria-label="Landing page">
            <a href="#use-cases">Use cases</a>
            <a href="#business-review">How it fits</a>
          </nav>
          <div className="landing-nav-actions">
            <button type="button" className="landing-theme" onClick={onToggleTheme} aria-label={`Switch to ${themeMode === 'dark' ? 'light' : 'dark'} theme`}>
              {themeMode === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
            </button>
            <button type="button" className="landing-sign-in" onClick={onSignIn}>Sign in</button>
          </div>
        </div>
      </header>

      <main id="landing-main">
        <section className="landing-hero" aria-labelledby="landing-heading">
          <div className="landing-container landing-hero-grid">
            <div className="landing-hero-copy">
              <h1 id="landing-heading">Get business answers from your spreadsheets.</h1>
              <p>Find what changed, understand where it happened, and decide what to do next. Ask a question about the CSV or Excel files your team already uses.</p>
              <div className="landing-hero-actions">
                <button type="button" className="landing-button landing-button-primary" onClick={onSignIn}>Open workspace <ArrowRight size={18} /></button>
                <button type="button" className="landing-button landing-button-secondary" ref={tourTriggerRef} onClick={openTour} aria-expanded={tourOpen} aria-controls={tourOpen ? 'landing-tour' : undefined}>
                  <CirclePlay size={18} /> Take the tour
                </button>
              </div>
            </div>

            <div className="landing-demo">
              <SampleAnalysis highlightedStep={tourOpen ? step : null} />
              {tourOpen && (
                <section
                  id="landing-tour" className="landing-tour" aria-labelledby="landing-tour-heading"
                  onKeyDown={(event) => { if (event.key === 'Escape') closeTour(); }}
                >
                  <div className="landing-tour-top">
                    <span><CirclePlay size={15} /> Guided tour</span>
                    <button type="button" onClick={closeTour} className="landing-tour-close" aria-label="Close tour"><X size={17} /></button>
                  </div>
                  <div className="landing-tour-content" aria-live="polite" aria-atomic="true">
                    <h2 id="landing-tour-heading" ref={tourHeadingRef} tabIndex={-1}>{tourSteps[step].title}</h2>
                    <p>{tourSteps[step].description}</p>
                    <span className="landing-tour-progress">Step {step + 1} of {tourSteps.length}</span>
                  </div>
                  <div className="landing-tour-controls">
                    {step > 0 && <button type="button" className="landing-tour-back" onClick={() => setStep(step - 1)}><ChevronLeft size={15} /> Back</button>}
                    <button type="button" className="landing-tour-next" onClick={() => lastStep ? closeTour() : setStep(step + 1)}>
                      {lastStep ? 'Finish tour' : 'Next'} <ArrowRight size={15} />
                    </button>
                  </div>
                </section>
              )}
            </div>
          </div>
        </section>

        <section className="landing-container landing-use-cases" id="use-cases" aria-labelledby="landing-use-cases-heading">
          <h2 id="landing-use-cases-heading">Answers for the work you do every week.</h2>
          <div className="landing-use-case-grid">
            {useCases.map(({ icon: Icon, title, question, detail }) => (
              <article key={title} className="landing-use-case">
                <span className="landing-use-case-icon"><Icon size={20} /></span>
                <h3>{title}</h3>
                <p className="landing-use-case-question">“{question}”</p>
                <p>{detail}</p>
              </article>
            ))}
          </div>
        </section>

        <section className="landing-container landing-review" id="business-review" aria-labelledby="landing-review-heading">
          <div className="landing-review-panel">
            <img src={`${import.meta.env.BASE_URL}business-review.webp`} alt="Colleagues reviewing a sales chart together" width={1200} height={800} loading="lazy" decoding="async" />
            <div className="landing-review-copy">
              <h2 id="landing-review-heading">Bring the evidence to your next business review.</h2>
              <ul>
                <li><strong>Bring the latest numbers.</strong> Upload a sales, operations, or finance spreadsheet.</li>
                <li><strong>Follow the question.</strong> Compare results, ask a follow-up, and check the figures behind the answer.</li>
                <li><strong>Share what matters.</strong> Export the findings and recommended actions as a report for your team.</li>
              </ul>
              <button type="button" className="landing-button landing-button-primary" onClick={onSignIn}>Open workspace <ArrowRight size={18} /></button>
            </div>
          </div>
        </section>
      </main>

      <footer className="landing-footer">
        <div className="landing-container landing-footer-content">
          <a href="#top" className="landing-brand"><BrandMark /><span>AI Data Analyst</span></a>
          <button type="button" className="landing-footer-tour" onClick={openTour}><CirclePlay size={17} /> Replay the tour</button>
        </div>
      </footer>
    </div>
  );
}
