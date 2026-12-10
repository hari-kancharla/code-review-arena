// The Code Review Arena mark.
//
// A filled square between two brackets. The square is the mark every figure on the
// site uses for a repaired case; the brackets are the gate it has to pass. The
// brackets take the text colour and the square is the one place the brand purple
// always appears.
//
// Geometry sits on a 32-unit grid and is all right angles, like the rest of the
// identity. Brackets are 3.6 units thick with 5.5-unit arms; the square is 10 units
// and sits 5 units clear of each bracket, so the three parts stay separate at 16px.

type MarkProps = {
  size?: number;
  className?: string;
  /** Square colour. Defaults to the purple of the surrounding theme; pass "currentColor" for one-colour use. */
  accent?: string;
  title?: string;
};

export function LogoMark({ size = 24, className, accent = "var(--accent-fill)", title }: MarkProps) {
  return (
    <svg
      aria-hidden={title ? undefined : true}
      className={className}
      fill="none"
      height={size}
      role={title ? "img" : undefined}
      viewBox="0 0 32 32"
      width={size}
      xmlns="http://www.w3.org/2000/svg"
    >
      {title ? <title>{title}</title> : null}
      <path d="M9.5 5H4v22h5.5" stroke="currentColor" strokeWidth="3.6" />
      <path d="M22.5 5H28v22h-5.5" stroke="currentColor" strokeWidth="3.6" />
      <rect fill={accent} height="10" width="10" x="11" y="11" />
    </svg>
  );
}

export function Logo({ className, size = 22 }: { className?: string; size?: number }) {
  return (
    <span className={className} style={{ alignItems: "center", display: "inline-flex", gap: 10 }}>
      <LogoMark size={size} />
      <span
        style={{
          fontSize: 16,
          fontWeight: 600,
          letterSpacing: "-0.025em",
          lineHeight: 1,
          whiteSpace: "nowrap",
        }}
      >
        Code Review Arena
      </span>
    </span>
  );
}
