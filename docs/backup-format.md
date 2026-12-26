# Backup format

A backup is one JSON file in UTF-8.

```json
{
  "app": "TempestTrack",
  "format": 1,
  "version": "1.0.0",
  "exported_at": "2026-12-20T10:00:00Z",
  "tables": { "titles": [ {} ], "entries": [ {} ] },
  "pictures": { "<sha256>.webp": "<base64>" }
}
```

`app` is `TempestWatch` in backups made before 1.9.0. Both names are read.

`format` rises only when older versions could no longer read the file. TempestTrack rejects files with a higher number than it knows,
unknown columns, and damaged links between the tables, before anything is changed.

`tables` contains the tables of the database, each as a list of rows with the column names as keys. The columns are described in
[migrations.py](../tempesttrack/storage/migrations.py).

| Table | Content |
|---|---|
| `titles` | Data of the title from its service: name, description, dates, length, addresses of the pictures |
| `title_names`, `title_genres` | Other names, genres |
| `external_ids` | The ids of the title at the services |
| `episodes`, `relations` | Episode lists, related titles |
| `entries` | What you recorded: status, progress, rating (1 to 100), notes, dates, your corrections (`edits`, JSON) |
| `history` | Watched episodes, read chapters and viewings. `at` is empty if the time is not known |
| `lists`, `list_items` | Collections and their order |
| `sync_links` | The state of both sides after the last sync |
| `video_links` | Video files that you chose for a title, by their name without the folder |
| `settings` | Settings |

`pictures` (since 1.11.0, may be missing) contains your own background pictures that are in use. The name is the SHA-256 of the
file with `.png`, `.jpg` or `.webp`; a picture that does not match its name is left out. Versions before 1.11.0 ignore it.

The background of a title is `look` in `entries.edits`, the one of the app is the setting `app_look`:

| Key | Value |
|---|---|
| `source` | `banner`, `character`, `own` or `off`. Only `own` for the app |
| `file` | With `own`: the name in `pictures` |
| `url`, `name` | With `character`: address of the picture (https), name of the character |
| `opacity`, `dim` | 0 to 1 |
| `blur` | 0 to 40, in pixels |
| `fit`, `position` | `cover` or `contain`; `center`, `top`, `bottom`, `left` or `right` |
| `colors`, `color` | Whether the colors of the page follow the picture, and the chosen one as `#RRGGBB` or `null` |

Not included: keys and accounts, downloaded covers and banners (they are loaded again), when related titles were last looked up, your own cover files, video folders, connected phones, and cached answers of the services.
