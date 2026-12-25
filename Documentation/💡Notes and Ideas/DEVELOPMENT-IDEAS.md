# Development ideas visible in the code

Roadmap items are only in the APK.audio `roadmap.htm`. History here cites ROAD-3452.

| Idea | Where | Reason |
|---|---|---|
| Borrow the site's own code | regen endpoint | WordPress knows its thumbnail sizes. |
| Temporary endpoint instead of a shell | three tools | The host permits only SFTP and web. |
| Time-boxed, resumable batches | `$budget`, `--start-offset` | The host stops long requests. |
| Preview by default | `upload` without `--commit` | A replaced file is gone. |
| One connection manager | `Connection` in `wp_media.py` | The other tools still hold their own copies. |
| Offload images to an API | `SHORTPIXEL_API_KEY` comment | Named as a future step in the example file. |
