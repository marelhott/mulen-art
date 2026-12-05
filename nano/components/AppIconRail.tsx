import React from 'react';
import { Camera, Library, Grid3X3, Images, Maximize2, User } from 'lucide-react';

export type RailRoute = 'mulen' | 'face-swap' | 'ai-upscaler' | 'reframe' | 'batch' | 'databanka';

function switchToMulenArt() {
  try {
    window.localStorage.setItem('mulen-active-app', 'art');
  } catch {
    // ignore storage errors
  }
  window.location.href = '/?app=art';
}

export function AppIconRail(props: {
  active: RailRoute;
  onNavigate: (route: RailRoute) => void;
  onOpenLibrary: () => void;
  onOpenFeed: () => void;
}) {
  const { active, onNavigate } = props;

  const items: Array<{ id: RailRoute; label: string; shortLabel: string; icon: React.ReactNode; bottom?: boolean }> = [
    { id: 'mulen', label: 'Mulen Nano', shortLabel: 'Nano', icon: <Grid3X3 className="w-[15px] h-[15px]" strokeWidth={1.6} /> },
    { id: 'ai-upscaler', label: 'AI Upscaler', shortLabel: 'Scale', icon: <Maximize2 className="w-[15px] h-[15px]" strokeWidth={1.6} /> },
    { id: 'face-swap', label: 'Face Swap', shortLabel: 'Face', icon: <User className="w-[15px] h-[15px]" strokeWidth={1.6} /> },
    { id: 'reframe', label: 'Reframe', shortLabel: 'Frame', icon: <Camera className="w-[15px] h-[15px]" strokeWidth={1.6} /> },
    { id: 'batch', label: 'Batch', shortLabel: 'Batch', icon: <Images className="w-[15px] h-[15px]" strokeWidth={1.6} />, bottom: true },
  ];

  const topItems = items.filter((item) => !item.bottom);
  const bottomItems = items.filter((item) => item.bottom);

  return (
    <nav className="mn-icon-rail flex w-[72px] shrink-0 overflow-y-auto border-r border-white/5 bg-[var(--bg-card)] flex-col items-center py-6 gap-2.5 z-30">
      {/* Persistent 1-click switcher to Mulen Art */}
      <button
        type="button"
        onClick={switchToMulenArt}
        title="Přepnout na Mulen Art"
        aria-label="Přepnout na Mulen Art"
        className="mn-app-switch relative w-14 min-h-[44px] mb-1 transition-colors flex flex-col items-center justify-center gap-1 text-zinc-400 hover:text-zinc-100"
      >
        <img
          src="/icons/brand-mark.png"
          alt="Mulen Art"
          className="mn-app-switch-logo w-[22px] h-[22px] object-contain opacity-80"
        />
        <span className="mn-rail-label max-w-full truncate text-[7px] font-bold uppercase tracking-[0.12em] leading-none">
          Art
        </span>
      </button>

      <div className="mn-rail-divider w-7 h-px bg-white/10 mb-1 shrink-0" />

      {topItems.map((item) => {
        const isActive = item.id === active;
        return (
          <button
            key={item.id}
            type="button"
            onClick={() => onNavigate(item.id)}
            title={item.label}
            aria-label={item.label}
            data-active={isActive ? 'true' : 'false'}
            className={`mn-rail-btn relative w-14 min-h-[48px] transition-colors flex flex-col items-center justify-center gap-1 ${
              isActive ? 'text-zinc-100' : 'text-zinc-400 hover:text-zinc-200'
            }`}
          >
            {item.icon}
            <span className="mn-rail-label max-w-full truncate text-[7px] font-bold uppercase tracking-[0.12em] leading-none">
              {item.shortLabel}
            </span>
            {isActive && <span className="mn-rail-indicator absolute left-0 top-1/2 -translate-y-1/2 w-[2px] h-6 bg-zinc-300 rounded-r-full" />}
          </button>
        );
      })}

      <div className="mt-auto flex w-full flex-col items-center gap-2.5 pt-4">
        <button
          type="button"
          onClick={props.onOpenLibrary}
          title="Sdílená knihovna zdrojů"
          aria-label="Sdílená knihovna zdrojů"
          className="mn-rail-btn flex min-h-[44px] w-14 flex-col items-center justify-center gap-1 text-[var(--text-secondary)] hover:text-[var(--accent)]"
        >
          <Library className="h-[15px] w-[15px]" strokeWidth={1.6} />
          <span className="mn-rail-label text-[7px] font-bold uppercase">Knihovna</span>
        </button>
        <button
          type="button"
          onClick={props.onOpenFeed}
          title="Výsledky ze všech sekcí"
          aria-label="Výsledky ze všech sekcí"
          className="mn-rail-btn flex min-h-[44px] w-14 flex-col items-center justify-center gap-1 text-[var(--text-secondary)] hover:text-[var(--accent)]"
        >
          <Images className="h-[15px] w-[15px]" strokeWidth={1.6} />
          <span className="mn-rail-label text-[7px] font-bold uppercase">Výsledky</span>
        </button>
      </div>

      {bottomItems.map((item) => {
        const isActive = item.id === active;
        return (
          <button
            key={item.id}
            type="button"
            onClick={() => onNavigate(item.id)}
            title={item.label}
            aria-label={item.label}
            data-active={isActive ? 'true' : 'false'}
            className={`mn-rail-btn relative w-14 min-h-[48px] transition-colors flex flex-col items-center justify-center gap-1 ${
              isActive ? 'text-zinc-100' : 'text-zinc-400 hover:text-zinc-200'
            }`}
          >
            {item.icon}
            <span className="mn-rail-label max-w-full truncate text-[7px] font-bold uppercase tracking-[0.12em] leading-none">
              {item.shortLabel}
            </span>
            {isActive && <span className="mn-rail-indicator absolute left-0 top-1/2 -translate-y-1/2 w-[2px] h-6 bg-zinc-300 rounded-r-full" />}
          </button>
        );
      })}
    </nav>
  );
}
