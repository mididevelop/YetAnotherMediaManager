# Changelog

All notable changes to YAMM. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow
[Semantic Versioning](https://semver.org) (see README "Versioning").

## [Unreleased]

### Fixed

- Converting short prompts for SDXL no longer adds invented details: items that share no
  word with the original are left out and named in the notes, and a short prompt the model
  loses too much of keeps its own wording.

## [0.121.3] – 2027-01-02

Better SDXL prompts from long originals

### Changed

- Converting long prompts for SDXL gives proper keyword lists: prompts of more than 60
  words are converted in sections and joined (at most 75 words, evenly from all sections),
  and the answers are tidied (sentences and run-on items split, repetitions and invented
  weights dropped). Very long prompts take more model calls and keep less of their text.

## [0.121.2] – 2027-01-02

Better time estimate for descriptions

### Changed

- The dialog for describing images estimates the time by the configured image size
  (`<Captions> ImageSize`), e.g. 4 s per image at 768 px on the GPU.

## [0.121.1] – 2027-01-02

Known images are checked much faster after an import

### Changed

- The analyses after an import (search by content, duplicates) check the known images much
  faster on slow drives (Windows drives in WSL, network shares): each file is asked for only
  once and several at the same time, and the duplicate analysis no longer loads the stored
  vectors it does not need. For 30,000 images on a Windows drive both checks together
  take about 11 seconds instead of almost 4 minutes.

## [0.121.0] – 2027-01-02

The image model runs on the GPU of the upscale agent

### Added

- The image model (titles, descriptions, tag proposals, topic names, prompt conversion) can
  run on the GPU of the upscale agent with llama.cpp (Vulkan): 1–2 s per image instead of
  over a minute on the CPU. The agent loads it on demand and unloads it when unused and
  before upscaling; while the agent is off or busy YAMM uses the CPU as before
  (`<Captions> Backend local`: always). Needs an updated agent with `<Captions> LlamaModel`
  (README "Image model on the GPU").

## [0.120.2] – 2027-01-01

Dependencies brought up to date

### Changed

- Dependencies brought up to date: torch 2.16, FastAPI 0.168.3, Vite 8.4.5 and
  TypeScript 7.1. The vectors of the search by content and of the duplicate finder stay the
  same, images need no new analysis.

## [0.120.1] – 2027-01-01

Aborted video requests no longer keep the server reading

### Changed

- Catalog pages show the stored file sizes instead of asking the drive for every image,
  which is faster on slow drives (Windows drives in WSL, network shares). A size changed
  outside YAMM is corrected by the catalog check.

### Fixed

- Seeking in or closing a video no longer leaves the server reading the file to its end for
  nobody, which kept the drive busy and slowed down pages and thumbnails.

## [0.120.0] – 2027-01-01

The full path of selected files can be copied

### Added

- The full path of selected files can be copied: "⧉ Pfad kopieren" in the context menus of
  the catalog and the folder view, in the menu "Dateien" of the selection bar and in the
  full-size view; several files give one path per line. Files on a Windows drive
  (`/mnt/f/…`) also offer the Windows path (`F:\…`).

## [0.119.0] – 2027-01-01

The filter bar is one line with menus, tiles show the orientation

### Added

- Tiles show a small sign for portrait, landscape or square before the image's size, in
  the catalog and the folder view (catalog types "KI-Bilder" and "Gemischt").

### Changed

- The filter bar is one line: one search field with a choice of what it searches (name and
  text, content, prompt, names) and the menus "Prompt", "Datei" and "Aufnahme", which open
  over the images instead of pushing them down ("Filter ▾" is gone). Everything set shows
  below as chips, also the searches the field does not show at the moment.

## [0.118.0] – 2027-01-01

The trash can be emptied, by hand or by itself after 30 days

### Added

- Emptying the trash: ⚙ → "🗑 Papierkorb …" shows what lies in the trash folder per day
  and deletes it for good, everything or only what is older than some days. Switched on
  there (off by default), the server deletes day folders older than 30 days (adjustable)
  by itself once a day. The status page shows the size and age of the trash.

## [0.117.1] – 2027-01-01

Upscaled videos keep their last frames

### Fixed

- Upscaled videos keep their last one or two frames: Video2X loses them in videos with
  reordered frames (B-frames, usual in MP4). YAMM now hands it a nearly lossless copy
  without them.

## [0.117.0] – 2027-01-01

Catalogs of generated images upscale small videos and animated GIFs too

### Added

- Catalogs of type "KI-Bilder" upscale small videos and animated GIFs with Video2X too,
  as "Digital Art" does. An upscaled video keeps its prompt.

## [0.116.1] – 2026-12-29

The phrase job shows progress and remaining time for its second step too

### Fixed

- The job "Prompt-Phrasen für die Abdeckung" shows progress and remaining time for its
  second step too, the prompt texts with the variants shown: it seemed to stand still at
  100 %. This step now also pauses between batches while another analysis waits or runs.

## [0.116.0] – 2026-12-28

Prompt phrases are encoded by a job of their own that lets other analyses go first

### Changed

- The phrases of the prompts (prompt coverage) are encoded by a job of their own,
  "Prompt-Phrasen für die Abdeckung", queued by the analysis for the search by content. It
  shows its progress and the remaining time and pauses while another analysis or a
  duplicate scan waits or runs: the first run takes hours in a catalog with many prompts
  and held up both analyses.

### Fixed

- Splitting the prompts of a large catalog into phrases no longer stops the server from
  answering meanwhile.

## [0.115.0] – 2026-12-27

Large files are found by order, filter and sum in the catalog

### Added

- Find large files (`specs/dateigroesse.md`): the catalog sorts by file size ("Größte"),
  filters by it ("Filter ▾" → "Größe", in MB or with a unit) and shows the size of all
  files of the filter above the grid. The size is stored (new column
  `catalog_images.file_size`: run `yamm-initdb`); a job measures the images already there
  when their catalog is opened.

## [0.114.0] – 2026-12-27

Videos from images: shorter times per image and shorter cross-fades

### Changed

- Videos from images: in an image sequence every image may stand from 0.1 s (in tenths of
  a second, before 0.5 s in half seconds) and cross-fade from 0.1 s (before 0.2 s).

### Fixed

- The dialog's fields for seconds keep what is typed, so "0.3" can be entered directly.

## [0.113.0] – 2026-12-26

Photo catalogs show where images were taken: map, place names, set by hand

### Added

- Where images were taken (`specs/gps.md`): positions come from the EXIF GPS data of
  images, RAW files and videos, from XMP sidecars and from Darktable's geotags; the first
  catalog check reads them for images already in the catalog (new columns
  `catalog_images.gps_*`: run `yamm-initdb`).
- Catalogs of type "Fotografie" and "Gemischt" show the position in the lightbox (with the
  nearest place and a link to OpenStreetMap), have a tab "Karte" with the images of the
  filter, and set or remove positions by hand ("Bearbeiten" → "📍 Ort …", undoable).
- Place names offline from GeoNames: `yamm-geonames download` (or "Ortsnamen laden");
  map tiles from `<Gps> TileUrl` (OpenStreetMap by default).
- XMP and JSON exports and the exchange zip carry the position.

## [0.112.0] – 2026-12-24

Videos can be upscaled to 640 on the long side

### Added

- Videos and animated GIFs can be upscaled to 640 on the long side instead of 1280
  ("auf 640" next to "⤢ Auf 1280 hochskalieren"): very small videos lose less detail.
  The result is `<stem>_x<factor>_640.mp4`.

## [0.111.0] – 2026-12-24

Video poster frames skip dim openings and can be chosen by hand

### Added

- A video's poster frame can be chosen by hand: "🖼 Als Vorschaubild" in the lightbox
  takes the frame the player stands at; "Vorschaubild automatisch" gives the choice back.
  The tile, the similar-image and the semantic search follow (new column
  `catalog_images.poster_time`: run `yamm-initdb`).

### Changed

- Videos that open dim (black, a fade-in, a title on black) get a poster frame from
  further in: after the frame a tenth into the video, those at 20 % … 60 % are looked
  at. The first catalog check after the update draws the dim video thumbnails again
  and the analysis reads the new frames.

## [0.110.11] – 2026-12-24

Videos with sound are encoded again

### Fixed

- Upscaled videos with sound are finished again, and converting a video with sound for
  the browser works again: since 0.110.9 both failed at the end with "EOFError: End of
  file: 'avcodec_send_packet()'". PyAV 19.1 numbers the closing packet of every stream 0,
  so the sound's one went to the finished video decoder.

## [0.110.10] – 2026-12-24

Video upscaling rides out an agent that stalls

### Fixed

- Upscaling a video no longer fails when the agent does not answer one look at the job:
  YAMM asks again and gives up only after 5 minutes without an answer. Docker Desktop's
  way to the Windows host stalls now and then for up to a minute, which ended long
  Video2X runs after 10–15 minutes with "not reachable: timed out".

## [0.110.9] – 2026-12-24

Dependencies brought up to date

### Changed

- Dependencies brought up to date: FastAPI 0.168, transformers 5.27.1, PyAV 19.1 and
  Vite 8.4.3. Video writing sets size, pixel format and encoder options on the codec
  context (`stream.cctx`), as PyAV 19.1 deprecates the stream's passthroughs.

## [0.110.8] – 2026-12-20

Duplicates tab takes over the catalog's choice

### Fixed

- The "Duplikate" tab takes over the folder, series, album or artist/work chosen in the
  catalog instead of keeping "Alle Bilder" (the rest of the catalog filter stays out); a
  choice made in the tab stays while that catalog choice is unchanged. The chosen series
  and album are named in the scope.

## [0.110.7] – 2026-12-20

Renaming names files of numbers only after their folder

### Changed

- Renaming gives files named by numbers only (pages and frames `001`, ids, the numbers left
  of a name in another script) the folder's name with a counter in their old order
  (`issue_1_the_beginning-001.jpg`); before they kept the bare numbers. Dates stay names.

## [0.110.6] – 2026-12-20

Renaming drops UUIDs, short-hash names and hex codes at the end

### Changed

- Renaming drops UUIDs (also cut off) with the DeviantArt id before them
  (`dach9zl-e88b7411-…-pigmillion` → `pigmillion`), leaves names of nothing but a short
  hash and numbers empty (`bf7e433_6`) and drops a six-digit hex code at the end of real
  words (`zoey_96a4a0` → `zoey`); `hq` is a filler word.

## [0.110.5] – 2026-12-20

Renaming drops shortened hashes and the number after a hash

### Fixed

- Renaming drops shortened hashes as a whole (hex only, from 14 characters) and the
  number after a hash: `a604c812…bd19d_0504` or a 38-character hash no longer leave
  `a604` or `e5702e` as a name, `…0882_493` no longer `f4434_493`.

## [0.110.4] – 2026-12-20

Catalog maintenance in named steps

### Changed

- The catalog maintenance runs in named steps (read the files, check them, count, store,
  clean up) instead of one long function (no change in behaviour).

## [0.110.3] – 2026-12-20

Shared number formatting, one captioner model loader, cover dialog on demand

### Changed

- Numbers are formatted by shared helpers of `@yamm/ui` (`formatCount`, `plural`,
  `formatMegabytes`) instead of a copy in each component; the captioner loads its model
  through one loader; the artists' cover dialog is loaded when opened (no change in
  behaviour).

## [0.110.2] – 2026-12-20

Captioner router split by topic

### Changed

- The captioner's endpoints are split by topic like those of the search and the prompts
  (no change in behaviour).

## [0.110.1] – 2026-12-20

Code cleanup: one dialog state, shared folder menus, browser tests and routers split by topic; fixes

### Fixed

- The grid no longer takes keys while the dialogs for converting PSDs, repairing or
  renaming files are open.
- An Escape pressed right as the lightbox shows closes the lightbox, not the dialog
  that opened it (the video of "Video aus Bildern").
- Upscaled images keep the vectors of their original also when the upscaling took long:
  the vectors were dated to the start of the job's transaction, before the new file, and
  the next analysis encoded the image again.

### Changed

- Folder menus share their entries and actions; the hint of "Ordner als Serie" reads the
  same everywhere.

## [0.110.0] – 2026-12-20

Artists overview: back from the catalog, folder, letter bar; folder menu in the catalog tree

### Added

- Right click on a folder of the catalog's folder tree: its menu (show only it, open in
  the folder view, new folder, rename, move, folder as series, variants, remove from the
  catalog, delete).

### Changed

- Artists and works opened from their overview: closing the last one in the filter leads
  back to the overview, where it was left; the catalog's folder tree opens and marks the
  artist's folder.
- The letter bar of the artists and works overview stands in the (so far empty) left
  sidebar, with the count per letter.

## [0.109.0] – 2026-12-20

Upscaling carries the vectors of the original instead of re-analysing

### Changed

- An upscaled image, video or GIF takes over the vectors of its original (similar-image
  and semantic search) instead of being analysed again; the analysis only runs when the
  original had none yet.

## [0.108.1] – 2026-12-20

Extension filter offers .gif

### Changed

- The extension filter of the filter bar offers `.gif`.

## [0.108.0] – 2026-12-19

Animated GIFs upscaled with Video2X into animated WebP (frame times, transparency, loop kept)

### Added

- Animated GIFs in "Digital Art" catalogs are upscaled with Video2X like videos (select
  only GIFs and videos: "⤢ Auf 1280 hochskalieren"): the frames go to Video2X as a
  lossless video, the result is an animated WebP `<stem>_x<n>.webp` with the GIF's frame
  times, transparency and loop count (`shared/animation.py`); ×4 stays the limit for
  small GIFs.

### Fixed

- The image upscaler refuses animated GIFs instead of turning them into a still PNG of
  their first frame.

## [0.107.1] – 2026-12-19

Captioner: every model call logs time, cores and kernel share; slow calls as a warning

### Changed

- Every call of the captioner's model (captions, tag proposals, topic names, prompt
  conversion) logs its time, tokens, busy cores and kernel share; a call where the CPU
  barely gets on (over 30 s with a quarter of the CPU time in the kernel or fewer than
  half of torch's threads busy) is logged as a warning.

## [0.107.0] – 2026-12-19

Prompt conversion: flawed answers are drawn once more and marked

### Changed

- A converted prompt with flaws (SDXL: no commas, sentences instead of keywords, more
  than 75 words; any target: less than half of the original's content words) is drawn
  once more with an instruction naming them. Answers without flaws win; flaws that remain
  are named in the notes and shown as a mark ("Mängel: …"), `details` holds `flaws` and
  `retried`.

## [0.106.0] – 2026-12-19

Prompt conversion for SDXL: keyword prompts tidied, CLIP tokens, candidates judged by SigLIP

### Changed

- Prompt conversion (`specs/prompt-konvertierung.md`, step 1): a prompt that is keywords
  already is only tidied for SDXL, without the model, and keeps its weights, LoRA tags,
  `BREAK` and variant groups; prompts in sentences keep their weights (where the phrase
  survives) and LoRA tags for SDXL. Variant groups `{a|b}` and wildcards `__name__` stay
  in every target, Midjourney parameters of the original become ratio, negative prompt
  and seed (others are named in the notes), and the SDXL negative prompt keeps its
  weights.
- SDXL conversions count their CLIP tokens (tokenizer of CLIP ViT-L/14, a few MB,
  loaded on the first SDXL conversion; estimated without it), set `BREAK` after the first
  75 tokens of a longer prompt and propose an SDXL size and generator values (CFG 6,
  30 steps, `DPM++ 2M Karras` unless the original was made for SDXL). Stored in the new
  column `prompt_suggestions.details` (migration `f6b8d0e2a457`) and returned by
  `/api/prompts/suggestions`.
- Prompt conversion with the model can write several candidates
  (`<Captions> ConvertCandidates`, default 1; further ones are drawn): the one kept keeps
  at least half of the original's content words and fits the image best by its SigLIP
  vector. Content words the proposal lost are named in its notes ("Fehlt: …"); `details`
  holds candidates, similarity and the share kept. `<Captions> ConvertWithImage On` also
  shows the model the image (off by default: no better texts at twice the time).
- The SDXL instruction asks for comma-separated keywords of at most 60 words (the model
  often left out only articles, without commas, and did not shorten long prompts).
- The proposal shows its CLIP tokens (orange over 75, red over 150), the proposed SDXL
  size and values (with a button copying them as an Automatic1111 parameter line), a mark
  "ohne Modell" for keyword prompts only tidied, and the content words it lost.
- Prompt conversion drops passages the original repeats (copied twice, or the beginning
  started again at the end; runs of 6 words or more, and 3 or more right after themselves),
  keeping their first place; the notes say how many words went.
- `<Captions> ConvertExamples` (off by default) shows the model up to that many
  well-rated keyword prompts of the catalog (at most 75 tokens, nearest by SigLIP) as
  style examples for SDXL.

## [0.105.0] – 2026-12-18

Prompt coverage completed

### Added

- Prompt fit with variants: an image whose prompt has variant groups `{a|b}` is compared
  with the alternatives it shows instead of the whole template (groups without a clear
  choice left out). The analysis of the search by content encodes these texts
  (`prompt_variant_embeddings`, migration `e5a7c9d1f346`; run "Fehlende analysieren" or
  `yamm-analyse --clip` once after the update).
- Prompt coverage knows more notations: Dynamic Prompts weights (`{0.7::a|b}`) and counts
  (`{2$$a|b|c}`: no single choice, each alternative a phrase), A1111 alternation `[a|b]`
  and prompt editing `[a:b:0.4]` (both parts phrases), wildcards `__name__` (grey, not
  judged), and German prompts (motif and filler words, `Meisterwerk` and other quality
  words).

## [0.104.0] – 2026-12-18

Prompt families

### Added

- Prompt families (`specs/prompt-familien.md`): "Liste | Familien" in the Prompts tab
  groups prompt texts that differ in a few places; each family shows a reference and
  what every other text changes (`18 → late 20s`, `+ slavic`), with images, mean stars
  and rejected ones, and opens all its images in the catalog.

## [0.103.0] – 2026-12-18

Prompt coverage in the evaluation

### Added

- Section "Abdeckung" in the prompt evaluation: the phrases without a visible effect
  (images whose prompt has them do not show them more than others, often filler and
  quality words) and those of the clearest effect, and the alternatives of all variant
  groups `{a|b}` with their images, mean stars, good and rejected ones.

## [0.102.0] – 2026-12-18

Variants on the prompt card

### Added

- "Varianten ▾" on the card of a prompt with variant groups `{a|b}` (Prompts tab): per
  group how many images show each alternative, with their mean stars and rejected ones
  (a click shows them in the catalog), and each image with the alternatives it shows.

## [0.101.0] – 2026-12-18

Prompt coverage in the lightbox

### Added

- Prompt coverage (`specs/prompt-abdeckung.md`): "🔍 Abdeckung" in the lightbox colours
  an image's prompt by what the image shows of it: clearly seen phrases, phrases weaker
  than in the other images of the prompt, the alternative of each variant group `{a|b}`
  the image shows; camera and quality words grey. The analysis of the search by content
  encodes the prompt phrases (new table `prompt_phrase_embeddings`, migration).

## [0.100.2] – 2026-12-18

Prompt fit ignores images alone with their prompt

### Changed

- Prompt fit no longer lists an image that is alone with its prompt text: without
  images of the same prompt to compare with, a long prompt alone scored low by itself.

## [0.100.1] – 2026-12-18

Zip export of the current filter from the ⚙ menu

### Added

- "📦 Als Zip mit Dateien …" in the ⚙ menu of the catalog view packs all images of the
  current filter into an exchange zip (`specs/austausch.md`).

## [0.100.0] – 2026-12-18

Exchange images with another installation as a zip

### Added

- Exchange images with another YAMM installation (`specs/austausch.md`): "📦 Als Zip mit
  Dateien …" in the selection's "Dateien ▾" packs the images with their XMP sidecars,
  prompt JSON, RAW+JPEG companions (optionally the originals of upscaled images) and
  their catalog data into a zip; "📦 Zip importieren …" in the folder view uploads it,
  unpacks it without overwriting anything (taken names get `-001`) and takes the images
  into the catalog with their tags, ratings, labels and texts. Catalog jobs `zip-export`
  and `zip-import`, API `/api/exchange`, command `yamm-exchange export|import`.
- The JSON export names where the capture time came from (`taken_source`).

## [0.99.0] – 2026-12-17

Prompt evaluation: generator filter and statistics, phrases against ratings, prompt fit

### Added

- Generator filter: the group "🎛 Generator" of the catalog filter narrows to the model,
  sampler, steps and CFG scale of the images' prompts.
- "📊 Auswertung" in the Prompts tab: images, mean rating, good and rejected shares per
  model, sampler, steps and CFG; prompt phrases occurring clearly more often with good or
  with rejected images; images that fit their prompt clearly worse than the other images
  of the same prompt (SigLIP, needs the search by content). Every entry opens its images
  in the catalog (`specs/prompt-auswertung.md`).
- The analysis of the search by content also encodes the prompt texts (new table
  `prompt_clip_embeddings`, migration).

## [0.98.0] – 2026-12-17

Tag suggestions from file names, bash completion

### Added

- Bash completion for the `yamm-*` commands (also after `uv run`) and the shortcut `yamm`
  for the usual Docker commands (`up`, `logs`, `update`, `exec yamm-…`, `psql`, …):
  `scripts/yamm-completion.bash`, see README "Shell completion".
- Tag suggestions from file names in catalogs of type "Digital Art" and "Gemischt": a tag
  whose name or synonym is written in the file name (`tifa_lockhart_beach_01.jpg`) is
  suggested (marked #), also for images not analysed for the search by content.

## [0.97.0] – 2026-12-17

Context menus in the folder view, sort buttons in the filter bar

### Added

- Context menus in the folder view: a right click on a folder of the tree opens it with
  its actions (new folder, rename, move, import, folder as series, remove from the catalog,
  delete), as does a right click on the free space of the view; a right click on images
  offers open, move and the selection (`specs/kontextmenue.md`).

### Changed

- The sort order of the catalog sits in the filter bar as a row of buttons ("Neueste |
  Älteste | ★ Beste | Name"); the select above the grid is gone.

### Fixed

- After "Videos hochskalieren …" from the context menu, every new selection opened the
  selection bar's "Dateien" menu by itself.

## [0.96.0] – 2026-12-17

Context menu in the catalog

### Added

- Context menu in the catalog: a right click on an image opens "Ordnen" (album, series,
  "Zur Serie hinzufügen", variants, RAW pair), upscaling and "Aus Katalog entfernen" for
  the selection; an image outside the selection is selected alone first, Shift+right click
  keeps the browser's menu (`specs/kontextmenue.md`).

## [0.95.0] – 2026-12-17

Tab Figuren: works and characters

### Added

- Tab "Figuren" in catalogs with names: the works (approved series names) as cards like
  the artists (cover, figures, search, letter bar, sorting also by number of characters,
  pinning, cover choice); "n Figuren ›" opens the characters of a work with a breadcrumb
  back (Esc, Alt+←), the search finds a work by its characters too, characters without a
  work stand apart (`specs/serien-figuren.md`).
- The filter bar's name field ("Artist, Werk, Figur …") proposes works and characters too
  (a character with its work). They go into the new filter field `works`: any of them,
  sub-tags included, ANDed with the artists and the rest ("Tifa by Ann"). Teal chips.

### Changed

- Covers and pinning (`catalog_artists`) hold for every card: artists, works and
  characters.

## [0.94.0] – 2026-12-17

Artist field in the filter bar

### Added

- Artist field in the filter bar of catalogs with names ("Digital Art", "Gemischt"):
  proposals while typing (names first, then names containing the text, then spellings;
  cover, number of images), Enter or a click takes one over, Backspace in the empty field
  takes the last one out. The artists are a filter field of their own (`artists`): any of
  them (sub-tags included), ANDed with the tags and the rest, so "Ann or Bob, on the beach"
  works. Violet chips; saved filters and exports carry the field; unknown artists of a
  saved filter are skipped (`specs/artist-filter.md`).

### Changed

- The tab "Artists" opens the catalog through the artist field instead of tags with ODER,
  so tags can be added with UND.

## [0.93.0] – 2026-12-17

Letter groups in the folder and tag trees

### Added

- Letter groups in the folder and tag trees: a level with 40 or more children shows closed
  groups A–Z ("#" first, a leading "the" and accents left out); a group of more than 60
  entries is split into blocks named like a dictionary ("Co – Cz", "S01_0 – S01_4"). While
  the quick filter is used the matches stand flat (all groups open from 40 matches). A
  chosen tag or folder opens its group; a closed group with chosen entries shows a dot
  (`specs/baum-gruppen.md`).

### Changed

- The tag tree remembers per catalog which tags are closed and which groups are open.

## [0.92.0] – 2026-12-16

Artist overview for Digital Art catalogs

### Added

- Tab "Artists" in catalogs of type "Digital Art" and "Gemischt": every tag right below
  `artist` as a card with cover, number of images, share of rated images and mean rating;
  search over names and spellings (spaces and signs left out), letter bar A–Z, sorting by
  name, images, last import or rating, "nur mit unbewerteten Bildern / ohne gewähltes
  Titelbild". A click opens the catalog filtered by the artist (sub-tags included),
  Strg+Klick marks several to open them together (ODER) or pin them. Pinned artists stand
  on top. The cover is the best rated image unless one is chosen on the card or with
  "★ Titelbild: <Artist>" in the selection bar; a rejected image is never a cover
  (`/api/artists`, table `catalog_artists`, `specs/artists.md`).

## [0.91.0] – 2026-12-16

Repair truncated JPEG and PNG files

### Added

- Truncated JPEG and PNG files can be repaired (selection → Dateien → "✚ Reparieren"):
  the readable part is written as a complete file under the same name, either cropped to
  what the file holds or with the grey part kept; the old file goes into the trash, tags,
  texts and sidecars stay and the notes record the repair (`POST /api/files/repair`).

### Changed

- Thumbnail and file addresses carry the file size besides the name, so a browser loads
  a rewritten file anew.

## [0.90.1] – 2026-12-16

Filter bar starts with prompt, file type and rejected

### Changed

- The expanded filter bar starts with the prompt search, the file type and the rejected
  images; file extension, prompt presence, missing, damaged, variants, date and shot
  details follow.

## [0.90.0] – 2026-12-16

Selection bar actions in three menus

### Added

- YAMM is licensed under the Apache License 2.0 (`LICENSE`, `license` in
  `pyproject.toml`, OCI label of the image).

### Changed

- The repository and the image `ghcr.io/mididevelop/yamm` are public: cloning needs no
  SSH key and pulling the image no `docker login`; README, Debian guide and the `.env`
  template no longer ask for them.
- The selection bar groups its actions in three menus instead of the row behind
  "⋯ Mehr": **Bearbeiten** (tag suggestions, fields, describing, file names, copy and
  paste of metadata), **Ordnen** (album, series, variants, RAW+JPEG pair) and **Dateien**
  (upscaling, restoring originals, PSD → JPEG, GIF join, video, export, removing from the
  catalog). Compare, similar, ▶ slideshow and delete stay in the first row; the controls
  of an opened series or album (order, cover, split, whole stacks) get a row of their own.

## [0.89.0] – 2026-12-15

Clearer layout of the thumbnail viewer

### Changed

- Clearer layout of the thumbnail viewer: the tabs stand in one row in the header (also
  with the sidebar hidden); the line above the grid holds the image count ("N Bilder von
  M", the catalog's number), the tile size, "Serien gestapelt" and the sort order; "⧉
  Duplikate prüfen" and "▤ Serien erkennen" for the current filter and the one-time
  Darktable import moved into the ⚙ menu; the hint on selecting and keys became a ⌨
  button with the list of keys; the number of tags stands over the tag tree.

## [0.88.0] – 2026-12-15

Digital Art catalogs without prompts

### Changed

- Catalogs of type "Digital Art" have no prompts any more (no tab "Prompts", no prompt
  filters, prompt sidecars are not read): digital art is not generated. The filter for
  converted prompts follows the image model ("KI-Bilder" and "Gemischt" only). The
  catalog dialog describes the types accordingly.

## [0.87.0] – 2026-12-15

Image model hidden in Digital Art and photo catalogs

### Changed

- The image model (captioner) is hidden in catalogs of type "Digital Art" and "Fotografie":
  no "Beschreiben (KI)", no model tag proposals among the tag suggestions, no topic names
  and no prompt conversion (new catalog feature `captioner`, only "KI-Bilder" and
  "Gemischt"). Too weak there to describe an image without a prompt. New jobs are refused
  (403), `GET /api/captions/status` reports `offered`; stored proposals stay in the
  database.

## [0.86.0] – 2026-12-15

Small videos of Digital Art catalogs upscaled with Video2X

### Added

- Upscaling videos with Video2X in catalogs of type "Digital Art" (`specs/videoskalierung.md`):
  selected videos get 1280 pixels on the long side; the AI factor (2 or 4) is the smallest
  that reaches it, a larger result is scaled down to exactly 1280 with the aspect ratio kept
  (640 × 360 → ×2, 500 × 281 → ×4 → 1280 × 720). The result `<stem>_x<n>.mp4` lies next to
  the original and plays in every browser; the catalog video points to it and the original
  can be restored, as with images. Runs on the upscale agent (new `POST /videos` tasks,
  `<Upscaler> Video2xBinary`) or locally, on the queue "Hochskalieren", with progress and
  cancelling. Other catalog types ("Gemischt" too) do not offer it. Update the upscale agent
  (`git pull` in its Windows folder, restart the task "YAMM Upscale-Agent") and set
  `Video2xBinary` in its `config\upscale-agent.json`.

### Changed

- The documentation treats the upscale agent running natively on Windows as the usual
  setup (WSL as the alternative) and describes how to update it.

## [0.85.2] – 2026-12-15

Catalog videos play in the browser first

### Changed

- The catalog lightbox plays every video in the browser first, like the folder view; the
  offer to convert shows only when the browser fails (mkv with H.264, HEVC, AC3 sound and
  the like often play in current Chrome/Edge or Firefox). The import's verdict
  (`video_playback`) stays as a hint on the tile and in the info panel ("nicht überall").
  A video whose sound plays but whose picture cannot be decoded counts as failed, in the
  lightbox and in the slideshow.

## [0.85.1] – 2026-12-15

Renaming fine-tuned

### Changed

- Renaming files: a part that repeats or goes on from an earlier one is left out
  (`bioshock bioshock_infinite elizabeth` → `bioshock_elizabeth`, a word written twice in a
  row in names with `_` only); post ids may have 4 digits (not a year) and a small counter
  after them (`-55595-1`, `_0001`); `so` is a filler word at the end; the folder's artist is
  also found misspelt by one letter (`kmspaint` under `1KMSpaint`).

### Fixed

- "Video aus Bildern": Escape that closes the finished video no longer closes the dialog
  behind it too.

## [0.85.0] – 2026-12-15

Renaming files to one scheme

### Added

- Renaming files to one scheme (`specs/umbenennen.md`): "Aa Dateinamen vereinheitlichen …"
  in the folder view (and for a selection in the catalog) shows old → new names first:
  lower case, `_` between words, without hashes, post ids, the folder's artist and filler
  words at the end; names left empty come from the image's series and persons. Equal names
  in a folder get `-001`, `-002` … in their old order. Sidecars and format variants follow,
  the catalog keeps every tag and rating. Old names stay searchable and are shown in the
  image info; ⚙ → Verlauf takes a run back. `yamm-rename` does the same in a terminal.

## [0.84.0] – 2026-12-15

Folder level for known series or characters

### Added

- Names: folder level "Serie oder Person" for folders where series and characters lie side
  by side (`artists/<artist>/tifa` next to `artists/<artist>/overwatch`): a folder there
  counts as the known series or character of that name, a character also by the start of
  its name (`tifa` → "tifa lockhart"). It proposes no new names. Rules suggested for
  `artists` use it on the two levels below the artist.

## [0.83.1] – 2026-12-15

Videos to convert found for older imports

### Fixed

- The filter "Videos zum Umwandeln" stayed empty for videos imported before 0.67.0 until the
  catalog was checked by hand. A short job now looks at them when the catalog is opened.

## [0.83.0] – 2026-12-14

Names with glued hashes, suggested series rules

### Added

- Names: rules for folders that hold series (`…/anime/A-E/<series>/<character>`) are
  suggested, recognised by the series among the tags, also when there are other rules.
- Names: "Vergessen" drops proposed and ignored names, e.g. after a wrong folder rule; the
  next search proposes what it still finds (`POST /api/names/forget`).

### Fixed

- Names with a number or hash glued to them (`harley_quinn_yagskie6f42387d….gif`,
  `rachel_amber457408.png`) are recognised.
- An ignored name no longer keeps an approved one written the same from counting.

## [0.82.0] – 2026-12-14

Tags from file and folder names

### Added

- Catalog type "Digital Art" (`digital_art`): like "KI-Bilder", plus tags from file and
  folder names (feature `name_tags`, also in "Gemischt"). The new tab "Namen" proposes
  artists, series and characters from the folders (rules say which level is which) and from
  the existing tags. Approved names give their tags to all images, also after every import;
  ignored and taken back ones do not, and a tag removed by hand is not given again.
  Migration: tables `catalog_name_rules`, `catalog_names`, `catalog_name_tags`, tag source
  `name`. API: `/api/names…`; images list such tags in `name_tags`. See `specs/namen.md`.

## [0.81.0] – 2026-12-14

Suggested names for topics

### Added

- Topics: "✨ Namen vorschlagen" lets the image model suggest names for numbered topics
  (`Thema N`) from typical images; SigLIP puts the title first that sets the topic apart.
  Names are taken over by a click, one by one or all at once. Runs in the background.
  New column `image_clusters.suggestions` (migration). API: `POST /api/captions/topics`,
  `POST /api/search/clusters/adopt-suggestions`,
  `DELETE /api/search/clusters/{id}/suggestions`.

## [0.80.0] – 2026-12-14

Filter for variants, topics from chosen images

### Added

- Filter "nur Varianten" under "Filter ▾": images of a variant group or a variant folder.
  The badge "≠ n" of a tile now opens its group; the ✕ of the chip brings the filter back.
  API: `variants` and `variant_group` (`variant_group_id` in a body) of the image lists.
- Topics: "Grundlage" chooses the images that are grouped (all, only untagged ones, from a
  number of stars on, the current catalog filter). API: `filter` of
  `POST /api/search/clusters`.

### Changed

- Rejected images no longer take part in the topics, unless the catalog filter chosen as
  the basis shows them.
- Too few images for topics are refused and the old topics stay; a small number of images
  is no longer split into more topics than it can fill.

## [0.79.0] – 2026-12-14

Tags without images on the status page

### Added

- The status page (new line "Tags") and `yamm-catalog-audit` name the tags that no image
  has, neither directly nor by a sub-tag. Only a hint: nothing is deleted.

### Fixed

- `yamm-catalog-audit` no longer hides its hints (RAW and JPEG as two entries) when it
  found nothing else.

## [0.78.0] – 2026-12-14

Albums: collections with an order made by hand

### Added

- Albums (`specs/alben.md`): collections with an order made by hand. "▦ Zu Album …" in the
  selection bar appends the selected images to an album or makes a new one; an opened album
  is reordered by dragging or with buttons, or sorted as a whole. An image can be in several
  albums; its files and metadata are not touched. Slideshow, video and the address
  `#slideshow?collection=<id>` play an album in its order, never mixed unless asked for.
  Taking back a removal from the catalog returns an image to its place. New table
  `catalog_collection_images` and column `catalog_collections.kind` (migration).
  API: `POST /api/catalog/collections` with `image_ids`, `…/{id}/images`,
  `…/{id}/images/remove`, `…/{id}/move`, `…/{id}/sort`; the image lists take
  `collection` (`collection_id` in a body) and the order `album`.

### Changed

- Reordering a series or album that is only partly loaded no longer jumps back to its start.

### Fixed

- After making a video of a slideshow started in the lightbox, the lightbox came back only
  for a moment. It stays open now; changed data (also after an import) reloads the grid
  once the lightbox is closed.

## [0.77.1] – 2026-12-14

Faster catalog pages on slow drives

### Changed

- The pages of the catalog view load faster when the images lie on a slow drive (a Windows
  drive in WSL, a network share): the server asks for the file sizes of a page's images
  in parallel instead of one after the other.

## [0.77.0] – 2026-12-14

Slideshows as videos and slideshow settings per collection

### Added

- Slideshows as videos (`specs/bildvideo.md` 8): the dialog "Video aus Bildern" has a
  second kind "Diashow" next to the image sequence. Every image stands for 1–60 s at 30
  or 25 fps, cut or cross-fading, in a fixed size on a 16:9 screen (1080p by default) and
  fitted whole on black, whole on a blurred background or filling the frame. It starts
  from the controls of a running show ("🎞 Video…", with the show's images, order and
  settings), from a collection (🎞) and from the whole filter (🎞 next to "▶ Diashow").
- A collection can keep slideshow settings of its own (`specs/diashow.md` 8): tick
  "Einstellungen bei dieser Sammlung speichern" in the start dialog (Shift+click on its
  ▶). They apply in every browser, also for the address `#slideshow?collection=<id>`,
  before the browser's settings. New column `catalog_collections.slideshow` (migration).

### Fixed

- A cross-fade of exactly half an image's time with an odd number of frames (e.g. 1.25 s
  of 2.5 s) failed with a server error instead of being rounded into the half.
- A click on ▶ of a slideshow right after the page loaded did nothing while the catalog was
  still being fetched; the buttons are disabled until then.

## [0.76.0] – 2026-12-11

Frontend tests, smaller frontend files and a smaller image

### Added

- Frontend unit tests (`npm test`) for undo (keys of this window's actions, Strg+Z
  passing over actions with nothing to take back, the notice text) and for the keys of
  the grid and the slideshow. The grid's keys (`gridKeyAction` in `keys.ts`) and the
  slideshow's (`slideshow/keys.ts`) are pure functions now; Strg+Z's search moved into
  `undo.ts` (`undoNewestOwn`). No change for users.
- Frontend unit tests for the filter chips (`filterBar/chips.ts`), the notice after editing
  several images (`catalogView/describeEdit.ts`) and the request bodies built from the
  filter (`api/body.ts`).

### Changed

- The largest frontend files are split up, without a change for users: `types.ts` and
  `api.ts` became the folders `types/` and `api/` (one file per area, `index.ts`
  re-exports, imports stay `./types` and `./api`); `CatalogDialog`, `FilterBar` and
  `CatalogView` keep their parts in `catalogDialog/`, `filterBar/` and `catalogView/`;
  `CatalogView` loads its pages with `useCatalogPages` and shows its notice with undo and
  Strg+Z through `useUndoNotice`.
- The Docker image is smaller: 1.72 GB instead of 2.19 GB, about 380 MB instead of 465 MB
  compressed. The build leaves out what a CPU server never runs: torch's C++ test programs
  and test data, its headers, protoc, the test suites of numpy, scipy and the other
  scientific packages, and the symbol tables of torch's libraries (C++ backtraces lose
  function names). Duplicate and content vectors are unchanged (the sums for a
  test image agree to four decimals).

## [0.75.0] – 2026-12-11

Undo for changes to catalog images

### Added

- Undo for changes to catalog images (`specs/rueckgaengig.md`): edits (rating, reject,
  color labels, text fields), tags, pasted metadata and removals from the catalog (images,
  missing files, folders) are recorded per catalog (`catalog_undo`, migration
  `b5d7f9a1c357`), also for a single image. The notice after an action offers
  "↶ Rückgängig", Strg+Z takes back the newest action of this browser window, and
  ⚙ → "↶ Verlauf …" lists the entries of all windows. Taking back restores a field or tag
  only where it still has the value the action gave it, so later changes stay; a removed
  image comes back with its id, tags, prompt link, variant group and SigLIP vector unless
  its file is in the catalog again. Entries are kept 30 days, at most 200; the
  maintenance and `yamm-db prune` drop expired ones. API: `GET /api/catalog/undo`,
  `POST /api/catalog/undo/{id}`, `POST /api/catalog/undo/group/{key}`; the actions take
  an optional `undo_group` query parameter that joins the parts of a large selection.
- Editing several images through the selection bar shows a notice (with "↶ Rückgängig").

## [0.74.0] – 2026-12-11

Python 3.15

### Changed

- YAMM runs on Python 3.15 (`.python-version`, `requires-python >= 3.15`, image
  `python:3.15-slim-bookworm` with 3.15.3, ruff `py315`, basedpyright 3.15); the image
  is about as large as before (2.19 GB). pydantic 2.14.4
  (pydantic-core 2.50.5), PyYAML 6.0.4 and httptools 0.9.0 have wheels for it; every
  extra has (torch 2.15 CPU, PyAV, pypdfium2, rawpy, Pillow). For a checkout (tools,
  tests, the Windows upscale agent): `uv self update` (uv 0.13 or newer knows Python
  3.15.2), then `uv sync` – it creates `.venv` anew.

## [0.73.0] – 2026-12-11

Embeddings in half precision, deeper vector searches

### Changed

- The CNN and SigLIP embeddings are stored in half precision (`halfvec`): tables and HNSW
  indexes take less than half the room (largest test catalog: 1.4 GB → 0.6 GB and
  0.6 GB → 0.26 GB) and are rebuilt faster. Cosine distances change by at most 0.0002; in
  a comparison on two catalogs no duplicate pair changed sides and the indexes' recall
  dropped by at most half a percentage point. The migration converts both columns and
  rebuilds their indexes: on a large catalog the first start takes a minute or two
  (`yamm-restore` migrates older backups the same way).
- Vector searches look deeper into the HNSW index (`hnsw.ef_search` at least 200 instead
  of pgvector's 40, `shared/vector_search.py`): similar images and the duplicate lookup of
  one image find 97.9 % instead of 92.7 % of the true 20 nearest (measured on 108 000
  vectors) at about 4 ms a query; the semantic search, which already went deeper for long
  result lists, uses the same floor.

## [0.72.6] – 2026-12-11

ruff checks ASYNC and PERF

### Changed

- ruff also checks the rule groups `ASYNC` (blocking calls in async functions) and `PERF`
  (performance anti-patterns). Their findings are fixed: the backup folder chooser
  expands `~` in its worker thread, `yamm-export --json FILE` writes the file off the event
  loop, four loops became comprehensions or `extend`. `ASYNC109` (a `timeout` parameter)
  stays off; tests may still touch files and poll jobs inline.

## [0.72.5] – 2026-12-11

Thumbnails revalidated by ETag

### Fixed

- Browsers show a redrawn thumbnail at once (e.g. turned upright by the catalog check, or
  of a file edited in place) instead of their copy of up to 24 hours: thumbnails and
  display copies (catalog and folder view) go out with `Cache-Control: no-cache` and an
  ETag of inode, change time, modification time and size; while it is unchanged the
  server answers `304 Not Modified` (`shared/cached_files.py`).

## [0.72.4] – 2026-12-11

Stricter type checking

### Changed

- Type checking is stricter: basedpyright mode "standard" plus five rules of "strict"
  (missing type arguments, deprecated APIs, comparisons that are always true or false,
  private names, non-exhaustive `match`). Context managers are annotated as `Generator`,
  `AnySelect` (`shared/database.py`) types queries passed between functions, rows of
  `catalog_info` are read with `.mappings()` instead of `Row._mapping`. Where imagededup
  and PyAV return `None` despite their annotations, small helpers say so.

## [0.72.3] – 2026-12-11

Type checking with basedpyright

### Changed

- Type checking: basedpyright (mode "basic", `[tool.basedpyright]` in `pyproject.toml`)
  checks `src/` in pre-commit and in a CI job of its own (`uv sync --all-extras`). The
  168 findings of the first run are fixed in the code; none was a runtime error. Along
  the way: video streams are read as typed `VideoStream`/`AudioStream`, positional
  pydantic `Field` defaults became `default=`, helpers `affected_rows` and `table_of`
  (`shared/database.py`) replace the untyped `rowcount`/`__table__` uses.

## [0.72.2] – 2026-12-11

Refuse changes from other web sites; PostgreSQL only on localhost

### Security

- Requests that change something (not `GET`/`HEAD`/`OPTIONS`) are refused with 403 when
  another web site sends them through the browser (CSRF; checked by `Sec-Fetch-Site`,
  else `Origin` against the host). Before, a page on any site could e.g. trigger
  `POST /api/catalog/images/remove-missing`, even with a password set.
- Docker: PostgreSQL listens on `127.0.0.1` only (was `0.0.0.0`, with the default
  password); `POSTGRES_BIND=0.0.0.0` in `.env` opens it to the network.

## [0.72.1] – 2026-12-09

Restore the catalog filter after the similarity view

### Changed

- "≈ Ähnliche Bilder": closing the similarity view (✕ on its chip) brings back the catalog
  filter it was opened from instead of leaving it reset (the similarity threshold stays).

## [0.72.0] – 2026-12-08

Exclude tags in the catalog filter

### Added

- Catalog filter: tags can be excluded (⊘ in the tag tree, Alt+click on a tile's tag):
  images carrying any excluded tag (or one of its sub-tags, unless "+Unter" is off) are
  left out, alone or together with the wanted tags; shown as red "ohne …" chips. Works in
  the duplicate scan's scope too. API: `exclude` (query) / `exclude_tags` (`FilterIn`);
  unknown excluded tags are ignored.

## [0.71.1] – 2026-12-08

Smooth cross-fades for videos from images

### Changed

- Videos from images cross-fade at 30 fps instead of 24 (24 fps alternates two and three
  refreshes of a 60 Hz screen, so fades juddered), without B-frames (they turned a fade
  into stairs; such videos grow a little), and a fade now starts and ends gently.

## [0.71.0] – 2026-12-08

Flowing order and cross-fades for videos from images

### Added

- Videos from images: flowing order ("fließend") puts similar images next to each other,
  from the vectors of the duplicate analysis or the search by content (up to 3000 images;
  images without a vector come last). API: `order=flow`, `unordered` in the preview.
- Videos from images: cross-fades between images (0.2–2 s, at most half the time of an
  image) with seconds per image; such videos run at 24 fps. API: `transition`,
  `fade_seconds`.

### Changed

- Videos from images allow up to 180 000 frames (was 36 000); the `video` extra needs numpy.

## [0.70.0] – 2026-12-08

Seconds per image for videos from images

### Added

- Videos from images: the pace can also be set as seconds per image (0.5–60 s in half
  seconds), for photo series; such videos run at 2 fps and hold every image for several
  equal frames. API: `seconds_per_image`.

### Changed

- Videos from images start at 4 frames per second instead of 12 (a value the browser
  already remembers stays).

## [0.69.0] – 2026-12-07

Videos from images

### Added

- Videos from images (`specs/bildvideo.md`): "⋯ Mehr" → "🎞 Video erstellen…" in the
  selection bar and a 🎞 on every series card make an MP4 of catalog images, one frame
  each (frames per second, repeat, ping-pong, order by file name, grid or date or by hand
  up to 200 images, size). The dialog previews images, frames and length, follows the
  job (queue "Bildvideos", also in the background) and plays the result. The video lands
  next to the first image (output folder with file protection) as a new catalog video
  with the rating, texts and tags of the first image if wished. Needs the `video` extra;
  API `/api/image-video`.

### Fixed

- Esc in the GIF join dialog closes it again; the grid's keys no longer act while the
  dialog is open (Esc cleared the selection instead).

## [0.68.0] – 2026-12-07

Variant groups on the tiles, local image build

### Added

- Images in a variant group get an amber "≠ n" badge on their tile (n = images in the
  group, the tooltip names the group); marking and unmarking variants updates the tiles
  right away. Catalog images carry the new field `variant_group`. Images that are
  variants only through a variant folder get no badge (the folder view shows those).
- `scripts/release.py --build` builds the YAMM image on this computer after tagging
  (`docker compose --profile app build yamm` with the new version), `--up` also restarts
  the container: a release without waiting for GitHub Actions.

## [0.67.0] – 2026-12-07

Browser playback of videos decided at import

### Added

- The import decides whether a browser can play a video as it is or needs a conversion
  (repack or encode; new `catalog_images.video_playback`). Such videos get an amber "⟳"
  badge on their tile, a "Browser" line in the info panel and a new media filter "Videos
  zum Umwandeln"; the import result counts them. The lightbox offers the conversion right
  away instead of after a failed attempt (with "Trotzdem im Browser abspielen"). Videos
  imported earlier are decided by the next catalog check. Migration `video_playback`:
  run `yamm-initdb`.

### Fixed

- The result of a catalog check now shows the RAW files that lost their JPEG and the
  lenses named from the files (the counters were not passed on).

## [0.66.0] – 2026-12-06

Variants in the duplicate scan

### Added

- Variants in the duplicate scan (`specs/varianten.md`): images that look alike on
  purpose are marked as variants of each other, and the scan by content no longer reports
  them as duplicates of each other; a real copy elsewhere is still found. A **variant
  folder** covers all images in it and below (new `catalog_info.variant_dirs`, set in the
  folder view and the catalog's "📁 Ordner ▾" menu, listed in the catalog dialog, moved
  along with relocated folders and dropped with deleted ones); a **variant group** joins
  single images ("≠ Keine Duplikate" on a result group, "≠ Markierte sind Varianten", and
  "≠ Varianten" / "≠ aufheben" in the catalog's selection bar; new table
  `catalog_variants`). The scan result counts the pairs left out. Migration `variants`:
  run `yamm-initdb`.

## [0.65.2] – 2026-12-06

More robust tests

### Changed

- Tests: a test whose background jobs never end fails after two minutes and names the
  jobs still active with where they wait (`JobRunner.wait_idle` takes a timeout), instead
  of holding the CI run until it is cancelled.
- Tests: the browser tests try the reset of the catalog again when PostgreSQL aborts it
  in a deadlock with a late request of the previous test.

## [0.65.1] – 2026-12-06

Rejected images in the similar-image view

### Fixed

- The similar-image view ("≈ Ähnliche") follows the filter for rejected images: hidden
  by default, shown or shown alone as chosen in the dropdown (it used to show them always).

## [0.65.0] – 2026-12-06

Camera RAW files and RAW+JPEG pairs

### Added

- Camera RAW files in the catalog (`specs/raw.md`): CR2/CR3/CRW, NEF/NRW, ARW/SRF/SR2,
  RAF, ORF, RW2/RWL, PEF, SRW, DNG, 3FR/FFF/IIQ, read with the new extra `raw` (`rawpy`
  with LibRaw bundled, `exifread`; in the Docker image). YAMM never develops RAW files
  for editing and never writes into them. The thumbnail is the camera's embedded preview,
  turned upright and decoded at a reduced scale where it is big; a preview that is
  missing, too small or a crop of the picture (Sony's 16:9 previews of 3:2 pictures) is
  developed at half size instead. The lightbox gets a WebP display copy; camera, lens,
  exposure and date come from the RAW file.
- RAW files are media in catalogs whose type has `raw` (photography and mixed): the
  folder import, the folder watch and the folder view take them; otherwise the folder
  import counts them as `skipped_raw` and the Darktable import leaves new RAW images out.
  `/api/catalog/stats` and the status page report whether RAW files can be read.
- RAW+JPEG pairs: a RAW file and the JPEG of the same name in one folder are one catalog
  entry; the RAW file leads, the JPEG is its companion (new column
  `catalog_images.companion_path`, migration `raw_companion`; run `yamm-initdb`). The
  JPEG is shown in tiles and the lightbox, size, date and EXIF come from the RAW file,
  the tags of both sidecars are joined. A JPEG imported before its RAW file becomes the
  pair (rating, tags and texts stay), a RAW entry gets a JPEG that turns up later.
  Darktable groups of a RAW file and its JPEG become pairs (`pair_conflicts` names a
  different JPEG rating).
- The companion goes along with every file operation: moving (folder view,
  `yamm-relocate --move`), relocating folders, deleting into the trash (with the
  sidecars of both), removing (the JPEG stays out of the folder watch) and splitting
  folders. Upscaling a RAW entry is refused. The catalog check forgets a vanished JPEG,
  `yamm-catalog-audit` names RAW and JPEG files that are two entries (`unpaired`, a hint).
- UI: tiles carry a badge RAW or RAW+JPG; the lightbox switches a pair between "JPEG" and
  "RAW-Vorschau" (`/file?display=true&raw=true`, generic lightbox views); the info panel
  names both files with their sizes; the filter "Art der Dateien" has "nur RAW"
  (`media=raw`) in catalogs with `raw`. "⇹ Begleitbild lösen" (info panel,
  `POST /api/catalog/images/detach-companion`) makes the JPEG an entry of its own,
  "⇄ Zu Paar verbinden" (selection bar, `POST /api/catalog/images/join-pair`) joins a RAW
  entry with the JPEG entry of the same name; neither touches a file.
- Lenses without `LensModel` (manual lenses) are named after EXIF `LensSpecification`
  (`105mm F1.4`), for JPEGs too; the first catalog check after the update fills in the
  missing lenses of images imported before (once per catalog, `lenses_named`).
- `tests/shared/test_raw_samples.py` checks real RAW files from `var/raw-samples/` (not
  in git): EXIF, preview, time and memory, pair and sidecar, and that the XMP export keeps
  Darktable's history.

## [0.64.1] – 2026-12-06

Slideshow in the order of the views

### Fixed

- The slideshow plays the images in the order the views show them: the filter in its
  sort order (newest first, oldest first, best rating, folder and name), a series and a
  series' stack in series order, the selection in the order of the grid with a selected
  stack's images where the stack is. `GET`/`POST /api/catalog/images/ids` take `order`
  (as `/images`; without it the ids stay sorted by id), `POST /api/catalog/series/stacks`
  takes `in_place`. Keys pressed while a show starts no longer reach the grid.

## [0.64.0] – 2026-12-05

Slideshow of catalog images

### Added

- Slideshow of catalog images (`specs/diashow.md`), full screen and advancing by itself:
  "▶ Diashow" in the catalog toolbar plays every image of the filter (not only the
  loaded tiles), the one under "⋯ Mehr" in the selection bar only the selection; `S` in
  the lightbox plays the same images from the shown one on; collections and the cards of
  the "Serien" tab have a ▶ of their own; `#slideshow?collection=<id>` (optionally
  `&shuffle=1&seconds=8`) starts a collection's show when the page loads, e.g. on a
  second screen or a TV. Rejected images, PDFs and missing files never run.
- The show fetches its images in blocks while it runs, decodes the next two in advance
  and skips one that does not load within 10 s; cut or cross-fade, whole image or
  filling the screen, in the filter's order or mixed, endless or stopping at the end.
  The keys rate the shown image (`0`–`5`, `R`, `F1`–`F5`; a rejected image leaves the
  show at once, the tiles show the changes afterwards); Space pauses, ← → page, `+`/`−`
  change the display time (2–60 s), `I` switches the overlay (position and stars, or
  with title, description, date and folder), `M` mixes, `F` full screen, Esc ends.
  Controls appear when the mouse moves; swiping pages on touch screens. Videos play to
  their end or at most a set time, muted by default, or are skipped. The screen stays
  on while the show runs.
- Shift+click on a ▶ (or Shift+S) opens the settings first; they are kept per catalog in
  the browser (`localStorage`), not in the database.
- Frontend unit tests with `node --test` (`npm test`, also in CI) for the slideshow's
  playlist, clock, settings and address.

## [0.63.0] – 2026-11-27

Remove a folder from the catalog, sub-folders included

### Added

- "⊖ Ordner aus Katalog entfernen …" (folder menu of the catalog page, and in the folder
  view) removes every catalog image below a folder, sub-folders included, from the
  catalog and stops watching it; the files stay (`POST /api/catalog/folder/remove`,
  with a `/preview` that counts the images and watched folders).

## [0.62.0] – 2026-11-27

Catalog types (KI-Bilder, Fotografie, Gemischt) and filters by shot settings

### Added

- Catalog type (`specs/katalogtyp.md`, step 1): every catalog has a type, "KI-Bilder"
  (`generative`), "Fotografie" (`photo`) or "Gemischt" (`mixed`), stored in
  `catalog_info.kind` (migration `catalog_kind`; existing catalogs become `mixed`).
  `yamm-catalog create|set --kind` sets it, `yamm-catalog list` shows it, `/api/catalogs`
  returns `kind` and the catalog's `features` and accepts `kind`.
- The catalog type hides and refuses what it does not offer, without deleting anything
  (step 2): without prompts ("Fotografie") the folder import and the folder watch read no
  sidecars, "Prompts einlesen", converting prompts and marking favorites answer 403, the
  captioner gets no prompt hint, `yamm-prompts-import` stops (`--force` reads anyway),
  and the UI shows no "Prompts" tab, no prompt filters and no prompt panel; chips of a
  saved prompt filter stay so they can be removed. Folder splitting and the hotfolder
  work only in types that offer them (a `hotfolder` is imported like any folder there),
  GIF joining likewise. The camera and lens filters are offered in "Fotografie" and
  "Gemischt". Reading prompts and filtering by them stays allowed in every type.
- The catalog dialog chooses the type (step 3): three buttons "KI-Bilder", "Fotografie",
  "Gemischt" with a line on what each shows and hides, also when creating a catalog
  (preset "Gemischt"). Switching to "Fotografie" asks once how many prompts stay stored
  but hidden (`GET /api/catalogs/{database}/prompts`). Without folder splitting in the
  type its options are hidden; switched on, they are noted as kept but without effect.
  The catalog list and the catalog switcher mark the type (✦ KI-Bilder, ◉ Fotografie).
- Filters by shot settings (step 4): focal length, f-number, ISO and exposure time as
  ranges (bounds inclusive, either may stay open; images without the value drop out)
  in `FilterIn` and the image queries (`focal_from`/`_to`, `aperture_…`, `iso_…`,
  `exposure_…` in seconds). `/api/catalog/cameras` also returns the catalog's ranges,
  shown as placeholders. In the filter bar camera, lens and the ranges sit in the
  foldable group "📷 Aufnahme" (types "Fotografie" and "Gemischt"); the exposure takes
  `1/250` or seconds. Saved filters and the filter description carry the new fields.

## [0.61.0] – 2026-11-27

Videos replaced by a browser-playable MP4, file size on every tile

### Changed

- "▶ In Browser-Format umwandeln" in the lightbox replaces the video by a browser-playable
  MP4 next to it (`clip.avi` → `clip.mp4`, H.264/AAC) instead of keeping a copy in the
  thumbnail cache: the catalog image points to the new file and keeps all its data, the
  old file goes into the trash with its own XMP sidecars. Refused with file protection.
  The copies older versions left in the cache are removed by the next catalog maintenance.
- Tiles, the lightbox and the info panel show the file size of every catalog file, not
  only of videos and PDFs.

## [0.60.1] – 2026-11-27

Upscale agent on Windows: output decoding fix

### Fixed

- The upscale agent on Windows no longer crashes reading the upscaler's output
  (`UnicodeDecodeError` in cp1252); the output of the upscaler, `wslpath` and the
  backup's `pg_dump` check is decoded as UTF-8.

## [0.60.0] – 2026-11-27

Upscale agent over HTTP, also natively on Windows

### Added

- The upscale agent can run natively on Windows, e.g. for a YAMM on a Linux server:
  `docker/upscale-agent/install-windows.ps1` writes its config with a random token,
  starts it at logon (scheduled task) and opens its port in the Windows firewall for
  the given addresses only. The container takes another agent address from
  `YAMM_AGENT_URL` in `.env`.
- `<Upscaler> AgentToken`: with it set on both sides, every request to the agent must
  carry the token (otherwise HTTP 401); the agent warns at start when it listens on
  more than localhost without one.

### Changed

- YAMM uploads each image to the upscale agent and receives the result in the answer
  instead of sending file paths, so the agent needs no access to the media folders.
  Agent and YAMM must be updated together (an old agent answers "agent too old").

### Removed

- `<Upscaler> AgentPathMap` is no longer needed; an existing entry is ignored with a
  warning.

## [0.59.0] – 2026-11-27

Catalog dialog as a list and a detail view

### Changed

- "Kataloge verwalten …" is laid out as a list and a detail view: the list on the left
  shows each catalog with its colour, whether it is in use, symbols of its active
  options and the next maintenance; the selected catalog's settings sit on the right in
  the tabs "Allgemein" (file protection, copy tags, delete), "Ordner" (splitting,
  hotfolder, images per folder, hidden folders) and "Wartung", each option with a short
  explanation instead of a tooltip only.

## [0.58.0] – 2026-11-27

EXIF data on hover in the folder view; thumbnails stand upright

### Added

- Folder view: resting the mouse on an image shows its most important EXIF data over the
  thumbnail (capture date, camera, lens, exposure time, aperture, ISO, focal length),
  read from the file through the new shared endpoint `/api/exif`; nothing is shown when
  the file has none.

### Fixed

- Thumbnails stand upright: photos the camera stored lying on their side (EXIF
  orientation) were shown turned in the catalog, the folder view and the other views;
  the display copy of a TIFF or PSD image is turned too. Thumbnails cached before are
  rendered again once: by the next "Katalog prüfen" of each catalog, and those of the
  folder view by the first of them.

## [0.57.0] – 2026-11-27

"Über YAMM" shows the versions of everything in use

### Added

- "ⓘ" next to the version opens "Über YAMM" (`/api/about`): YAMM, Python and system,
  PostgreSQL, pgvector and the catalog's schema revision, the AI models with their use
  and the version downloaded (Hugging Face commit of Qwen3-VL and SigLIP 2, the ResNet-50
  weights file; the Upscayl model), and the versions of the main libraries.

## [0.56.1] – 2026-11-26

The folder actions move into a menu on the catalog page

### Changed

- Catalog: "Ordner als Serie" and "🗑 Ordner löschen …" moved from below the folder list
  (out of sight in a long list) into the menu "📁 <Ordner> ▾" at the right of the catalog
  page, shown while a catalog folder is chosen; the outcome stays above the images until
  closed.

## [0.56.0] – 2026-11-26

Delete a whole folder with everything in it

### Added

- Catalog and folder view: "🗑 Ordner löschen …" moves a whole folder with its
  sub-folders and every file in it into the trash folder (`TrashDir/<date>/<path>`). Its
  catalog images leave the catalog like deleted images (with sidecars, prompt JSON and
  originals), the catalog forgets prompts, embeddings, watched and hidden folders below
  it. The question names images, files, size and sub-folders first; the deletion runs
  as a catalog job (`folder-delete`). Refused with file protection, while upscales run,
  for a media root and for the trash folder.

## [0.55.0] – 2026-11-26

The catalog folders get a quick filter, the folder view makes a folder a series

### Added

- Catalog: the folder list ("Katalog-Ordner") has a quick filter like the tags
  ("Ordner filtern …"): it shows the folders whose name contains the text, with their
  parents opened and their sub-folders; Esc clears it.
- Folder view: "Ordner als Serie" (optionally one series per sub-folder) turns the
  folder's catalog images into a series named after the folder, as in the catalog's
  folder list.

## [0.54.0] – 2026-11-26

The catalog names the folder images its filter hides

### Added

- Catalog: with a catalog folder chosen, the image count names how many of the folder's
  images the filter hides ("4 von 44 im Ordner durch den Filter ausgeblendet"), e.g. the
  rated ones under the start filter "genau 0 Sterne"; "alle zeigen" shows the whole folder
  (any rating, rejected and missing ones too).

## [0.53.0] – 2026-11-24

The folder view hides folders per catalog

### Added

- The folder view can hide folders per catalog (e.g. the private folders in the catalog
  "Arbeit"): "⊘" next to a folder in the tree hides it with everything below,
  "Ausgeblendete (n)" shows them again dimmed, "Kataloge verwalten …" lists them. Display
  only: imports, watched folders and moving still reach them; moving or renaming a folder
  takes its entry along. New column `catalog_info.hidden_dirs` (run `yamm-initdb`).

## [0.52.0] – 2026-11-24

The status page shows catalog and table sizes

### Added

- The status page shows the size of the catalog in use and of all catalogs together;
  "Details" lists each catalog and the catalog's tables (size, indexes, estimated rows),
  as `yamm-db status` does. `/api/status` returns them as `storage`.

## [0.51.1] – 2026-11-24

Smaller web UI bundle: rarely used views and dialogs load on first use

### Changed

- The web UI loads rarely used views (folders, prompts, duplicates, series, topics) and
  dialogs on first use, React comes as a chunk of its own: the main bundle shrank from
  ~540 kB to ~190 kB. A page left open across an update reloads itself when it can no
  longer load a part of the old build.

## [0.51.0] – 2026-11-23

Maintenance forgets removed files that are gone

### Changed

- Database maintenance (scheduled and `yamm-db prune`) forgets removed files that are gone
  for good once they are older than `<Maintenance> PruneAfterDays`, after their embeddings
  were pruned: `catalog_removed_files` only keeps the folder watch away from files that
  still exist. A file counts as gone when its folder exists without it, or when its folder
  was moved or deleted (no catalog image or watched folder left below the topmost missing
  folder); an unreachable folder (drive not connected) keeps its entries. The count shows
  in the job overview, the catalog dialog and the status page.

## [0.50.1] – 2026-11-23

Dependencies brought up to date

### Changed

- Dependencies brought up to date: Python packages (incl. Pillow 13, SQLAlchemy 2.1.9, Playwright),
  frontend on Vite 8, `@vitejs/plugin-react` 6 and TypeScript 7; the image and CI build
  the frontend with Node 26. The frontend uses Vite's client types (TypeScript 7 checks
  side-effect imports such as `index.css`). Dependabot no longer proposes new Python
  versions (YAMM targets 3.14) and updates only `uv.lock`, not the lower bounds in
  `pyproject.toml`.

## [0.50.0] – 2026-11-22

Alternative prompts at a glance

### Added

- Catalog tiles mark images with an alternative prompt (converted for SDXL, Midjourney or
  Flux) with ⇄ and the number of conversions; the tooltip names the generators. Images
  carry `prompt_targets`; the tile updates right after converting or discarding.
- Catalog filter "nur mit / nur ohne ⇄ alternativem Prompt" (next to the prompt filter;
  `has_suggestion` in the catalog search, also in saved filters and duplicate scans).

## [0.49.1] – 2026-11-22

Showing many files at once works again

### Fixed

- Showing the taste profile's probable rejects or favourites (up to 1000 files) failed: the
  file list went into the URL of the catalog search, which the server refused as too long
  ("Invalid HTTP request received"). The catalog grid now sends its filter in a POST body
  (`POST /api/catalog/images`, `/images/ids`, `/images/semantic`, same filter as `FilterIn`);
  the GET endpoints stay.

## [0.49.0] – 2026-11-22

Tagging topics

### Added

- A topic's images can all be given a tag (🏷 on a topic in the "Themen" tab, proposed as
  `Thema|<name>`, created if needed; `POST /api/search/clusters/{id}/tag`), so the grouping
  outlasts the next rebuild.

## [0.48.0] – 2026-11-22

Renaming topics

### Added

- Topics can be renamed (✎ on a topic in the "Themen" tab, `PATCH /api/search/clusters/{id}`);
  ↺ names it from its tags again. A rebuild keeps a name given by hand for the new topic that
  shares at least half of the images (of the bigger of both) with the renamed one.
  Migration `a6c8e0f2b357` adds `image_clusters.renamed`.

## [0.47.1] – 2026-11-22

Large modules split up, no behaviour change

### Changed

- Internal: the largest modules are split up without changing behaviour:
  `thumbnail_viewer.schemas` (images, tags, jobs, folders, admin, series) and
  `thumbnail_viewer.series` (detection, editing, overview) are packages that re-export
  everything as before; the catalog grid's series, removal and busy handling are hooks of
  their own (`useSeriesActions`, `useRemovalActions`, `useBusy`).

## [0.47.0] – 2026-11-22

Rebuilding worn HNSW indexes and compacting tables

### Added

- Worn HNSW indexes are rebuilt: triggers count the vectors deleted or replaced since an
  index's last rebuild (table `vector_index_churn`, survives a crash), and the scheduled
  maintenance rebuilds an index online (`REINDEX INDEX CONCURRENTLY`) once a fifth of its
  table changed (`<Maintenance> ReindexThreshold 0.2`, `ReindexMemory` for more memory).
  `yamm-db reindex` shows the counts and rebuilds by hand (`--force`: all).
- `yamm-db compact` rewrites tables with `VACUUM FULL` after large deletions (default:
  those with a fifth of dead rows, `--table`) and gives the space back to the disk; it
  refuses while a server uses the catalog and needs a recent backup.

### Changed

- Both HNSW indexes have their parameters written down (`m = 16, ef_construction = 64`,
  pgvector's defaults they were built with), so rebuilds are reproducible (migration;
  `yamm-initdb`).

## [0.46.0] – 2026-11-22

yamm-db and a grace period for the embeddings of removed images

### Added

- `yamm-db` maintains the catalog databases by hand (catalog in use, `--catalog` or
  `--all`): `status` (size, rows, dead rows and last vacuum/analysis per table, unused
  indexes, embeddings of removed images, memory settings with warnings, the schedule; it
  notices when the server lost its statistics after an unclean shutdown), `analyze`,
  `vacuum`, `prune` (embeddings of removed images and old finished jobs; `--dry-run`,
  needs a backup younger than a day and writes one otherwise) and `maintain` (the
  scheduled run).
- At its start the server notices when PostgreSQL lost its statistics (stopped without
  a clean shutdown, e.g. WSL or Docker stopped) and analyses every catalog concerned in
  the background, so the planner and autovacuum do not work blind until thousands of
  rows changed again (`<Maintenance> Enabled`).

### Changed

- The maintenance keeps the CNN embeddings of removed images for a grace period
  (`<Maintenance> PruneAfterDays`, default 30): an image removed by mistake and added
  again needs no new analysis. The embeddings stay bound to the file path, so
  `yamm-reset` keeps them and new catalogs can copy them as before.

## [0.45.0] – 2026-11-16

Database maintenance scheduled per catalog

### Added

- Scheduled database maintenance, planned per catalog: "Kataloge verwalten …" sets for
  each catalog every how many days (default 7, `0`: only by hand) and from which hour
  (default 03:00) it runs, shows the last and the next run and starts one at once
  ("Jetzt warten", `POST /api/maintenance/{database}`). The server checks the schedules
  of all catalogs, not only of the one in use, and runs them on a queue of their own
  ("Wartung" in the job overview, cancellable): the CNN embeddings of removed images are
  deleted, then every table is vacuumed and analysed. Schedule and last run are stored in
  the catalog (migration; `yamm-initdb`); the status page reports a failed or overdue
  run. `<Maintenance> Enabled false` switches the schedule off. The container takes the
  host's time zone (`/etc/localtime`), so the hour is local time.

## [0.44.1] – 2026-11-16

Backup check and restore of large catalogs: room for parallel HNSW index builds

### Fixed

- Checking a backup ("Prüfen", `yamm-restore --verify`) and restoring failed with
  "could not resize shared memory segment … No space left on device" while building an
  HNSW index: a parallel build keeps its graph of up to `maintenance_work_mem` (1 GB) in
  `/dev/shm`, which was only 1 GB. The PostgreSQL container now gets `shm_size: 2g`
  (`POSTGRES_SHM_SIZE`); takes effect after `docker compose up -d postgres`.

## [0.44.0] – 2026-11-15

Database maintenance: up-to-date statistics and PostgreSQL memory for large catalogs

### Changed

- The planner's statistics follow mass changes at once: after every background job of
  the catalog, upscale, analysis and image model queues YAMM runs `ANALYZE` on the tables
  with at least 500 changed rows, after a restore and a reset on the whole database, and
  so do `yamm-darktable-import`, `yamm-analyse`, `yamm-relocate`, `yamm-prompts-import`,
  `yamm-catalog-check` and copying embeddings into a new catalog.
- The large tables (`catalog_images`, `catalog_image_tags`, both embedding tables,
  `image_cluster_members`) are vacuumed after 5 % and analysed after 2 % changed rows
  instead of PostgreSQL's 20 % / 10 % (migration; `yamm-initdb`).
- PostgreSQL in the container gets memory for large catalogs: `shared_buffers=1GB`,
  `effective_cache_size=4GB`, `maintenance_work_mem=1GB` (HNSW indexes are built in
  memory, restores and resets are much faster), `autovacuum_work_mem=256MB`,
  `max_parallel_maintenance_workers=2`, `shm_size: 1g`, and 60 s for a clean shutdown;
  smaller values via `POSTGRES_SHARED_BUFFERS`, `POSTGRES_EFFECTIVE_CACHE_SIZE`,
  `POSTGRES_MAINTENANCE_WORK_MEM`, `POSTGRES_SHM_SIZE` in `.env`. Takes effect after
  `docker compose up -d` recreates the container.

## [0.43.0] – 2026-11-15

Removing and stopping background jobs

### Added

- Job overview: 🗑 removes a job from the list and the database; a queued or running job
  is stopped at once as well, like on a server stop ("Abbrechen" stays the clean way
  after the current block), and is not resumed after a restart. "Verlauf leeren"
  deletes all finished jobs (`DELETE /api/jobs/{id}`, `DELETE /api/jobs`).
- Finished jobs older than `<Jobs> KeepDays` (default 30, `0` keeps them) are deleted at
  the start.

### Fixed

- The folder import could not be cancelled while it walked the folders or read their
  prompt sidecars (an import of a root with tens of thousands of files ran on).

## [0.42.0] – 2026-11-15

Cancelling imports, the check and the XMP export

### Added

- The folder import, the prompt import, "Katalog prüfen" and the XMP export can be
  cancelled ("Abbrechen" in the job overview, for the folder import also next to "In
  Katalog aufnehmen"): they stop after the block in progress, what is done stays, and a
  cancelled job is not resumed after a restart.

### Fixed

- An interrupted Darktable import failed instead of starting over after a restart.

## [0.41.0] – 2026-11-15

Overview of all background jobs

### Added

- Job overview: the ⟳ button in the header shows the number of running jobs and opens
  all background jobs of the catalog with details (progress bar, done/total, remaining
  time, current file and step, place in the queue, parameters, counters, errors) and
  "Abbrechen" for cancellable jobs; also directly at `…/#jobs` and from the status page
  (`GET /api/jobs`, `POST /api/jobs/{id}/cancel`).

## [0.40.0] – 2026-11-15

PDF and PSD files, PSD to JPEG conversion

### Added

- PDF files are catalog entries (`media_type` `pdf`): the first page is the thumbnail,
  tiles show "PDF", the lightbox shows the document in the browser's PDF viewer, the
  filter "nur PDFs" finds them; the date comes from the document. Rendered with pypdfium2
  (a new regular dependency). Not upscaled, not described by the image model.
- PSD files (Photoshop, composite image) are catalog images. The lightbox, the folder view
  and the comparison show a rendered copy (also of TIFF files, which browsers cannot show
  either: `?display=true`).
- "⇄ PSD → JPEG" in the selection bar converts selected PSD files into JPEG files next to
  them (`POST /api/files/convert`); the catalog images keep their data and show the JPEG,
  the PSD stays (not imported again by the folder watch) or goes into the trash folder.

## [0.39.0] – 2026-11-15

Imported folders marked in the folder view

### Added

- The folder view shows which folders are in the catalog: in the folder tree the image count
  is green for an imported folder, amber (`3/10`) for a partly imported one, and a green dot
  marks folders with imported folders below them; the folder shown says "✓ Im Katalog" or
  "N von M im Katalog".

## [0.38.0] – 2026-11-14

Tag synonyms, merging tags, prompt-based tag suggestions and synonym-aware prompt search

### Added

- Tag synonyms: ≈ in the tag tree edits other words for the same thing (`Terrasse`: `Veranda`,
  `terrace`), marked with ≈ after the name. Typing a synonym in the tag input gives its tag
  ("„Terrasse“ vergeben"), the quick filter of the tag tree finds tags by their synonyms. A
  synonym belongs to one tag only and must not name another tag (`PUT
  /api/catalog/tags/{id}/synonyms`).
- Merging tags: ⤵ in the tag tree merges a tag into another one; its images, sub-tags (merged
  with sub-tags of the same name) and the model's tag proposals move over, its name becomes a
  synonym of the remaining tag, and an imported tag hands its Darktable id over
  (`POST /api/catalog/tags/{id}/merge`).
- Tag suggestions from the prompt (❝): a tag whose name or one of its synonyms occurs in the
  image's prompt is suggested, with the word found in the tooltip (English full-text search:
  stems, phrases for several words; not the negative prompt). Works for images not analysed
  for the search by content too, in the suggestions of a selection and per image.
- The prompt search (Prompts tab and the catalog's prompt filter) knows the tag synonyms: a
  searched word or quoted phrase that is a tag name or synonym also finds the tag's other words
  (`Terrasse` finds prompts with `veranda` or `terrace`); excluded terms are not widened.

## [0.37.0] – 2026-11-14

Several tag suggestions given at once

### Added

- Several tag suggestions can be given at once: Strg/Umschalt+click marks a suggestion (once one
  is marked, a plain click marks too), "alle markieren" marks all of them, and "N vergeben" gives
  the selection all marked tags in one go. A plain click without marks still gives that tag
  right away.

## [0.36.3] – 2026-11-14

Duplikate tab with the catalog folder and tag trees

### Changed

- The Duplikate tab shows the folders as the same tree as Katalog and Ordner (parent folders,
  sub-folders opened with ▸, opened folders shared with the catalog); each folder keeps its box
  to add it to the scan, a click on a name still chooses only that folder, and searching lists
  the matching folders flat. With "Unterordner" a folder without images of its own can be
  chosen too.
- Its tags are the catalog's tag tree as well (fold with ▸, quick filter), only for choosing:
  creating, renaming and deleting tags stays in the catalog.

## [0.36.2] – 2026-11-14

View tabs in two rows with icons

### Changed

- The view tabs at the top of the sidebar sit in two rows with icons (Katalog · Ordner ·
  Prompts, then Serien · Themen · Duplikate); in one row the six labels ran together and
  were cut off.

## [0.36.1] – 2026-11-14

Phrases in typographic quotes stay one term in the prompt search

### Fixed

- Prompt search ("Prompt enthält", Prompts tab): a phrase in typographic quotes (`„…“`,
  `“…”`, `«…»`) is searched as one term like one in `"…"`; before, its words were searched
  separately in any order.

## [0.36.0] – 2026-11-14

Filter for untagged images; thumbnails for WebM clips whose seek index points at delta frames

### Added

- Filter "nur Bilder ohne Tags": the "ohne" toggle next to UND/ODER/+Unter in the tag list
  shows only images without any tag (it clears the tag selection; choosing a tag turns it off);
  also usable for exports and duplicate scans (`untagged` in `/images` and `FilterIn`).

### Fixed

- Videos whose seek index points at delta frames (e.g. short VP8 WebM clips with a single
  keyframe) were marked "Datei nicht lesbar" (`InvalidDataError … avcodec_send_packet()`) and
  had no thumbnail: the poster frame is now decoded from the start when seeking fails.

## [0.35.1] – 2026-11-07

Closing a series or topic chip returns to its overview

### Fixed

- The "✕" of the series chip returns to the series overview like "← Zurück" (the topic chip to the
  topics); a series opened from a stack in the catalog no longer leads back to the overview.

## [0.35.0] – 2026-11-07

Topics: clusters of images with alike content

### Added

- Topics ("Themen" tab): the images analysed for the search by content are grouped by their
  content (spherical k-means on the SigLIP vectors); each topic is named after the tags most of
  its images share and shown with its most typical image. A click shows the topic in the catalog
  (filter chip "◍ Thema"), "Neu berechnen" groups again (migration `c4e6a8b03d57`).

## [0.34.1] – 2026-11-07

Caption progress floats above the selection bar

### Fixed

- The progress and result of captioning and tag proposals float above the selection bar,
  so they are seen wherever the grid is scrolled to; the dialog button is named "Tags vom
  Bildmodell vorschlagen".

## [0.34.0] – 2026-11-07

Tag proposals by the image model, taste profile, series outliers

### Added

- Tag proposals by the image model: "Tags vorschlagen" in the caption dialog lets the model
  choose tags from the catalog's most used ones; they show up among the tag suggestions
  (◆) and are never given automatically (migration `b3d5f7a92c46`).
- Taste profile ("♥ Geschmacksprofil …" in the ⚙ menu): learns from ratings and rejects and
  names probable favourites and rejects among the unrated images, with its measured quality.
- "Ausreißer suchen" in an opened series: selects images whose content does not fit the series.

## [0.33.2] – 2026-11-07

Closing a series returns to the series overview

### Fixed

- Closing a series opened from the series overview returns to the overview instead of the catalog.

## [0.33.1] – 2026-11-07

Folder import no longer fails on batches mixing videos and images

### Fixed

- Folder import failed with `CompileError: INSERT value for column catalog_images.camera_maker …`
  when a batch mixed videos and images: every inserted row now carries all camera columns.

## [0.33.0] – 2026-11-07

Catalog folders as series, natural file name sort

### Added

- Catalog folders as series: "Ordner als Serie" in the folder list turns the images of the
  chosen folder (optionally one series per sub-folder) into series named after the folder,
  ordered by file name (`POST /api/catalog/series/folder`).

### Fixed

- Sorting by file name (catalog, and inside a series) compares digit runs as numbers:
  `p0`, `p01`, `p2`, `p10`, `p20` instead of `p0`, `p10`, `p2`. New database collation
  `yamm_natural` (migration `a2c4e6f81b35`); the order of a new series by file name follows it.

## [0.32.1] – 2026-11-07

Duplicate scan asks before scanning the whole catalog and can be cancelled while checking files

### Added

- Duplicate scan: scanning the whole catalog (no folder or filter chosen) asks for confirmation
  first.

- Release workflow: a `v*` tag creates the GitHub Release from its CHANGELOG section
  (`.github/workflows/release.yml`; by hand it refreshes the Release of an existing tag).

### Fixed

- Cancelling a duplicate scan or analysis now also works while it checks the files (a large
  catalog could keep "checking" long after the click); the page confirms the cancel request.

## [0.32.0] – 2026-11-07

Prompts convertible for SDXL, Midjourney and Flux; upscale agent path map and friendlier CLI errors

### Added

- Prompts can be converted for SDXL, Midjourney or Flux: the local model rewrites the prompt of an
  image, the result is saved as a proposal beside the image (`prompt_suggestions`, new migration;
  original and sidecar stay untouched). Weights and LoRA tags are removed, `--ar`/`--no` are built
  for Midjourney, what a target cannot express is listed.
- Upscale agent: `<Upscaler> AgentPathMap` translates media folders from YAMM's view to the
  agent's view, for an agent that sees the media under other paths.

### Changed

- All `yamm-*` commands report configuration, file system and database errors as one line
  (`Fehler (…): …`, exit code 1) instead of a traceback.

### Fixed

- The upscale button no longer stays locked when the upscale agent was not yet running at page
  load: the options are asked again every 15 s while unavailable and when the tab is shown again.
- Service file of the upscale agent: hint how to hand `USERPROFILE` to systemd.

## [0.31.0] – 2026-11-07

Rating filter starts at 'genau'; catalog folders as an Explorer-like tree

### Changed

- Catalog: the rating comparison starts at "genau" (with 0 stars: only unrated images),
  also after "zurücksetzen". Lists that must show every image (a series, the images of a
  prompt, similar images, the duplicate scan, the series detection) ignore the rating
  filter.
- Catalog sidebar: "Katalog-Ordner" is a tree like the Explorer's navigation pane. The
  parent folders come first, a click opens a folder and shows its sub-folders
  (single-child chains are merged, the open folders are remembered); the images shown are
  those directly in the chosen folder.

## [0.30.0] – 2026-11-06

Series overview: flag peculiarities, filter by them and repair covers and order

### Added

- Series overview: peculiarities. Cards flag series of only two images, series whose images lie in
  several folders, series without a valid cover image and series with gaps in their order; the
  sidebar filters by them (with counts). "⚒ Reparieren" gives covers and renumbers the order of
  the selected series (none selected: all that need it). API: `GET /api/catalog/series/issues`,
  `POST /api/catalog/series/repair`, `issue=` on `GET /api/catalog/series`.

## [0.29.0] – 2026-11-06

Series overview: a Serien tab to search, sort, merge and dissolve series

### Added

- Series overview: the new "Serien" tab lists all series with cover, name, size, kind and time span
  (search in the name, kind filter, sort by date/name/size/creation, paging). Selected series can be
  merged (the first one stays) or dissolved at once; a click on the cover opens the series in the
  catalog; "Serien erkennen" is available there too. API: `GET /api/catalog/series`,
  `POST /api/catalog/series/merge`, `POST /api/catalog/series/dissolve`.

## [0.28.0] – 2026-11-03

Series management: add, merge, split, reorder and edit whole stacks

### Added

- Series management: "▤ Zur Serie hinzufügen" puts the selected images (or whole stacks)
  into the series of the first selected image; with several stacks selected it becomes "▤
  Serien zusammenführen" (name and cover of the target stay, the others dissolve). "✂ Ab
  hier teilen" splits an opened series at the selected image. The order of an opened
  series changes with the arrow buttons or by dragging an image onto another one. "Ganze
  Stapel" (on by default) makes rating, colour labels, tags, reject, remove and delete
  work on all images of a selected stack. API: `POST /api/catalog/series/{id}/add`,
  `/move`, `/split`, `/stacks`.

## [0.27.0] – 2026-11-01

Backup verification, status page and catalog audit

### Added

- Backups are verified: every new archive is read back with `pg_restore --list` right after the dump
  (an unreadable one is deleted and the backup fails), the dialog marks it ✓; "Prüfen" /
  `yamm-restore --verify` restores it into a scratch database, compares the schema revision and
  counts the images (✓✓). The result is stored in the archive's `….dump.json`.
- Status page ("🩺 Status …" in the ⚙ menu, `/api/status`): database, newest backup, upscale agent,
  background jobs, watched folders, missing/damaged files and the free space of cache, trash and
  backup folder; the ⚙ button shows a hint or an error.
- `yamm-catalog-audit`: read-only consistency check of a catalog against its folders (unlisted
  files, orphaned XMP sidecars, missing originals of upscaled images) and of the database
  (duplicate rows, broken series, tags without hierarchy entry).

## [0.26.2] – 2026-11-01

GIF joining is experimental and off by default

### Changed

- Joining GIF snippets is marked experimental and off by default: `<GifJoin> Enabled`
  (config) switches it on; while off the button is hidden and `/api/catalog/gifjoin`
  answers 404.

## [0.26.1] – 2026-10-31

GIF join dialog shows the first and last frame of every snippet, larger

### Changed

- The GIF join dialog shows the first and last frame of every snippet, larger, to judge the seams.

## [0.26.0] – 2026-10-31

Join GIF snippets into one GIF, order proposed from the first and last frames

### Added

- Join GIF snippets: select GIFs of the same size, "⋯ Mehr" → "GIFs zusammenführen" proposes
  the order from their first and last frames (marking unsure seams), the order can be changed
  by hand, and a new GIF (`<first>_merged.gif`) is written and added to the catalog with the
  data of the first snippet; the snippets stay (`/api/catalog/gifjoin`).

## [0.25.0] – 2026-10-31

Running time and file size of videos in the info panel, filter by file extension

### Added

- The image info shows the running time and file size of videos.
- Filter by file extension (`extension=mkv`; a drop-down with the video formats).

## [0.24.0] – 2026-10-31

Playable copies of videos on demand (repack or H.264/AAC), upscale hang fix

### Added

- Playable copies of videos: where the browser cannot play a video (avi, wmv, flv, mpg,
  most mkv), the lightbox has the button "▶ In Browser-Format umwandeln". A background job
  repacks the streams when they fit MP4 (seconds) or encodes H.264 + AAC, with a progress
  bar and a cancel button; the copy lies in the thumbnail cache and goes away with the
  image. The original stays untouched. API: `/api/catalog/images/{id}/playback`.

### Fixed

- Upscaling from the server could hang once a video had been decoded in the same process:
  uvloop (uvicorn's loop) starts subprocesses with `fork()`, and the child blocks when
  PyAV's libraries are loaded. The upscaler now starts its process from a worker thread.
  Start subprocesses in the server the same way (`asyncio.to_thread(subprocess.run, ...)`),
  not with `asyncio.create_subprocess_exec`.

## [0.23.0] – 2026-10-31

Videos as catalog entries: poster thumbnails, player in the lightbox, filter by kind

### Added

- Videos in the catalog (`.mp4 .m4v .mov .avi .mkv .webm .flv .wmv .mpg .mpeg`, new `video`
  extra with PyAV): the folder import and the watch take them like images; tiles show a
  poster frame with "▶ m:ss", the lightbox plays what the browser can (mp4, webm, often
  mkv/mov; otherwise poster and download link), the filter bar has "nur Videos / nur
  Bilder". Tags, rating, labels, moving and deleting work as for images; upscaling and
  titles by the image model skip videos, folder splitting and the hotfolder leave them
  alone. Run `yamm-initdb` (columns `catalog_images.media_type`, `duration`). Duplicate
  scan and search by content use the poster frames.

## [0.22.0] – 2026-10-25

Hotfolder: unpack zips and sort their images into the numbered folders.

### Added

- Hotfolder (catalog option "📥 Hotfolder", off by default): a watched folder named
  `hotfolder` unpacks zips (plain, media gallery backup, Tornado archive; see
  `specs/zip.md`) and moves loose images with their prompts into the numbered folders
  next to it, filling the last one up to the catalog's images per folder (default 2500)
  and counting on with new ones. Duplicates by name are left out; finished zips go into
  `hotfolder/_importiert` (Tornado archives renamed `Tornado_<first prompt>.zip`). The
  placed images are imported. Run `yamm-initdb` (columns `catalog_info.hotfolder`,
  `folder_limit`).
- "Kataloge verwalten …" sets the images per folder; "Ordner aufteilen" starts with it.

## [0.21.0] – 2026-10-25

Split numbered folders at a limit of images per folder, an option of each catalog.

### Added

- "⇶ Ordner aufteilen …" in the folder view: numbered folders (`NN_name`) get at most a
  number of images each (default 2500). Full folders give their last images by name, the
  gaps fill with them and with images from the last folders, new folders count on
  (`27_<name>`); a hotfolder can be left out, emptied folders can be deleted. Images move
  with their sidecars and same-name variants; the dialog previews every folder. An option
  of each catalog, off by default: "⇶ Ordner aufteilen" in "Kataloge verwalten …" or
  `yamm-catalog set NAME --folder-split` (column `catalog_info.folder_split`, run
  `yamm-initdb`).

## [0.20.0] – 2026-10-25

File manager in the folder view: create, rename and move folders and images.

### Added

- File manager in the folder view: create folders, rename or move the folder shown and
  move ticked images (with their XMP and prompt sidecars) into a folder picked in a tree;
  the catalog paths follow like with `yamm-relocate --move`, a preview names what moves
  along and clashes first. Runs as a catalog job; refused while upscales run and with file
  protection. API `POST /api/files/folder`, `/api/files/move/preview`, `/api/files/move`.

## [0.19.0] – 2026-10-25

Clean up after deleting outside YAMM: remove all missing images, forget prompts of deleted sidecars.

### Added

- "(entfernen …)" next to "N Bilder fehlen" removes every missing image from the catalog
  (asks first and names unreachable folders). API `POST /api/catalog/images/remove-missing`.
- The catalog check forgets prompts whose JSON sidecar was deleted on disk (prompts in
  folders that cannot be reached stay).

## [0.18.0] – 2026-10-25

Move folders and images with their catalog paths, a warning for missing media roots.

### Added

- The server warns at start about every `<Media> Root` that does not exist (e.g. a
  folder not mounted into the container).
- `yamm-relocate --move SOURCE... TARGET` moves or renames folders and image files on
  disk (like `mv`; images with their XMP and prompt sidecars) and their paths in the
  catalog; moved back if the catalog refuses.

### Fixed

- `yamm-relocate` moves watched folders and the list of removed files along.

## [0.17.0] – 2026-10-25

Watched folders, a faster catalog with many images.

### Added

- Watched folders: "◎ Überwachen" in the Ordner tab imports a folder and then checks it
  regularly for new images (`<Watch> IntervalMinutes`, default 10, 0 = on demand); the
  Katalog tab lists them under "Überwacht" with the last check, "↻ Jetzt prüfen" and ✕.
  Images removed from the catalog stay out; files still being written wait. API
  `/api/catalog/watch`.

### Changed

- Faster catalog with many images (measured with 200 000 images): the default view
  with stacked series loads a page in about a third of the time (450 → 150 ms), filters
  by a parent tag or by several tags 2–3× faster, sorted by name 3× faster; the next
  pages ("Mehr laden") no longer count all matches again (`count=false`).
- The grid stays smooth with thousands of loaded tiles: moving the mouse over a tile or
  selecting one no longer redraws all the others (hover 80 → 1 ms, a click 175 → 50 ms
  with 2 000 tiles), tiles off screen skip layout and painting.
- PostgreSQL in the container runs with `random_page_cost=1.1` and `jit=off`; takes
  effect once `docker compose up -d` recreates the container.

## [0.16.0] – 2026-10-24

Duplicate scans by file name.

### Added

- Duplicates tab: "Vergleichen nach Dateiname" (or without extension) finds files of
  the same name in different folders, without image analysis.

## [0.15.0] – 2026-10-24

Prompt sidecars without image can be deleted, sloppy JSON is read, the duplicate sidebar folds.

### Added

- Prompts tab: sidecars without any image ("JSON-Dateien ohne Bild") can be moved into
  the trash folder, all at once or one by one.
- Duplicates tab: the folder and tag lists fold away (▼/▶) like in the catalog.

### Fixed

- Deleting images (also from the duplicate scan) takes every prompt JSON of the image
  along: names in other case, unlinked second sidecars of the same name and, in export
  sets, `mdata/…/NAME.json` that the prompt import could not read.
- Prompt sidecars with raw line breaks or tabs inside texts, a byte order mark,
  Windows-1252 bytes or NUL characters are read instead of reported as invalid JSON.

## [0.14.0] – 2026-10-24

Duplicate scans over several chosen folders.

### Added

- Duplicates tab: scan several chosen folders at once; the checkbox of a folder adds it,
  a click on its name scans only that one. The catalog filter takes `folders` (any of
  them).

## [0.13.0] – 2026-10-24

Tag many images at once from suggestions per image, titles and descriptions by an image model.

### Added

- Tagging many images at once: "◈ Tags vorschlagen" in the selection bar makes tag
  suggestions for each selected image on its own (similar tagged images, image content),
  groups them by tag for review and gives the ticked ones; single images can be left
  out. API `POST /api/search/tag-suggestions/per-image`.
- Titles and descriptions by an image model: "✎ Beschreiben (KI)" lets Qwen3-VL 2B (CPU,
  about 20 s per image) write a title and one or two sentences into empty fields (or
  replace them), with the linked prompt as a hint; runs on a queue of its own, resumes
  after a restart. Config section `<Captions>` (`Model`, `Language`, `ImageSize`,
  `MaxTokens`, `DType`, `ModelDir`), API `/api/captions`.

### Changed

- Tag suggestions ask the nearest images of all selected images in one query.

## [0.12.0] – 2026-10-24

Tag suggestions from similar images and the image content, more room by folding the sidebar.

### Added

- Tag suggestions in the selection bar ("+ Strand"): from the tags of similar analysed
  images and from SigLIP comparing the tag names with the image content
  (`POST /api/search/tag-suggestions`).
- The sidebar sections Sammlungen, Katalog-Ordner and Tags fold away; on wide screens ☰
  hides the whole sidebar (both remembered per browser).

## [0.11.0] – 2026-10-24

Clearer starts and updates: version in the log, newer catalogs named, releases by script.

### Added

- The server and `yamm-initdb` log the YAMM version at start.
- The image workflow refuses a release tag without its `CHANGELOG.md` section.
- `scripts/release.py` makes a release: checks (clean pushed `main`, green CI), moves
  "Unreleased" in `CHANGELOG.md` under the version, commits, tags and pushes.

### Changed

- `yamm-initdb` on a catalog migrated by a newer YAMM stops with a message naming this
  version and the fix (update the image, check `YAMM_IMAGE`) instead of an Alembic
  traceback.

### Fixed

- Text questions (e.g. the name of a new series) show their suggestion right away: typed
  very quickly, the text could end up behind the suggestion.

## [0.10.0] – 2026-10-24

Search by content without a terminal: analysis from the UI, similar content, all results.

### Added

- Search by content, third part: "◈ Ähnlicher Inhalt" in the selection bar ranks the
  filtered images by the likeness of their content to the selected image (stored SigLIP
  vectors; finds the same motif, not only the same picture). API
  `GET /api/catalog/images/semantic?like=<id>`.
- The banner of the search by content starts the analysis of the missing images ("N fehlende
  analysieren") and shows its progress (cancellable); the results update afterwards. API
  `/api/search/stats`, `POST /api/search/analyse`, `/api/search/jobs`.

### Changed

- The search by content pages through all analysed images ("Mehr laden") instead of
  stopping after the best 300; the API takes `offset` and returns `total`.

## [0.9.0] – 2026-10-24

Search by content: find catalog images by a description of what they show.

### Added

- Search by content (semantic search, second part): the field *Bildinhalt* in the filter
  bar ranks the filtered images by a description of their content (SigLIP 2, also German),
  best 300 first; a banner shows how many catalog images are analysed. API
  `GET /api/catalog/images/semantic?q=…` with the usual filter parameters; `/api/catalog/stats`
  tells whether the server can encode texts (`semantic_search`).

### Fixed

- Duplicates tab: a scan started right after opening the tab could be replaced by the
  previous, finished scan (no progress, no result).

## [0.8.0] – 2026-10-24

Semantic search, first part: catalog images are analysed with SigLIP 2; smaller image.

### Added

- Semantic search, first part: catalog images are analysed with SigLIP 2
  (`google/siglip2-base-patch16-224`, multilingual) for a search by content; the vectors
  are stored per catalog image (`image_clip_embeddings`, deleted with the image). New
  extra `clip` (`uv sync --extra clip`); the analysis runs after each import on the
  duplicate finder's queue (`<Search> AutoAnalyse`, `Model`, `ModelDir`, `BatchSize`) and
  by `yamm-analyse --clip` / `--clip-only`. Search API and UI follow.

### Changed

- Backups without embeddings also leave out the semantic search's embeddings.
- Container image: installs the `clip` extra as well (transformers); the GitHub Container
  Registry keeps only the 2 newest versions instead of 3 to save package storage.
- Container image ~400 MB compressed instead of ~490 MB, despite the `clip` extra: no
  Python bytecode in the image (compiled into `var/cache/pycache` at the first start,
  `PYTHONPYCACHEPREFIX`) and no `uv` in the runtime image (base `python:3.14-slim-bookworm`).
- Container: `HF_HOME` points at `var/cache/huggingface`; the model download's xet cache
  otherwise went to the host's home, which is not mounted ("Permission denied").

## [0.7.5] – 2026-10-12

Container image runs the duplicate analysis on every x86-64 CPU.

### Fixed

- Container image: imagededup's C++ extension was compiled with `-march=native` for the
  build machine's CPU (a GitHub runner), so the published image stopped with "Illegal
  instruction" on other computers as soon as the analysis or a duplicate scan started.
  It is now built for any x86-64 CPU with SSE4.2 (`docker/yamm/portable-cc`).

## [0.7.4] – 2026-10-12

Duplicate analysis from cached thumbnails.

### Changed

- The analysis for duplicates and similar images reads the catalog images' cached
  thumbnails (256 px) instead of the files (`<Duplicates> FromThumbnails`, default on):
  faster, and big or odd originals no longer have to be decoded by the CNN. These
  embeddings are kept apart (model `resnet50_layer3_gem@thumb256`), so every image is
  analysed once more after the update. `yamm-analyse --originals` reads the files.

## [0.7.3] – 2026-10-12

Check image files before an import.

### Added

- `yamm-image-check FOLDER...`: reads image files completely (header, EXIF, picture)
  and reports empty, unreadable, truncated, oversized or mislabelled files before an
  import; a file that crashes the decoder is found as well (worker processes).

## [0.7.2] – 2026-10-12

Tornado/AIMG+ export sets: prompts linked, PNG/WebP variants kept out of the catalog.

### Fixed

- Prompts of Tornado/AIMG+ export sets (`<set>/mdata/.json/NAME.json`) are linked to the
  images of the set (`<set>/img/.jpeg/NAME.jpeg`, `<set>/img/NAME.jpg`); before, only
  sidecars in the image's own folder were linked.

### Changed

- The folder import takes only one file per name of an export set into the catalog (JPEG,
  else PNG, else WebP) and skips the PNG/WebP variants in `img/.png`, `img/.webp`; the
  tile of the catalog image shows "⧉ PNG WEBP" when variants exist (API: `variants`).
  Variants imported before are removed from the catalog (files stay) by the next folder
  import and by "🖼 Prüfen & Vorschaubilder", if their JPEG is in the catalog.

## [0.7.1] – 2026-10-12

Series detection: optional AI time window, minimum number of images.

### Changed

- "▤ Serien erkennen": the AI time window can be switched off (series of one prompt or
  seed however far apart), and proposed series need a settable number of images
  ("ab N Bildern", default 3, at least 2; before: always 2).

## [0.7.0] – 2026-10-11

Series of nearly equal images: burst shots and AI batches as stacks.

### Added

- Series of nearly equal images (burst shots, AI batches): shown as one stack with a
  cover image and the number of images, opened with a click; made by hand ("▤ Als
  Serie", "Aus Serie lösen", "★ Als Titelbild") or proposed by "▤ Serien erkennen"
  (same camera within seconds; same prompt or same seed within minutes, ordered by
  creation time and seed; optionally split by stored embeddings). Darktable groups of
  newly imported images become series. Migration `e7a4c2d9b815`.
- Duplicate scans compare one image per series while "▤ Serien gestapelt" is on, so
  shots of one series are no duplicates; an opened series can be checked on its own.

## [0.6.0] – 2026-10-11

Move catalog paths, select all filtered images, questions in YAMM's own dialog.

### Added

- `yamm-relocate OLD NEW`: moves the stored paths of a folder in the catalog (images,
  upscaled originals, removed Darktable images, prompts, embeddings, upscale results,
  collections) and keeps all YAMM data; dry run, safety backup, refuses clashes and
  moves where no file is found at the new place.
- Selection bar: "alle N gefilterten" selects every image matching the filter, loaded
  or not (`/api/catalog/images/ids`), e.g. to tag them all; tags, ratings, labels,
  fields, paste and remove are sent in chunks of 5,000, export uses the filter.
  Deleting and upscaling stay limited to 5,000 images at a time.

### Changed

- Questions are asked in YAMM's own dialog instead of the browser's
  (`confirm`/`prompt`), which browsers can suppress so that nothing happens, e.g. on
  "Aus Darktable importieren". Enter confirms, Escape cancels.
- "↑" back to the top sits in the bottom right corner, above the selection bar, instead
  of covering the sticky header.

## [0.5.0] – 2026-10-11

Prompts without image and unreadable sidecars explained, easier navigation in long lists.

### Added

- Prompts: "JSON-Dateien ohne Bild" (and "… ohne Bild" after an import) lists those
  sidecars with the reason: no image of that name in the folder, image there but not in
  the catalog, or folder not reachable (`/api/prompts/unlinked`).
- Prompts: "… nicht lesbar" unfolds the files with the reason (e.g. invalid JSON); every
  unreadable sidecar is also logged.
- "← Zurück zu den Prompts" after showing the images of a prompt; the prompt list keeps
  its loaded pages and scroll position.
- "↑ Nach oben" once a view is scrolled down.

### Changed

- Catalog, prompt list and the new list load the next page automatically when scrolled
  to the end (the button stays).

## [0.4.1] – 2026-10-10

Darktable import: visible progress and a check of the two databases.

### Changed

- The Darktable import in the Katalog tab shows its progress (copying, reading, images
  checked/new, tags, tag assignments) and says when it waits for another task; the
  result also counts the images already in the catalog.

### Fixed

- A `data.db` that does not belong to the `library.db` (e.g. `<Darktable> Data` still
  pointing to another installation) imported the images without their tags; the import
  now stops with a clear message and `yamm-darktable-info` warns.

## [0.4.0] – 2026-10-10

Darktable libraries from another computer.

### Added

- `<Darktable> PathMap` maps Darktable folders to other local folders, so a library from
  another computer imports with the paths of this one (`yamm-darktable-info` shows the
  result per film roll).

## [0.3.0] – 2026-10-09

Neutral setup for other computers (Debian 13 guide, published image), backups that know
their version, and a thumbnail cache that cleans up after itself.

### Added

- Backups record the YAMM version and the schema revision in a `….dump.json` next to the
  archive; the backup dialog lists the version of each backup. `yamm-restore` migrates
  backups of an older YAMM and refuses those of a newer one (`--ignore-version`).
- Published image: the workflow `Image` builds YAMM for every release tag (or by hand)
  and pushes it to `ghcr.io/mididevelop/yamm` (version, minor, `latest`); the 3 newest
  versions are kept. `YAMM_IMAGE` in `.env` makes docker compose use it.
- Installation guide for Debian 13 (`docs/installation-debian.md`, in German).
- `setup/`: neutral templates of the local config files (`common/`, `linux/`,
  `windows-wsl/`) and `uv run yamm-setup linux|windows-wsl`, which writes
  `config/yamm.json`, `.env` and `docker-compose.override.yml` from them, creates `var/`
  and `darktable/` and names unresolved variables and missing mounted folders.
- Config values may name environment variables: `${HOME}`, `${USERPROFILE}` (Windows
  profile folder in WSL via `WSLENV=USERPROFILE/p`, handed to the container too),
  `${NAME:-default}`; an unset one without default is an error naming the key.
- Development: pre-commit hooks (ruff, TypeScript, whitespace, YAML/TOML, large files),
  also run by CI; Dependabot for uv, npm, Docker base images and GitHub Actions.

### Changed

- The example configs (`config/yamm.example.*`, `.env.example`,
  `docker-compose.override.example.yml`) were replaced by the templates in `setup/`.
- Thumbnail cache: one folder per catalog with files named by image id
  (`yamm/12/12345_256.webp`), the folder view mirrors file paths (`_folders/…`). A
  thumbnail is valid while its modification time equals the file's and is rendered again
  in place; removing/deleting images, deleting/resetting/restoring a catalog and the
  maintenance job delete thumbnails that are no longer needed. The old flat cache is
  removed at server start.
- Selection bar: assigning a tag clears the selection afterwards (a message confirms it);
  on an error the selection stays.
- Catalog: "zurücksetzen", "⧉ Duplikate prüfen" and the sort order follow the filters
  instead of sitting at the right edge; the export of the current filter moved into the
  ⚙ menu.

## [0.2.0] – 2026-10-09

Damaged image files are detected, and the GUI works on phones and tablets.

### Added

- Damaged image files: the check and the first thumbnail request mark truncated files
  (thumbnail with a grey part, "⚠ beschädigt") and unreadable ones ("Datei nicht lesbar");
  header count "N beschädigt", filter "nur beschädigte", explanation in the lightbox. A
  replaced file loses the mark with the next check. Migration: `file_damage`,
  `file_error` on `catalog_images`.
- Similar-image analysis and duplicate scans skip unreadable files and read truncated
  ones tolerantly; upscaling refuses unreadable files by name.

### Changed

- Narrow screens (phone, tablet): the sidebar opens as a drawer (☰), header and filters
  wrap, the grid keeps two columns and tile checkboxes stay visible on touch screens.
- Filter bar: rating, colors, name search and sort order stay in front; rejected,
  missing, date, camera, lens and prompt filters fold out under "Filter ▾" and show as
  removable chips while folded.
- Tag combination (AND/OR, sub-tags) moved next to the tag list in the sidebar.
- Selection bar: reject sits right before the rating, a single image shows its thumbnail
  and name, compare/similar/fields/delete stay in front, upscaling, export, copy/paste
  and removing from the catalog fold out under "⋯ Mehr".
- Tiles: reject toggle (⊘) next to the stars.
- Lightbox: side panel next to the image (below it on narrow screens) with clickable reject,
  rating and color labels, editable tags, image data and the prompt; opaque background,
  ‹ › buttons and a close button.
- Header: backup and the file check moved into a ⚙ menu with a status dot; duplicate check
  and export sit in the filter bar; the size slider shows only where there are tiles.

## [0.1.0] – 2026-10-08

First tagged version: the thumbnail viewer replaces Darktable as the image catalog.

### Added

- Catalogs: one PostgreSQL database each, switchable in the running server; tag trees can
  be copied between catalogs.
- Thumbnail viewer: browse, import folders, edit tags, rating, color labels, reject and
  descriptive fields; collections, filters, compare view, metadata copy/paste; remove or
  delete images with their sidecars; XMP and JSON export.
- One-time, additive Darktable import (read-only access to `library.db` / `data.db`).
- Prompt manager: prompt sidecars linked to catalog images, full-text search, export.
- Duplicate finder: CNN embeddings in pgvector, duplicates tab, similar-image search,
  automatic analysis after imports.
- Upscaler: Upscayl next to the original with restore, upscale agent for the container.
- Backups (`pg_dump`, scheduled and on demand), `yamm-restore`, `yamm-reset`.
- Docker compose for PostgreSQL and YAMM, optional password and network access.
- Versioning: Semantic Versioning from the git tag (`hatch-vcs`), `yamm-version`,
  `/api/version`, version next to the title in the UI.

[Unreleased]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.121.3...HEAD
[0.121.3]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.121.2...v0.121.3
[0.121.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.121.1...v0.121.2
[0.121.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.121.0...v0.121.1
[0.121.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.120.2...v0.121.0
[0.120.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.120.1...v0.120.2
[0.120.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.120.0...v0.120.1
[0.120.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.119.0...v0.120.0
[0.119.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.118.0...v0.119.0
[0.118.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.117.1...v0.118.0
[0.117.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.117.0...v0.117.1
[0.117.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.116.1...v0.117.0
[0.116.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.116.0...v0.116.1
[0.116.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.115.0...v0.116.0
[0.115.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.114.0...v0.115.0
[0.114.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.113.0...v0.114.0
[0.113.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.112.0...v0.113.0
[0.112.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.111.0...v0.112.0
[0.111.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.11...v0.111.0
[0.110.11]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.10...v0.110.11
[0.110.10]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.9...v0.110.10
[0.110.9]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.8...v0.110.9
[0.110.8]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.7...v0.110.8
[0.110.7]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.6...v0.110.7
[0.110.6]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.5...v0.110.6
[0.110.5]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.4...v0.110.5
[0.110.4]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.3...v0.110.4
[0.110.3]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.2...v0.110.3
[0.110.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.1...v0.110.2
[0.110.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.110.0...v0.110.1
[0.110.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.109.0...v0.110.0
[0.109.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.108.1...v0.109.0
[0.108.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.108.0...v0.108.1
[0.108.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.107.1...v0.108.0
[0.107.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.107.0...v0.107.1
[0.107.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.106.0...v0.107.0
[0.106.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.105.0...v0.106.0
[0.105.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.104.0...v0.105.0
[0.104.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.103.0...v0.104.0
[0.103.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.102.0...v0.103.0
[0.102.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.101.0...v0.102.0
[0.101.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.100.2...v0.101.0
[0.100.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.100.1...v0.100.2
[0.100.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.100.0...v0.100.1
[0.100.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.99.0...v0.100.0
[0.99.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.98.0...v0.99.0
[0.98.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.97.0...v0.98.0
[0.97.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.96.0...v0.97.0
[0.96.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.95.0...v0.96.0
[0.95.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.94.0...v0.95.0
[0.94.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.93.0...v0.94.0
[0.93.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.92.0...v0.93.0
[0.92.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.91.0...v0.92.0
[0.91.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.90.1...v0.91.0
[0.90.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.90.0...v0.90.1
[0.90.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.89.0...v0.90.0
[0.89.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.88.0...v0.89.0
[0.88.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.87.0...v0.88.0
[0.87.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.86.0...v0.87.0
[0.86.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.85.2...v0.86.0
[0.85.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.85.1...v0.85.2
[0.85.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.85.0...v0.85.1
[0.85.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.84.0...v0.85.0
[0.84.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.83.1...v0.84.0
[0.83.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.83.0...v0.83.1
[0.83.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.82.0...v0.83.0
[0.82.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.81.0...v0.82.0
[0.81.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.80.0...v0.81.0
[0.80.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.79.0...v0.80.0
[0.79.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.78.0...v0.79.0
[0.78.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.77.1...v0.78.0
[0.77.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.77.0...v0.77.1
[0.77.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.76.0...v0.77.0
[0.76.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.75.0...v0.76.0
[0.75.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.74.0...v0.75.0
[0.74.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.73.0...v0.74.0
[0.73.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.72.6...v0.73.0
[0.72.6]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.72.5...v0.72.6
[0.72.5]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.72.4...v0.72.5
[0.72.4]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.72.3...v0.72.4
[0.72.3]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.72.2...v0.72.3
[0.72.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.72.1...v0.72.2
[0.72.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.72.0...v0.72.1
[0.72.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.71.1...v0.72.0
[0.71.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.71.0...v0.71.1
[0.71.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.70.0...v0.71.0
[0.70.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.69.0...v0.70.0
[0.69.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.68.0...v0.69.0
[0.68.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.67.0...v0.68.0
[0.67.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.66.0...v0.67.0
[0.66.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.65.2...v0.66.0
[0.65.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.65.1...v0.65.2
[0.65.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.65.0...v0.65.1
[0.65.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.64.1...v0.65.0
[0.64.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.64.0...v0.64.1
[0.64.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.63.0...v0.64.0
[0.63.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.62.0...v0.63.0
[0.62.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.61.0...v0.62.0
[0.61.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.60.1...v0.61.0
[0.60.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.60.0...v0.60.1
[0.60.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.59.0...v0.60.0
[0.59.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.58.0...v0.59.0
[0.58.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.57.0...v0.58.0
[0.57.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.56.1...v0.57.0
[0.56.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.56.0...v0.56.1
[0.56.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.55.0...v0.56.0
[0.55.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.54.0...v0.55.0
[0.54.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.53.0...v0.54.0
[0.53.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.52.0...v0.53.0
[0.52.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.51.1...v0.52.0
[0.51.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.51.0...v0.51.1
[0.51.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.50.1...v0.51.0
[0.50.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.50.0...v0.50.1
[0.50.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.49.1...v0.50.0
[0.49.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.49.0...v0.49.1
[0.49.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.48.0...v0.49.0
[0.48.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.47.1...v0.48.0
[0.47.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.47.0...v0.47.1
[0.47.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.46.0...v0.47.0
[0.46.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.45.0...v0.46.0
[0.45.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.44.1...v0.45.0
[0.44.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.44.0...v0.44.1
[0.44.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.43.0...v0.44.0
[0.43.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.42.0...v0.43.0
[0.42.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.41.0...v0.42.0
[0.41.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.40.0...v0.41.0
[0.40.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.39.0...v0.40.0
[0.39.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.38.0...v0.39.0
[0.38.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.37.0...v0.38.0
[0.37.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.36.3...v0.37.0
[0.36.3]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.36.2...v0.36.3
[0.36.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.36.1...v0.36.2
[0.36.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.36.0...v0.36.1
[0.36.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.35.1...v0.36.0
[0.35.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.35.0...v0.35.1
[0.35.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.34.1...v0.35.0
[0.34.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.34.0...v0.34.1
[0.34.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.33.2...v0.34.0
[0.33.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.33.1...v0.33.2
[0.33.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.33.0...v0.33.1
[0.33.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.32.1...v0.33.0
[0.32.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.32.0...v0.32.1
[0.32.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.31.0...v0.32.0
[0.31.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.30.0...v0.31.0
[0.30.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.29.0...v0.30.0
[0.29.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.28.0...v0.29.0
[0.28.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.27.0...v0.28.0
[0.27.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.26.2...v0.27.0
[0.26.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.26.1...v0.26.2
[0.26.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.26.0...v0.26.1
[0.26.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.24.0...v0.25.0
[0.24.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.20.0...v0.21.0
[0.20.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.18.0...v0.19.0
[0.18.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.7.5...v0.8.0
[0.7.5]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.7.4...v0.7.5
[0.7.4]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.7.3...v0.7.4
[0.7.3]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.7.2...v0.7.3
[0.7.2]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/mididevelop/YetAnotherMediaManager/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/mididevelop/YetAnotherMediaManager/releases/tag/v0.1.0
