/**
 * The analysis parameters.
 *
 * Field names match the library's TreeParams exactly, so what you set here,
 * what goes in a config file, and what the CLI takes are all the same words.
 */

export const DEFAULT_PARAMS = {
  start_time: '2026-07-20T11:55:00Z',
  end_time: '2026-07-25T12:05:00Z',
  time_difference_between_calls: 1000,
  phone_numbers_expansion: '+15550000001',
  phone_numbers_exclude: '',
  phone_numbers_circle: '',
  is_tree_up: true,
  max_layers: 4,
  minimal_call_length: 30,
  fan_out_limit: '',
  minimal_tree_layers: 0,
  minimal_tree_width: 0,
}

const toNumbers = (text) =>
  text
    .split(/[\s,]+/)
    .map((number) => number.trim())
    .filter(Boolean)

const pad2 = (n) => String(n).padStart(2, '0')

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
    time_difference_between_calls: Number(form.time_difference_between_calls),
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
  return params
}

export default function ParamsForm({ value, onChange, disabled }) {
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
      <h2>Parameters</h2>

      <label className="field">
        <span>Start time (UTC)</span>
        <input
          type="datetime-local"
          step="1"
          value={toPickerValue(value.start_time)}
          onChange={setDate('start_time')}
          disabled={disabled}
        />
      </label>

      <label className="field">
        <span>End time (UTC)</span>
        <input
          type="datetime-local"
          step="1"
          value={toPickerValue(value.end_time)}
          onChange={setDate('end_time')}
          disabled={disabled}
        />
      </label>
      <small>
        Times are UTC. Root calls are any call overlapping this range -- a wide
        range can surface several unrelated trees, not just one.
      </small>

      <label className="field">
        <span>Seed numbers</span>
        <textarea
          rows={2}
          value={value.phone_numbers_expansion}
          onChange={set('phone_numbers_expansion')}
          placeholder="+15550100001, +15550100002"
          disabled={disabled}
        />
        <small>
          Comma or space separated. Optional when circle numbers are set —
          every circle number then seeds a tree.
        </small>
      </label>

      <label className="field">
        <span>Circle numbers</span>
        <textarea
          rows={2}
          value={value.phone_numbers_circle}
          onChange={set('phone_numbers_circle')}
          placeholder="closed circle (optional)"
          disabled={disabled}
        />
        <small>
          When set, trees only contain these numbers (plus the seeds). The
          whole circle is fetched in one batch, so builds are faster too.
        </small>
      </label>

      <label className="field">
        <span>Exclude numbers</span>
        <textarea
          rows={2}
          value={value.phone_numbers_exclude}
          onChange={set('phone_numbers_exclude')}
          placeholder="numbers to filter out (optional)"
          disabled={disabled}
        />
        <small>Deny-list: these never enter or expand a tree.</small>
      </label>

      <div className="row">
        <label className="field">
          <span>Window (s)</span>
          <input
            type="number"
            min="0"
            value={value.time_difference_between_calls}
            onChange={set('time_difference_between_calls')}
            disabled={disabled}
          />
          <small>Max gap between chained calls. Independent of the range above.</small>
        </label>

        <label className="field">
          <span>Max layers</span>
          <input
            type="number"
            min="0"
            value={value.max_layers}
            onChange={set('max_layers')}
            disabled={disabled}
          />
          <small>Steps, not tiers: {Number(value.max_layers) + 1} tiers.</small>
        </label>
      </div>

      <div className="row">
        <label className="field">
          <span>Min call length (s)</span>
          <input
            type="number"
            min="0"
            value={value.minimal_call_length}
            onChange={set('minimal_call_length')}
            disabled={disabled}
          />
        </label>

        <label className="field">
          <span>Fan-out limit</span>
          <input
            type="number"
            min="1"
            value={value.fan_out_limit}
            onChange={set('fan_out_limit')}
            placeholder="none"
            disabled={disabled}
          />
          <small>Guards against hub numbers.</small>
        </label>
      </div>

      <div className="row">
        <label className="field">
          <span>Min tree layers</span>
          <input
            type="number"
            min="0"
            max={value.max_layers}
            value={value.minimal_tree_layers}
            onChange={set('minimal_tree_layers')}
            disabled={disabled}
          />
          <small>
            Steps, like max layers above: {Number(value.minimal_tree_layers) + 1} tiers
            or more.
          </small>
        </label>

        <label className="field">
          <span>Min tree width</span>
          <input
            type="number"
            min="0"
            value={value.minimal_tree_width}
            onChange={set('minimal_tree_width')}
            disabled={disabled}
          />
          <small>Calls in the widest tier. A straight chain is width 1.</small>
        </label>
      </div>
      <small>
        Both filter the finished forest, discarding trees with too little shape
        to be worth reading. 0 keeps everything.
      </small>

      <fieldset className="direction">
        <legend>Direction</legend>
        <label>
          <input
            type="radio"
            checked={value.is_tree_up === true}
            onChange={() => onChange({ ...value, is_tree_up: true })}
            disabled={disabled}
          />
          Up — many callers into one
        </label>
        <label>
          <input
            type="radio"
            checked={value.is_tree_up === false}
            onChange={() => onChange({ ...value, is_tree_up: false })}
            disabled={disabled}
          />
          Down — one out to many
        </label>
      </fieldset>
    </section>
  )
}
