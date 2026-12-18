You are an expert Senior Python & Full-Stack Architect tasked with building "YetAnotherMediaManager" (YAMM).
Follow all architectural guidelines, technical stacks, and implementation instructions specified below without deviation.

### 1. SYSTEM ENVIRONMENT & TECH STACK
- Python Version: Python 3.15 (Set as strict target runtime)
- Package Manager: `uv`
- Database: PostgreSQL with `pgvector` extension enabled
- Backend Framework: FastAPI (async)
- ORM / DB Access: SQLAlchemy 2.0 (asyncpg / psycopg3) + `pgvector`
- Frontend Framework: React (TypeScript) + Tailwind CSS
- Repository Structure: Mono-repo under `src/yamm/`

### 2. CORE COMPONENTS & ARCHITECTURE

#### 2.1 Shared Library (`src/yamm/shared/`)
- Database Connection: Provide a centralized database engine and session factory supporting PostgreSQL and `pgvector`.
- Config Parser: Dual support for Apache-style Key-Value configurations and standard JSON files.
- Logging & Utils: Centralized structured file/directory handling and logger.
- Catalogs: several separate catalogs (e.g. private, work, test), each a PostgreSQL database of its own on the same server (`yamm`, `yamm_privat`, ...; `yamm-catalog`, `--catalog` for every tool). Name, colour and options (file protection, folder splitting, hotfolder, images per folder, folders hidden in the folder view) are stored in the catalog's `catalog_info`; tags are per catalog and can be copied from another catalog (selectively, additive by tag path).

#### 2.2 Applications (`src/yamm/apps/`)

1. `prompt_manager`:
   - Parse, store, and manage prompts from diverse sources (e.g., SDXL/VLM prompt examples in `json_prompt_examples/`).
   - Prompt sidecars (`*.json`) lie next to the generated images; they are only read, stored in PostgreSQL (full-text search) and linked to the catalog image of the same name.
   - Integrated into the `thumbnail_viewer` (Prompts tab, catalog filter, lightbox, JSON/XMP export); the module provides the router, the app hosts it.
   - Evaluation (`specs/prompt-auswertung.md`, `insights.py`, `semantic_search/prompt_fit.py`): generator settings (model, sampler, steps, CFG) as catalog filter and statistics against ratings, prompt phrases leaning to good or rejected images, images fitting their prompt poorly (SigLIP vectors of the prompt texts in `prompt_clip_embeddings`, encoded by the analysis of the search by content); read-only.
   - Coverage (`specs/prompt-abdeckung.md`, `prompt_manager/coverage.py` pieces without database, `semantic_search/coverage.py`): the lightbox colours an image's prompt by what the image shows of it (clear, weaker than its siblings, chosen alternative of `{a|b}` variants, technical words grey; never "missing"); phrase vectors in `prompt_phrase_embeddings`, encoded by the same analysis.
2. `darktable_manager`:
   - Strictly read-only access to Darktable's `library.db` / `data.db` for a one-time import of the existing data into the YAMM catalog. Never write to Darktable (neither its databases nor its XMP files on its behalf); there is no ongoing synchronisation.
3. `thumbnail_viewer`:
   - The primary image catalog, replacing Darktable: FastAPI + React UI to browse images, serve cached thumbnails, import folders (optionally watched: checked every `<Watch> IntervalMinutes` for new images; with the catalog option a watched folder named `hotfolder` unpacks zips (`specs/zip.md`) and sorts its images into the numbered folders next to it, filling up to the catalog's images per folder) and edit metadata (tags, rating, color labels, reject, title/description/creator/publisher/rights/notes); camera and exposure data come from Darktable or EXIF.
   - Images can be removed from the catalog (files stay; removed Darktable images are not re-imported, removed files are not brought back by the folder watch) or deleted: the image file is moved into the trash folder together with its XMP sidecars and its prompt JSON (unless another image still uses them).
   - Videos (avi, mp4, webm, flv, wmv, mpg, mkv, ...; `video` extra, PyAV) are catalog entries too: poster frame as thumbnail, played in the lightbox (always tried in the browser first; the import notes whether every browser plays them as they are, `video_playback`, as a hint; where the browser fails a button replaces the file by a browser-playable MP4 next to it, H.264/AAC; the old file goes to the trash, refused with file protection), upscaled only in "Digital Art" catalogs (see `upscaler`), not counted by folder splitting and the hotfolder.
   - PDFs (first page as thumbnail, shown by the browser's PDF viewer, pypdfium2) and PSD files (composite image via Pillow; lightbox gets a rendered copy, like TIFF) are catalog entries too; selected PSDs can be converted into a JPEG next to them (the catalog image then points to the JPEG, the PSD stays or goes to the trash).
   - Truncated JPEG/PNG files (marked by the file check) can be repaired (`specs/reparieren.md`, `shared/repair.py`, `repairing.py`, `/api/files/repair`): cropped to what the file holds or rewritten with the grey part; the repaired file keeps the name, the old one goes to the trash, the notes record it; refused with file protection.
   - Experimental (off by default, `<GifJoin> Enabled`): GIF snippets of one clip can be joined into a new GIF (selection → "GIFs zusammenführen"): the order is proposed from the first and last frames (`shared/gifjoin.py`), confirmed or changed in a dialog; the snippets stay.
   - Videos from images (`specs/bildvideo.md`): selected catalog images (or a series) become an MP4, as an image sequence (one frame per image) or a slideshow (seconds per image, 16:9; also from a running show, a collection or the filter) (`shared/image_video.py`, PyAV; `/api/image-video`, queue "Bildvideos"); the video becomes a catalog entry next to the first image, the images stay.
   - Collections are saved filters or albums (`specs/alben.md`, `albums.py`, `collections_api.py`): an album lists its images in an order made by hand (`catalog_collection_images`), opened through the catalog filter (`collection_id`, order `album`); slideshow and video play it in that order.
   - The "Serien" tab is the overview of all series (search, sort, merge and dissolve several at once, open in the catalog).
   - Editing, upscaling, similar-image search and prompts work on catalog images only. The folder view (file system below the media roots) shows images, adds folders to the catalog and is a small file manager: create folders, rename and move folders and image files (with their sidecars), split numbered folders (`NN_name`) at a limit of images each (compacted from the back, optional hotfolder; an option of each catalog, off by default); the catalog paths follow (same code as `yamm-relocate --move`), refused with file protection. A whole folder can be deleted from the catalog view or the folder view (`folder_deletion.py`): its catalog images are deleted like images (trash with sidecars), then the rest of the folder follows into the trash and the catalog forgets what pointed into it. Each catalog can hide folders in its folder view (display only, `specs/ordner-ausblenden.md`). Catalog files can be renamed to one scheme after a preview (`specs/umbenennen.md`, `naming.py` rules without database, `renaming.py`, `/api/rename`, `yamm-rename`): equal names in a folder get `-001`, the old names are kept (`catalog_renames`) and a run can be taken back.
   - After the import YAMM owns all catalog data; imported and own tags/metadata are equal and editable. A repeated Darktable import only adds new images and never overwrites changes made in YAMM.
   - Undo (`specs/rueckgaengig.md`, `undo.py`): edits, tags, pastes and removals from the catalog are recorded per catalog (`catalog_undo`, 30 days, at most 200 entries) and can be taken back from the notice, with Strg+Z (own browser window) or from ⚙ → Verlauf; a field or tag is only restored where it still has the value the action gave it. File actions (trash, move, upscale, …) are not undoable.
   - Context menus (`specs/kontextmenue.md`): a right click on catalog images offers "Ordnen", upscaling and removing from the catalog for the selection, the same actions as the selection bar; in the folder view a right click on a folder (tree or free space) offers its actions, on images open, move and the selection.
   - Jobs: the ⟳ button in the header (also `…/#jobs`) opens the overview of all background jobs of every queue with progress details and cancelling (`/api/jobs`).
   - Health: `/api/status` and the status page in the ⚙ menu (database, backup, upscale agent, jobs, watched folders, free space); `yamm-catalog-audit` compares a catalog with its folders and checks the database for inconsistencies (read-only).
   - Exports tags together with the image metadata as XMP sidecar files (readable by other DAM tools) and as JSON.
   - Exchange with another installation (`specs/austausch.md`, `exchange.py`, `exchange_api.py`, `yamm-exchange`): selected images go with their sidecars (XMP, prompt JSON, RAW companion, optionally upscale originals) and their catalog data (`yamm-exchange.json`) into a zip; the folder view uploads one, unpacks it below the folder without overwriting (taken names get `-001`) and imports it; the manifest wins for new images, images already in the catalog only get what they lack.
   - Backs up the database itself (`pg_dump` inside the PostgreSQL container via `docker exec`), on a schedule and on demand, into a folder chosen in the UI (default `var/backups`); new archives are read back right away and can be test-restored into a scratch database (`yamm-restore --verify`, "Prüfen" in the UI); restoring is the command `yamm-restore`; `yamm-reset` empties the database (safety backup first, CNN embeddings kept unless `--embeddings`). Database maintenance (embeddings of images removed more than `<Maintenance> PruneAfterDays` ago — the CNN embeddings stay bound to the file path, not the catalog image — then the entries of removed files that are gone for good, `VACUUM (ANALYZE)` and rebuilding an HNSW index once `<Maintenance> ReindexThreshold` of its vectors changed, counted by triggers in `vector_index_churn`) is scheduled per catalog (`catalog_info`, set in the catalog dialog); the server runs the due ones of all catalogs on its queue "Wartung" (`/api/maintenance`); `yamm-db status|analyze|vacuum|prune|reindex|compact|maintain` does it by hand (`compact` = `VACUUM FULL`, only without a server).
4. `upscaler`:
   - Standalone module calling `Upscayl CLI` / Vulkan binaries via Python `subprocess`.
   - MUST NOT rely on direct PyTorch/ROCm execution due to AMD RX 5500 Vulkan execution model.
   - Command pattern wrapper around Vulkan executables (e.g., `-g 0` for RX 5500 GPU targeting).
   - Catalog images are upscaled next to their original (`bild_x2.jpeg`, same format); the catalog image then points to the result and remembers the original (`original_*`), which can be restored. Deleting keeps the original unless "Original mit löschen" is ticked. With file protection results go to `<Upscaler> OutputDir` instead.
   - Videos of catalogs of type "Digital Art" (`Feature.VIDEO_UPSCALE`, not "Gemischt") are upscaled with Video2X (`video2x.exe`, Vulkan, `realesr-animevideov3`; `upscaler/video.py`, `thumbnail_viewer/video_upscale.py`, `specs/videoskalierung.md`) to 1280 on the long side: the smallest AI factor (2 or 4) that gets there, then scaled down to exactly that, aspect ratio kept; YAMM encodes the final `<stem>_x<n>.mp4`, which then stands for the catalog video like an upscaled image.
   - `yamm-upscale-agent`: a small HTTP service running where the GPU is (here: natively on Windows, a clone in `C:\applications\upscale-agent` started by the scheduled task "YAMM Upscale-Agent" from `docker/upscale-agent/install-windows.ps1`, config `config\upscale-agent.json`; running it in WSL is only the alternative) that upscales images and videos (`/videos` tasks) for the YAMM container (which cannot start the Windows binary or reach the GPU); clients set `<Upscaler> AgentUrl` (container: `YAMM_AGENT_URL`), upload the image and get the result back over HTTP (no shared folders); `<Upscaler> AgentToken` on both sides secures it.
5. `duplicate_finder`:
   - Finds visual image duplicates among catalog images; integrated into the `thumbnail_viewer` (Duplikate tab, `/api/duplicates`) like `prompt_manager`: the module provides the router and the scan service, the app hosts it under one address. Duplicates are deleted through the catalog (trash folder with sidecars).
   - Variants (`specs/varianten.md`): images of a variant folder of the catalog (`variant_dirs`) or of one variant group (`catalog_variants`) are not paired with each other by the scan; a copy elsewhere still is.
   - Uses `imagededup` with CNN/ResNet-50 feature extraction (`CNNEval`).
   - Feature vectors (1024-dimension) are stored in PostgreSQL using `pgvector` in half precision (`HALFVEC(1024)`, HNSW with `halfvec_cosine_ops`; index scans search `hnsw.ef_search` ≥ 200 deep, `shared/vector_search.py`).
   - New catalog images are analysed (embeddings only) in a background job after each import (`<Duplicates> AutoAnalyse`, needs the `ml` extra; `yamm-analyse` in a terminal), so the similar-image search knows them.
   - Search execution supports both SQL-level cosine distance query (`<->` / `cosine_distance`) for single image lookup, and `imagededup.methods.CNN.find_duplicates()` for batch folder scans.
6. `semantic_search`:
   - SigLIP 2 vectors (768, pgvector) of catalog images (`clip` extra, CPU): search by content, similar content, tag suggestions (per selection or per image; also from the prompt and, with `name_tags`, from the file name), a taste profile (logistic regression on ratings/rejects → probable favourites/rejects among unrated images, `taste.py`) series outliers (`outliers.py`) and topics (k-means clusters of the vectors, tab "Themen", `clusters.py`); hosted by the `thumbnail_viewer` (`/api/search`).
7. `captioner`:
   - Only catalogs of type "KI-Bilder" and "Gemischt" offer it (`Feature.CAPTIONER`); for "Digital Art" and "Fotografie" every part of it is hidden and refused.
   - A small vision-language model (default Qwen3-VL 2B via `transformers`, CPU, `clip` extra) writes titles and descriptions of catalog images into their fields, optionally with the linked prompt as a hint; background job on its own queue, hosted by the `thumbnail_viewer` (`/api/captions`, `<Captions>`).
   - The same model proposes tags for images from the catalog's most used tags (`tag_proposals`, shown among the tag suggestions, never applied by itself; `captioner/tagging.py`).
   - The same model suggests names for topics from a sheet of typical images, ranked by SigLIP (`image_clusters.suggestions`, taken over by a click; `captioner/topics.py`).
   - The same model converts an image's prompt for SDXL, Midjourney or Flux (`prompt_manager/convert.py`: mechanical parts in code, wording by the model); results are stored as proposals beside the image (`prompt_suggestions`), never in the sidecar.

8. `name_tagger`:
   - Tags from file and folder names (`specs/namen.md`; feature `name_tags` of the catalog types "Digital Art" and "Gemischt", tab "Namen", `/api/names`): folder rules say which level names artists, series or characters; names are proposed from these folders and the existing tags, and only approved names give tags (source `name`, after every import; a tag removed by hand is not given again, `catalog_name_tags`). `matching.py` holds the rules without database, `names.py` the list and the tagging; hosted by the `thumbnail_viewer`.
   - The tab "Artists" (`specs/artists.md`, `artists.py`, `/api/artists`) shows every tag right below `artist` as a card (cover, figures, search, letter bar, sorting, pinning); only the cover chosen by hand and pinning are stored (`catalog_artists`, they follow renamed and merged tags); a rejected image is never a cover. The tab "Figuren" (`specs/serien-figuren.md`) shows the works (approved series names, called "Werke" in the UI) and their characters the same way; `catalog_artists` holds cover and pinning of every card. The filter bar's name field (`specs/artist-filter.md`) fills the filter fields `artists` and `works` (works and characters): each any of them, sub-tags included, ANDed with each other and the tags.

### 3. CODING CONVENTIONS & GUIDELINES
- Always write type-hinted, clean Python 3.15 code.
- Manage all dependencies exclusively via `uv`.
- Keep API endpoints modular and decoupled from underlying CLI tools or ML engines.

### 4. COMPLIANCE & PEP STANDARDS
- **PEP 8 & PEP 257:** Strict adherence to Python code formatting and docstring conventions.
- **Modern Type Annotations (PEP 484, 585, 604):** Mandatory strict type hinting across all modules. Use standard collections and union operators (e.g., `list[Path]`, `str | None`).
- **Project Configuration (PEP 621, 735):** All dependencies, tools, and metadata must be defined in `pyproject.toml` using `uv`.
- **Formatting/Linting Tooling:** Code generated by the agent must comply with `ruff` rules (Ruff replaces Flake8, Black, and isort).
