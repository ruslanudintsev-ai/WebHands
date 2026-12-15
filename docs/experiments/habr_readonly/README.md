# Read-only real-site probe: Habr (2026-12-15)

Goal: see how the local 4B model handles a real, unfamiliar site without login
and without any write action. No accounts were used and nothing was posted.

| Probe | Result |
|---|---|
| Habr SQL hub page (`/ru/hubs/sql/`) | `VERIFIED` in 2 steps: model read the server-rendered page and listed real article titles/authors/dates in `finish(summary)` |
| Habr search page (`/ru/search/?q=SQLite...`) before `press_key` | Failed: snapshot showed the input (`name=q`) but the magnifying-glass icon is a decorative `<span><svg>` (not an interactive element), the form has only a hidden submit input, and the model had no Enter tool. It clicked the input, saw no results and called `report_login_required` by mistake |
| Same search page after adding `press_key` + prompt fix | Model focused the input and pressed Enter; the GET search form navigated and results appeared (titles like «Два ключа в SQLite…», «Анатомия SQLite-провайдера…»). The 4B model then repeated `read_page` and was stopped by the loop detector (`LOOP_DETECTED`), which is the intended guard |
| Unit/integration tests | `press_key` Enter on a GET search form navigates and verifies; Enter on a form containing a Publish control returns `APPROVAL_REQUIRED` |

Takeaways:
- Server-rendered pages are readable by the 4B model today.
- Dynamic/search forms need `press_key("Enter")`; decorative icons may not exist as
  interactive refs.
- Small models still loop or misclassify missing content; bounded loops and the
  explicit prompt rule for `report_login_required` are required.
