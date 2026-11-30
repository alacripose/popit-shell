# Popit bridge toast

A separate popit-shell toast app for one handoff: the owner's Steam login, entered on
Windows, sent once to the Debian receiver over HTTPS.

It is not the main desk. It carries only the controls the handoff needs: account, password,
Steam Guard, send, wish receipt, and close. The native surface is a 430×54 always-on-top
bar at the bottom right, with `Open` for the HTTPS page and `×` to close.

## Run

```sh
python bridge_toast/receiver.py --port 5248 --token-file TOKEN --cert cert.pem --key key.pem
python bridge_toast/app.py --port 5247 --debian https://127.0.0.1:5248 \
  --token-file TOKEN --debian-ca cert.pem --window
```

The app serves `https://127.0.0.1:5247/` with a self-signed certificate. The certificate
names `127.0.0.1`, `localhost` and the WSL address. The receiver stores the login at
`/run/popit-steam-login.json` with mode `0600`; it never returns the values.

## Wish

`POST /api/wish` accepts one `popit.wish/1` request envelope. A valid wish is adopted as a
task and answered `accepted` / `wish-accepted`. It carries `authority: none` and executes
nothing. A wish that claims authority is refused `wish-authority-claimed`.

## Receipts

`runlogs/bridge-toast/receipts.jsonl` records the wish, every login handoff, and every
refusal. A login receipt records character counts and a boolean guard flag, never a value.

## Controls

| Control | Route |
|---|---|
| state | `GET /api/state` |
| receipts | `GET /api/receipts` |
| wish | `POST /api/wish` |
| login handoff | `POST /api/login` |

## Refusals

| Code | Meaning |
|---|---|
| `bridge-target-absent` | no `--debian` receiver was configured |
| `wish-authority-claimed` | the wish tried to carry authority |
| `wish-schema` | not a `popit.wish/1` envelope |
| `steam-login-incomplete` | account or password is empty |
| `receiver-unreachable` | the HTTPS handoff did not reach Debian |
