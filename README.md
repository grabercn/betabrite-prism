# prismsign

Unofficial, open-source control software for the **BetaBrite Prism** LED sign. It replaces the old
Windows-only Prism program with a web page, a command line tool and a small JSON API that run on
Windows, macOS and Linux.

> [!NOTE]
> **Confirmed on a real BetaBrite Prism** (firmware 10364001) from Windows 11 with a Sabrent CB-DB9P
> (PL2303GS) adapter at 9600 baud: alerts display, and the sign answers queries in both 8N1 and 7E2.
> Stored messages, pictures and setting the clock haven't been checked on the sign yet.

## Install

Download the file for your system from [Releases](../../releases) and run it. The builds aren't
code-signed, so Windows and macOS will warn you the first time.

Or use Python 3.9 or newer:

```
pip install "prismsign[usb] @ git+https://github.com/grabercn/betabrite-prism"
prismsign
```

With no command, it opens the web page at `http://127.0.0.1:8377/`.

## Connect the sign

You need an **RS-232** USB adapter with a 9-pin male end (not a "TTL" one) and the sign's
phone-style cable. See [docs/CONNECTOR.md](docs/CONNECTOR.md) for pins and
[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) if nothing happens.

| `--connection` | Use |
|---|---|
| `auto` (default) | The only USB serial adapter. If there are several, you choose |
| `COM3`, `/dev/ttyUSB0`, `/dev/cu.usbserial-…` | A specific serial port |
| `tcp://192.168.1.50:3001` | A serial-to-Ethernet adapter |
| `pl2303` | A PL2303 HX/TA adapter without Prolific's driver |
| `usb` | A sign with its own USB port (untested) |
| `dry-run` | Sends nothing and prints the bytes |

## Command line

```
prismsign ports
prismsign show "{green}Welcome" "{#FF00FF}It is {time}" --mode rollup
prismsign alert "{red}{flash}Back in 5 minutes"
prismsign end-alert
prismsign clock
prismsign -c COM3 beep
prismsign clear --yes
prismsign follow http://hub.example/status
```

`show` and pictures **replace everything stored on the sign**. `alert` doesn't: it appears on top until
you remove it.

## Formatting

| Tag | Result |
|---|---|
| `{red}` `{green}` `{amber}` `{orange}` `{yellow}` `{brown}` `{dimred}` `{dimgreen}` | Colour |
| `{rainbow}` `{rainbow2}` `{mix}` `{autocolor}` | Multi-colour effects |
| `{#FF8800}` | RGB colour. **Text stayed blank on the sign we tested**, so prefer the named colours |
| `{time}` `{date}` | Live clock and date |
| `{flash}` … `{/flash}`, `{wide}` … `{/wide}` | Flashing, wide letters |
| `{font:7bold}` | Fonts `5`, `5bold`, `7`, `7bold`, `7serif`, `7boldserif`, `7shadow`, `7wide`, `7widebold` |
| `{speed:1}` to `{speed:5}`, `{nohold}` | Speed |
| `{nl}`, `{page}` | New line, new page |
| `{{` and `}}` | A literal brace |

Text is plain ASCII. **Effects:** rotate, hold, flash, rollup, rolldown, rollleft, rollright, wipeup,
wipedown, wipeleft, wiperight, scroll, auto, rollin, rollout, wipein, wipeout, compressed, twinkle,
sparkle, snow, interlock, switch, spray, starburst. **Animations:** welcome, slots, newsflash, trumpet,
thankyou, nosmoking, dontdrink, fish, fireworks, balloons, cherrybomb.

## Use it as a status light

The sign can show what another program is doing. Give it a URL that returns JSON with an `activity` (or
`state`) of `idle`, `thinking`, `working`, `delegating`, `needs-you`, `done` or `error`:

```
{"activity": "working"}
```

Use the **Status** panel on the web page, or `prismsign follow URL`. It checks every 2 seconds and only
changes the sign when the state does. Going from busy to idle shows "Done" for 4 seconds, and errors show
for 6. If the URL stops answering, the status is taken off the sign. Statuses are alerts, so stored messages
are kept. The web app remembers the URL in `.prismsign.json` in your home folder.

### Show Claude Code agents

Tick **Show working Claude Code agents** in the Status panel. Each busy agent takes a turn scrolling across the
sign with its name and latest step, such as `1: Website - Run the tests`, then `2: Game - Editing map.py`.
Each
step scrolls once; when there's nothing new, the sign shows a still count, such as "2 working". With none
working, nothing is shown. It needs Claude Code installed.

This puts session names and lines of agents' replies on the sign and the web page, so think about who can see
them. It uses an agent's own words or a step's short description, never raw commands or file contents.

To include another macOS or Linux computer, set up SSH key login to it, run this, and restart the app:

```
prismsign agents --add user@computer
```

`prismsign agents` alone lists the agents working now. Cloud sessions aren't included, because the
`claude agents --json` command it uses only lists sessions on one computer.
## Control it from other devices

By default only your own computer can reach the web page. To allow your network:

```
prismsign web --host 0.0.0.0
```

It prints a link containing an access token. Traffic isn't encrypted, so use this only on a network you
trust, and don't forward the port to the internet.

### API

Send JSON with `Content-Type: application/json`, plus `X-Prism-Token` when a token is in use.

| Request | Body |
|---|---|
| `GET /api/info` | |
| `POST /api/show` | `{"messages": [{"text": "{red}Hi", "mode": "hold"}]}` |
| `POST /api/alert` | `{"text": "Hi", "mode": "flash"}` |
| `POST /api/end-alert` | `{}` |
| `POST /api/picture` | `{"rows": ["0120…", …]}`, up to 7 rows of 80 digits, 0-8 |
| `POST /api/clock` | `{"military": false}` |
| `POST /api/beep`, `/reset`, `/clear`, `/query` | `{}` |
| `GET /api/follow` | |
| `POST /api/follow` | `{"url": "http://hub.example/status", "enabled": true, "agents": true}` |
| `POST /api/follow/test` | `{"state": "working"}` |
| `POST /api/connection` | `{"connection": "COM3"}` |

```
curl -X POST http://127.0.0.1:8377/api/alert -H "Content-Type: application/json" -d '{"text":"{green}Hello"}'
```

A successful response means the bytes were sent, not that the sign showed them.

## Development

```
pip install -e ".[usb]"
python -m unittest discover -s tests
```

The protocol is documented in [docs/PROTOCOL.md](docs/PROTOCOL.md). Pushing a `v*` tag builds the
downloads for all three systems.

## License

[MIT](LICENSE). Not affiliated with or endorsed by Adaptive Micro Systems. BetaBrite is a trademark of
its owner.
