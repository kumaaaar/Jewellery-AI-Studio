# Jewellery AI Studio

Upload a jewellery photo → the app reads the tag and writes a **listing brief** → an employee checks and
corrects it → **six image prompts** are written from the client's two fixed prompt files → six listing
images are made → details go to an Excel catalogue. Login ID + password, no public sign-up.

Built so you can develop with **no API key** (mock / Ollama) and later switch to Gemini by editing `.env`.

## Run it

**Windows (PowerShell), one line at a time:**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1        # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
copy .env.example .env             # development defaults: mock for everything
python scripts/create_user.py kumar --admin    # asks for a password, once
streamlit run app.py
```

**Mac / Linux:**
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python scripts/create_user.py kumar --admin
streamlit run app.py
```

Next time: activate the environment, then `streamlit run app.py`.

Tests (no Streamlit or key needed): `python -m pytest -q tests`

## Accounts

- The **first admin** is created with `python scripts/create_user.py <id> --admin`.
- Anyone can use *Request an account* on the login page. Nothing works until an admin approves it
  on the **Admin** page (sidebar shows "Admin (n waiting)").
- Admins can also create accounts directly, deactivate/activate, reset passwords, and change roles.
  The only active admin can't be deactivated or demoted.

## Free options (no API key)

| Job | Free choice | Honest expectation |
|---|---|---|
| Read the tag (weights, purity) | **RapidOCR**: `pip install -r requirements-ocr.txt` (installs `rapidocr` + `onnxruntime`; if pip can't find a matching version, use Python 3.12 for the `.venv`). Sidebar then shows "Tag OCR: on" | Good on clear printed tags. Numbers it finds replace the AI's guesses. Check the numbers anyway. |
| Understand the photo, write the brief and prompts | **Ollama** vision model, `VISION_PROVIDER=ollama` | `qwen2.5vl:3b` (or `:7b` if your PC has the RAM) follows the instructions best. **moondream** is tiny and fast but only good at short captions: expect poor briefs and prompts. |
| Make the six images | **ComfyUI**, `IMAGE_PROVIDER=comfyui` | Needs a good GPU and an image-*editing* workflow. Free local models often change the jewellery (stones, shape), which is a failed image for a shop. Use for experiments, not for listings. |

```bash
ollama pull qwen2.5vl:3b        # or: ollama pull moondream
```
`.env`: `VISION_PROVIDER=ollama`, `OLLAMA_MODEL=qwen2.5vl:3b`. Ollama reads photos but cannot make images.

**ComfyUI:** start ComfyUI, build or download an image-to-image workflow, export it with *Save (API format)*
(enable Dev mode in its settings), and replace values with the markers `__PROMPT__` (text),
`__IMAGE__` (product photo), `__IMAGE2__` (model photo, if used), `__SEED__`. Save it as
`comfyui_workflow.json` next to `app.py` and set `IMAGE_PROVIDER=comfyui`. The app uploads the photos,
runs the workflow and takes the first image it produces.

## Going live with Gemini

```
VISION_PROVIDER=gemini
IMAGE_PROVIDER=gemini
GEMINI_API_KEY=...                         # the owner's key; never commit .env
GEMINI_VISION_MODEL=gemini-3.8-flash       # reads photos, writes brief/prompts
GEMINI_IMAGE_MODEL=gemini-nano-banana-2.1  # makes the images ("Nano Banana")
```
Model names were current in Google's docs on 1 Dec 2026 but Google renames them often: check
https://ai.google.dev/gemini-api/docs/image-generation before relying on them. The image code uses
Google's newer "Interactions" request and falls back to the older route; it has only been tested
against a fake server, not the real service.

## Layout

```
app.py                  Streamlit pages: Process, Catalogue, Reference photos (login first)
studio/prompts/         the client's two FIXED prompts + extract_tag.txt (reads weights off the tag)
studio/providers/       mock, ollama, gemini, comfyui: swapped by name in .env
studio/ocr.py           free tag reading (RapidOCR) + weight/purity rules
studio/brief.py         parse the brief, size class from weight (Small <3 g, Medium 3-8 g, Large >8 g)
studio/writer.py        six prompts; enforces the source-of-truth sentence and the fixed ending
studio/pipeline.py      photo -> brief -> prompts -> six tiles (skips what lacks its reference photo)
studio/db.py, auth.py   SQLite, users, salted PBKDF2 passwords, lock-out after 5 wrong tries
studio/export.py        catalogue.xlsx
tests/                  12 tests, incl. a fake Ollama server
```

## The six tiles and what each needs

| # | Tile | Needs |
|---|---|---|
| 1 | Main image | the photo |
| 2 | Feature photo | the photo (see "not built yet") |
| 3 | Lifestyle home | model photo for that category + size class |
| 4 | Size and scale | width and height in mm, measured by the employee |
| 5 | What's in the box | the store's box photo (used as it is) |
| 6 | Lifestyle on the go | model photo, as tile 3 |

A tile without what it needs is skipped and the page says why. Upload photos once under *Reference photos*.

## Not built yet

- **Image quality is unproven**: only mock images were produced. Test Gemini on 10-20 real photos.
- **Gemini and ComfyUI code have never run against the real services** (fake-server tests only).
- **Everyone sees all products** (not private per user). Admins can delete anything; employees only their own.
- **Refreshing the browser signs you out** (login lives in the page session). Your work stays saved.
- **No image QC / auto-retry**, no regenerate-one-tile button.
- **Tile 2 is just the photo**: the labelled zoom-circle infographic is not composed.
- **No Google Drive / Sheets sync**, no admin page for creating users (use the script), no PostgreSQL,
  background queue or deployment files (plan: Ubuntu VPS + Caddy).
- **The Streamlit page itself has not been run** (Streamlit wasn't installable where this was built);
  the logic under it is tested.
- Prompts are fixed files: editing them means editing `studio/prompts/`, not the UI.

## Notes on the client's prompts

They are used verbatim. Things worth raising with the client: the brief asks the model to invent a
customer **QUOTE** (exported as "Tagline"; don't present it as a real review), a guessed **BOX**
list (the employee should correct it), and an estimated **SIZE** (tile 4 only uses the mm values the
employee types in).
