/**
 * Light or dark, for the shell and the forest inside it together.
 *
 * Until somebody presses the button the page follows the system setting, and
 * keeps following it if that changes. Pressing it pins a choice, remembered in
 * localStorage, which is written as `data-theme` on <html> -- the attribute
 * both stylesheets already read, so the app and the viewer it embeds cannot
 * end up in different modes. The viewer is a separate document in an iframe,
 * so ResultView carries the resolved theme across as a message.
 */

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

const STORAGE_KEY = 'calltrees.theme'
const DARK_QUERY = '(prefers-color-scheme: dark)'

function savedChoice() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    return saved === 'light' || saved === 'dark' ? saved : null
  } catch {
    return null
  }
}

function systemTheme() {
  if (typeof window === 'undefined' || !window.matchMedia) return 'light'
  return window.matchMedia(DARK_QUERY).matches ? 'dark' : 'light'
}

const ThemeContext = createContext({ theme: 'light', toggleTheme: () => {} })

export function ThemeProvider({ children }) {
  // null = no choice made, follow the system
  const [choice, setChoice] = useState(savedChoice)
  const [system, setSystem] = useState(systemTheme)
  const theme = choice ?? system

  useEffect(() => {
    if (!window.matchMedia) return undefined
    const query = window.matchMedia(DARK_QUERY)
    const onChange = () => setSystem(query.matches ? 'dark' : 'light')
    query.addEventListener('change', onChange)
    return () => query.removeEventListener('change', onChange)
  }, [])

  useEffect(() => {
    if (choice) document.documentElement.setAttribute('data-theme', choice)
    else document.documentElement.removeAttribute('data-theme')
  }, [choice])

  const toggleTheme = useCallback(() => {
    const next = theme === 'dark' ? 'light' : 'dark'
    setChoice(next)
    try {
      localStorage.setItem(STORAGE_KEY, next)
    } catch {
      /* private mode: the choice just does not outlive the tab */
    }
  }, [theme])

  const value = useMemo(() => ({ theme, toggleTheme }), [theme, toggleTheme])
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

export function useTheme() {
  return useContext(ThemeContext)
}
