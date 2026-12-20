import { useEffect, useRef } from "react";
import { NavLink, Outlet, useLocation } from "react-router";
import { ThemeSwitch } from "./ThemeSwitch";

function Wordmark() {
  return (
    <span className="flex items-center gap-2">
      <svg aria-hidden="true" viewBox="0 0 28 28" className="h-6 w-6 shrink-0">
        <rect width="28" height="28" rx="6" className="fill-ink" />
        <path
          d="M7 9.5h14M7 14h14M7 18.5h14"
          className="stroke-paper"
          strokeOpacity="0.4"
          strokeWidth="1.4"
        />
        <path d="M12.6 6v16M15.4 6v16" className="stroke-paper" strokeWidth="1.6" />
      </svg>
      <span className="hidden text-[15px] font-medium tracking-[-0.01em] sm:inline">Ledgerline</span>
      <span className="hidden text-[15px] text-muted sm:inline">Lab</span>
    </span>
  );
}

// The current destination is marked by an amber bar under it: the accent marks the current selection.
const linkClass = ({ isActive }: { isActive: boolean }) =>
  `relative flex h-14 shrink-0 items-center px-2 text-sm font-medium whitespace-nowrap transition-colors duration-[120ms] after:absolute after:inset-x-2 after:bottom-0 after:h-0.5 after:rounded-full sm:px-3 sm:after:inset-x-3 ${
    isActive ? "text-ink after:bg-accent" : "text-muted hover:text-ink after:bg-transparent"
  }`;

export function Layout() {
  // On a phone the nav scrolls sideways: keep the current page's link in view.
  const nav = useRef<HTMLElement>(null);
  const { pathname } = useLocation();
  useEffect(() => {
    // Sideways only: scrollIntoView would also move the page up to the header.
    const show = () => {
      const bar = nav.current;
      const link = bar?.querySelector('[aria-current="page"]');
      if (!bar || !link) return;
      const a = link.getBoundingClientRect();
      const b = bar.getBoundingClientRect();
      if (a.right > b.right) bar.scrollLeft += a.right - b.right;
      else if (a.left < b.left) bar.scrollLeft -= b.left - a.left;
    };
    if (pathname) show();
    window.addEventListener("resize", show);
    return () => window.removeEventListener("resize", show);
  }, [pathname]);

  return (
    <div className="min-h-screen bg-paper">
      <header className="border-b border-rule bg-paper">
        <div className="container flex h-14 items-center gap-4 sm:gap-6">
          <NavLink to="/" aria-label="Ledgerline Lab home" className="shrink-0 rounded-sm">
            <Wordmark />
          </NavLink>
          <nav
            ref={nav}
            aria-label="Main"
            className="-mx-2 flex min-w-0 overflow-x-auto [scrollbar-width:none] sm:-mx-3"
          >
            <NavLink to="/" end className={linkClass}>
              Attacks
            </NavLink>
            <NavLink to="/coverage" className={linkClass}>
              Coverage
            </NavLink>
            <NavLink to="/policy" className={linkClass}>
              Policy
            </NavLink>
            <NavLink to="/connections" className={linkClass}>
              Connections
            </NavLink>
          </nav>
          <div className="ml-auto">
            <ThemeSwitch />
          </div>
        </div>
      </header>
      <main className="container pt-10 pb-24">
        <Outlet />
      </main>
    </div>
  );
}
