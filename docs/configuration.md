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

The `*_key` fields describe your service's payload shape, so a differently
named API needs no code change. If the shape differs more than that, write a
`fetch_batch` — the contract is documented on `RemoteCallSource` in
`src/calltrees/sources/remote.py`.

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
