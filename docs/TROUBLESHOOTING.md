# Troubleshooting

## The port won't open on Windows 11

If Device Manager says *"PL2303TA DO NOT SUPPORT WINDOWS 11 OR LATER"*, Prolific's driver is refusing to
run your adapter's older chip. Versions 3.8.43.0 and 3.9.3.0 both contain this block. Options, best first:

1. **Use a newer adapter**, with an FTDI or PL2303 G-series chip (GC, GS, GT and so on).
2. **Skip Prolific's driver.** Use [Zadig](https://zadig.akeo.ie/) to give the adapter the **WinUSB**
   driver, then run `prismsign -c pl2303 …`.
   - Zadig's *List All Devices* shows everything, including your mouse and keyboard. **Check that the USB
     ID is `067B 2303`** before clicking *Replace Driver*.
   - The COM port disappears until you undo it: in Device Manager, uninstall the device, tick the option
     to remove its driver, then replug.
3. **Install the 2015 driver 3.6.81.357.** It opened the port on Windows 11 in our test, after the newer
   driver was removed. Windows Update may replace it again.

## Everything says "sent", but the sign doesn't change

"Sent" means the computer handed over the data. The sign doesn't confirm it. Try these in order:

1. Run `prismsign beep` and `prismsign alert TEST`.
2. Reseat both ends of the cable. Turn the sign off and on.
3. Name the port with `-c`, in case the wrong one was chosen.
4. Try `--framing 7E2`.
5. Test the adapter alone, as below.
6. Swap the adapter, then the cable. If neither helps, the sign's port may have failed.

### Test the adapter

Unplug the sign cable from the adapter. Bridge **pins 2 and 3** firmly with a piece of wire, open the port
in any serial terminal with local echo off, and type. If the letters come back, the adapter sends and
receives. If they don't, first make sure the bridge is really making contact.

CTS and DSR being "on" doesn't prove the sign is connected, because the sign's cable loops them back
itself. See [CONNECTOR.md](CONNECTOR.md).

## Linux: permission denied

Add yourself to the serial group, then log out and in: `sudo usermod -aG dialout $USER`
(`uucp` on Arch). The `pl2303` and `usb` connections need a udev rule or root.
