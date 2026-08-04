/**
 * Switch the interface language.
 *
 * A segmented control rather than a <select>, because there are two options and
 * both fit: the language you are not using is the thing you want to click, and
 * with a dropdown that takes two clicks and a read. Each label is written in
 * its own language -- "עברית" is legible to someone who cannot read the English
 * around it, which is the whole point of the control.
 */

import { LANGUAGES, useI18n } from '../i18n.jsx'

export default function LanguageToggle() {
  const { lang, setLang, t } = useI18n()

  return (
    <div className="langs" role="group" aria-label={t('lang.label')}>
      {LANGUAGES.map((option) => (
        <button
          key={option.code}
          type="button"
          lang={option.code}
          dir={option.dir}
          aria-pressed={option.code === lang}
          onClick={() => setLang(option.code)}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}
