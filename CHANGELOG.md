# Changelog

Sve značajne promjene idu ovdje. Format: [Keep a Changelog](https://keepachangelog.com/),
verzije po [SemVer](https://semver.org/).

## [0.4.1] - 2026-12-02

### Added

- **SSO keepalive.** Keycloak gasi sesiju nakon ~30 min neaktivnosti, a polling
  svaka 3 h je previše rijetko — zato je obnova znala pasti. Integracija sada
  svakih 10 min prođe `prompt=none` (samo ako ima SSO kolačiće), što osvježi
  Keycloak sesiju i vrati svježu portalnu.
- Dijagnostika: `renewal.sso_cookies`, `last_keepalive`, `keepalive_failures` —
  iz toga se odmah vidi je li SSO uvezen i radi li obnova.

### Fixed

- Tiha obnova je prije vraćala `true` i kad portal odbije kod (završi na
  `/sso`); sada uspjeh znači da je završila na `/profil`.

## [0.4.0] - 2026-12-02

### Added

- **Automatsko obnavljanje sesije.** Config flow (i reauth) ima drugo,
  opcionalno polje za SSO zahtjev s `login.hrvatskitelekom.hr`. S tim
  kolačićem integracija sama ponovi `prompt=none` handshake i dobije svježu
  portalnu sesiju — bez tebe, dokle god traje Keycloak sesija (tjednima).
  Bez njega ostaje samo portalni kolačić i reauth kad on istekne.
- Kolačići se vežu na domenu iz koje su došli (`.bonbon.hr` vs
  `.hrvatskitelekom.hr`) i nikad se ne šalju na pogrešan host.

## [0.3.2] - 2026-12-01

### Fixed

- **HTTP 400 se tretira kao istekla sesija.** Portal na mrtvu PHP sesiju
  odgovara 400 (ne samo 401), pa je integracija vrtjela „failed setup, will
  retry" u nedogled. Sada ide kroz tihu obnovu, a ako ne uspije — reauth prompt
  (zalijepiš svježi cURL).
- Poruka o grešci sada sadrži **prvih 160 znakova odgovora portala**, pa se iz
  samog teksta vidi je li sesija ili nešto drugo.
- U debug log se ispiše koliko kolačića i koliko bajtova Cookie headera je
  poslano (bez vrijednosti) kad portal odbije zahtjev.

## [0.3.1] - 2026-12-01

### Fixed

- **Kartica je nestala kad integracija ne uspije.** Registracija kartice je
  bila na kraju `async_setup_entry`, pa ako prvi refresh padne (istekla sesija,
  portal nedostupan), Home Assistant nikad ne učita `bonbon-card.js` i dashboard
  prikaže „Custom element doesn't exist". Sada se kartica registrira u
  `async_setup`, neovisno o stanju računa — i može se dodati prije nego je
  integracija uopće konfigurirana.

## [0.3.0] - 2026-12-01

### Added

- **Odabir brojeva po kartici**: `numbers:` u konfiguraciji kartice prima pune
  brojeve, labele (`b1`) ili zadnje 4 znamenke (`0805`). Bez te opcije kartica
  prikazuje sve brojeve računa.
- Vizualni uređivač kartice sada ima checkboxe za brojeve uz odabir računa, pa
  se 2 od 4 broja označe bez pisanja YAMLa.

## [0.2.2] - 2026-12-01

### Fixed

- **Količina paketa se sada stvarno čita.** Portal je ne šalje kao broj nego u
  labelama progress bara (`text_right_label_arr: ["4", "GB"]`), a
  `predefined_value` opisuje razdoblje u danima. Zato je „Free megabajti" prije
  bio bez GB. Sada: 4/4 GB (b1), 5/5 GB (b2) — kako i web prikazuje.
- Lijevi label je „koliko je ostalo", desni je veličina paketa; ako postoji samo
  veličina, ostatak se računa iz postotka.

## [0.2.1] - 2026-12-01

### Fixed

- Tabovi brojeva više ne klize izvan kartice: pilule su kompaktne (labela ili
  zadnje 4 znamenke) i **prelamaju se u više redova**, pa se i četvrti broj vidi
  i odabere bez horizontalnog skrolanja. Puni broj je u `title`/`aria-label` i u
  hero dijelu.

## [0.2.0] - 2026-12-01

### Added

- **Brojevi u prikazu** — multi-select u opcijama integracije. Neoznačeni
  brojevi ne dobiju entitete, pa ih nema ni na kartici.
- `package_names` atribut na senzoru aktivnih paketa (lista imena, vidljiva u
  HA bez otvaranja kartice).

### Changed

- Kartica: gradijentni rub, druga aurora u pozadini, shimmer na progress
  barovima, imena paketa s obojenim markerom po vrsti.
- Ring valjanosti piše „1 dan" / „ISTEKLO" umjesto negativnih dana.

## [0.1.6] - 2026-12-01

### Fixed

- **Broj aktivnih paketa.** `/profile/status` ne vraća pakete nego četiri
  kategorije (Internet, Razgovori, Ostalo, Kombinacije), a pravi paketi su u
  `options[]` s `active_flag`. Prije se svaka kategorija brojala kao paket, pa
  je broj s jednim Free megabajt paketom prikazivao „4 aktivna paketa".
  Sada se čitaju samo opcije s `active_flag: true`.
- Količina se čita iz `progress_bar` samo kad je u stvarnoj jedinici (GB/MB/
  minuta/SMS); dnevni barovi opisuju razdoblje i više ne glume kvotu.
- Kartica za paket bez kvote više ne crta lažni bar.

## [0.1.5] - 2026-12-01

### Added

- Dijagnostika sada sadrži **sirovi odgovor portala** (`/profile/status` i
  `/package/list-all2` po broju). Kad se broj paketa ne poklapa s onim što
  portal prikazuje, iz dijagnostike se vidi točno koje polje to određuje.

## [0.1.4] - 2026-12-01

### Fixed

- **Rušenje pri dohvaćanju paketa bez jedinice.** `_unit()` je vraćao
  `None.lower()` kad paket nije imao ni `unit` ni prepoznatljiv naziv, pa je
  cijeli config flow završio kao „unknown error". Sada takav paket dobije
  `unit: null` i prikaže se s onim što ima.
- `can_activate` se više ne pretpostavlja kao objekt (portal je znao poslati i
  listu).
- Neočekivana iznimka u flowu/pollingu više ne izlazi kao generička poruka:
  logira se s tracebackom, a korisnik dobije normalnu poruku.

## [0.1.3] - 2026-12-01

### Fixed

- Prihvat "Copy as cURL" iz **Windows/cmd** formata (`^"` i `^` nastavci,
  CRLF) i "Copy as fetch" — dosad su padali na parsiranju.
- Kolačići iz zalijepljenog zahtjeva sada se vežu na `.bonbon.hr`, pa sesija
  kopirana na `www.bonbon.hr` vrijedi i za `api4.bonbon.hr`.
- Jasne poruke umjesto jedne općenite: `OPTIONS` (preflight) zahtjev, zahtjev
  bez kolačića, zahtjev s drugog hosta.

## [0.1.2] - 2026-11-24

### Fixed

- `manifest.json` ključevi su poredani kako hassfest traži (`domain`, `name`,
  pa abecedno), pa validacija prolazi. Build skripta sada odbija napraviti zip
  s pogrešnim poretkom.

## [0.1.1] - 2026-11-24

### Fixed

- **Layout release zipa.** HACS raspakirava release asset direktno u
  `custom_components/<domena>`, pa zip sada sadrži `manifest.json` u korijenu
  umjesto ugniježđene `custom_components/` mape. 0.1.0 instaliran preko HACS-a
  završio je kao `custom_components/bonbon/custom_components/bonbon/manifest.json`,
  što Home Assistant prijavljuje kao integraciju bez manifesta.
- Verzija za cache-busting kartice čita se iz `manifest.json` umjesto iz druge
  hardkodirane konstante.

## [0.1.0] - 2026-11-24

### Added

- Prva verzija integracije `bonbon` za Home Assistant 2026.11+.
- Prijava preko sesije iz preglednika ("Copy as cURL"), bez lozinke i bez
  automatizacije Google prijave.
- Perzistentni cookie jar koji preživi restart Home Assistenta.
- Dvostupanjsko tiho obnavljanje sesije: prvo preko otvorene portala stranice,
  zatim SSO handshake s `prompt=none`; reauth flow tek kad oboje padne.
- Polling svaka 3 sata, podesivo 1–24 h.
- Više brojeva po računu, svaki kao zaseban uređaj; podaci se dohvaćaju po broju
  (`/profile/status` i `/package/list-all2` s `{"msisdn": ...}`).
- Senzori: broj, stanje računa (+ `spending` i `portal_message`), valjanost
  (+ `days_left`), aktivni paketi (s atributima), preostale količine za
  podatke/minute/SMS.
- Graciozno ponašanje kad portal za neki broj vrati `status.success: 0`
  (istekao / neregistriran broj): broj ostaje vidljiv, kartica pokaže poruku
  portala umjesto praznih polja.
- Kartica `custom:bonbon-card` s više brojeva, animiranim stanjem, ringom
  valjanosti, progress barovima paketa i porukom portala; automatski se
  registrira kao frontend resurs.
- HACS metadata (`zip_release`), hassfest/HACS/ruff provjere, HA test harness
  testovi i release workflow na tag.
