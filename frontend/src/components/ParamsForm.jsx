/**
 * The analysis parameters.
 *
 * Field names match the library's TreeParams exactly, so what you set here,
 * what goes in a config file, and what the CLI takes are all the same words.
 */

export const DEFAULT_PARAMS = {
  start_time: '2026-07-20T11:55:00Z',
  end_time: '2026-07-20T12:05:00Z',
  time_difference_between_calls: 300,
  phone_numbers_expansion: '+15550100001',
  phone_numbers_exclude: '',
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

/** Form state (strings) -> the API's params object. */
export function toApiParams(form) {
  const params = {
    start_time: form.start_time,
    end_time: form.end_time,
    time_difference_between_calls: Number(form.time_difference_between_calls),
    phone_numbers_expansion: toNumbers(form.phone_numbers_expansion),
    phone_numbers_exclude: toNumbers(form.phone_numbers_exclude),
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

  return (
    <section className="panel">
      <h2>Parameters</h2>

      <div className="row">
        <label className="field">
          <span>Start time</span>
          <input
            type="text"
            value={value.start_time}
            onChange={set('start_time')}
            placeholder="2026-07-20T11:55:00Z"
            disabled={disabled}
          />
        </label>

        <label className="field">
          <span>End time</span>
          <input
            type="text"
            value={value.end_time}
            onChange={set('end_time')}
            placeholder="2026-07-20T12:05:00Z"
            disabled={disabled}
          />
        </label>
      </div>
      <small>
        ISO 8601 or epoch seconds, no zone means UTC. Root calls are any call
        overlapping this range -- a wide range can surface several unrelated
        trees, not just one.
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
        <small>Comma or space separated.</small>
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
