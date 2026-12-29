# Tutorial

A first-time user can see a heat map on a simulated board quickly; experienced users never have to start the wizard. The tutorial can be **skipped**, **replayed** or started from any topic at any time, for anyone on a shared computer. Applies to module 11.

Related: [Boards and the two simulators](boards.md) · [Software guide](software.md) · [Wiring mapping and swipe recognition](wiring_mapping.md) · [Small array on a large board](small_array.md).

## 1 Entries (always available)

- **Welcome Start area**: a permanent “Tutorial” entry next to “Select board”, visible without scrolling.
- **Help → Tutorial…**: a command in the Help menu.
- **Command Palette (Ctrl+Shift+P)**: “Tutorial: Quick start · simulated board”, “Tutorial: choose a topic…” and “Tutorial: resume …”.
- **Help page**: a Tutorial entry.

On first entry a **non-blocking** hint appears: “First time here? Learn capture with a simulated board”, with Start tutorial / Skip. It never opens a forced dialog and never steals focus from startup, upgrade, draft recovery or connection. If the default workspace is not the Welcome page, a one-time dismissible hint points to Help → Tutorial. Skipping keeps the permanent entries and the hint does not nag again; upgrading existing users keeps their workspace and lets them start from the menu.

## 2 Topics and steps

There are 8 topics; each can start on its own. You can start over even after using them, and resume after leaving midway.

| Topic | Steps | Summary |
|---|---:|---|
| Quick start · simulated board | 7 | Choose board → connect simulator and confirm idle → continuous/P2/rate → review default wiring and reverse preview → start simulation, heat map and trend → understand recording, drafts, saving and CSV → stop this board / disconnect / stop all |
| Connect a real board | 5 | Board and interface capability, manually choose and connect a port, identity and control ownership, troubleshooting order, stop or disconnect this board |
| Adjust frame rate | 5 | Choose board first, enter the whole rate, caps/presets/capability, request/ack/received, stop this board before changing rate |
| Check wiring | 6 | Open wiring mapping, pin/channel/row-column relationships, row paste/swap/reverse, lookup preview and undo, swipe recognition preview then confirm, apply and save preset |
| Records & CSV | 6 | Capture ≠ recording, ending recording makes a draft, choose a location and save explicitly, export full-array CSV by range, size estimate/chunking/cancel, review the chain |
| Sensors & pressure curves | 7 | Library and current binding, board resistance vs PC pressure, save reusable sensors and curves, apply to a chosen board, resistance-only, stop this board before changing sensor, finish |
| Sensor profiles & power-on reuse | 7 | Choose a saved combination, resume/change/resistance-only, optional fixed install, resistance-only works, change sensor → stop then unbind, same sensor/new cable or board, finish |
| Small array on a large board | 7 | A 9×9 sample on a 12×12 board, access methods and preview, list unused lines and confirm once, swipe never guesses 9, apply and store 9×9 with unused list, show 81 points while the board scans 12×12, finish |

Progress stores only the local user's **tutorial version, topic, step and first-run hint state** (`ui/tutorial/version`, `ui/tutorial/topic`, `ui/tutorial/step`, `ui/tutorial/first_run`); it stores no port, experiment data, path or device identity. On a shared computer, entries never disappear because a previous person completed them.

## 3 Using and navigating it

- Each step teaches one action: it highlights the real control and shows short copy, step count, Previous, Next, Skip step and End.
- Esc exits; ← / → move prev/next; while editing an input use Alt+←/→ or the buttons.
- You can **Follow along** in the real workbench or use **Demo only**. Previous, Next, Skip, replay and close only control the explanation and **never resend commands or repeat saves**.
- The tip card never blocks the target control, Stop button or window close; targets are located by stable action IDs / objectNames, never screen coordinates or Chinese text matching.
- It respects rounded corners, themes and font size; switching language, moving the window, scrolling, hiding the sidebar or narrowing repositions it. When a target is temporarily invisible, “Locate” only switches page or expands the sidebar and scrolls to it — it changes no settings, records or capture.
- Very small windows fall back to a collapsible bottom step bar or help-page text; disabled controls explain the prerequisite and next step; demos need no network, video or external hardware.
- The completion page offers Learn another / Back to workbench; entries remain in Welcome, the Help menu, the Command Palette and the Help page.

## 4 Three modes and safety boundaries

| Mode | Behaviour |
|---|---|
| **Demo only** | Isolated in-memory samples, simulated controls or local schematics, always labelled “Tutorial demo”: no serial access, no START/STOP, no background recording, no real presets changed, no Recent entries, no download/install/upgrade, no practice files left in user folders |
| **Follow along** | Lets you personally create or select a **simulated** instance in the real workbench; Next/Skip never click, start, save or discard for you, and the tutorial never confirms device control or recording actions |
| **Read-only** | Used automatically when capture/recording is active or unsaved drafts exist: no page switching, no settings or record changes; explanations remain visible |

Other safety rules:

- The Connect a real board topic explains identity, interfaces, control ownership and troubleshooting by capability; **it never probes real serial ports during the demo** and never preempts another app's ownership.
- The wiring topic explains connector pins, channels and sensor rows/columns; mirroring never fixes electrical miswiring.
- The records topic separates capture, draft, formal save and export; the sensor topic explains board resistance versus PC pressure conversion.
- If you manually start a simulated session while following along, closing the tutorial never stops it and never touches other boards: it explains that it is still running and offers Return to that simulated board, Exit tutorial (keep capturing), or Cancel.
- With an experiment or draft, Locate in read-only mode never switches pages; conditions are re-checked before resuming.
- After an abnormal exit or restart, tutorial progress only affects the explanation position, never experiments, records or device state.

## 5 Tutorial topics and the manual

The tutorial is a guided tour; it does not replace details and limits in the manual:

- Boards and simulation: [Boards and the two simulators](boards.md)
- Frame rate: [Custom whole-frame rate](frame_rate.md)
- Wiring and swiping: [Wiring mapping and swipe recognition](wiring_mapping.md)
- Records and CSV: [CSV export and long recordings](csv_export.md)
- Sensors and profiles: [Sensor profiles and power-on reuse](sensor_profiles.md)
- Small array on a large board: [Small array on a large board](small_array.md)
- Software-update capability limits: [Software guide](software.md) section 11

## 6 Verification and untested items

- Verified offscreen with isolated settings: first run/skip/restart, a new user on the same machine replaying, locate failure, collapsed targets, language/font/theme switching, narrow windows, keyboard exit, two-board experiments and recording left uninterrupted; command, workspace, Recent and file lists were compared before and after — the main flows caused no side effects (only the tutorial's own progress was written to settings).
- Real serial devices, real DPI/window managers and repositioning under different system scaling still need field review; see `08_验证/待复验/工作台交互与传感器库01/11_使用教程/` and integration `未测项.md`.
