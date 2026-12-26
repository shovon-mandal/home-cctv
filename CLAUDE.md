# Home CCTV: rules for every change

## Always keep the user guides up to date (standing rule from the owner)
Whenever anything a user can see or do changes (a page, button, word, setting, alert, default, step), update
**both** PDF guides in the **same** pull request:

- `docs/HomeCCTV-User-Guide-Bangla.pdf` and `docs/HomeCCTV-User-Guide-English.pdf`
- words: `docs/guide-src/bn.html` and `docs/guide-src/en.html` (same pages, pictures and red numbers in both)
- pictures: `docs/guide-src/shots.mjs` takes them from the real dashboard with sample data
- how to build: `docs/guide-src/README.md`. Look at the changed pages, then run the tests.

Never edit a PDF by hand. Every index line must link to its page, and every page back to the index.

**Do not rename or move the PDFs.** The dashboard opens them from GitHub (`main`), so a guide on `main` reaches
everyone at once. `install.sh` and `web/server.py` use the same names.

## This repository is public
Only sample data in guides, pictures, tests and examples: no real camera pictures, addresses, passwords, stream
links, outside links or names of family members.

## Other
- Servers with auto update pull `main` every 10 minutes, so whatever is merged goes live.
- The APK is built only when `android/` changes.
- Dashboard text: English in `web/index.html` (`I18N`), Bangla in `web/lang/bn.js`. Change both.
- Tests: `python3 -m unittest discover tests`
