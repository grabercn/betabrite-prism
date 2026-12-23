# Connector and wiring

```
Computer ── USB ──> RS-232 adapter ── DB9 ──> sign cable ── 6-pin modular plug ──> sign
```

## Serial settings

**9600 baud, 8 data bits, no parity, 1 stop bit (8N1), no flow control, DTR and RTS on.**

These come from disassembling the vendor's program. It uses 8N1 when its display configuration has
`Protocol` above 3 (the BetaBrite Prism has 4) and 7E2 otherwise. This software offers `--framing 7E2`
for older signs.

## DB9 end (adapter side, male)

Looking into the pins, with the row of five on top:

```
 1  2  3  4  5
  6  7  8  9
```

| Pin | Signal | Direction | Needed |
|---|---|---|---|
| 2 | RXD | sign to computer | Only for replies |
| 3 | TXD | computer to sign | **Yes** |
| 5 | GND | | **Yes** |
| 4 | DTR | from computer | Looped in the cable |
| 1, 6 | DCD, DSR | to computer | Looped in the cable |
| 7 | RTS | from computer | Looped in the cable |
| 8 | CTS | to computer | Looped in the cable |

**Measured on one sign cable:** RTS returns on CTS, and DTR returns on DSR and DCD, even when the sign
end is unplugged. So those signals only show that the *cable* is attached. They say nothing about the
sign.

## 6-pin end (sign side)

> [!CAUTION]
> This mapping is **not verified on a BetaBrite Prism**. It was published for a different sign, the Alpha
> 215C. Check your cable with a multimeter before building one.

| Modular pin | DB9 pin | Signal at the computer |
|---|---|---|
| 1 | 5 | GND |
| 3 | 2 | RXD |
| 4 | 3 | TXD |

Source: [ALPHA 215C data cable construction](https://wls.wwco.com/ledsigns/alpha/cable.html). Wire
colours vary between cables, so go by pin position. Flat phone cords may reverse the pin order from one
end to the other, and many have only 2 or 4 wires.

- This is RS-232, not Ethernet or a phone line. Never plug the sign into either.
- 3.3 V or 5 V "TTL" adapters don't use RS-232 levels and won't work.

## Other connections the vendor's software supports

- **USB:** device `8765:1234`, one bulk pipe each way. Not all signs have the port.
- **TCP:** the same bytes over a raw connection, port 3001 in its default settings.
