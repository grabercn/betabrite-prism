# Protocol

The sign uses the Alpha sign communications protocol. Evidence for each part is marked:

- **[L]** seen in a transmission log written by the vendor's Prism software
- **[P]** found by disassembling that software
- **[R]** taken from a third-party implementation of the protocol, not confirmed here

## Frame

```
NUL×5  SOH  type  address  ( STX  body  ETX  checksum )×N  EOT
00…    01   "Z"   "00"       02         03   4 hex digits   04
```

- **[P]** Five NUL bytes come first. **[R]** The sign uses them to detect the baud rate.
- **[L]** Type `Z` means every sign type and address `00` means every sign.
- **[L]** The checksum is the 16-bit sum of all bytes from STX through ETX, as uppercase hex.
- **[R]** Leave 100 ms after each STX when several commands share a frame.

Checksum examples **[L]**:

| Body | Checksum |
|---|---|
| `E$AAL03E6FF00` | `0306` |
| `E 0345` | `0136` |
| `E;032722` | `01B5` |
| `E'S` | `00C4` |
| `E.TUA` | `0162` |

## Commands

| Body | Meaning | Evidence |
|---|---|---|
| `E$` + entries | Set up memory. **Erases everything.** With no entries, just clears | L (clear: R) |
| `A` + label + data | Write a text file | L |
| `E.TU` + labels | Run order | L |
| `E ` + `HHMM` | Time | L |
| `E;` + `MMDDYY` | Date | L |
| `E'S` / `E'M` | 12-hour / 24-hour clock | L / P |
| `E&` + `1`-`7` | Day of week, 1 = Sunday | R |
| `A0` + data | Priority message on top of the others. No data removes it. Limit: 125 bytes after `A0`; longer ones are ignored and `F*` reports an error. Several mode fields work | Tested |
| `I` + label + `HHWW` + rows | Write a picture. Hex size, one digit per pixel, CR after each row | R |
| `E(0` | Beep | R |
| `E,` | Restart, keeping memory | R |
| `F"` | Read general information | R |

Memory entries:

| Entry | Meaning | Evidence |
|---|---|---|
| label `AL` size `FF00` | Text file, locked from the remote, 4 hex digits of size, always shown | L |
| label `DL` `HHWW` `4000` | Picture file, 8 colours | R |

## Text data

Each message begins with `ESC position mode`, for example `1B "0" "o"`. Special modes are `n` plus one
more character.

| Bytes | Meaning | Evidence |
|---|---|---|
| `1C` digit | Preset colour. `C` picks colours automatically | L |
| `1C "Z" RRGGBB` | RGB colour in hex. Alert text using it was stored but stayed blank on firmware 10364001 | L, P |
| `1A` character | Font. `3` is the normal 7-high font | L |
| `15` to `19` | Speed 1 to 5 | L (`17`), R |
| `0D`, `0C` | New line, new page | L |
| `13`, `0B "0"` | Current time, current date | R |
| `07 "1"`, `07 "0"` | Flash on, off | R |
| `12`, `11` | Wide on, off | R |
| `14` label | Insert a picture | R |

Mode, colour and font codes are listed at the top of
[`prismsign/protocol.py`](../prismsign/protocol.py).

## Not implemented

String files, run times and days, dots pictures in RGB, serial address changes, and accented characters.
