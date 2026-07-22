# Configuration

Flags override the config file, which overrides defaults.

```bash
calltrees validate job.json          # check without running
calltrees build --config job.json
calltrees build --config job.json --max-layers 2   # flag wins
```

## A file source

```json
{
  "start_time": "2026-07-20T11:55:00Z",
  "end_time": "2026-07-20T12:05:00Z",
  "time_difference_between_calls": 300,
  "phone_numbers_expansion": ["+15550100001"],
  "is_tree_up": true,
  "max_layers": 4,
  "minimal_call_length": 30,
  "fan_out_limit": 25,
  "source": { "type": "file", "path": "records.json" },
  "output_format": "html",
  "output_path": "trees.html"
}
```

## A service source

```json
{
  "start_time": "2026-07-20T11:55:00Z",
  "end_time": "2026-07-20T12:05:00Z",
  "time_difference_between_calls": 300,
  "phone_numbers_expansion": ["+15550100001"],
  "is_tree_up": true,
  "max_layers": 4,
  "fan_out_limit": 25,
  "source": {
    "type": "http",
    "url": "https://REPLACE-ME/api/calls",
    "chunk_size": 50,
    "max_workers": 4,
    "start_rate": 2.0,
    "max_rate": 25.0,
    "numbers_key": "numbers",
    "role_key": "role",
    "role_values": ["receiver", "caller"],
    "since_key": "start_after",
    "until_key": "start_before",
    "records_key": "records"
  }
}
```

The `*_key` fields rename the four keys of a **flat** request body. Two more
fields cover services that expect anything else:

- `time_format` — how `since`/`until` are rendered: `"epoch"` (seconds, the
  default), `"epoch_ms"` (integer milliseconds), or `"iso"` (ISO 8601 UTC).
- `records_path` — a dotted path to the records array in the response, for
  services that nest it (`"hits.records"`). Without it, a top-level array or a
  top-level `records_key` is used, as before.

### A nested request body

When the body is more than a flat object, give a `body_template`: the exact
JSON your service expects, with `{{numbers}}`, `{{since}}`, `{{until}}`, and
`{{role}}` dropped wherever those values belong. It nests to any depth, and a
value that is *exactly* a placeholder becomes the real typed value — so
`"{{numbers}}"` is sent as a JSON array, not as text.

```json
"source": {
  "type": "http",
  "url": "https://REPLACE-ME/query",
  "headers": { "Authorization": "Bearer ${API_TOKEN}" },
  "chunk_size": 100,
  "body_template": {
    "field": "{{numbers}}",
    "role": "{{role}}",
    "time_field": { "match": { "start_time": "{{since}}", "end_time": "{{until}}" } }
  },
  "time_format": "iso",
  "records_path": "hits.records"
}
```

`body_template` replaces the flat `*_key` body when set; `role_values` still
decides what `{{role}}` resolves to (first value up-tree, second down-tree).
`${ENV_VAR}` interpolation runs over the template too, so a token can sit
inside it. If a service differs by *more* than body shape — signed requests,
pagination — write a `fetch_batch` instead; the contract is documented on
`RemoteCallSource` in `src/calltrees/sources/remote.py`.

### Credentials

**Never commit them.** `headers` is available for a token, but read it from the
environment at runtime rather than storing it in a tracked file:

```python
import os
from calltrees import http_json_fetcher
fetcher = http_json_fetcher(url, headers={"Authorization": f"Bearer {os.environ['API_TOKEN']}"})
```

`.gitignore` already excludes `job.local.json`, `.env`, and `secrets.json`. Put
anything sensitive in one of those.

## Mapping your record schema

```json
{
  "fields": {
    "call_id": "id",
    "caller": "a_number",
    "receiver": "b_number",
    "start": "begin_ts",
    "end": "end_ts"
  }
}
```

Or per-run: `--field-caller a_number --field-start begin_ts`.

## Tuning

| Setting | Raise it when | Lower it when |
|---|---|---|
| `chunk_size` | the service accepts large batches | requests time out |
| `max_workers` | throughput is low and 429s are rare | 429s are frequent |
| `start_rate` | you know the limit is generous | the first burst gets throttled |
| `fan_out_limit` | trees look truncated | a hub number floods the forest |
| `max_call_duration` | your data has very long calls | fetch windows are needlessly wide |

`max_call_duration` widens every fetch window, so an unnecessarily large value
costs bandwidth on every request. Too small, and a long call straddling a
boundary is missed. Four hours is a safe default for voice.

## Reading the output

`--verbose` reports progress to **stderr**, so stdout stays clean for piping:

```bash
calltrees build --config job.json --format json --verbose > trees.json
```
