# Qur'an TikTok Generator

Makes vertical videos (TikTok, Reels, Shorts) of Qur'an recitations: the Arabic
text, a translation, the verse number and the reciter's name, timed to the
recitation, over background footage of your choice.
See the results on [@quran_2_listen](https://www.tiktok.com/@quran_2_listen)
and [@heartfeltrecitations](https://www.tiktok.com/@heartfeltrecitations).

Everything is driven by data files: **adding a recitation or a new video never
requires touching code.** There's a desktop app (below) and a command line.

> **Windows only for now.** Rendering works anywhere Python and ImageMagick run,
> but uploading (Brave profiles), the Explorer buttons and the shortcuts are
> Windows-specific.

---

## Quick start

You need [Python 3.10+](https://www.python.org/downloads/) and
[ImageMagick 7](https://imagemagick.org/script/download.php#windows) (it draws
the text). FFmpeg comes with the Python packages.

```powershell
git clone https://github.com/9iiota/quran-tiktok-generator.git
cd quran-tiktok-generator
python -m venv .venv
.venv\Scripts\activate
pip install -e .
qtg check
qtg gui
```

`pip install -e ".[harvest,dev]"` also installs the optional parts: `qtg
harvest` (cutting clips from long videos) and the tests. Keep the `-e`: the app
reads its recitations and settings from the folder you cloned.

On the first run `settings.yaml` is created from `settings.example.yaml`. It
holds your accounts, fonts, colours and video settings; change it in the app's
Settings page or by hand. It is never committed, so updating the code with
`git pull` keeps your settings.

ImageMagick is found automatically. If it isn't, set `imagemagick:` in
`settings.yaml` to the full path of `magick.exe`.

### What you add yourself

The repository holds the **text and timing** of over 200 recitations
(`assets/surahs/<Reciter>/<Surah (chapter.verses)>/`: `chapter.csv`,
`Markers.csv`, `videos.yaml`), but not the audio or any footage:

1. **Audio**: put the recording in its recitation folder as `audio.mp3` (or
   `audio.wav`). `qtg check` marks the recitations that are still missing it.
   Or add your own recitation; see [Adding a recitation](#adding-a-recitation).
2. **Background footage**: put videos in `assets/background_clips/my_clips/`
   (any folder works; point `clips:` in `settings.yaml` at it). Only use footage
   you're allowed to post. `qtg harvest` can cut a long video into clips.
3. **Timing** for new recitations comes from markers exported from
   [Adobe Audition](#adding-a-recitation) as `Markers.csv`. The app's **Lines &
   markers** page then shows every line next to its marker time.

`python -m qtg ...` works everywhere `qtg ...` does; the rest of this README
uses `python -m qtg`.

---

## The app (GUI)

```powershell
python -m qtg gui
```

Or click **Qur'an TikTok Generator** in `shortcuts\` (right-click → **Pin to
taskbar**; it starts without a terminal window). Everything the commands below
can do, in one window:

- **Make**: pick reciter → recitation → video (or other verses), account,
  continuous footage, quick preview, keep real duration, a **background video,
  this time only** (one file as the whole background from a start second,
  without adding it to `videos.yaml`; with a random pick, only videos short
  enough for it are picked), and **Make a random
  video** with the same "least made first" chances (or **Don't track**). Renders
  run in the background with a progress bar; queue several at once. **Cancel**
  on a video's card removes it from the queue, or stops it (within a second, or
  right after the short audio step) and deletes the half-written files. In the
  terminal, Ctrl+C does the same.
- **Review**: when a video is ready its card offers **Review**: watch it in the
  app, then **Upload to TikTok** (Brave profile + Explorer + caption on the
  clipboard), **Again** with new footage, **Delete**, or **Done**. The **Count in
  random history** switch is on for random picks and off for videos you chose.
  Nothing plays or pops up by itself.
- **Library**: every recitation with a status dot (green = ready, amber = no
  markers yet, red = problem). **Files** opens the recitation's folder in
  Explorer, or `chapter.csv`, `Markers.csv` or the audio in their own app;
  **Reload files** reads them again after you changed them outside the app
  (the Make page and failed renders have a folder button too). **Lines & markers** edits `chapter.csv` next to
  each line's marker time: split (copies the line below for you to trim), move,
  delete, play a line's audio, auto-number verses, and a warning when markers
  and lines don't match. **Videos** edits `videos.yaml` as forms. **Check** runs
  the checks. **New recitation** creates a folder from an audio file.
- **Random history**: counts and chances per account, +/− per video, undo.
- **Made videos**: everything in `output/`, to watch, upload or delete later,
  or to make again: **Same footage** re-renders it with the same clips, cut,
  account and options but the current text from `chapter.csv` (handy after
  updating the Arabic or fixing a translation); **Open in Make** jumps to the
  Make tab with everything preset, plus a **Reuse that video's footage** switch,
  so you can change options first. Each video's `.plan.json` records how it was
  made; for older videos this is worked out from the file name and footage.
  Same footage needs the same number of lines: if you split or merged lines
  since, make it with new footage instead. **Check lines & verses in the
  library** opens the video's recitation on its Lines & markers tab, scrolled to
  that video's lines (highlighted).

The account selector at the top right applies everywhere; the menu next to it
changes the app's style (five dark and four light ones). Saving `videos.yaml`
from the app rewrites the file, so comments in it are not kept; edits that
wouldn't load (a typo in the verses, a verse from another chapter) are refused
and the file is left as it was. If the app window can't start it opens in Brave
instead (`--browser` forces that); problems are logged in `.cache\gui.log`.

## Everyday use

```powershell
python -m qtg make                          # pick reciter > recitation > video from a list
python -m qtg make mossad ankabut 54-57     # search words + verses
python -m qtg make luhaidan waqiah --all    # every video of a recitation
python -m qtg make mossad ankabut 54-57 --account dutch
python -m qtg make ... --preview            # fast low-quality encode to check timing
python -m qtg make ... --continuous         # footage not cut at every line, just this once
python -m qtg make ... --dry-run            # print the timeline only, no rendering
python -m qtg make --again                  # the last video you picked again, new footage
python -m qtg make --random [words]         # a random video, favouring ones made least often
python -m qtg make --random --no-track      # a random video, all equal chances, not counted
python -m qtg stats [--list]                # how often --random made each video
python -m qtg count --undo                  # take back the last counted random video
python -m qtg shorten [video.mp4]           # lower the header duration of a long video
python -m qtg upload [video.mp4]            # TikTok upload page in the account's Brave profile
python -m qtg profiles                      # Brave profiles and which account uses which
python -m qtg settings                      # show the global settings
python -m qtg settings min_clip_duration 1.5  # change one ('off' for an empty value)
python -m qtg settings min_clip_duration --reset  # back to the default (no name: all, after asking)
python -m qtg batch queue.txt               # one query per line, e.g. "mossad ankabut 54-57"
python -m qtg list [words]                  # recitations and their videos
python -m qtg show mossad ankabut           # line numbers, marker times, videos
python -m qtg check [words] [--text]        # validate everything (run after editing files)
python -m qtg arabic --old                  # recitations still using the older Arabic spelling
python -m qtg arabic luhaidan imran 3.16    # preview the new Arabic for one; add --apply to save
python -m qtg translate [words] -l nl       # add a missing translation column
```

### One-click shortcuts

`shortcuts\make heartfelt continuous.bat` runs
`make --random --continuous --account heartfeltrecitations` in the project
folder with its own Python; when a video is done, press a key to make another. Next
to it is a shortcut (`Make heartfelt continuous.lnk`): right-click it →
**Pin to taskbar** (on Windows 11 you may need **Show more options** first).

For another command, copy the `.bat`, change the `-m qtg make ...` line, then
make a shortcut to it: right-click the `.bat` → **Show more options** → **Create
shortcut**, open the shortcut's **Properties** and put `cmd.exe /c ` in front of
the **Target** (Windows only pins shortcuts to programs), then pin it.

### Random videos

`make --random` picks from every video in every `videos.yaml` (a recitation
without a list counts as one video of the whole recitation). Search words narrow
it down: `make --random luhaidan` only picks Muhammad Al-Luhaidan videos.

It keeps count per account in `random_history.json`, so the videos even out over
time: a video made one more time than the least-made videos has **25%** of their
chance (4× less likely), two more times 6.25%, and so on. Change it with **Chance
once made** on the Settings page, `python -m qtg settings repeat_chance 0`, or
`random: repeat_chance:` in `settings.yaml`. **0%** means strictly in turn: a
video is only picked again once every other video has been made as often (videos
set to "never pick" don't count). **100%** ignores the history. A pick is
counted once, when you keep the video: deleting it with `d` doesn't count, `a`
(new footage) doesn't count twice, and `--dry-run` never counts.
`python -m qtg stats` shows the counts and chances (`--account`, `--list`).

`--no-track` picks with equal chances for every video, ignoring the counts, and
doesn't record anything.

Videos you make yourself (a normal `make`, or `--again`) can count too: after you
keep one, it asks `Count it in the random history for '<account>'?  [y/N]`.
Enter means no. It only asks for videos `--random` could pick (listed in
`videos.yaml`, or the whole recitation when there's no list), and not after `d`,
with `--no-review` or in `batch`.

Changed your mind about a pick counting?

- right after making it, answer **n** ("done, but don't count it") at the review
  question;
- later: `python -m qtg count --undo` takes back the most recently counted pick
  (run it again for the one before, and so on);
- or fix any video's count directly: `python -m qtg count luhaidan imran 135-136
  --add -1` (or `--set 0`; `--account` for another account). Without `--add`/`--set`
  it just shows the count.

Never want a video picked at random? **Never pick** next to it on the Random
history page (or `python -m qtg count <words> <verses> --never`, undo with
`--allow`) gives it a 0% chance, for every account and also with `--no-track`.
You can still make it yourself whenever you like.

### Reviewing and uploading

When a video is ready the terminal beeps and asks (nothing pops up, so it waits
until you're ready):

```
Happy with it?  [p] play  [u] upload  [a] again with new footage  [d] delete  [Enter] done
```

(After `make --random` it also offers **[n]**: done, but don't count it.)

- **p** plays it in your video player (as often as you like).
- **u** opens Brave on the TikTok upload page, in the Brave profile of that
  account, opens Explorer with the video selected so you can drag it onto the
  page, and copies the caption so you can paste it with Ctrl+V. Nothing is
  posted automatically. The caption comes from the video's name:
  `Al-An'am (6.160-165) - Maher Al-Muaiqly - quran_2_listen en ....mp4` becomes
  `Al-An'am (6:160-165) - Maher Al-Muaiqly` (without the reciter for Unknown
  ones). Change it with `caption:` / `caption_without_reciter:` under `upload:`
  in `settings.yaml` (fields `{surah} {chapter} {verses} {reciter}`, so you can
  add hashtags), or turn it off with `copy_caption: false`.
- **a** makes the same video again with new random footage (and asks again).
- **d** deletes the video (close the player first), then offers **a** again.

The profile is the one with the same name as the account (your Brave profile
`quran_2_listen` for the account `quran_2_listen`). For other accounts set
`browser_profile:` in `settings.yaml`; `python -m qtg profiles` shows the names.
To upload later: `python -m qtg upload` (newest video) or
`python -m qtg upload "output/dutch/....mp4"`.

Settings under `upload:` in `settings.yaml`: `autoplay: true` plays the video
right away, `beep: false` silences the beep. Turn the question off with
`--no-review` or `review: false`; `batch` never asks.

### Loudness

Some recordings are much quieter or louder than others, so every video's audio is
brought to the same loudness: **-14 LUFS**. Only the part used in the video is
measured, and it's turned up or down by one fixed amount, so the recitation keeps
its natural dynamics. A limiter keeps peaks from distorting. Your audio files are
never changed.

Change it with **Loudness** on the Settings page or `loudness:` under `video:` in
`settings.yaml` (per account if you like): closer to 0 is louder, `null` turns it
off. Videos you already made keep their old audio until you make them again.

### Long videos and TikTok muting

TikTok sometimes mutes Qur'an recitations longer than a minute. Videos of 60s or
longer therefore get **59s written as their duration in the MP4 header** right
after rendering (this replaces the separate video-metadata-editor script). Only
that header value changes; the audio and video are untouched and play at full
length. Settings under `video:` in `settings.yaml`, per account if you like:
`metadata_duration: 59` (`null` = off) and `metadata_duration_from: 60`.

- `--keep-duration` on `make` skips it for one video.
- `python -m qtg shorten [video.mp4]` does it for an existing video (the newest
  one by default); `--seconds 5` writes another value, `--restore` puts the real
  duration back.

### Output

Videos are written to `output/<account>/`; the program never deletes or
overwrites anything in there (only `d` above does, when you choose it). After
every video the commands to make it again are printed:

- **new footage:** `python -m qtg make --again` repeats your last pick (also the
  account, `--name` and `--continuous`; flags you add now take priority), or use
  the printed `make "Reciter" "Folder" verses` command, which keeps working later.
- **same footage:** next to every video there is a `.plan.json` file with the
  background footage that was used; the printed command with
  `--plan that-file.plan.json` re-renders the exact same video (for example after
  fixing a typo in a translation). `--seed 123` gives the same random choices again.

---

## Background clips from a movie (harvest)

Instead of scrubbing through a movie in Premiere, let `harvest` find the shots
worth using: it splits the movie at every cut, leaves out still, dark, too short
and text/credits shots, and uses CLIP (an image model) to leave out people and
animals. When only one side of a shot is free of people, the clip is cropped to
that side.

```powershell
python -m qtg harvest "F:\movies\Film\Film.mp4" --to anime
```

1. The first run analyzes the whole movie (about 5-15 minutes for a feature
   film; the result is cached, so changing a threshold later is instant).
2. The clips are cut into `assets/background_clips/anime/_review/` as
   `Film (1).mp4`, `Film (2).mp4`, ... and `review.html` opens, with every clip
   playing.
3. Delete the clips you don't want from `_review` (in Explorer), then move the
   rest into the clip folder:

```powershell
python -m qtg harvest --accept anime
```

In the app, the **Background clips** page does the same with a preview of every
clip: pick a movie, click a clip to reject it, change the crop or trim it, move
the filter sliders (instant once the movie is analyzed), then **Save** puts the
kept clips straight into the clip folder you choose.

The **Clip folders** page shows every clip in every clip folder as a still
(made once, cached in `.cache/clip-thumbs`); hover to play it, double-click (or
the corner button) to watch it full size, with ← → to browse and D to disable.
Click a clip to disable it: it stays in the folder but is never used as footage
(it's listed in that folder's `disabled.txt`; delete a line there to use it
again, or click it again in the app). At least one clip per folder stays in use.

Too much or too little? See what it would cut with `--list`, then adjust:
`--min-motion 0.01` (only clearly moving shots), `--people 0.15` (stricter about
people), `--min-length 3`, `--max-length 10`. Add `--replace` to cut a movie again
while its clips are still waiting in `_review`. The defaults live under
`harvest:` in `settings.yaml`. Several movies at once:
`python -m qtg harvest movie1.mp4 movie2.mkv --to anime --no-open`.

A person detector (YOLOX-s, downloaded once, 35 MB) also looks for single people and
animals, including small and distant ones; clips are cropped away from them or left out.
Motion is measured per part of the picture, so people moving next to a still picture
don't count as motion.

CLIP runs on the GPU through DirectML (`onnxruntime-directml`, any DirectX 12
card). The first run converts the model, which needs PyTorch and OpenCLIP once:

```powershell
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install open_clip_torch onnx
```

(`--no-people` skips CLIP entirely: much faster, but more clips to delete.)

---

## Adding a recitation

1. **Create the folder** (downloads the verse text and translations):

   ```powershell
   python -m qtg new "Fatih Seferagic" mulk 1-30 --audio C:\Downloads\mulk.mp3
   ```

   This creates `assets/surahs/Fatih Seferagic/Al-Mulk (67.1-30)/` with
   `audio.mp3`, `chapter.csv` (one row per verse, Arabic + every language in
   `settings.yaml`) and a starter `videos.yaml`.

   Or create the folder by hand (named
   `Surah (chapter.first-last)`), drop the audio in and just run `make` on it.
   The first run creates `chapter.csv` and `videos.yaml`, then stops with the
   next steps (markers, splitting the text); run `make` again once those are
   done. `python -m qtg init` does the same first step for every new folder at
   once. Use `Unknown` as the reciter folder to hide the reciter's name in the
   video. `make --random` skips folders until they have both `chapter.csv` and
   `Markers.csv`.

2. **Split verses into lines** in `chapter.csv`, the way they should appear on
   screen. Insert rows and leave the `verse` cell empty on every extra line of a
   verse, then split the translation to match. If you'd rather not care about
   the `verse` column at all, leave it empty everywhere and run
   `python -m qtg number <words>`: the lines are matched against the Qur'an text
   and the first line of each verse gets its number (this also happens
   automatically when you make a video).

3. **Place markers** in Adobe Audition and export them as `Markers.csv` into the
   folder:
   - one marker (any type: Cue, CD Track...) at the **start of every line**, in
     the same order as the rows of `chapter.csv`,
   - one more at the **end** of the last line (without it the end of the audio
     file is used),
   - a marker of type **Subclip** makes the previous line's text fade out at that
     moment while the footage keeps playing until the next marker (for long
     pauses).

   Markers only need to cover the part you want to use; `check` tells you which
   lines have no timing yet. More markers than lines is an error: `make` stops
   and asks you to split `chapter.csv` to match, rather than putting the text
   out of sync.

4. **List the videos** you want in `videos.yaml`, then `python -m qtg check` and
   `python -m qtg make`.

### Older Arabic text

Older `chapter.csv` files use a simplified Arabic spelling (plain alif `ا`
instead of `ٱ`, no small alif or madda marks); newer ones use the Uthmani text
from quran.com. To update one, keeping the way you split and repeated lines:

- **App:** open it in the Library; the line editor says how many lines use the
  older spelling. **Compare & update Arabic** shows every line old → new side by
  side; words whose letters differ (a real change in wording, not just
  diacritics) are highlighted. **Replace all lines and save** updates the whole
  file (the previous one is kept as `chapter.csv.bak`); **Cancel** changes nothing.
  **Update all Arabic** (top of the Library) lists every recitation with older
  text, each with **Compare**, and updates them all in one go (each keeps its
  `.bak`).

quran.com is only asked once per surah (and translation): the answers are
cached in `.cache\quran`, so updating everything normally makes no requests at
all. New requests are spaced at least half a second apart, and "too many
requests" or a brief outage is retried after a pause (as long as quran.com asks
for) up to four times.
- **Terminal:** `python -m qtg arabic <words>` shows old → new per line;
  `--apply` saves it and keeps the previous file as `chapter.csv.bak`.
  `python -m qtg arabic --old` lists every recitation that still has old text
  (`--old --apply` updates them all after asking).

Every line is matched against the verse by its letters (ignoring diacritics),
including repeats and lines that run into the next verse, and every line gets
the current text, stop marks (`ۚ ۖ`...) included. Lines that matched less well
are marked **check** so you look at those first. A file only counts as "old"
when the spelling differs, not when a stop mark is missing. Marks your files
never use are left out of all fetched text: `۞`, the small zero `۟` and the
one-off marks `ۣ ۪ ۫`.

A missing translation language (e.g. `nl`) is added automatically when you make
a video for an account in that language, or right away with **+ nl translation**
in the line editor or `python -m qtg translate <words> -l nl`. Verses split over
several lines get the full translation on their first line; split it by hand.

### videos.yaml

```yaml
videos:
  - verses: 54-60
    end_offset: -0.4
  - verses: 54-57
    cut_on_lines: false     # footage carries over between lines/verses
  - verses: 56-57
    end_offset: -0.5
    end_line: 12
  - verses: 63-65
    name: with video
    background: video.mp4   # the original recording, in sync with the audio
    background_x: 300
  - verses: 54-64
    name: rain
    background: C:/Videos/rain.mp4   # any long video as the whole background...
    background_start: 0              # ...played from its beginning
```

An empty list (or no `videos.yaml`) means one video of the whole recitation.
`make` also accepts verses that aren't listed, e.g. `make mossad ankabut 58-60`.

| Key | Meaning | Default |
|---|---|---|
| `verses` | verses to show: `5`, `5-9` | required |
| `end_offset` | seconds added to the video end (negative = earlier) | `0.0` |
| `offset` | seconds added to every line start | `-0.2` |
| `start_offset` | seconds added to the video start | same as `offset` |
| `start_line`, `end_line` | force the first/last line (row number in `chapter.csv`, see `show`) | from `verses` |
| `cut_on_lines` | `false` = footage isn't cut at every new line, so a clip can carry over into the next line/verse | `video.cut_on_lines` in settings (`true`) |
| `background` | one video file used as the whole background (relative to this folder, or a full path) | random footage |
| `background_start` | where in that video to start, in seconds. Leave it out for the original recording of the recitation: the video then runs in sync with the audio | in sync with the audio |
| `background_x`, `background_y` | pixel offset into that background video | centred |
| `name` | label to tell apart videos with the same verses (`make ... --name "with video"`) | |

Top-level keys apply to every video in the file: `cut_on_lines`, `offset`, `start_offset`,
`end_offset`, plus `reciter` (display name), `audio` (file name, when it isn't
`audio.mp3`/`audio.wav`) and `chapter` (when the folder name has no
`(chapter.verses)`).

---

## settings.yaml

The everyday settings (minimum clip length, footage speed, new clip per line,
offsets, text fade, encoder, the 59s header trick, random repeat penalty, the
review/upload options and captions, default account, clip harvesting) can be
changed without opening the file: the **Settings** page in the app, or
`python -m qtg settings <name> <value>`. Only that one line of the file changes
(comments stay), the result is checked before it's saved, the previous file is
kept as `settings.yaml.bak`, and the app uses the new values right away. Values
an account overrides (shown as "Overridden by …") stay as the account has them.
Under **Minimum clip length** the page shows, per clip folder (and the accounts
using it), how many clips are long enough for the value you're typing (and the
footage speed), updated live; `python -m qtg settings min_clip_duration` prints
the same. Clip lengths are measured once (in the background, with progress) and
cached.

The texts are on that page too: per element (Arabic, translation, verse
number, reciter name) whether it's shown, its font, size, text box width,
position and colour, the verse number format, and the theme colours and shade.
A **Text preview** next to them renders one frame with the values on the page
(saved or not), starting at the longest line in the library (or search a
verse: `2:255`, `maryam 93`, `luhaidan baqarah`), so you can see
whether the Arabic fits before making a video. **Reset to default** (per
setting, or **Reset all**) goes back to `settings.defaults.yaml`; **Make these
the defaults** overwrites that file with the current settings. Settings it
doesn't have reset to the built-in defaults. **Export…** saves a copy of
`settings.yaml` wherever you like; **Import…** reads such a file and puts every
setting of this page that differs into the form as unsaved changes, to review
(and preview) before **Save settings**. Accounts, paths and languages are never
imported.
**↺** next to a setting (or **Reset all to defaults**) puts the built-in default
back in the form; press **Save settings** to keep it.

Holds the paths, translation languages, colour themes, the default video/text
layout and the accounts. Each account only lists what differs from `defaults`:

```yaml
accounts:
  quran_2_listen:
    clips: [assets/background_clips/anime]
  dutch:
    language: nl
  big_text:
    text:
      arabic: {size: 52}
    video:
      allow_mirrored_clips: false
      cut_on_lines: false     # footage isn't cut at every new line
```

New language: add its quran.com translation id under `languages`
(`nl: 235`); the column is added to a recitation's `chapter.csv` the first time a
video is made in that language. For lines that split a verse you should then
split the translation by hand (the full translation is put on the first line).

---

## Project layout

```
  settings.example.yaml  template for settings.yaml (made on the first run)
  settings.yaml          your accounts, layout, defaults (not committed)
  assets/surahs/         recitations: <Reciter>/<Surah (c.a-b)>/{audio, Markers.csv, chapter.csv, videos.yaml}
  assets/background_clips/, assets/fonts/
  output/                rendered videos (+ .plan.json)
  qtg/
    cli.py               commands
    pipeline.py          init / check / prepare a video
    library.py           recitation folders, chapter.csv, videos.yaml
    markers.py           Audition marker export
    timeline.py          lines + markers -> exact timings (pure logic)
    numbering.py         automatic verse numbers
    background.py        choosing footage, reproducible plans
    harvest.py           finding background clips in a movie
    render.py            MoviePy/ImageMagick composition
    quran.py             chapter data (bundled) + quran.com text (cached)
    config.py            settings.yaml
  tests/                 python -m pytest
```

---

## Credits

- Qur'an text and translations: [quran.com](https://quran.com) (fetched when a
  recitation is created).
- Fonts: the Arabic is set in **KFGQPC HafsEx1 Uthmanic Script** by the King Fahd
  Glorious Qur'an Printing Complex, and the other text in **Butler** by Fabian De
  Smet (CC BY-SA 4.0). The app's interface uses **Instrument Sans** (SIL Open
  Font License).
  The fonts keep their own licences; see [assets/fonts/README.md](assets/fonts/README.md).

---

## History: v1

This is version 2, a rewrite. The original version is kept at the
[`v1-final`](https://github.com/9iiota/quran-tiktok-generator/tree/v1-final) tag.
Compared to v1:

Fixed:
- `videoMap` was accepted but never used. Its replacement, `--plan`, does work.
- Videos with a single background video (`backgroundVideo`) came out with **no
  text** (the text clips were added to a throw-away list).
- Picking footage could loop forever once every clip had been used, or when no
  remaining clip fit; `allowDuplicateClips` was ignored. Clips are now handed out
  without repeats until all have been used, and the loop always ends.
- Timestamps past 59:59 crashed (`%M:%S` parsing), which breaks long recitations.
- Errors while building a line were printed and skipped, giving a video with
  missing lines. Errors now stop the video with a clear message.
- CSV files were written without `newline=""`, which created the blank rows the
  old `RemoveEmptyRows` kept cleaning up.
- `chapter.csv` was rewritten on every run (timestamps, verse numbers). v2 only
  reads it; `Markers.csv` is the single source of timing.
- Folder parsing used the first numbers anywhere in the path and split on `\`,
  so a reciter with a digit in the name or a path with `/` broke.
- Hard-coded ImageMagick path; chapter names fetched from the API on every run,
  without a timeout. Chapter data is now bundled and API answers are cached.
- Background clips were cropped at native resolution (anything not ~1080p tall
  looked wrong); they are now scaled to cover the frame.
- Video files were opened again and again just to read their length, and never
  closed. Clip info is now cached in `.cache/clips.json`.
- Output was written into the asset folders; it now goes to `output/<account>/`
  with H.264 + AAC + `yuv420p` (plays everywhere).
- Automatic verse numbering got smarter: it walks through the verses in order,
  so repeats and verses that start with the same words (Al-Hashr 22-24, the
  Ar-Rahman refrain) are numbered correctly. `check --text` lists the places
  where your `verse` column and the automatic numbering disagree.

New:
- Presets are `videos.yaml` files next to the audio; `qtg new`, `init`, `check`,
  `show`, `list`, `batch`, an interactive picker, and `--preview` / `--dry-run`.
- `cut_on_lines: false` / `--continuous`: background footage no longer has to
  change at every line, so a clip can run on into the next verse.
- `background_start`: use any long video as the whole background, not only the
  original recording (which v1 always started at the audio's timestamp).
- Reproducible backgrounds with `--plan` / `--seed`.
