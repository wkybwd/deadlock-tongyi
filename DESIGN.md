---
version: beta
name: Tongyi Occult Noir UI
description: Unified Deadlock-native visual language for zero-popup in-game translation bubbles, minimal status indicators, and the local browser configuration workbench.
colors:
  canvas: "#151311"
  surface: "#1c1916"
  raised: "#27221d"
  primary: "#d6b472"
  text: "#f2eadc"
  muted: "#a69d8f"
  border: "#3d352c"
  success: "#5ac8a8"
  warning: "#e5ae63"
  danger: "#e06c5c"
typography:
  display:
    fontFamily: "Noto Sans SC, HarmonyOS Sans SC, Microsoft YaHei UI, Microsoft YaHei, sans-serif"
  utility:
    fontFamily: "Arial, sans-serif"
rounded:
  panel: "12px"
  section: "8px"
  control: "6px"
  bubble: "2px 6px 6px 6px"
spacing:
  section-gap: "8px"
  row-height: "34px"
components:
  connectionIndicatorSuccess:
    backgroundColor: "{colors.success}"
  connectionIndicatorWarning:
    backgroundColor: "{colors.warning}"
  connectionIndicatorError:
    backgroundColor: "{colors.danger}"
  translationBubbleNoir:
    backgroundColor: "rgba(20, 18, 16, 0.91)"
    textColor: "#f3ebdc"
    accentEdge: "#d6b472"
  translationBubbleSoul:
    backgroundColor: "rgba(16, 22, 20, 0.90)"
    textColor: "#eaf4f0"
    accentEdge: "#5ac8a8"
  translationBubbleParchment:
    backgroundColor: "rgba(229, 219, 200, 0.95)"
    textColor: "#1a1714"
    accentEdge: "#a8823c"
---

# Tongyi Design System (Occult Noir)

## Overview

Tongyi serves Chinese-speaking Deadlock players across two clean, zero-friction touchpoints: zero-popup in-game translation bubbles + minimal status dot/line (`dlchat.css` + `dlchat.js` + `chat.xml`), and the offline-capable browser configuration workbench (`dlchat/bridge/settings_page.py`).

Both surfaces share one Deadlock-native palette inspired by 1940s occult noir New York: obsidian charcoal surfaces, warm parchment typography, aged brass primary accents, and soul-jade active indicators. All configuration—provider/endpoint setup, password-masked API key management, toggles, separator, trigger key, and live bubble previews—lives exclusively in the browser workbench (`http://localhost:8791/settings`), keeping the in-game HUD completely free of popup windows or extra buttons.

## Colors

`canvas` (`#151311`), `surface` (`#1c1916`), and `raised` (`#27221d`) establish three warm dark depth levels. `primary` (`#d6b472`, aged brass) marks the primary receive/send section edge, hover focus, and dirty Save actions. `success` (`#5ac8a8`, soul jade) marks enabled toggles and healthy bridge status; `warning` (`#e5ae63`) and `danger` (`#e06c5c`) mark degraded or failed states with distinct text and left-edge styling.

Translation bubbles support three presets controlled from settings without recompiling the VPK:
- **墨曜暖金 (`noir`, default)**: Charcoal ink surface + warm parchment text + 3px brass edge.
- **炭影魂绿 (`soul`)**: Deep slate-jade surface + mint-parchment text + 3px soul-jade edge.
- **暖纸融合 (`parchment`)**: Aged parchment surface + charcoal ink text + 3px antique gold edge.

## Typography

Every CJK surface—including translation bubbles, chat inline text, and settings controls—explicitly declares `"Noto Sans SC", "HarmonyOS Sans SC", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif` with `0.2px` letter spacing and `normal` body weight for crisp rendering on Windows. Default bubble translation size is `14px` (configurable `13px`–`16px`).

## Layout

Configuration is 100% centralized in the local browser workbench (`http://localhost:8791/settings`); changes hot-sync automatically into Deadlock over idle `/api/v1/health` heartbeats (~15s) and translation responses without recompiling the VPK or restarting the game.

Inside Deadlock, Tongyi renders zero popups and zero buttons—only an `8px` connection status dot (`#DLChatDot`) beside `#ChatInput` and an auto-fading single-line status label (`#DLChatStatus`) above `#ChatControls`. Players can mute or resume translation mid-match without touching the mouse via `/ty off` and `/ty on` in chat; typing `/tongyi` clears the input and displays the browser workbench URL on `#DLChatStatus`.

## Do's and Don'ts

- Do keep `DESIGN.md`, `mod/panorama/styles/dlchat.css`, and `dlchat/bridge/settings_page.py` aligned on the same palette tokens.
- Do preserve all official Deadlock Build 25614556 XML snippets and node contracts enforced by `scripts/check_mod_layouts.py`.
- Do keep bubble inline styling three-state (`normal` / `pending` / `failed`) so failed bubbles never inherit normal colors.
- Don't add external CDN assets to the local `/settings` workbench page.
- Don't hide the bridge HTML panel with `visibility: collapse`.
