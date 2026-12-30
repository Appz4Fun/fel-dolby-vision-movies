# Retail package identifiers

Use the [product index](../data/retail/products.json) to check an edition before
buying a disc or comparing a scan. It includes international alternatives,
bundles and unresolved listings. For confirmed FEL releases and playback
evidence, use the [FEL catalog](../data/releases.json). A GTIN identifies a
retail package. Different pressings can share a barcode.

## Find a package

Match the catalog's `bluray_url` to the product's `url`. For Blu-ray.com links,
the number at the end of the path is the lookup key. The Japanese Square Enix
box uses its publisher number `SQEX-20087-8`. Check the market and edition
before accepting a match. A film title alone can point to multiple products.

```sh
jq '.["422837"]' data/retail/products.json
jq '.["389267"]' data/retail/sets.json
```

The first lookup returns the Canadian bilingual *Resident Evil* (2026) UHD,
UPC `043396651623`. The second shows which reviewed components belong to the
US *Deathstalker* double feature. Keep codes as strings to retain leading zeros.

## What's covered

| Product records | Where to look |
| ---: | --- |
| 1,791 | `identifiers.gtin` belongs to the listed retail product, which can itself be a collection. |
| 117 | `set_identifiers.gtin` belongs to a shared box. Follow `set_url` or `set_title` where available. |
| 2 | `variants` separates the two printings of *The Wiz* and the NTSC and PAL VHS bundles of *Art Attack*. |
| 24 | `package_ids` points to one or more boxes in the [set index](../data/retail/sets.json). Each component lacks a separate confirmed code. |
| 1 | `bundle_contents` links the two products sold together in a single offer. |
| 43 | `barcode_status` is `unresolved`. A known store SKU can still be present. |
| **1,978** | **Total product listings** |

### Reading the fields

- `gtin` is also recorded as `upc` for 12 digits or `ean` for 13 digits.
  `jan` marks a documented Japanese article number. Check digits catch
  transcription errors but cannot establish which edition a number belongs to.
- `catalog_number` records a catalog code. The more specific
  `distributor_catalog_number`, `distributor_sku` and `article_number` fields
  retain their own meanings. Missing fields have no confirmed value.
- `listing_date` comes from the product listing. `reviewed_date` records a
  date checked separately. `initial_date` and `general_retail_date` distinguish
  a limited launch from wider distribution. For example, the German
  [Princess Mononoke Mediabook](https://www.blu-ray.com/movies/Prinzessin-Mononoke-4K-Blu-ray/425784/)
  lists January 22, 2027 for the exclusive launch and February 19 for general sale.
- `check_packaging: true` flags 13 records where the available cover or sleeve
  differs from the listing or does not corroborate its code. Check the physical
  copy before using the identifier.

`barcode_evidence` describes the basis for a single code. A retailer search
link provides weaker evidence than readable packaging.

| Basis | Records | How the number was matched |
| --- | ---: | --- |
| `back_cover` | 572 | Back artwork corroborates the recorded code. |
| `retailer_match` | 495 | A retailer code resolved to the same product and market. |
| `retailer_link` | 490 | The listing embeds the number in a product-specific retailer search link. |
| `edition_review` | 151 | Other edition checks, including regional listings and distributor records. |
| `box_set` | 117 | The number applies only to the shared package. |
| `publisher` | 83 | A label or publisher listed the product code. |

## Recently matched editions

These 15 listings account for 14 distinct codes. The two *Last Cannibal World*
editions illustrate why a barcode alone cannot identify a slipcover.

| Product and market | GTIN | Edition check | Additional source |
| --- | --- | --- | --- |
| [Perfect Days (CA, 359557)](https://www.blu-ray.com/movies/Perfect-Days-4K-Blu-ray/359557/) | `715515299312` | Criterion UHD and Blu-ray combo. | [baystvideo.com](https://baystvideo.com/products/perfect-days-2023) |
| [Terrifier 3 (CA, 373996)](https://www.blu-ray.com/movies/Terrifier-3-4K-Blu-ray/373996/) | `767685170342` | Lenticular slipcover, released alongside the SteelBook. | [baystvideo.com](https://baystvideo.com/products/terrifier-3-2024) |
| [Terrifier 3 (CA, 373997)](https://www.blu-ray.com/movies/Terrifier-3-4K-Blu-ray/373997/) | `767685170311` | SteelBook with a separate UPC. | [baystvideo.com](https://baystvideo.com/products/terrifier-3-2024) |
| [Last Cannibal World (US, 376213)](https://www.blu-ray.com/movies/Last-Cannibal-World-4K-Blu-ray/376213/) | `760137170464` | Severin exclusive three-disc edition with slipcover. | [severinfilms.com](https://severinfilms.com/en-gb/products/last-cannibal-world-le-3-disc-4k-uhd-booklet-w-exclusive-slipcover) |
| [Mad Foxes (US, 381046)](https://www.blu-ray.com/movies/Mad-Foxes-4K-Blu-ray/381046/) | `615629537921` | Cauldron limited edition with rigid slipcase and folded poster. | [cauldron-films.com](https://www.cauldron-films.com/collections/front-page-titles/products/mad-foxes-limited-uhd-blu-ray-w-slipcase) |
| [Last Cannibal World (CA, 385984)](https://www.blu-ray.com/movies/Last-Cannibal-World-4K-Blu-ray/385984/) | `760137170464` | Later standard UHD edition. The retailer dates differ. | [videomatica.com](https://videomatica.com/products/last-cannibal-world-4k-uhd-blu-ray-combo) |
| [Terrifier Triple (DE, 387551)](https://www.blu-ray.com/movies/Terrifier-Triple-4K-Blu-ray/387551/) | `0722034772226` | Six-disc Big Book limited to 1,000 copies. Sellers disagree on availability dates. | [dtmshop.dtm.at](https://dtmshop.dtm.at/TERRIFIER-1-3-4K-UHD-Blu-Ray-DVD-6Discs-BigBook-Limited-1000-Edition/3477222) |
| [Point Break (FR, 389012)](https://www.blu-ray.com/movies/Point-Break-4K-Blu-ray/389012/) | `3512394008809` | French single UHD of the 1991 film. | [e.leclerc](https://www.e.leclerc/fp/point-break-3512394008809) |
| [The Girl Who Leapt Through Time (CA, 400818)](https://www.blu-ray.com/movies/The-Girl-Who-Leapt-Through-Time-4K-Blu-ray/400818/) | `881190023198` | Cult Epics CE231, the 1983 live-action film. | [videomatica.com](https://videomatica.com/products/girl-who-leapt-through-time-the-4k-uhd-blu-ray-combo) |
| [Dead Again (CA, 408063)](https://www.blu-ray.com/movies/Dead-Again-4K-Blu-ray/408063/) | `738329272692` | Canadian combo shares its UPC with the US edition. Printing unconfirmed. | [videomatica.com](https://videomatica.com/products/dead-again-4k-uhd-blu-ray-combo) |
| [The Evil Dead (CA, 413885)](https://www.blu-ray.com/movies/The-Evil-Dead-4K-Blu-ray/413885/) | `043396648326` | 45th anniversary SteelBook. The same UPC appears in the US. | [victorvictorvictor.com](https://victorvictorvictor.com/en/products/the-evil-dead-45th-anniversary-steelbook-4k-uhd) |
| [Cannibal Holocaust (CA, 420350)](https://www.blu-ray.com/movies/Cannibal-Holocaust-4K-Blu-ray/420350/) | `652799001722` | Deluxe set with one UHD, four Blu-rays and a CD. | [baystvideo.com](https://baystvideo.com/products/cannibal-holocaust-2) |
| [Resident Evil (CA, 422837)](https://www.blu-ray.com/movies/Resident-Evil-4K-Blu-ray/422837/) | `043396651623` | Bilingual Canadian back cover of the 2026 film. | [renaud-bray.com](https://www.renaud-bray.com/products/resident-evil-2026-4k) |
| [The Furious (FR, 424549)](https://www.blu-ray.com/movies/The-Furious-4K-Blu-ray/424549/) | `3512394017009` | Seven7 French single UHD. Retailers list different dates. | [e.leclerc](https://www.e.leclerc/fp/the-furious-blu-ray-disc-4k-3512394017009) |
| [Obsession (DE, 427239)](https://www.blu-ray.com/movies/Obsession-4K-Blu-ray/427239/) | `4020628526078` | Plaion collector package with a 24-page booklet and four cards. | [shop.plaionpictures.com](https://shop.plaionpictures.com/obsession-du-sollst-mich-lieben-collectors-edition-4k-uhd-blu-ray) |

## Box sets and bundles

The [set index](../data/retail/sets.json) maps 24 component listings to 36
outer boxes through 60 checked links. Its `components` lists only the entries
checked here. A box can contain other titles. The table below covers this
component review separately from the 117 shared codes in the product index.

For 17 boxes the outer artwork yielded a readable barcode. Seven other codes
come from product listings and seven from retailers or labels. Five packages
have confirmed contents but no confirmed outer code. The US listing for
304432 shows an Australian import. Its EAN applies to the imported package.

| Outer package | Outer GTIN | Evidence |
| --- | --- | --- |
| [Men in Black Trilogy (US, 185990)](https://www.blu-ray.com/movies/Men-in-Black-Trilogy-4K-Blu-ray/185990/) | `043396507692` | Product listing |
| [Spider-Man Legacy Collection (US, 186849)](https://www.blu-ray.com/movies/Spider-Man-Legacy-Collection-4K-Blu-ray/186849/) | `043396507388` | [Back scan](https://images.static-bluray.com/movies/covers/186849_back.jpg) |
| [Spider-Man Limited Edition 4K Collection Blu-ray (US, 188951)](https://www.blu-ray.com/movies/Spider-Man-Limited-Edition-4K-Collection-Blu-ray/188951/) | `043396501768` | [Slipback scan](https://images.static-bluray.com/movies/covers/188951_slipback.jpg) |
| [Men in Black Trilogy (US, 190037)](https://www.blu-ray.com/movies/Men-in-Black-Trilogy-4K-Blu-ray/190037/) | `043396518087` | [Slipback scan](https://images.static-bluray.com/movies/covers/190037_slipback.jpg) |
| [Bad Boys I & II (US, 206492)](https://www.blu-ray.com/movies/Bad-Boys-I-and-II-4K-Blu-ray/206492/) | `043396539488` | [Slipback scan](https://images.static-bluray.com/movies/covers/206492_slipback.jpg) |
| [Bad Boys 1 & 2 (US, 208512)](https://www.blu-ray.com/movies/Bad-Boys-1-and-2-4K-Blu-ray/208512/) | `043396540422` | [Slipback scan](https://images.static-bluray.com/movies/covers/208512_slipback.jpg) |
| [Sicario: Day of the Soldado (KR, 231565)](https://www.blu-ray.com/movies/Sicario-Day-of-the-Soldado-4K-Blu-ray/231565/) | Unknown | KimchiDVD Type D one-click exclusive 73. The outer barcode is unknown. |
| [The Lord of the Rings: The Motion Picture Trilogy 4K Giftset Blu-ray (US, 262477)](https://www.blu-ray.com/movies/The-Lord-of-the-Rings-The-Motion-Picture-Trilogy-4K-Giftset-Blu-ray/262477/) | `883929714780` | [Slipback scan](https://images.static-bluray.com/movies/covers/262477_slipback.jpg) |
| [Resident Evil: The Complete Collection (US, 274254)](https://www.blu-ray.com/movies/Resident-Evil-The-Complete-Collection-4K-Blu-ray/274254/) | `043396569683` | [Slipback scan](https://images.static-bluray.com/movies/covers/274254_slipback.jpg) |
| [The Lord of the Rings: The Motion Picture Trilogy (US, 278511)](https://www.blu-ray.com/movies/The-Lord-of-the-Rings-The-Motion-Picture-Trilogy-4K-Blu-ray/278511/) | `883929716593` | [Slipback scan](https://images.static-bluray.com/movies/covers/278511_slipback.jpg) |
| [The Lord of the Rings: The Motion Picture Trilogy (US, 278517)](https://www.blu-ray.com/movies/The-Lord-of-the-Rings-The-Motion-Picture-Trilogy-4K-Blu-ray/278517/) | `883929704736` | [Slipback scan](https://images.static-bluray.com/movies/covers/278517_slipback.jpg) |
| [Resident Evil : L'Intégrale (FR, 294834)](https://www.blu-ray.com/movies/Resident-Evil--LIntegrale-4K-Blu-ray/294834/) | `3512392129575` | [Slipback scan](https://images.static-bluray.com/movies/covers/294834_slipback.jpg) |
| [Middle Earth 31-Disc Ultimate Collector's Edition (US, 297743)](https://www.blu-ray.com/movies/Middle-Earth-31-Disc-Ultimate-Collectors-Edition-4K-Blu-ray/297743/) | `883929704743` | [Back scan](https://images.static-bluray.com/movies/covers/297743_back.jpg) |
| [François Truffaut-Les Aventures d'Antoine Doinel (FR, 302373)](https://www.blu-ray.com/movies/Francois-Truffaut-Les-Aventures-dAntoine-Doinel-4K-Blu-ray/302373/) | `3333298301625` | [laboutique.carlottafilms.com](https://laboutique.carlottafilms.com/collections/francois-truffaut/products/coffret-les-aventures-dantoine-doinel) |
| [Resident Evil Six Movie Collection (US, 304432)](https://www.blu-ray.com/movies/Resident-Evil-Six-Movie-Collection-4K-Blu-ray/304432/) | `9317731167027` | [Back scan](https://images.static-bluray.com/movies/covers/304432_back.jpg) |
| [Spider-Man Trilogy (US, 305733)](https://www.blu-ray.com/movies/Spider-Man-Trilogy-4K-Blu-ray/305733/) | `043396580411` | [Back scan](https://images.static-bluray.com/movies/covers/305733_back.jpg) |
| [The Godfather Trilogy (US, 307776)](https://www.blu-ray.com/movies/The-Godfather-Trilogy-4K-Blu-ray/307776/) | `191329216156` | [Back scan](https://images.static-bluray.com/movies/covers/307776_back.jpg) |
| [The Godfather Trilogy (US, 307780)](https://www.blu-ray.com/movies/The-Godfather-Trilogy-4K-Blu-ray/307780/) | `191329216149` | [Back scan](https://images.static-bluray.com/movies/covers/307780_back.jpg) |
| [Men in Black Trilogy (US, 317291)](https://www.blu-ray.com/movies/Men-in-Black-Trilogy-4K-Blu-ray/317291/) | `043396582422` | [ccvideo.com](https://www.ccvideo.com/men-in-black-3-movie-collection/043396582422) |
| [Resident Evil 1-6 Collection (DE, 320549)](https://www.blu-ray.com/movies/Resident-Evil-1-6-Collection-4K-Blu-ray/320549/) | `4011976352983` | Product listing |
| [Resident Evil : La Saga (FR, 321142)](https://www.blu-ray.com/movies/Resident-Evil--La-Saga-4K-Blu-ray/321142/) | `3512394001268` | Product listing |
| [Resident Evil : L'Intégrale (FR, 328486)](https://www.blu-ray.com/movies/Resident-Evil--LIntegrale-4K-Blu-ray/328486/) | `5051889698869` | Product listing |
| [Divergente Intégrale 4K : Divergente + Divergente 2 : L'insurection + Divergente 3 : Au-del' du mur 4Ks Blu-ray (FR, 328741)](https://www.blu-ray.com/movies/Divergente-Integrale-4K--Divergente-and-Divergente-2--Linsurection-and-Divergente-3--Au-dela-du-mur-4Ks-Blu-ray/328741/) | `3475001063731` | [e.leclerc](https://www.e.leclerc/fp/divergente-coffret-cinq-destins-un-seul-choix-l-insurrection-au-dela-du-mur-3475001063731) |
| [Chucky 4-7 (US, 337464)](https://www.blu-ray.com/movies/Chucky-4-7-4K-Blu-ray/337464/) | Unknown | Shout bundle with exclusive slips, posters, stickers, cards and pins. |
| [Chucky 4-7 (US, 337465)](https://www.blu-ray.com/movies/Chucky-4-7-4K-Blu-ray/337465/) | Unknown | Shout bundle with exclusive slips, posters and stickers. No cards or pins listed. |
| [Resident Evil: The Complete Collection (US, 346546)](https://www.blu-ray.com/movies/Resident-Evil-The-Complete-Collection-4K-Blu-ray/346546/) | `043396633872` | Product listing |
| [Middle-Earth: 6-Film Collection (US, 380408)](https://www.blu-ray.com/movies/Middle-Earth-6-Film-Collection-4K-Blu-ray/380408/) | `883929836963` | [Back scan](https://images.static-bluray.com/movies/covers/380408_back.jpg) |
| [Deathstalker / Deathstalker II (US, 389267)](https://www.blu-ray.com/movies/Deathstalker-and-Deathstalker-II-4K-Blu-ray/389267/) | `826663255249` | [Slipback scan](https://images.static-bluray.com/movies/covers/389267_slipback.jpg) |
| [Deathstalker / Deathstalker II (CA, 389409)](https://www.blu-ray.com/movies/Deathstalker-and-Deathstalker-II-4K-Blu-ray/389409/) | `826663255249` | [baystvideo.com](https://baystvideo.com/products/deathstalker-deathstalker-2-double-feature) |
| [The Luc Besson Collection (CA, 400795)](https://www.blu-ray.com/movies/The-Luc-Besson-Collection-4K-Blu-ray/400795/) | `043396635555` | [baystvideo.com](https://baystvideo.com/products/luc-besson-9-film-collection) |
| [Resident Evil : L'Intégrale (FR, 403877)](https://www.blu-ray.com/movies/Resident-Evil--LIntegrale-4K-Blu-ray/403877/) | `3512394005938` | Product listing |
| [Tiger on the Beat I & II (CA, 406227)](https://www.blu-ray.com/movies/Tiger-on-the-Beat-I-and-II-4K-Blu-ray/406227/) | `826663268089` | [gruv.ca](https://gruv.ca/collections/shout-factory-top-sellers/products/tiger-on-the-beat-i-ii-uhd-_1000861168) |
| [Deathstalker Triple Feature (US, 409694)](https://www.blu-ray.com/movies/Deathstalker-Triple-Feature-4K-Blu-ray/409694/) | `826663269338` | [hdmoviesource.com](https://www.hdmoviesource.com/Deathstalker-Triple-Feature-SteelBook-4K-Ultra-HD-p/17569.htm) |
| [Deathstalker (CA, 410621)](https://www.blu-ray.com/movies/Deathstalker-4K-Blu-ray/410621/) | Unknown | The available triple-feature SteelBook number belongs to a US import. |
| [The Godfather Trilogy (US, 421765)](https://www.blu-ray.com/movies/The-Godfather-Trilogy-4K-Blu-ray/421765/) | `843501053201` | Product listing |
| [The Godfather Trilogy (US, 423629)](https://www.blu-ray.com/movies/The-Godfather-Trilogy-4K-Blu-ray/423629/) | Unknown | The 2022 box and the 2026 deluxe edition cannot identify this DigiPack. |

The separate [Final Fantasy two-film offer](https://www.blu-ray.com/movies/Final-Fantasy-VII-Advent-Children-Complete-and-Kingsglaive-Final-Fantasy-XV-4K-Blu-ray/302795/)
includes *Advent Children Complete* and *Kingsglaive*. Neither individual
barcode establishes a code for the combined offer.

## Listings still missing a barcode

Each row needs evidence for the exact package, such as a readable back panel
or an edition-specific distributor listing.

| Product and market | What remains unconfirmed |
| --- | --- |
| [A Bronx Tale (US, 345936)](https://www.blu-ray.com/movies/A-Bronx-Tale-4K-Blu-ray/345936/) | Two candidate codes share the same release date. |
| [Abbott & Costello Horror Collection (US, 382765)](https://www.blu-ray.com/movies/Abbott-and-Costello-Horror-Collection-4K-Blu-ray/382765/) | The available barcode belongs to one film in this collection. |
| [Aftersun (KR, 406980)](https://www.blu-ray.com/movies/Aftersun-4K-Blu-ray/406980/) | Plain Archive PA100 is a series reference. |
| [Air America (US, 386951)](https://www.blu-ray.com/movies/Air-America-4K-Blu-ray/386951/) | A seller reference is available but the slipcover barcode is unreadable. |
| [An Autumn's Tale (CN, 358417)](https://www.blu-ray.com/movies/An-Autumns-Tale-4K-Blu-ray/358417/) | The World Cinema Library series number does not identify a barcode. |
| [Anaconda (HK, 407058)](https://www.blu-ray.com/movies/Anaconda-4K-Blu-ray/407058/) | The Hong Kong SteelBook has no verified retail code. |
| [Arbor Day (US, 388542)](https://www.blu-ray.com/movies/Arbor-Day-4K-Blu-ray/388542/) | The limited slipcover needs a separate match from the standard edition. |
| [Back to Black (FR, 359150)](https://www.blu-ray.com/movies/Back-to-Black-4K-Blu-ray/359150/) | The available code is for Germany. A French package needs its own evidence. |
| [Belle (JP, 315579)](https://www.blu-ray.com/movies/Belle-4K-Blu-ray/315579/) | Two Japanese Amazon offers share a date and require separate package evidence. |
| [Belle (JP, 317764)](https://www.blu-ray.com/movies/Belle-4K-Blu-ray/317764/) | Two Japanese Amazon offers share a date and require separate package evidence. |
| [Black Cat, White Cat (CN, 329044)](https://www.blu-ray.com/movies/Black-Cat-White-Cat-4K-Blu-ray/329044/) | The World Cinema Library series number does not identify a barcode. |
| [Dark Shadows (CA, 412124)](https://www.blu-ray.com/movies/Dark-Shadows-4K-Blu-ray/412124/) | The available SteelBook evidence differs in date or market. |
| [Detective Story (JP, 358642)](https://www.blu-ray.com/movies/Detective-Story-4K-Blu-ray/358642/) | The Amazon Japan bonus edition needs an edition-specific JAN. |
| [Halloween: The Curse of Michael Myers (US, 321315)](https://www.blu-ray.com/movies/Halloween-The-Curse-of-Michael-Myers-4K-Blu-ray/321315/) | The collection reference points to another component. |
| [Kiki's Delivery Service (US, 407238)](https://www.blu-ray.com/movies/Kikis-Delivery-Service-4K-Blu-ray/407238/) | The Japanese UHD cannot establish a local package barcode. |
| [Kiki's Delivery Service (UK, 415967)](https://www.blu-ray.com/movies/Kikis-Delivery-Service-4K-Blu-ray/415967/) | The Japanese UHD cannot establish a local package barcode. |
| [Kill Bill: The Whole Bloody Affair (CA, 413522)](https://www.blu-ray.com/movies/Kill-Bill-The-Whole-Bloody-Affair-4K-Blu-ray/413522/) | Same-day Canadian packages differ in disc count. |
| [Kill Bill: The Whole Bloody Affair (CA, 420307)](https://www.blu-ray.com/movies/Kill-Bill-The-Whole-Bloody-Affair-4K-Blu-ray/420307/) | Same-day Canadian packages differ in disc count. |
| [Kingsglaive: Final Fantasy XV (HK, 288083)](https://www.blu-ray.com/movies/Kingsglaive-Final-Fantasy-XV-4K-Blu-ray/288083/) | A separate code is needed for the local UHD combo. |
| [Kingsglaive: Final Fantasy XV (CA, 343826)](https://www.blu-ray.com/movies/Kingsglaive-Final-Fantasy-XV-4K-Blu-ray/343826/) | A separate code is needed for the local UHD combo. |
| [Kingsglaive: Final Fantasy XV (IT, 346637)](https://www.blu-ray.com/movies/Kingsglaive-Final-Fantasy-XV-4K-Blu-ray/346637/) | A separate code is needed for the local UHD combo. |
| [La Grande Vadrouille (CN, 392891)](https://www.blu-ray.com/movies/La-Grande-Vadrouille-4K-Blu-ray/392891/) | The World Cinema Library series number does not identify a barcode. |
| [Let Him Rest in Peace (JP, 360541)](https://www.blu-ray.com/movies/Let-Him-Rest-in-Peace-4K-Blu-ray/360541/) | The Amazon Japan bonus edition needs an edition-specific JAN. |
| [London Has Fallen (DE, 272351)](https://www.blu-ray.com/movies/London-Has-Fallen-4K-Blu-ray/272351/) | The available code identifies the six-disc trilogy. |
| [Olympus Has Fallen (DE, 272352)](https://www.blu-ray.com/movies/Olympus-Has-Fallen-4K-Blu-ray/272352/) | The available code identifies the six-disc trilogy. |
| [Only the Brave (JP, 310999)](https://www.blu-ray.com/movies/Only-the-Brave-4K-Blu-ray/310999/) | The GAGA store exclusive lacks a separate verified JAN. |
| [Princess Mononoke (US, 407598)](https://www.blu-ray.com/movies/Princess-Mononoke-4K-Blu-ray/407598/) | The Japanese UHD cannot establish a local package barcode. |
| [Princess Mononoke (UK, 411545)](https://www.blu-ray.com/movies/Princess-Mononoke-4K-Blu-ray/411545/) | The Japanese UHD cannot establish a local package barcode. |
| [Rambo: First Blood Part II (US, 343027)](https://www.blu-ray.com/movies/Rambo-First-Blood-Part-II-4K-Blu-ray/343027/) | The regular release code cannot establish the Walmart SteelBook. |
| [Resident Evil (JP, 427693)](https://www.blu-ray.com/movies/Resident-Evil-4K-Blu-ray/427693/) | The Amazon Japan bonus edition needs an edition-specific JAN. |
| [Resident Evil (JP, 427694)](https://www.blu-ray.com/movies/Resident-Evil-4K-Blu-ray/427694/) | The Amazon Japan bonus edition needs an edition-specific JAN. |
| [Resident Evil: Extinction (DE, 328265)](https://www.blu-ray.com/movies/Resident-Evil-Extinction-4K-Blu-ray/328265/) | The six-film Cover B package cannot establish the Cover A code. |
| [Showing Up (US, 347997)](https://www.blu-ray.com/movies/Showing-Up-4K-Blu-ray/347997/) | A24 supplies a store SKU only. |
| [Sicario: Day of the Soldado (KR, 231565)](https://www.blu-ray.com/movies/Sicario-Day-of-the-Soldado-4K-Blu-ray/231565/) | KimchiDVD Type D one-click exclusive 73. The outer barcode is unknown. |
| [Sicario: Day of the Soldado (CA, 421129)](https://www.blu-ray.com/movies/Sicario-Day-of-the-Soldado-4K-Blu-ray/421129/) | The US code cannot establish the Canadian digital combo. |
| [Terrifier 3 (CA, 380061)](https://www.blu-ray.com/movies/Terrifier-3-4K-Blu-ray/380061/) | The December slipcover and SteelBook codes cannot establish the February box. |
| [The Evil Dead (FR, 412981)](https://www.blu-ray.com/movies/The-Evil-Dead-4K-Blu-ray/412981/) | The French two-disc package must be distinguished from the edition with a DVD. |
| [The Expendables (CA, 177290)](https://www.blu-ray.com/movies/The-Expendables-4K-Blu-ray/177290/) | Bilingual and digital editions share a release date. The packaging must distinguish them. |
| [The Expendables (CA, 377017)](https://www.blu-ray.com/movies/The-Expendables-4K-Blu-ray/377017/) | Bilingual and digital editions share a release date. The packaging must distinguish them. |
| [The Girl Who Leapt Through Time (JP, 418570)](https://www.blu-ray.com/movies/The-Girl-Who-Leapt-Through-Time-4K-Blu-ray/418570/) | The Amazon Japan bonus edition needs an edition-specific JAN. |
| [The Last Black Man in San Francisco (US, 301615)](https://www.blu-ray.com/movies/The-Last-Black-Man-in-San-Francisco-4K-Blu-ray/301615/) | A24 supplies a store SKU only. |
| [The Return of the Living Dead (US, 321293)](https://www.blu-ray.com/movies/The-Return-of-the-Living-Dead-4K-Blu-ray/321293/) | The standard slipcover code cannot establish the pin bundle. |
| [Tiger on the Beat 2 (FR, 427431)](https://www.blu-ray.com/movies/Tiger-on-the-Beat-2-4K-Blu-ray/427431/) | The French code covers a two-film package. |
