/**
 * The mark.
 *
 * What the product does, drawn once: several calls converging on one number.
 * Three leaves feeding a single root is the up-tree in miniature, and it is
 * the same shape read the other way for a down-tree, so one mark covers both.
 *
 * Inline SVG rather than an <img>: it costs no request (the app is served
 * into networks that cannot reach anything else), it inherits the theme
 * through custom properties, and it stays sharp at any size. The same
 * geometry is the favicon -- as a data: URI in index.html and in the
 * standalone viewer page -- so the tab and the masthead show one mark.
 *
 * The colours are the viewer's own depth ramp (--L2 / --L3 there), so the
 * logo is drawn from the same palette as the trees it stands for.
 */

export default function Logo({ size = 26 }) {
  return (
    <svg
      className="logo"
      width={size}
      height={size}
      viewBox="0 0 32 32"
      role="img"
      aria-hidden="true"
      focusable="false"
    >
      <g
        className="logo-edges"
        fill="none"
        strokeWidth="2"
        strokeLinecap="round"
      >
        <path d="M6.5 8.5 16 23" />
        <path d="M16 8.5 16 23" />
        <path d="M25.5 8.5 16 23" />
      </g>
      <circle className="logo-leaf" cx="6.5" cy="7" r="3.6" />
      <circle className="logo-leaf" cx="16" cy="7" r="3.6" />
      <circle className="logo-leaf" cx="25.5" cy="7" r="3.6" />
      <circle className="logo-root" cx="16" cy="24.5" r="5" />
    </svg>
  )
}
