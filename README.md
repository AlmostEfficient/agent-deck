# deck

always-on Stream Deck daemon. shows live Codex/Claude usage as colored buttons, types prompts as keystrokes — no clipboard touch, so Raycast history and STT apps stay clean.

built on [`streamdeck-mcp`](https://github.com/verygoodplugins/streamdeck-mcp)'s USB driver.

---

## what it does

**usage buttons** — polls `meter/cli/usage-hud --json` every 60s. shows remaining % per window per provider. color is green > 60%, amber 25–60%, red < 25%, gray on error or missing window.

**prompt buttons** — press a key, it types the prompt text via CGEvent keystrokes. newlines collapse to spaces by default; set `allow_newlines: true` per button if you need them raw.

---

## setup

only one process can own the USB device. quit Companion / the Elgato app / `streamdeck-mcp-usb` first.

```bash
uv venv && uv pip install -e .
./helpers/build-deck-type.sh
.venv/bin/python deckd.py --write-default-config
.venv/bin/python deckd.py --foreground
```

## permission (one switch, once)

typing keystrokes needs Accessibility. trigger the prompt:

```bash
./helpers/deck-type --request
```

flip `deck-type` ON in the panel that opens. it's codesigned with a stable identifier, so the grant survives rebuilds.

note: run from a terminal, `deck-type` looks "already trusted" — it borrows the terminal's permission. the grant that matters registers the first time the **daemon** runs it. if paste silently does nothing once it's running always-on, also toggle the daemon's python (`.venv/bin/python`) on in the same panel.

## always-on (launchagent)

```bash
./install-deckd-launchagent.sh
```

## config

| path | what |
|---|---|
| `~/.streamdeck-mcp/deckd.json` | button layout, poll interval, helper path |
| `~/.streamdeck-mcp/prompts/*.txt` | prompt text files |
| `~/.streamdeck-mcp/deckd.log` | logs |
