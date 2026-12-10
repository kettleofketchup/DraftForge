# DraftForge icon assets

A simplified DF lettermark and anvil, using the existing logo's cyan-to-magenta palette. The full logo in `frontend/app/assets/DFLogo.png` remains unchanged.

| Asset                   | Use                                              |
| ----------------------- | ------------------------------------------------ |
| `df-icon.svg`           | Editable, scalable master; 256×256 viewBox       |
| `df-icon-256.png`       | Exact 256×256 PNG for uploads and integrations   |
| `/favicon.svg`          | Browser SVG favicon, identical to the master     |
| `/favicon.ico`          | Browser fallback: 16, 32, 48, 64, and 256 pixels |
| `/apple-touch-icon.png` | 180×180 Apple touch icon                         |
| `/logo192.png`          | 192×192 application icon                         |
| `/logo512.png`          | 512×512 application icon                         |

The dark tile is part of the artwork; its rounded corners are transparent. Preserve the square aspect ratio and do not stretch or recolor the mark.

## Regenerate

Run from the repository root with ImageMagick 7 installed:

```sh
cp frontend/public/brand/df-icon.svg frontend/public/favicon.svg
magick -background none -density 768 frontend/public/brand/df-icon.svg -resize 512x512 -depth 8 frontend/public/logo512.png
magick frontend/public/logo512.png -resize 256x256 frontend/public/brand/df-icon-256.png
magick frontend/public/logo512.png -resize 192x192 frontend/public/logo192.png
magick frontend/public/logo512.png -resize 180x180 frontend/public/apple-touch-icon.png
magick frontend/public/logo512.png -define icon:auto-resize=256,64,48,32,16 frontend/public/favicon.ico
```
