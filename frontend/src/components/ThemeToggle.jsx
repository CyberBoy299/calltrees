/**
 * Switch between light and dark.
 *
 * One icon button rather than a segmented pair: there are only two states, and
 * the icon shows the one you would get by pressing it -- a moon in light mode,
 * a sun in dark. The words are still there, as the accessible name and the
 * tooltip. Inline SVG, so it costs no request on a network with none to spare.
 */

import { useI18n } from '../i18n.jsx'
import { useTheme } from '../theme.jsx'

const ICON = {
  width: 16,
  height: 16,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 2,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': true,
  focusable: false,
}

function Moon() {
  return (
    <svg {...ICON}>
      <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
    </svg>
  )
}

function Sun() {
  return (
    <svg {...ICON}>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </svg>
  )
}

export default function ThemeToggle() {
  const { theme, toggleTheme } = useTheme()
  const { t } = useI18n()
  const dark = theme === 'dark'
  const label = dark ? t('theme.light') : t('theme.dark')

  return (
    <button
      type="button"
      className="fold theme-toggle"
      onClick={toggleTheme}
      aria-label={label}
      title={`${label} — ${t('theme.hint')}`}
    >
      {dark ? <Sun /> : <Moon />}
    </button>
  )
}
