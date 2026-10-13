/**
 * Language: the strings, and the direction that comes with them.
 *
 * One flat dictionary per language, keyed by dotted names, so a missing
 * translation is a visible key rather than a blank -- and so adding a language
 * is adding one object here and one entry to LANGUAGES.
 *
 * Direction is a property of the language, not a separate setting: picking
 * Hebrew turns the whole document RTL (`<html dir>`), and the stylesheet is
 * written in logical properties so nothing else has to know. The choice is
 * remembered in localStorage, and it also travels to the backend, because the
 * result view is a page the backend renders (see api/client.js).
 */

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'

export const LANGUAGES = [
  { code: 'en', label: 'English', dir: 'ltr' },
  { code: 'he', label: 'עברית', dir: 'rtl' },
]

const DIRS = Object.fromEntries(LANGUAGES.map((l) => [l.code, l.dir]))
const STORAGE_KEY = 'calltrees.lang'

const STRINGS = {
  en: {
    'app.title': 'calltrees',
    'app.tagline': 'Chains of calls linked in time, from your CDR providers.',
    'app.apiUnreachable': 'Cannot reach the API: {detail}',
    'app.run': 'Build trees',
    'app.running': 'Building…',
    'app.rerun': 'Re-run on these calls',
    'app.rerunHint':
      'Runs everything again over the calls the last build already fetched — a different window, filters, direction or commentary, with no provider traffic and no waiting. It cannot reach calls that were never fetched, so a wider range will find less, not more.',

    'app.collapse': 'Hide parameters',
    'app.expand': 'Show parameters',
    'app.collapseHint':
      'Folds the parameters away and gives the whole window to the forest. They keep whatever you set; showing them again changes nothing.',

    'lang.label': 'Language',

    'theme.dark': 'Dark mode',
    'theme.light': 'Light mode',
    'theme.hint': 'Switches the page and the forest between light and dark. Remembered in this browser.',

    'provider.heading': 'Provider',
    'provider.none':
      'No providers configured. Point CALLTREES_REGISTRY at a providers.json on the backend, or use inline records.',
    'provider.source': 'Source',
    'provider.mapping': 'Field mapping',
    'provider.mappingHint':
      'Which key in this provider’s rows holds each field. Change one only for this run; leave blank to use the provider’s own.',

    'params.heading': 'Parameters',
    'params.hints': 'hints',
    'params.hintsHint':
      'Show the explanation under every field. Off by default so the whole form fits on one screen.',
    'params.startTime': 'Start time (UTC)',
    'params.endTime': 'End time (UTC)',
    'params.rangeHint':
      'Times are UTC. Root calls are any call overlapping this range -- a wide range can surface several unrelated trees, not just one.',
    'params.seeds': 'Seed numbers',
    'params.seedsHint':
      'Comma or space separated. Optional when circle numbers are set — every circle number then seeds a tree.',
    'params.circle': 'Circle numbers',
    'params.circlePlaceholder': 'closed circle (optional)',
    'params.circleHint':
      'When set, trees only contain these numbers (plus the seeds). The whole circle is fetched in one batch, so builds are faster too.',
    'params.exclude': 'Exclude numbers',
    'params.excludePlaceholder': 'numbers to filter out (optional)',
    'params.excludeHint': 'Deny-list: these never enter or expand a tree.',
    'params.score': 'Score trees',
    'params.scoreHint':
      'Ask the scoring service for a score per call, then rank and colour the ' +
      'trees by it. Scoring that fails never fails the build.',
    'params.packageId': 'Package id',
    'params.packageIdPlaceholder': 'e.g. case-4821',
    'params.packageIdHint':
      'Which case, batch or dataset to score against. Sent only to the scoring service, wherever config/scoring.json writes {{package_id}} — in the url, a header, or the body. A service configured to expect one is not asked without it.',
    'params.identify': 'Identify numbers',
    'params.identifyHint':
      'Ask the directory who each number belongs to — a picture, a name, a line of context and whatever fields it sends. Shown on the card in the details panel, and used as the name in every view. A lookup that fails never fails the build.',
    'params.transcribe': 'Fetch transcripts',
    'params.transcribeHint':
      'Ask the speech service what was said on each call, read in the Speech tab. Capped per build; any call it did not cover can be fetched on its own when you open it.',
    'params.window': 'Window (min)',
    'params.windowHint': 'Max gap between chained calls, in minutes. Independent of the range above.',
    'params.maxLayers': 'Max layers',
    'params.maxLayersHint': 'Steps, not tiers: {tiers} tiers.',
    'params.minCall': 'Min call length (s)',
    'params.maxCall': 'Max call length (s)',
    'params.maxCallPlaceholder': 'none',
    'params.maxCallHint': 'Drops calls longer than this.',
    'params.fanOut': 'Fan-out limit',
    'params.fanOutPlaceholder': 'none',
    'params.fanOutHint': 'Guards against hub numbers.',
    'params.minTreeLayers': 'Min tree layers',
    'params.minTreeLayersHint': 'Steps, like max layers above: {tiers} tiers or more.',
    'params.minTreeWidth': 'Min tree width',
    'params.minTreeWidthHint': 'Calls in the widest tier. A straight chain is width 1.',
    'params.shapeHint':
      'Both filter the finished forest, discarding trees with too little shape to be worth reading. 0 keeps everything.',
    'params.summarize': 'Summarise each layer',
    'params.experimental': 'experimental',
    'params.summarizeHint':
      'Has a language model write one short sentence per hop — “John called 3 taxi drivers and his brother” — from the identifications on each party. Adds time to the build; a summary that fails never fails the build.',
    'params.direction': 'Direction',
    'params.up': 'Up — many callers into one',
    'params.down': 'Down — one out to many',

    'status.failed': 'Failed',
    'status.done': 'Done',
    'status.building': 'Building…',
    'status.idle': 'Pick a provider, set parameters, and run a build.',
    'status.noCalls':
      'No calls matched. Check the anchor time, the seed numbers, and the field mapping.',
    'status.truncated': '{count} node(s) hit the fan-out limit and were truncated.',
    'status.progress': 'Progress',
    'status.performance': 'performance',
    'status.perfAria': 'run performance',

    'phase.aria': 'what this build is doing',
    'phase.trees': 'Trees',
    'phase.scores': 'Scores',
    'phase.identities': 'Identities',
    'phase.transcripts': 'Transcripts',
    'phase.summaries': 'Summaries',
    'phase.pending': 'waiting',
    'phase.running': 'still running',
    'phase.done': 'finished',
    'phase.skipped': 'skipped',
    'phase.failed': 'failed',

    'tile.calls': 'calls',
    'tile.trees': 'trees',
    'tile.roots': 'root calls',
    'tile.depth': 'tiers deep',
    'tile.numbers': 'numbers',

    'perf.runtime': 'runtime',
    'perf.runtimeHint': 'Wall-clock time the build took, from start to finish.',
    'perf.requests': 'requests',
    'perf.requestsHint': 'Network requests sent to the provider. 0 for a local / in-memory source.',
    'perf.cached': 'cached',
    'perf.cachedHint': 'Numbers answered from an earlier fetch this build instead of re-queried.',
    'perf.lookups': 'lookups',
    'perf.lookupsHint':
      'Batched fetches issued — about one per expansion layer. Scales with max_layers, not tree size.',
    'perf.queried': 'queried',
    'perf.queriedHint': 'Distinct phone numbers looked up across all fetches.',
    'perf.rows': 'rows',
    'perf.rowsHint': 'Records the source returned across all fetches.',

    'result.hint': 'Interactive, self-contained — the download is one file that works offline.',
    'result.live':
      'Still building — this is the forest as it stands, and it grows as each layer lands.',
    'result.download': 'Download',
    'result.rendering': 'Rendering…',
    'result.frameTitle': 'Call trees',
  },

  he: {
    'app.title': 'calltrees',
    'app.tagline': 'שרשראות שיחות המקושרות בזמן, מתוך ספקי פירוט השיחות שלך.',
    'app.apiUnreachable': 'אין גישה ל‑API: {detail}',
    'app.run': 'בניית עצים',
    'app.running': 'בונה…',
    'app.rerun': 'הרצה חוזרת על השיחות האלה',
    'app.rerunHint':
      'מריץ הכול מחדש על השיחות שהבנייה האחרונה כבר שלפה — חלון אחר, מסננים, כיוון או פרשנות, בלי תעבורה אל הספק ובלי המתנה. אי אפשר להגיע לשיחות שמעולם לא נשלפו, ולכן טווח רחב יותר ימצא פחות, לא יותר.',

    'app.collapse': 'הסתרת הפרמטרים',
    'app.expand': 'הצגת הפרמטרים',
    'app.collapseHint':
      'מקפל את הפרמטרים ונותן את כל החלון לעצים. מה שהוגדר נשמר; הצגה חוזרת אינה משנה דבר.',

    'lang.label': 'שפה',

    'theme.dark': 'מצב כהה',
    'theme.light': 'מצב בהיר',
    'theme.hint': 'מחליף את הדף ואת העצים בין בהיר לכהה. נשמר בדפדפן הזה.',

    'provider.heading': 'ספק',
    'provider.none':
      'לא הוגדרו ספקים. הפנה את CALLTREES_REGISTRY לקובץ providers.json בשרת, או השתמש ברשומות מוטמעות.',
    'provider.source': 'מקור',
    'provider.mapping': 'מיפוי שדות',
    'provider.mappingHint':
      'איזה מפתח ברשומות של ספק זה מחזיק כל שדה. שינוי כאן חל על ההרצה הזו בלבד; השאר ריק כדי להשתמש במיפוי של הספק.',

    'params.heading': 'פרמטרים',
    'params.hints': 'הסברים',
    'params.hintsHint':
      'הצגת ההסבר מתחת לכל שדה. כבוי כברירת מחדל כדי שכל הטופס ייכנס למסך אחד.',
    'params.startTime': 'זמן התחלה (UTC)',
    'params.endTime': 'זמן סיום (UTC)',
    'params.rangeHint':
      'הזמנים ב‑UTC. שיחת שורש היא כל שיחה החופפת לטווח הזה — טווח רחב עשוי לחשוף כמה עצים שאינם קשורים זה לזה, ולא רק אחד.',
    'params.seeds': 'מספרי זרע',
    'params.seedsHint':
      'מופרדים בפסיק או ברווח. אופציונלי כאשר מוגדרים מספרי מעגל — אז כל מספר במעגל מזריע עץ משלו.',
    'params.circle': 'מספרי מעגל',
    'params.circlePlaceholder': 'מעגל סגור (אופציונלי)',
    'params.circleHint':
      'כאשר מוגדר, העצים יכילו רק את המספרים האלה (בתוספת הזרעים). כל המעגל נשלף באצווה אחת, ולכן הבנייה גם מהירה יותר.',
    'params.exclude': 'מספרים להחרגה',
    'params.excludePlaceholder': 'מספרים לסינון (אופציונלי)',
    'params.excludeHint': 'רשימת חסימה: מספרים אלה לעולם לא ייכנסו לעץ ולא יורחבו.',
    'params.score': 'דירוג עצים',
    'params.scoreHint':
      'בקשת ציון לכל שיחה משירות הדירוג, ולאחר מכן מיון וצביעה של העצים לפיו. ' +
      'כישלון בדירוג לעולם אינו מכשיל את הבנייה.',
    'params.packageId': 'מזהה חבילה',
    'params.packageIdPlaceholder': 'לדוגמה case-4821',
    'params.packageIdHint':
      'מול איזה תיק, מקבץ או מאגר לדרג. נשלח רק לשירות הדירוג, בכל מקום שבו config/scoring.json כותב ‎{{package_id}}‎ — בכתובת, בכותרת או בגוף הבקשה. שירות שמוגדר לצפות למזהה כזה לא נשאל בלעדיו.',
    'params.identify': 'זיהוי מספרים',
    'params.identifyHint':
      'בקשה מהמדריך לדעת למי שייך כל מספר — תמונה, שם, שורת הקשר וכל שדה שהוא שולח. מוצג בכרטיס שבחלונית הפרטים, ומשמש כשם בכל התצוגות. כישלון בשליפה לעולם אינו מכשיל את הבנייה.',
    'params.transcribe': 'שליפת תמלולים',
    'params.transcribeHint':
      'בקשה משירות התמלול לדעת מה נאמר בכל שיחה, לקריאה בלשונית התמלול. יש תקרה לכל בנייה; כל שיחה שלא נכללה ניתנת לשליפה בנפרד כשפותחים אותה.',
    'params.window': 'חלון (דק׳)',
    'params.windowHint': 'הפער המרבי בין שיחות בשרשרת, בדקות. בלתי תלוי בטווח שלמעלה.',
    'params.maxLayers': 'מקסימום שכבות',
    'params.maxLayersHint': 'צעדים, לא מפלסים: {tiers} מפלסים.',
    'params.minCall': 'אורך שיחה מזערי (שנ׳)',
    'params.maxCall': 'אורך שיחה מרבי (שנ׳)',
    'params.maxCallPlaceholder': 'ללא',
    'params.maxCallHint': 'משמיט שיחות ארוכות מזה.',
    'params.fanOut': 'מגבלת התפצלות',
    'params.fanOutPlaceholder': 'ללא',
    'params.fanOutHint': 'הגנה מפני מספרי צומת עמוסים.',
    'params.minTreeLayers': 'מינימום שכבות בעץ',
    'params.minTreeLayersHint': 'צעדים, כמו מקסימום שכבות שלמעלה: {tiers} מפלסים ומעלה.',
    'params.minTreeWidth': 'מינימום רוחב עץ',
    'params.minTreeWidthHint': 'שיחות במפלס הרחב ביותר. שרשרת ישרה היא ברוחב 1.',
    'params.shapeHint':
      'שניהם מסננים את היער המוגמר ומשליכים עצים דלי צורה מכדי שיהיה בהם עניין. הערך 0 משאיר הכול.',
    'params.summarize': 'סכם כל שכבה',
    'params.experimental': 'ניסיוני',
    'params.summarizeHint':
      'מודל שפה כותב משפט קצר לכל קפיצה — ״ג׳ון התקשר ל‑3 נהגי מונית ולאחיו״ — מתוך הזיהויים של הצדדים. מאריך את זמן הבנייה; כישלון בסיכום לעולם לא מכשיל את הבנייה.',
    'params.direction': 'כיוון',
    'params.up': 'למעלה — מתקשרים רבים אל אחד',
    'params.down': 'למטה — אחד החוצה אל רבים',

    'status.failed': 'נכשל',
    'status.done': 'הושלם',
    'status.building': 'בונה…',
    'status.idle': 'בחר ספק, הגדר פרמטרים והרץ בנייה.',
    'status.noCalls':
      'לא נמצאו שיחות תואמות. בדוק את טווח הזמן, את מספרי הזרע ואת מיפוי השדות.',
    'status.truncated': '{count} צמתים הגיעו למגבלת ההתפצלות ונקטעו.',
    'status.progress': 'התקדמות',
    'status.performance': 'ביצועים',
    'status.perfAria': 'ביצועי ההרצה',

    'phase.aria': 'מה הבנייה מבצעת כעת',
    'phase.trees': 'עצים',
    'phase.scores': 'דירוג',
    'phase.identities': 'זיהוי',
    'phase.transcripts': 'תמלולים',
    'phase.summaries': 'סיכומים',
    'phase.pending': 'ממתין',
    'phase.running': 'עדיין רץ',
    'phase.done': 'הסתיים',
    'phase.skipped': 'דולג',
    'phase.failed': 'נכשל',

    'tile.calls': 'שיחות',
    'tile.trees': 'עצים',
    'tile.roots': 'שיחות שורש',
    'tile.depth': 'מפלסים לעומק',
    'tile.numbers': 'מספרים',

    'perf.runtime': 'זמן ריצה',
    'perf.runtimeHint': 'זמן השעון שהבנייה ארכה, מתחילתה ועד סופה.',
    'perf.requests': 'בקשות',
    'perf.requestsHint': 'בקשות רשת שנשלחו לספק. 0 עבור מקור מקומי או מקור בזיכרון.',
    'perf.cached': 'מהמטמון',
    'perf.cachedHint': 'מספרים שנענו משליפה קודמת בבנייה הזו במקום להישלף שוב.',
    'perf.lookups': 'שליפות',
    'perf.lookupsHint':
      'שליפות מקובצות שבוצעו — בערך אחת לכל שכבת הרחבה. גדל עם max_layers, לא עם גודל העץ.',
    'perf.queried': 'נשאלו',
    'perf.queriedHint': 'מספרי טלפון ייחודיים שנשאלו בכל השליפות.',
    'perf.rows': 'רשומות',
    'perf.rowsHint': 'הרשומות שהמקור החזיר בכל השליפות.',

    'result.hint': 'אינטראקטיבי ועצמאי — הקובץ שיורד הוא קובץ אחד שעובד גם בלי אינטרנט.',
    'result.live':
      'עדיין בבנייה — זהו היער כפי שהוא כרגע, והוא גדל עם כל שכבה שנוחתת.',
    'result.download': 'הורדה',
    'result.rendering': 'מרנדר…',
    'result.frameTitle': 'עצי שיחות',
  },
}

const I18nContext = createContext(null)

function initialLang() {
  if (typeof localStorage !== 'undefined') {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved && STRINGS[saved]) return saved
  }
  // A Hebrew browser gets Hebrew on the first visit; anything else gets English.
  if (typeof navigator !== 'undefined') {
    const preferred = (navigator.languages || [navigator.language || '']).map((l) =>
      String(l).toLowerCase(),
    )
    if (preferred.some((l) => l.startsWith('he') || l.startsWith('iw'))) return 'he'
  }
  return 'en'
}

export function I18nProvider({ children }) {
  const [lang, setLangState] = useState(initialLang)
  const dir = DIRS[lang] ?? 'ltr'

  // The document itself carries the language: `dir` drives every logical
  // property in the stylesheet, and `lang` drives font and hyphenation choices.
  useEffect(() => {
    document.documentElement.setAttribute('lang', lang)
    document.documentElement.setAttribute('dir', dir)
  }, [lang, dir])

  const setLang = useCallback((next) => {
    if (!STRINGS[next]) return
    setLangState(next)
    try {
      localStorage.setItem(STORAGE_KEY, next)
    } catch {
      /* private mode: the choice just does not outlive the tab */
    }
  }, [])

  const t = useCallback(
    (key, vars) => {
      const template = STRINGS[lang][key] ?? STRINGS.en[key] ?? key
      if (!vars) return template
      return template.replace(/\{(\w+)\}/g, (whole, name) =>
        name in vars ? String(vars[name]) : whole,
      )
    },
    [lang],
  )

  const value = useMemo(() => ({ lang, setLang, dir, t }), [lang, setLang, dir, t])
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useI18n() {
  const found = useContext(I18nContext)
  if (!found) throw new Error('useI18n must be used inside <I18nProvider>')
  return found
}
