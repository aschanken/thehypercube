# Vendored libraries

Fetched with `npm pack <pkg>@<version>`; the files are the packages' own ESM builds, unmodified.
They import each other by bare name, so every page carries an import map (see `index.html`).

| file | package | version | licence |
|---|---|---|---|
| `preact-10.24.3.module.js` | preact (`dist/preact.module.js`) | 10.24.3 | MIT (`LICENSE-preact.txt`) |
| `preact-hooks-10.24.3.module.js` | preact (`hooks/dist/hooks.module.js`) | 10.24.3 | MIT |
| `htm-3.1.1.module.js` | htm (`dist/htm.module.js`) | 3.1.1 | Apache-2.0 (`LICENSE-htm.txt`) |
| `signals-core-1.8.0.module.js` | @preact/signals-core | 1.8.0 | MIT (`LICENSE-signals.txt`) |
| `signals-1.3.0.module.js` | @preact/signals | 1.3.0 | MIT (`LICENSE-signals.txt`) |
| `asciinema-player-3.19.0.min.js`, `asciinema-player-3.19.0.css` | asciinema-player (`dist/bundle/`), the terminal behind the console | 3.19.0 | Apache-2.0 (`LICENSE-asciinema-player.txt`) |
