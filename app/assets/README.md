# MedinaStation artwork

[Field guide](../../docs/README.md) · [Quick reference](../../docs/MedinaStation-quickstart.pdf) · [Project home](../../README.md)

<img src="medina-lockup.svg" width="420" alt="MedinaStation wordmark with station and ring">

The long drum and antenna masts take their shape from Medina Station in *The Expanse*. The small emblem keeps the same angled hull, amber ring and four-point star as the [original badge](medinastation.png).

## Pick an asset

| Asset | Use it for |
|---|---|
| [Square mark · SVG](medina-mark.svg) or [512 px PNG](medina-mark.png) | App icons and avatars. Leave the dark background around the ring. |
| [Horizontal logo · SVG](medina-lockup.svg) | Document covers and headers. The lettering uses paths, so it needs no installed font. |
| [Orbital illustration · 2172 × 724 PNG](medina-orbit.png) | Wide headers and slides. Use the full 3:1 frame to show both masts. |
| [Full terminal banner](medina.txt) or [compact banner](medina-compact.txt) | Plain ASCII for Herdr panes and command-line demos. |

<img src="medina-mark.svg" width="112" alt="Square icon">
<img src="medinastation.png" width="112" alt="Original station badge">

![A cylindrical station with a long antenna spine in front of an amber ring](medina-orbit.png)

## Terminal art

Run `./medina remote art` in the checkout. It reads local files and needs no station login. The demo uses the same art. A wide `team` board shows just the lettering.

- **73 columns or more** displays the full station.
- **32–72 columns** displays the compact version below.
- **Under 32 columns** displays the name alone. Redirecting output preserves the full banner.

```text
             .-====-.
       +   .'  .--.  '.     .
         _/___/____\___\_
    |  .' |  | ==== |  | '.  |
  ==#=|===|==|======|==|===|=#==
    |  '._|__|______|__|_.'  |
          \   \    /   /
      .    '.  '--'  .'   +
             '-====-'

      M E D I N A  STATION
```

## Color and legibility

Use midnight blue `#0C1B36` as the background, warm white `#FAF5E7` for text, sky blue `#79BCF6` for the lower hull and amber `#FFB643` for the ring. Pair state colors with words and symbols, as in `[* LISTENING]` and `[= QUEUE ONLY]`.
