import React from "react";

export function NanoDotLogo({ size = 22 }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 40 40"
      width={size}
      height={size}
      fill="none"
      aria-hidden="true"
    >
      <circle cx="20" cy="20" r="2.4" fill="currentColor" />
      <circle cx="20" cy="9.5" r="1.7" fill="currentColor" />
      <circle cx="27.4" cy="12.6" r="1.6" fill="currentColor" opacity="0.95" />
      <circle cx="30.5" cy="20" r="1.5" fill="currentColor" opacity="0.9" />
      <circle cx="27.4" cy="27.4" r="1.6" fill="currentColor" opacity="0.95" />
      <circle cx="20" cy="30.5" r="1.7" fill="currentColor" />
      <circle cx="12.6" cy="27.4" r="1.6" fill="currentColor" opacity="0.95" />
      <circle cx="9.5" cy="20" r="1.5" fill="currentColor" opacity="0.9" />
      <circle cx="12.6" cy="12.6" r="1.6" fill="currentColor" opacity="0.95" />
      <circle cx="20" cy="5.8" r="1.05" fill="currentColor" opacity="0.55" />
      <circle cx="30" cy="10" r="1.0" fill="currentColor" opacity="0.45" />
      <circle cx="34.2" cy="20" r="0.95" fill="currentColor" opacity="0.4" />
      <circle cx="30" cy="30" r="1.0" fill="currentColor" opacity="0.45" />
      <circle cx="20" cy="34.2" r="1.05" fill="currentColor" opacity="0.55" />
      <circle cx="10" cy="30" r="1.0" fill="currentColor" opacity="0.45" />
      <circle cx="5.8" cy="20" r="0.95" fill="currentColor" opacity="0.4" />
      <circle cx="10" cy="10" r="1.0" fill="currentColor" opacity="0.45" />
    </svg>
  );
}

export default function AppLauncher({ onSelectArt, onSelectNano }) {
  const isLight =
    typeof document !== "undefined" &&
    document.documentElement.dataset.theme !== "dark";

  const surface = isLight ? "#fcfcfc" : "#0b0c0a";
  const cardBg = isLight ? "#ffffff" : "#141613";
  const cardBorder = isLight ? "rgba(28, 28, 28, 0.1)" : "rgba(244, 246, 238, 0.12)";
  const textMain = isLight ? "#1c1c1c" : "#f2f4ec";
  const textMuted = isLight ? "rgba(28, 28, 28, 0.56)" : "rgba(242, 244, 236, 0.58)";

  const cardStyle = {
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    justifyContent: "center",
    gap: 14,
    width: 220,
    height: 220,
    padding: 24,
    borderRadius: 16,
    border: `1px solid ${cardBorder}`,
    background: cardBg,
    color: textMain,
    cursor: "pointer",
    textAlign: "center",
    boxShadow: isLight
      ? "0 1px 3px rgba(0,0,0,0.04), 0 8px 24px -8px rgba(0,0,0,0.06)"
      : "0 14px 36px rgba(0,0,0,0.45)",
    transition: "transform 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease",
  };

  return (
    <main
      style={{
        position: "fixed",
        inset: 0,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        gap: 28,
        padding: 24,
        background: surface,
        color: textMain,
        fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        zIndex: 9999,
      }}
    >
      <div style={{ textAlign: "center" }}>
        <h1 style={{ margin: 0, fontSize: 18, fontWeight: 600, letterSpacing: "-0.01em" }}>
          Vyber aplikaci
        </h1>
        <p style={{ margin: "6px 0 0", fontSize: 13, color: textMuted }}>
          Volba se zapamatuje. Kdykoli můžeš přepnout jedním klikem v levé liště.
        </p>
      </div>

      <div style={{ display: "flex", flexWrap: "wrap", gap: 18, justifyContent: "center" }}>
        <button
          type="button"
          onClick={onSelectArt}
          style={cardStyle}
          onMouseEnter={(e) => {
            e.currentTarget.style.transform = "translateY(-2px)";
            e.currentTarget.style.borderColor = isLight ? "rgba(28,28,28,0.28)" : "rgba(168,191,143,0.45)";
          }}
          onMouseLeave={(e) => {
            e.currentTarget.style.transform = "translateY(0)";
            e.currentTarget.style.borderColor = cardBorder;
          }}
        >
          <img
            src="/icons/brand-mark.png"
            alt="Mulen Art"
            width={44}
            height={44}
            style={{ objectFit: "contain", opacity: isLight ? 0.85 : 0.92, filter: isLight ? "none" : "invert(1) brightness(1.4)" }}
          />
          <div>
            <div style={{ fontSize: 15, fontWeight: 600 }}>Mulen Art</div>
            <div style={{ marginTop: 4, fontSize: 12, color: textMuted }}>
              Ateliér, Vari, unCLIP, Reduce, Koláž, Breeder
            </div>
          </div>
        </button>

        <button
          type="button"
          onClick={onSelectNano}
          style={cardStyle}
          onMouseEnter={(e) => {
            e.currentTarget.style.transform = "translateY(-2px)";
            e.currentTarget.style.borderColor = isLight ? "rgba(28,28,28,0.28)" : "rgba(168,191,143,0.45)";
          }}
          onMouseLeave={(e) => {
            e.currentTarget.style.transform = "translateY(0)";
            e.currentTarget.style.borderColor = cardBorder;
          }}
        >
          <div style={{ color: isLight ? "#46484e" : "#a8bf8f", display: "flex" }}>
            <NanoDotLogo size={46} />
          </div>
          <div>
            <div style={{ fontSize: 15, fontWeight: 600 }}>Mulen Nano</div>
            <div style={{ marginTop: 4, fontSize: 12, color: textMuted }}>
              Nano, Scale, Face, Frame, Batch
            </div>
          </div>
        </button>
      </div>
    </main>
  );
}
