# Hailstone server index

The list of EQEmu servers that [Hailstone](https://github.com/projecthailstone/hailstone-client) shows under
**Find servers**. A player finds it on the login screen's Servers card and in the first-start setup.

The player picks a server and presses **Add**, and it becomes one of their saved servers. A listing can name add-ons
the server needs or suggests. Those can be installed from the same place, through the add-on manager's usual install
card: it shows what the add-on is and what it asks to do, and nothing is installed until the player says yes.

When a listing's address changes, players who added that server see **This server moved**, and they choose whether
to take the new address. Hailstone never rewrites a saved server by itself.

The list is shown alphabetically by name. There are no featured spots.

## The file

`hailstone-server-index.txt` is plain text, one record per line:

```
hailstone-server-index 1
serial <n>
server  <id> <host> <port>
name    <id> <text>
desc    <id> <text>
discord <id> <https url>
web     <id> <https url>
addon   <id> <add-on name> required|recommended
signature <128 hex digits>
```

| Record | Meaning |
|---|---|
| `server` | A server. `id` is 1-32 of `a-z`, `0-9` and `-`, starting with a letter or digit, and is listed once. `host` is the login server's address as players type it (letters, digits, `-` and `.`), and `port` is its port (1-65535). Every other record for the server comes below this line. |
| `name` | The server's name as players see it: the rest of the line, 1-64 bytes. Exactly one per server. |
| `desc` | What the server is, in a sentence or two: the rest of the line, 1-200 characters. Exactly one per server. |
| `discord` | The server's Discord invite, an `https://` address. Optional. |
| `web` | The server's website, an `https://` address. Optional. |
| `addon` | An add-on for the server, by its name in [hailstone-addon-index](https://github.com/projecthailstone/hailstone-addon-index), then `required` (the server needs it) or `recommended`. Optional, at most 16 per server. |
| `serial` | Written by `hailstone_sign` when it signs. Hailstone refuses an index older than the one it already has. |
| `signature` | The Hailstone release key's signature over everything above it. Hailstone ignores an index that isn't signed with that key. |

Lines starting with `#` are comments. Hailstone skips records it doesn't know. A record it knows that doesn't parse
makes it refuse the whole file, so run `tools/check_index.py` before you send a change.

An example, for a made-up server:

```
server  example-eq play.example.org 5999
name    example-eq Example EQ
desc    example-eq Classic to Velious with a few custom zones. Two-box limit.
discord example-eq https://discord.example.org/invite
web     example-eq https://example.org
addon   example-eq exampleeq required
```

## Listing your server

Open a pull request that adds one block like the one above. Keep the blocks in alphabetical order by id.

- The server is a public EQEmu server, reachable from the internet, that accepts RoF2 clients.
- You run the server, or are on its staff.
- Add-ons it names are already in [hailstone-addon-index](https://github.com/projecthailstone/hailstone-addon-index).
  List them there first.
- The description says what the server is. Claims such as "the best server" are left out.

Check the file before you send it:

```sh
python3 tools/check_index.py
```

It checks everything Hailstone checks, and also that the address is public, isn't listed twice, and that each add-on
is in the add-on index. A maintainer signs the file after merging.

## Listing policy

The policy for who is listed is still being decided. For now, maintainers decide case by case.

## Signing (maintainers)

```sh
tools/sign.sh            # runs tools/check_index.py, signs with ~/.config/hailstone-release/release-key.secret, then verifies
```

`tools/sign.sh` uses `hailstone_sign` from a Hailstone build (`HAILSTONE_SIGN=/path/to/hailstone_sign` to name
another one). It stops if `tools/check_index.py` finds a problem.

The tests for the checker: `python3 -m unittest discover -s tests`.

The list is data; anyone may copy it.
