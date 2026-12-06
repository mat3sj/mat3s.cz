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

1. DNS: A záznam pro `mat3s.cz` i `www.mat3s.cz` na IP dropletu.
2. Na dropletu:

   ```bash
   git clone https://github.com/mat3sj/mat3s.cz.git /srv/mat3s.cz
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
4. Aktualizace: `cd /srv/mat3s.cz && git pull`. Caddy čte soubory z disku, takže restart není potřeba.
