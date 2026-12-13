- Replaced the deprecated `i18next-parser` with `i18next-cli` for translation key
  extraction, removing its vulnerable nested js-yaml, esbuild and i18next copies.
  `npm audit` drops from 13 advisories to 9. Extraction now also covers the captain
  review preview strings, which `i18n:extract` previously deleted.
