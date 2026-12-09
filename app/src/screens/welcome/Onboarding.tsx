// How it works (docs/webapp/2_DESIGN.md 5.3): three cards, Next or swipe, Skip at any time. Finishing or skipping
// remembers it (orbis.onboarded). Also opened from More, "How Orbis works".
import { useRef, useState } from "react";
import { markOnboarded } from "../../shell/intro";
import { Illustration } from "../../ui/Brand";

const CARDS = [
  { art: "chips" as const, title: "Tell us what you like", body: "Describe the trip in your own words, or tap what you enjoy." },
  { art: "route" as const, title: "Get a day-by-day plan", body: "Opening hours, travel time and weather are already worked in." },
  { art: "swap" as const, title: "Stay on track", body: "When something changes, Orbis suggests a fix and you choose." },
];

export default function Onboarding({ onDone }: { onDone: () => void }) {
  const [index, setIndex] = useState(0);
  const touchX = useRef<number | null>(null);
  const card = CARDS[index];
  const last = index === CARDS.length - 1;

  const finish = () => {
    markOnboarded();
    onDone();
  };
  const go = (next: number) => setIndex(Math.max(0, Math.min(CARDS.length - 1, next)));

  return (
    <main
      className="onboarding"
      data-testid="onboarding"
      onTouchStart={(e) => (touchX.current = e.touches[0].clientX)}
      onTouchEnd={(e) => {
        if (touchX.current === null) return;
        const dx = e.changedTouches[0].clientX - touchX.current;
        touchX.current = null;
        if (Math.abs(dx) > 40) go(index + (dx < 0 ? 1 : -1));
      }}
    >
      <div className="onboarding-top">
        <button type="button" className="button button-text" onClick={finish} data-testid="onboarding-skip">
          Skip
        </button>
      </div>
      <section key={index} className="onboarding-card" aria-live="polite" data-testid={`onboarding-card-${index + 1}`}>
        <Illustration name={card.art} width={240} />
        <h1 className="onboarding-title">{card.title}</h1>
        <p className="onboarding-body">{card.body}</p>
      </section>
      <div className="onboarding-dots" role="tablist" aria-label="How it works">
        {CARDS.map((c, i) => (
          <button
            key={c.title}
            type="button"
            role="tab"
            aria-selected={i === index}
            aria-label={`${i + 1} of ${CARDS.length}: ${c.title}`}
            className={`onboarding-dot${i === index ? " is-active" : ""}`}
            onClick={() => go(i)}
          />
        ))}
      </div>
      <div className="onboarding-actions">
        {last ? (
          <button type="button" className="button button-primary" onClick={finish} data-testid="onboarding-start">
            Start planning
          </button>
        ) : (
          <button type="button" className="button button-sage" onClick={() => go(index + 1)} data-testid="onboarding-next">
            Next
          </button>
        )}
      </div>
    </main>
  );
}
