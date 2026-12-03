# App icon variants (2026-12-02)

The first icon (`icon-night.png`, shown as "Avant") was too dark to find on a home screen.
Three brighter variants of the same record, rendered among plain icons on a light and a dark
wallpaper (`home-light.png`, `home-dark.png`):

- `icon-ember.png` — **in use.** Ember-to-red field, white arc: the most legible on both wallpapers.
- `icon-cream.png` — light cream field, the black record at full contrast; superb on dark, softer on light.
- `icon-petrol.png` — teal-blue field, amber arc; strong on light, quieter on dark.

To switch: `swift Tools/make_app_icon.swift HAPRevival/Resources/Assets.xcassets/AppIcon.appiconset/AppIcon.png cream`
(or `petrol`), then rebuild.
