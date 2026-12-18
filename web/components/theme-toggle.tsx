"use client";

const KEY = "concord.theme";

/** Flip between light and dark and remember the choice in this browser. Which icon shows is
 * decided by CSS from data-theme, so this renders the same on the server and in the browser. */
export function ThemeToggle() {
  function toggle() {
    const root = document.documentElement;
    const next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
    root.setAttribute("data-theme", next);
    try {
      window.localStorage.setItem(KEY, next);
    } catch {
      // Private windows may refuse storage; the switch still applies to this page.
    }
  }

  return (
    <button type="button" onClick={toggle} className="pill gap-2 px-3" aria-label="Switch between light and dark theme"
      title="Switch between light and dark theme">
      <svg className="when-dark size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
        aria-hidden>
        <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5Z" strokeLinejoin="round" />
      </svg>
      <svg className="when-light size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
        aria-hidden>
        <circle cx="12" cy="12" r="4" />
        <path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"
          strokeLinecap="round" />
      </svg>
      <span className="when-dark">Dark</span>
      <span className="when-light">Light</span>
    </button>
  );
}
