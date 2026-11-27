# Udemy Downloader

A small Python app that downloads courses your own account is entitled to access from a Udemy Business portal, using cookies exported from your logged-in browser. It has both a desktop GUI and a CLI.

> Use this only for content your account is entitled to access, and keep offline copies private. DRM-protected lectures are detected and skipped; nothing here bypasses access controls.

## Quick start

### 1. Set up once

One shared script works on Windows and macOS. It creates a project-local `.venv`, installs the requirements, and verifies the installation.

```powershell
# Windows
python setup.py

# macOS
python3 setup.py
```

To set up and open the GUI in one step, add `--launch`:

```powershell
python setup.py --launch      # Windows
python3 setup.py --launch     # macOS
```

`imageio-ffmpeg` supplies an ffmpeg binary automatically; an `ffmpeg` on `PATH` also works. You can point to a specific binary with `config.json` → `ffmpeg_path` or `--ffmpeg`.

### 2. Activate the environment

The setup script installs dependencies into `.venv`, not your system Python. Activate it before running the CLI directly:

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate
```

If PowerShell blocks activation, use the interpreter directly instead:

```powershell
.\.venv\Scripts\python.exe udemy_dl.py check-cookies
```

On macOS, that equivalent is `.venv/bin/python udemy_dl.py check-cookies`.

### 3. Export your cookies

The app reads `cookies.json` in browser-extension JSON format: a list of objects with `name`, `value`, `domain`, `path`, `expirationDate`, and so on.

1. Log in to **your** portal in Chrome, Edge, or Firefox, for example `https://ltm.udemy.com`.
2. Export cookies for that site with an extension such as **Get cookies.txt LOCALLY** or **Cookie-Editor** in JSON format.
3. Save the export as `cookies.json` in this project folder, replacing the existing file.
4. Verify it:

```powershell
python udemy_dl.py check-cookies
```

This prints cookie names, domains, and expiry only — never cookie values. Host-only cookies such as those on `ltm.udemy.com` are preserved, so all requests go to the same portal host.

Session cookies expire when you log out of the browser. Re-export `cookies.json` when that happens.

### 4. Open the GUI

```powershell
python udemy_gui.py
# or
python udemy_dl.py gui
```

The GUI loads your enrolled courses automatically from the portal in the **Portal domain** field.

### 5. Download a course from the dropdown

1. In **Enrolled course**, pick any course from your account. Choosing it fills the course URL automatically.
2. Check **Portal domain**. It is filled from the link, but you can edit it and click **Refresh courses** for another portal such as `acme.udemy.com`.
3. Choose your options:
   - **Quality**: `best`, `worst`, or a maximum height such as `720`.
   - **Prefer**: `mp4` (default) or `hls` when only streams are available.
   - **Workers**: number of lectures downloaded at once; default `5`.
   - **Subtitles**: saves `.vtt` files beside videos; on by default.
   - **Embed subtitles**: muxes captions into the MP4.
   - **Resume**: continues partial downloads; on by default.
   - **Chapters / Lectures**: optional filters, e.g. `1-3` or `35747662,1-4`.
4. Click **Estimate size** if you want the full-course size before downloading.
5. Click **Download whole course**.

You will see an overall progress bar, an indeterminate activity bar for checks/estimates, and five live per-lecture bars with percentages, speed, and status. **Stop** finishes the current lecture and then halts.

### 6. Find your files

Files are written under the project-local `downloads` folder:

```text
downloads/
  Building a Processor with Verilog HDL from Scratch/
    01 - Adding Arithmetic Unit/
      002 - Agenda.mp4
      002 - Agenda.vtt
```

Relative paths are resolved from this project folder, even if you launch the GUI from elsewhere. Settings are saved in `gui_settings.json`.

### 7. Re-run safely

Resume is on by default:

- Progressive MP4 downloads continue from `.part` files using HTTP Range.
- HLS downloads cache segments in `.playlists/` and only fetch missing ones.
- Finished lecture IDs are stored in `downloaded.txt`.

Just select the same course and download again. Use **Force** in the GUI or `--force` in the CLI only when you intentionally want to overwrite existing files.

## GUI guide

| Control | What it does |
| --- | --- |
| **Enrolled course** | Pick a course your account is subscribed to; sets the course URL automatically. |
| **Refresh courses** | Reloads the enrolled list after changing cookies or portal domain. |
| **Course / lecture link** | Paste any course or lecture URL. Click **Paste** to read it from the clipboard. |
| **Portal domain** | Host used for all API and media requests. Edit for another Udemy Business portal. |
| **Cookies file / folder** | Choose a `cookies.json` file or a folder containing `cookies*.json`. |
| **Refresh cookies** | Validates the current cookies and reloads the enrolled course list. |
| **Output folder** | Destination root; defaults to `downloads`. |
| **Quality / Prefer** | Video quality and preferred source type. |
| **Workers** | Parallel lecture downloads, `1`–`8`, default `5`. |
| **Chapters / Lectures** | Restrict the download to indices, ranges, or lecture IDs. |
| **Estimate size** | Estimates bytes for the full course at the selected quality. |
| **Check cookies** | Logs cookie names/domains/expiry and validates them. |
| **List lectures** | Prints chapters and lectures for the selected course. |
| **Download whole course** | Previews, estimates, then downloads the selected course. |
| **Stop** | Cancels after the current lecture completes. |
| **Clear log** | Clears only the event log; never prints cookie values. |

## CLI guide

Run these after activating `.venv`, or replace `python` with `.venv\Scripts\python.exe` (Windows) / `.venv/bin/python` (macOS).

```powershell
# One command: paste any course/lecture link to download the entire course
python udemy_dl.py "https://ltm.udemy.com/course/building-a-processor-with-verilog-hdl-from-scratch/learn/lecture/35747662#overview"

# Same thing, explicit form
python udemy_dl.py download --all "<pasted link>"

# List chapters and lectures (the * marks the lecture from your URL)
python udemy_dl.py info "https://ltm.udemy.com/course/building-a-processor-with-verilog-hdl-from-scratch/learn/lecture/35747662#overview"

# Preview what would be downloaded
python udemy_dl.py download "<URL>" --dry-run

# Whole course, best available quality
python udemy_dl.py download "<URL>"

# Chapters 1-3, 720p max, with subtitles, 4 lectures at once
python udemy_dl.py download "<URL>" --chapter 1-3 --quality 720 --subtitles --workers 4

# One lecture by ID, overwrite existing file
python udemy_dl.py download "<URL>" --lecture 35747662 --force
```

`--lecture` accepts lecture IDs (`35747662`) or lecture indices/ranges (`1-4`). Chapter filters use indices.

### CLI options

| Option | Meaning |
| --- | --- |
| `--output DIR` | Destination root (default `downloads`) |
| `--quality VALUE` | `best`, `worst`, or a maximum height like `720` |
| `--prefer mp4\|hls` | Source type preferred at equal quality (default `mp4`) |
| `--chapter SPEC` | e.g. `1-3,5` |
| `--lecture SPEC` | e.g. `35747662,1-4` |
| `--workers N` | Lectures downloaded in parallel (default 5) |
| `--subtitles` / `--no-subtitles` | Save VTT captions next to the video (on by default) |
| `--embed-subtitles` | Mux captions into the MP4 |
| `--resume` / `--no-resume` | Resume partial files and skip finished lectures (on by default) |
| `--all` | Download every video in the course, with subtitles |
| `--force` | Ignore archive and existing files |
| `--dry-run` | Print the plan without downloading |
| `--archive FILE` | Lecture ID ledger (default `downloaded.txt`) |
| `--config FILE` | Alternate config file |
| `--cookies FILE` | Alternate cookies file |

Defaults live in `config.json`, including the output template:

```text
"{course_title}/{chapter_index:02d} - {chapter_title}/{lecture_index:03d} - {title}"
```

So files land in `downloads/<course name>/<chapter>/<video>.mp4`, with subtitles beside each video.

## How it works

1. Parses the course/lecture URL and keeps the portal host.
2. Loads your enrolled courses from `/api-2.0/users/me/subscribed-courses/`.
3. Resolves the numeric course ID from the page (`__NEXT_DATA__`, `courseId`, etc.).
4. Fetches `/api-2.0/courses/{id}/cached-subscriber-curriculum-items/` for chapters and lectures.
5. Fetches `/api-2.0/users/me/subscribed-courses/{id}/lectures/{lid}/` for the video asset, captions, and DRM flag.
6. Prefers progressive MP4; otherwise filters the HLS master playlist to the requested quality and lets ffmpeg remux it to MP4.
7. Saves subtitles by default as `<video name>.vtt` beside the MP4, with retries and locale fallback.
8. Resumes partial downloads via `.part` + HTTP Range or cached HLS segments, and records finished lectures in `downloaded.txt`.
9. Estimates size with HTTP `HEAD`/Range for MP4 and HLS playlist bandwidth × duration for streams.

Errors such as expired cookies (401/403), CAPTCHA challenges, missing entitlement, non-video assets, and DRM are reported per lecture rather than aborting the whole course.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| No enrolled courses in the dropdown | Check **Portal domain**, click **Refresh courses**, and re-export cookies. |
| `401` / `403` or “access denied” | Your session expired. Log in again in the browser and replace `cookies.json`. |
| CAPTCHA challenge | Solve it in the browser, then re-export cookies. |
| “DRM-protected lecture” | Skipped intentionally; no bypass is attempted. |
| “not a video asset” | The item is an article/quiz/file, not a lecture video. |
| Download restarts from zero | Keep `.part` and `.playlists/`; do not use `--force` unless overwriting. |
| Wrong portal / wrong account | Edit **Portal domain** and use the cookies exported from that site. |
| ffmpeg unavailable | `imageio-ffmpeg` is installed by setup; otherwise set `ffmpeg_path` in `config.json`. |

Cookie values are never printed in logs.

## Tests

After activating `.venv`:

```powershell
python -m unittest discover -s tests
```
