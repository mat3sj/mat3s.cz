# mat3s.cz

Rozcestník na `mat3s.cz`: jedna statická stránka s dlaždicí pro každou službu na subdoméně.
Žádný build, žádný framework. Celý web je `public/`.

## Přidání služby

V `public/index.html` zkopíruj jeden `<li>` s `<a class="tile">` a uprav `href`, ikonu, název, popis
a `--accent` (barvu dlaždice). Klávesová zkratka (1–9) se přidělí podle pořadí a stav online/offline
se zjistí z `href`, takže víc nic měnit nemusíš.

Lokálně stačí otevřít `public/index.html` v prohlížeči.

## Nasazení

Web servíruje rovnou společný Caddy v `/srv/edge` na dropletu (ten, co dělá HTTPS pro
`zpevnik` a `mr-paralympia`), takže nepotřebuje vlastní kontejner.

1. DNS: A záznam pro `mat3s.cz` i `www.mat3s.cz` na IP dropletu (`207.154.251.240`) a žádný AAAA,
   droplet nemá IPv6.
2. Soubory na droplet:

   ```bash
   rsync -av --delete --exclude .git --exclude .idea --exclude .DS_Store ./ root@207.154.251.240:/srv/mat3s.cz/
   ```

3. V `/srv/edge/docker-compose.yml` přidej Caddymu volume se stránkou:

   ```yaml
       volumes:
         - ./Caddyfile:/etc/caddy/Caddyfile:ro
         - /srv/mat3s.cz/public:/srv/mat3s.cz:ro
         - data:/data
         - config:/config
   ```

   a do `/srv/edge/Caddyfile`:

   ```
   mat3s.cz {
   	root * /srv/mat3s.cz
   	encode gzip
   	file_server
   }

   www.mat3s.cz {
   	redir https://mat3s.cz{uri} permanent
   }
   ```

   Pak `cd /srv/edge && docker compose up -d` (nový volume vyžaduje znovu vytvořit kontejner,
   samotný restart nestačí).
4. Aktualizace: zopakuj `rsync` z kroku 2. Caddy čte soubory z disku, takže restart není potřeba.
