/**
 * The analysis parameters.
 *
 * Field names match the library's TreeParams exactly, so what you set here,
 * what goes in a config file, and what the CLI takes are all the same words.
 * The labels are translated; the names underneath them are not, because they
 * are the API's vocabulary and a translated key would not resolve.
 *
 * The one deliberate exception is the linking window, which is entered in
 * MINUTES here and sent in seconds. Nobody thinks about a gap between two
 * calls in seconds -- "20 minutes" is the sentence an analyst says, and "1200"
 * is arithmetic they had to do first. The name carries its unit
 * (`time_difference_between_calls_minutes`) precisely because it is NOT the
 * API's field: same name, different unit is a trap, so the name differs too.
 * `toApiParams` is the only place the conversion happens, and the wire, the
 * engine and every providers.json stay in seconds exactly as before.
 */

import { useI18n } from '../i18n.jsx'

export const DEFAULT_PARAMS = {
  start_time: '2026-07-20T11:55:00Z',
  end_time: '2026-07-25T12:05:00Z',
  // Minutes. Was 1000 seconds, which is 16m40s -- a number that only looked
  // deliberate. 15 minutes is the same order and is a figure someone chose.
  time_difference_between_calls_minutes: 15,
  phone_numbers_expansion: '+15550000001',
  phone_numbers_exclude: '',
  phone_numbers_circle: '',
  is_tree_up: true,
  max_layers: 4,
  minimal_call_length: 30,
  // Blank, not 0: the field is empty until somebody wants a ceiling, and an
  // empty box reads as "no maximum" where a 0 reads as a setting.
  maximal_call_length: '',
  fan_out_limit: '',
  minimal_tree_layers: 0,
  minimal_tree_width: 0,
  summarize: false,
  score: false,
  identify: false,
  transcribe: false,
  // Not an analysis parameter: it scopes the SCORING request, and only where
  // config/scoring.json writes {{package_id}} into its url, headers or body.
  package_id: '',
}

const toNumbers = (text) =>
  text
    .split(/[\s,]+/)
    .map((number) => number.trim())
    .filter(Boolean)

const pad2 = (n) => String(n).padStart(2, '0')

/** Minutes as typed -> the seconds the API takes. Blank reads as 0, not NaN. */
export const minutesToSeconds = (minutes) => {
  const value = Number(minutes)
  return Number.isFinite(value) ? Math.round(value * 60) : 0
}

/**
 * Stored value (ISO 8601, with or without a zone, or epoch seconds) -> the
 * value a <input type="datetime-local"> wants: "YYYY-MM-DDTHH:mm:ss", no zone.
 * We render the UTC wall-clock, so a stored "12:00Z" shows as 12:00 in the
 * picker -- matching how the backend reads a zone-less time as UTC.
 */
function toPickerValue(stored) {
  if (stored === '' || stored == null) return ''
  const text = String(stored).trim()
  const ms = /^\d+(\.\d+)?$/.test(text) ? Number(text) * 1000 : Date.parse(text)
  if (!Number.isFinite(ms)) return '' // let the user keep typing an odd value
  const d = new Date(ms)
  return (
    `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())}` +
    `T${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}:${pad2(d.getUTCSeconds())}`
  )
}

/** Picker value ("...THH:mm" or "...THH:mm:ss", read as UTC) -> stored ISO-Z. */
function fromPickerValue(value) {
  if (!value) return ''
  return value.length <= 16 ? `${value}:00Z` : `${value}Z`
}

/** Form state (strings) -> the API's params object. */
export function toApiParams(form) {
  const params = {
    start_time: form.start_time,
    end_time: form.end_time,
    // The one unit conversion in the app: minutes in the form, seconds on the
    // wire. Doing it here keeps every other layer in one unit.
    time_difference_between_calls: minutesToSeconds(
      form.time_difference_between_calls_minutes,
    ),
    phone_numbers_expansion: toNumbers(form.phone_numbers_expansion),
    phone_numbers_exclude: toNumbers(form.phone_numbers_exclude),
    phone_numbers_circle: toNumbers(form.phone_numbers_circle),
    is_tree_up: form.is_tree_up,
    max_layers: Number(form.max_layers),
    minimal_call_length: Number(form.minimal_call_length),
    minimal_tree_layers: Number(form.minimal_tree_layers),
    minimal_tree_width: Number(form.minimal_tree_width),
  }
  // Omitted rather than sent as null: no cap is the library's default.
  if (String(form.fan_out_limit).trim()) {
    params.fan_out_limit = Number(form.fan_out_limit)
  }
  // Same for the ceiling on call length. Sending 0 would mean the same thing to
  // the API, but omitting it keeps "the analyst asked for no maximum" and "the
  // analyst asked for a maximum of nothing" from looking identical on the wire.
  if (String(form.maximal_call_length).trim()) {
    params.maximal_call_length = Number(form.maximal_call_length)
  }
  return params
}

export default function ParamsForm({
  value,
  onChange,
  disabled,
  hints,
  onToggleHints,
  summariesAvailable,
  scoresAvailable,
  identitiesAvailable,
  transcriptsAvailable,
}) {
  const { t } = useI18n()

  const set = (key) => (event) => {
    const input = event.target
    onChange({
      ...value,
      [key]: input.type === 'checkbox' ? input.checked : input.value,
    })
  }

  // Datetime fields store ISO-Z but edit through a native picker (UTC clock).
  const setDate = (key) => (event) =>
    onChange({ ...value, [key]: fromPickerValue(event.target.value) })

  return (
    <section className="panel">
      {/* The hints are the panel's own switch rather than a global setting:
          they are what makes this form too tall to read at a glance, and
          hiding them is how every parameter gets to be on screen together.
          They are one click from being back, and they are off rather than
          on hover: a tooltip on every field turns a sweep across the form
          into a sequence of boxes popping up under the cursor. */}
      <h2>
        {t('params.heading')}
        <button
          type="button"
          className="hints-toggle"
          aria-pressed={hints === true}
          onClick={onToggleHints}
         
        >
          {t('params.hints')}
        </button>
      </h2>

      {/* Timestamps and phone numbers are pinned LTR: both mix digits with
          neutral characters (slashes, a leading "+") that the bidi algorithm
          would otherwise park at the wrong end of the value. The plain number
          fields are NOT pinned -- digits render LTR anyway, so leaving them
          alone lets them sit at the start of the line like their labels. */}
      {/* The two ends of the range are one decision, so they share a line
          wherever the column is wide enough for two date pickers and stack
          where it is not -- see .row.roomy. A clipped date is worse than a
          second line. */}
      <div className="row roomy">
        <label className="field">
          <span>{t('params.startTime')}</span>
          <input
            type="datetime-local"
            step="1"
            dir="ltr"
            value={toPickerValue(value.start_time)}
            onChange={setDate('start_time')}
            disabled={disabled}
          />
        </label>

        <label className="field">
          <span>{t('params.endTime')}</span>
          <input
            type="datetime-local"
            step="1"
            dir="ltr"
            value={toPickerValue(value.end_time)}
            onChange={setDate('end_time')}
            disabled={disabled}
          />
        </label>
      </div>
      <small>{t('params.rangeHint')}</small>

      <label className="field">
        <span>{t('params.seeds')}</span>
        <textarea
          rows={2}
          dir="ltr"
          value={value.phone_numbers_expansion}
          onChange={set('phone_numbers_expansion')}
          placeholder="+15550100001, +15550100002"
          disabled={disabled}
        />
        <small>{t('params.seedsHint')}</small>
      </label>

      {/* Both are number lists that shape which numbers may appear at all --
          one an allow-list, one a deny-list -- so they read as a pair. */}
      <div className="row">
        <label className="field">
          <span>{t('params.circle')}</span>
          <textarea
            rows={1}
            dir="ltr"
            value={value.phone_numbers_circle}
            onChange={set('phone_numbers_circle')}
            placeholder={t('params.circlePlaceholder')}
            disabled={disabled}
          />
          <small>{t('params.circleHint')}</small>
        </label>

        <label className="field">
          <span>{t('params.exclude')}</span>
          <textarea
            rows={1}
            dir="ltr"
            value={value.phone_numbers_exclude}
            onChange={set('phone_numbers_exclude')}
            placeholder={t('params.excludePlaceholder')}
            disabled={disabled}
          />
          <small>{t('params.excludeHint')}</small>
        </label>
      </div>

      {/* How far the expansion goes: what counts as a link, how many steps,
          and how wide a single step may get. */}
      <div className="row three">
        <label className="field">
          <span>{t('params.window')}</span>
          <input
            type="number"
            min="0"
            step="any"
            value={value.time_difference_between_calls_minutes}
            onChange={set('time_difference_between_calls_minutes')}
            disabled={disabled}
          />
          <small>{t('params.windowHint')}</small>
        </label>

        <label
          className="field"
         
        >
          <span>{t('params.maxLayers')}</span>
          <input
            type="number"
            min="0"
            value={value.max_layers}
            onChange={set('max_layers')}
            disabled={disabled}
          />
          <small>{t('params.maxLayersHint', { tiers: Number(value.max_layers) + 1 })}</small>
        </label>

        <label className="field">
          <span>{t('params.fanOut')}</span>
          <input
            type="number"
            min="1"
            value={value.fan_out_limit}
            onChange={set('fan_out_limit')}
            placeholder={t('params.fanOutPlaceholder')}
            disabled={disabled}
          />
          <small>{t('params.fanOutHint')}</small>
        </label>
      </div>

      {/* The two length bounds sit together, because they are one decision
          about which calls are worth looking at and reading them apart invites
          setting a ceiling below the floor. */}
      <div className="row">
        <label className="field">
          <span>{t('params.minCall')}</span>
          <input
            type="number"
            min="0"
            value={value.minimal_call_length}
            onChange={set('minimal_call_length')}
            disabled={disabled}
          />
        </label>

        <label className="field">
          <span>{t('params.maxCall')}</span>
          <input
            type="number"
            min="0"
            value={value.maximal_call_length}
            onChange={set('maximal_call_length')}
            placeholder={t('params.maxCallPlaceholder')}
            disabled={disabled}
          />
          <small>{t('params.maxCallHint')}</small>
        </label>
      </div>

      <div className="row">
        <label className="field">
          <span>{t('params.minTreeLayers')}</span>
          <input
            type="number"
            min="0"
            max={value.max_layers}
            value={value.minimal_tree_layers}
            onChange={set('minimal_tree_layers')}
            disabled={disabled}
          />
          <small>
            {t('params.minTreeLayersHint', {
              tiers: Number(value.minimal_tree_layers) + 1,
            })}
          </small>
        </label>

        <label className="field">
          <span>{t('params.minTreeWidth')}</span>
          <input
            type="number"
            min="0"
            value={value.minimal_tree_width}
            onChange={set('minimal_tree_width')}
            disabled={disabled}
          />
          <small>{t('params.minTreeWidthHint')}</small>
        </label>
      </div>
      <small>{t('params.shapeHint')}</small>

      {/* The commentaries, two to a line. None of them changes which forest
          gets built, only what is written about it, so they sit together in
          a block of their own below the analysis parameters. */}
      <div className="checks">
      {/* Experimental, and only offered when the server can actually do it --
          the backend reports that in /api/health. Hidden rather than disabled:
          on a deployment with no LLM configured this is not a switch the user
          could turn on, so showing it greyed out would only raise a question
          with no answer. */}
      {summariesAvailable && (
        <label className="check">
          <input
            type="checkbox"
            checked={value.summarize === true}
            onChange={set('summarize')}
            disabled={disabled}
          />
          <span>
            {t('params.summarize')} <em className="beta">{t('params.experimental')}</em>
          </span>
          <small>{t('params.summarizeHint')}</small>
        </label>
      )}

      {/* Same rule as the summaries switch: only offered where the server has
          a scoring service, because a checkbox that cannot do anything raises
          a question with no answer. */}
      {/* The package id lives inside the scoring switch rather than beside it:
          it is what the scoring service is asked ABOUT, so it belongs to that
          control and not to the analysis parameters above. */}
      {scoresAvailable && (
        /* Wide: it carries a field of its own, which does not fit a half. */
        <div
          className={`check${value.score === true ? ' wide' : ''}`}
         
        >
          <input
            id="score-switch"
            type="checkbox"
            checked={value.score === true}
            onChange={set('score')}
            disabled={disabled}
          />
          <label htmlFor="score-switch">{t('params.score')}</label>
          <small>{t('params.scoreHint')}</small>
          {/* Shown with the switch rather than beside it, greyed out. A field
              that cannot be typed into until you tick something above it is a
              question the form is asking too early -- and it was holding a
              row of the screen open for a service this build is not using.
              Ticking the box widens the switch to a full line and reveals it,
              which is also how you find out the id is wanted at all. */}
          {value.score === true && (
            <label className="check-field field">
              <span>{t('params.packageId')}</span>
              <input
                type="text"
                dir="ltr"
                value={value.package_id}
                onChange={set('package_id')}
                placeholder={t('params.packageIdPlaceholder')}
                disabled={disabled}
              />
              <small>{t('params.packageIdHint')}</small>
            </label>
          )}
        </div>
      )}

      {/* Same rule again, twice: a control that cannot do anything on this
          deployment is not shown at all. */}
      {identitiesAvailable && (
        <label className="check">
          <input
            type="checkbox"
            checked={value.identify === true}
            onChange={set('identify')}
            disabled={disabled}
          />
          <span>{t('params.identify')}</span>
          <small>{t('params.identifyHint')}</small>
        </label>
      )}

      {transcriptsAvailable && (
        <label className="check">
          <input
            type="checkbox"
            checked={value.transcribe === true}
            onChange={set('transcribe')}
            disabled={disabled}
          />
          <span>{t('params.transcribe')}</span>
          <small>{t('params.transcribeHint')}</small>
        </label>
      )}
      </div>

      <fieldset className="direction">
        <legend>{t('params.direction')}</legend>
        <label>
          <input
            type="radio"
            checked={value.is_tree_up === true}
            onChange={() => onChange({ ...value, is_tree_up: true })}
            disabled={disabled}
          />
          {t('params.up')}
        </label>
        <label>
          <input
            type="radio"
            checked={value.is_tree_up === false}
            onChange={() => onChange({ ...value, is_tree_up: false })}
            disabled={disabled}
          />
          {t('params.down')}
        </label>
      </fieldset>
    </section>
  )
}
