// Welcome (docs/webapp/2_DESIGN.md 5.2): the first visit ever. Plan a trip, see how it works, or try the demo.
import { Icon } from "../../shell/icons";
import { markOnboarded } from "../../shell/intro";
import { Illustration, LogoMark } from "../../ui/Brand";

export default function Welcome({ onPlan, onHowItWorks }: { onPlan: () => void; onHowItWorks: () => void }) {
  return (
    <main className="welcome" data-testid="welcome">
      <div className="welcome-blob" aria-hidden="true" />
      <div className="welcome-body">
        <LogoMark size={56} />
        <h1 className="welcome-title">Plan once. Orbis adapts when the day changes.</h1>
        <p className="welcome-sub">Rain, closures and traffic are checked for you, and changes are only made when you say yes.</p>
        <div className="welcome-actions">
          <button
            type="button"
            className="button button-primary welcome-primary"
            onClick={() => {
              markOnboarded();
              onPlan();
            }}
            data-testid="welcome-plan"
          >
            Plan a trip
          </button>
          <button type="button" className="button button-text" onClick={onHowItWorks} data-testid="welcome-how">
            See how it works
          </button>
          <a
            className="welcome-demo"
            href="/?mock=1#/plan"
            onClick={() => markOnboarded()}
            data-testid="welcome-demo"
          >
            Try the demo
          </a>
        </div>
      </div>
      <div className="welcome-foot">
        <Illustration name="hills" width={400} />
        <p className="welcome-place">
          <Icon name="pin" size={16} /> Munnar, Kerala
        </p>
      </div>
    </main>
  );
}
