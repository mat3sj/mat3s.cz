# mat3s.cz

Rozcestník na `mat3s.cz`: jedna statická stránka s dlaždicí pro každou službu na subdoméně.
Žádný build, žádný framework. Celý web je `public/`.

## Přidání služby

V `public/index.html` zkopíruj jeden `<li>` s `<a class="tile">` a uprav `href`, ikonu, název, popis
a `--accent` (barvu dlaždice). Klávesová zkratka (1–9) se přidělí podle pořadí a stav online/offline
se zjistí z `href`, takže víc nic měnit nemusíš.

Lokálně stačí otevřít `public/index.html` v prohlížeči.

## Nasazení

Web servíruje rovnou společný Caddy v `/srv/edge` na dropletu (`207.154.251.240`, ten, co dělá HTTPS
pro všechny subdomény), takže nepotřebuje vlastní kontejner.

Statické weby leží v `/srv/static/<doména>` a Caddy má celé `/srv/static` připojené jen pro čtení.
Další statický web je tedy jen nová složka a blok v `/srv/edge/Caddyfile`, po kterém stačí
`cd /srv/edge && docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile`, bez výpadku.

DNS: A záznam pro `mat3s.cz` i `www.mat3s.cz` na `207.154.251.240` a žádný AAAA, droplet nemá IPv6.

Nahrání nebo aktualizace (`stats.json` na serveru generuje sběrač, proto se nepřepisuje):

```bash
rsync -av --delete --exclude .DS_Store --exclude stats.json public/ root@207.154.251.240:/srv/static/mat3s.cz/
```

Caddy čte soubory z disku, takže restart není potřeba.

## Stav serveru (`/stav`)

Stránka s využitím dropletu, vidět ji může jen přihlášený Google účet ze seznamu.

- `stats/collect.py` každých 5 minut (systemd `mat3s-stats.timer`) zapíše
  `/srv/static/mat3s.cz/stav/stats.json`: CPU, RAM, swap, disk, odchozí přenos za měsíc (limit 1000 GiB),
  kontejnery, weby z `/srv/edge/Caddyfile` a jejich certifikáty, zálohy v `/srv/backups`, potřeba restartu.
  Mezistav (čítače, historie za 7 dní) drží v `/var/lib/mat3s-stats/state.json`.
- `public/stav/index.html` data zobrazí, prahy varování jsou v `LIMITS` na začátku skriptu.
- Přihlášení dělá [oauth2-proxy](https://oauth2-proxy.github.io/oauth2-proxy/) jako služba `oauth2-proxy`
  v `/srv/edge/docker-compose.yml` (jen na `127.0.0.1:4180`). Caddy se ho na každý požadavek na `/stav*`
  zeptá (`forward_auth`) a nepřihlášeného pošle na Google.
  - `/srv/edge/oauth2-proxy/oauth2-proxy.env`: Client ID a secret od Googlu a tajemství cookie (jen root).
  - `/srv/edge/oauth2-proxy/emails.txt`: povolené účty, jeden na řádek, změna platí hned.
  - Po změně `.env`: `cd /srv/edge && docker compose up -d oauth2-proxy`.

Nasazení sběrače:

```bash
rsync -av stats/ root@207.154.251.240:/srv/stats/
ssh root@207.154.251.240 'install -m 644 /srv/stats/mat3s-stats.* /etc/systemd/system/ && systemctl daemon-reload && systemctl enable --now mat3s-stats.timer'
```

## Zálohy

`backup/backup.sh` každou noc ve 3:00 pražského času (systemd `mat3s-backup.timer`) zazálohuje databáze
do `/srv/backups/<aplikace>/` a nechá je tam 14 dní:

- Mr. Paralympia: `pg_dump` z kontejneru `db`, `paralympia-<datum>.sql.gz`, ověřený podle konce dumpu.
- Čárky: jejich databáze `carky` ve stejném Postgresu, `carky-<datum>.sql.gz`, ověřená stejně.
- Zpěvník: online záloha SQLite z volume `zpevnik_sqlite-data`, `zpevnik-<datum>.sqlite3.gz`,
  ověřená přes `PRAGMA integrity_check`.

Stránka `/stav` varuje, když je některá záloha starší než 36 hodin. Zálohy jsou na stejném dropletu,
takže chrání před chybou v aplikaci nebo smazáním dat, ne před ztrátou celého dropletu.

Obnova:

```bash
# Mr. Paralympia
gzip -dc /srv/backups/mr_paralympia/paralympia-<datum>.sql.gz | (cd /srv/mr_paralympia && docker compose exec -T db psql -U paralympia paralympia)
# Čárky (se zastavenou appkou; do prázdné databáze carky)
cd /srv/carky && docker compose stop
gzip -dc /srv/backups/carky/carky-<datum>.sql.gz | (cd /srv/mr_paralympia && docker compose exec -T db psql -U paralympia carky)
cd /srv/carky && docker compose start
# Zpěvník (se zastavenou appkou)
cd /root/zpevnik && docker compose stop web
gzip -dc /srv/backups/zpevnik/zpevnik-<datum>.sqlite3.gz > /var/lib/docker/volumes/zpevnik_sqlite-data/_data/db.sqlite3
chown 10001:10001 /var/lib/docker/volumes/zpevnik_sqlite-data/_data/db.sqlite3   # uživatel appky v kontejneru
docker compose start web
```

Nasazení:

```bash
rsync -av backup/ root@207.154.251.240:/srv/backup/
ssh root@207.154.251.240 'install -m 644 /srv/backup/mat3s-backup.* /etc/systemd/system/ && systemctl daemon-reload && systemctl enable --now mat3s-backup.timer'
```

Blok v `/srv/edge/Caddyfile`:

```
mat3s.cz {
	@html path / */ *.html
	header @html Cache-Control "no-cache"
	root * /srv/static/mat3s.cz
	encode gzip

	handle /oauth2/* {
		reverse_proxy 127.0.0.1:4180 {
			header_up X-Real-IP {remote_host}
			header_up X-Forwarded-Uri {uri}
		}
	}

	handle /stav* {
		forward_auth 127.0.0.1:4180 {
			uri /oauth2/auth
			copy_headers X-Auth-Request-Email
			@unauthorized status 401
			handle_response @unauthorized {
				redir * /oauth2/start?rd={uri}
			}
		}
		header Cache-Control "no-store"
		file_server
	}

	handle {
		file_server
	}
}

www.mat3s.cz {
	redir https://mat3s.cz{uri} permanent
}
```
