# remarkable-newspaper-daily

Fetches the daily newspaper as a PDF and uploads it to your reMarkable cloud
account, keeping the most recent N days and moving older issues to the trash.

Sources:

* `nyt` — New York Times
* `wapo` — Washington Post

## Requirements

* Python 3.11+ (dependencies via `pipenv install`)
* [rmapi-js](https://github.com/jwoglom/rmapi-js) v12+ on `PATH`, which needs
  Node 22 or newer

Install the CLI from a release tarball (runs no lifecycle scripts, so it needs
neither bun nor a toolchain):

```sh
npm install -g https://github.com/jwoglom/rmapi-js/releases/download/v12.0.0/jwoglom-rmapi-js-12.0.0.tgz
rmapi-js --version
```

This project invokes `rmapi-js` rather than `rmapi`, because the Go clients
(`ddvk/rmapi`, `juruen/rmapi`) also install a binary named `rmapi` and the two
are not flag-compatible. Set `RMAPI_BIN` to override the binary name.

## Authentication

Once, interactively:

1. Get an 8-letter code from https://my.remarkable.com/device/browser/connect
2. `rmapi-js auth register ABCDEFGH`

That exchanges the code for a device token, which does not expire and is stored
mode 0600 in the config directory (`$RMAPI_CONFIG_DIR`, else
`~/.config/rmapi-js`). A session token is cached alongside it and refreshed
automatically.

You can also pass the code to this tool directly with `--register-device-token`.

### Headless and container use

Supply an existing device token instead of registering:

```sh
export RMAPI_DEVICE_TOKEN="<token>"   # from `rmapi-js auth token --print-token`
```

The device token is a long-lived credential. Keep it in a secret store or an
environment variable — never commit it, and never bake it into an image.

Note the config directory must still be **writable** even when
`RMAPI_DEVICE_TOKEN` is set: the session token and the hash cache are written
there. Persisting it across runs is worthwhile (the hash cache is large and
avoids refetching), but losing it is not fatal when the token comes from the
environment.

## Usage

```
usage: main.py [-h] [--sources {wapo,nyt} [{wapo,nyt} ...]] [--max-days MAX_DAYS]
               [--folder FOLDER] [--only-front] [--dry-run] [--skip-fetch]
               [--date DATE] [--register-device-token REGISTER_DEVICE_TOKEN]
               [--relogin-command RELOGIN_COMMAND]
```

| Flag | Meaning |
| --- | --- |
| `--sources` | Which papers to fetch |
| `--max-days` | Issues to keep per paper; older ones are trashed (`-1` disables) |
| `--folder` | reMarkable folder to write to (default `Newspapers`), created if absent |
| `--only-front` | Only fetch the front page |
| `--dry-run` | Report what would be uploaded and deleted, change nothing |
| `--skip-fetch` | Skip fetching (useful with `--dry-run`) |
| `--date` | Override today's date, `YYYYMMDD` |
| `--register-device-token` | One-time 8-letter registration code |
| `--relogin-command` | Shell command to run when reauthentication is needed |

Example:

```sh
pipenv run python main.py --sources nyt wapo --max-days 7 --folder Newspapers
```

## Docker

```sh
docker build -t remarkable-newspaper-daily .
docker run --rm \
  -e RMAPI_DEVICE_TOKEN \
  -v ~/.config/rmapi-js:/home/appuser/.config/rmapi-js \
  remarkable-newspaper-daily --sources nyt wapo
```

## Notes

* Deletion moves issues to the reMarkable **trash**, which neither this tool nor
  the reMarkable API empties. The trash grows over time and has to be emptied
  from a device or from my.remarkable.com.
* Uploaded documents are named without a file extension, so `New York Times
  20260101.pdf` appears as `New York Times 20260101`. The dedupe logic depends
  on that name shape.
* Old issues are deleted by id, resolved from a listing of `--folder`, so a
  duplicate or unexpected name can never cause something outside that folder to
  be removed.
