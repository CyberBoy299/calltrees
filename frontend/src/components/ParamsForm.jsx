/**
 * The analysis parameters.
 *
 * Field names match the library's TreeParams exactly, so what you set here,
 * what goes in a config file, and what the CLI takes are all the same words.
 */

export const DEFAULT_PARAMS = {
  time_stamp: '2026-07-20T12:00:00Z',
  time_difference_between_calls: 300,
  phone_numbers_expansion: '+15550100001',
  is_tree_up: true,
  max_layers: 4,
  minimal_call_length: 30,
  fan_out_limit: '',
}

/** Form state (strings) -> the API's params object. */
export function toApiParams(form) {
  const params = {
    time_stamp: form.time_stamp,
    time_difference_between_calls: Number(form.time_difference_between_calls),
    phone_numbers_expansion: form.phone_numbers_expansion
      .split(/[\s,]+/)
      .map((number) => number.trim())
      .filter(Boolean),
    is_tree_up: form.is_tree_up,
    max_layers: Number(form.max_layers),
    minimal_call_length: Number(form.minimal_call_length),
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

      <label className="field">
        <span>Anchor time</span>
        <input
          type="text"
          value={value.time_stamp}
          onChange={set('time_stamp')}
          placeholder="2026-07-20T12:00:00Z"
          disabled={disabled}
        />
        <small>ISO 8601 or epoch seconds. No zone means UTC.</small>
      </label>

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
