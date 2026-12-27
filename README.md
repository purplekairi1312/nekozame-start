<p align="center"><img src="docs/start.jpg" alt="nekozame-start: a clock, a search box and links over a photo of pink flowers"></p>

<p align="center"><em>A new install, before anything is changed.</em></p>

# nekozame-start

A start page for a home server: a picture, the clock, a search box and links, with
widgets that show what the server and the things on it are doing. It is laid out
the way [Tabliss](https://tabliss.io) is, but it runs on the server, so every
device opens the same page.

No dependencies: Python 3 and cron. The page is one plain HTML file that any web
server can serve.

## Features

- Widgets on a 3x3 grid over a background picture: Time, Greeting, Search, Links, Photo, Message, Notes, To-dos, Torrents, Minecraft, Tailscale, Weather, Quote, Contributions
- Settings panel on the page (the button in the top left corner, or `S`); changes show at once and are saved on the server
- Links get the site's own icon, fetched by the server once a week
- A link can be checked every minute; it turns yellow when it stops answering
- Links to qBittorrent and to Minecraft servers show the speed and the players
- Search finds a link as you type, opens a typed address, or searches the web
- Torrents: download and upload speed and the active torrents of a qBittorrent Web UI
- Contributions: GitHub, GitLab, Codeberg, any Forgejo or Gitea, and git repositories in a folder, here or on another machine over ssh; several sources add up
- Background pictures by day and by night, and photos shown as a print beside the clock
- `W` hides the widgets, `F` is fullscreen
- With JavaScript off: the links as a plain list, reloaded every two minutes
- Updates itself once a day
- A power cut leaves the old page or the new one, never half of one

## Install

1. Download it with git to where the web server can read it, for example `git clone https://git.softnoise.space/nekozame-start.git /var/www/sites/start`.
2. Add it to your crontab: `* * * * * /var/www/sites/start/run.sh`
3. Serve the `public/` folder with any web server.
4. Open the page and press `S`.

The page lists what you run, so serve it only inside your own network or tailnet.

`run.sh` also starts the settings service (`serve.py`, port 8934) and keeps it
running. It answers the machine itself and a Tailscale network. To let another
network change the page, write it in `data/networks`, one a line, for example
`192.168.1.0/24`. Everyone it answers can change the page.

## Your files

Everything of yours is in `data/`, which is not part of this repository:

| File | What it is |
| --- | --- |
| `data/start.org` | the links |
| `data/layout.json` | the widgets and the background settings |
| `data/secrets.json` | passwords typed in the settings |
| `data/photos/` | photos for the Photo widget |
| `data/backgrounds/top/day/`, `data/backgrounds/top/night/` | the pictures behind; night is 20:00 to 07:00, and an empty folder uses the other one |
| `data/removed/` | pictures removed in the settings (nothing is deleted) |
| `data/favicon-32.png`, `-180.png`, `-512.png` | your own page icon |
| `data/networks` | more networks that may change the page |
| `data/no-update` | an empty file here stops the daily update |

The first run fills `data/` from `example/` and from the pictures that come with it.

To keep your files in git, make `data/` a repository of its own and give it an
`origin`. What is saved on the page is then committed, and every quarter of an
hour `run.sh` pulls and pushes, so a copy edited elsewhere stays the same.
Passwords are left out.

## Updates

Once a day `run.sh` pulls this repository. It only moves forward, does nothing
when a file here was changed by hand, and puts the old version back when the new
one doesn't start.

## start.org

| Line | Meaning |
| --- | --- |
| `#+title: start` | the page's title |
| `#+search: https://example.org/?q=%s` | the search engine |
| `* name` | links, checked every minute |
| `* name :bookmarks:` | links, not checked |
| `* name :machines:` | items are `- name :: address :: note :: ssh host` |

A link is `- [[address][name]] :: note`. A checked one can end with:

| Ending | Meaning |
| --- | --- |
| `:: check http://other/address` | open this address instead |
| `:: check tcp host:port` | only see if the port is open |
| `:: check container machine:name` | see if that Docker or Podman container runs |
| `:: check none` | don't check |
| `:: widget qbittorrent` | speeds and active downloads |
| `:: widget minecraft host:port` | who is playing |
| `:: icon http://address/of/picture.png` | your own picture instead of the site's icon |

`machine:` needs ssh without a password from the server to that machine, and
Python 3 there.

## Widgets that ask other places

The server asks, never the browser, and keeps the answer until it is due again.

| Widget | Asks | How often |
| --- | --- | --- |
| Torrents | your qBittorrent Web UI | every minute |
| Minecraft | the Java servers you list, the way the game's server list does | every minute |
| Tailscale | `tailscale status --json` on the server | every minute |
| Weather | [Open-Meteo](https://open-meteo.com), with the place you typed | every 15 minutes |
| Quote | Wikiquote, PoetryDB, ZenQuotes, a Bible verse, or your own lines | every hour or day |
| Contributions | the service you choose, about the user name you typed | every hour |

Where only root may ask Tailscale (OpenBSD), let root's cron leave a copy:

```
* * * * * /usr/local/bin/tailscale status --json > /var/www/sites/start/tailscale.json.new && mv /var/www/sites/start/tailscale.json.new /var/www/sites/start/tailscale.json
```

## License

- Code: GPL-3.0-or-later, see `COPYING`
- Background pictures: Creative Commons, each named in `backgrounds/SOURCES.md`
- Font: Zen Antique, SIL Open Font License, see `fonts/OFL.txt`

Not affiliated with Tabliss.
