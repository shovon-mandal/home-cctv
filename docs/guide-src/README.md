# How the user guides are made

`bn.html` and `en.html` are the text, `build.mjs` turns them into the two PDFs in `docs/`.

```
cd docs/guide-src
npm install && npx playwright install chromium
npm run shots                 # all pictures again (about a minute; needs python3 and ffmpeg)
node shots.mjs live alerts    # or only these
npm run build                 # both PDFs
```

To use a browser that is already installed, set `CHROMIUM=/path/to/chrome`.

- **Text**: change the same page in both files. The shorthand (`<page>`, `<shot>`, `{1}`, `{p:id}`) is explained at the
  top of `build.mjs`. Change `DATE` there too.
- **Pictures**: `demo.py` starts the real dashboard with made-up cameras (`scene.js` draws them), and `shots.mjs`
  opens each screen, puts the red numbers on it and saves it in `img/en` and `img/bn`. A new picture is one line in `SHOTS`.
- **New page**: add it to both files and to a `<toc>` line on the index page.
- The build stops when a page is too full, a picture is missing, a page is not in the index, or the two languages
  do not match.
