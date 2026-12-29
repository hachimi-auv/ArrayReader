# Sharing and search notes

English · [简体中文](share.zh-CN.md)

## Canonical links

- Repository: <https://github.com/hachimi-auv/ArrayReader>
- Latest desktop release: <https://github.com/hachimi-auv/ArrayReader/releases/latest>
- Desktop 1.3.2 release: <https://github.com/hachimi-auv/ArrayReader/releases/tag/host-v1.3.2>
- Firmware 1.0.1 candidate: <https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1>
- Hero images (simulated 12 × 12 data): [English: docs/images/arrayreader-main-en-US.png](images/arrayreader-main-en-US.png) · [Chinese: docs/images/arrayreader-main-zh-CN.png](images/arrayreader-main-zh-CN.png)

## One-paragraph description

ArrayReader is a Windows desktop application and L1 V1-mini firmware for reading passive resistive sensor arrays. It shows a live 12 × 12 resistance heatmap, records and replays data, and estimates pressure when a matching sensor calibration curve is supplied. The bilingual interface includes software-update and board-extension centres. 1.3.2 adds the workbench 01 feature set (board centre, sensor library and reusable profiles, wiring mapping with optional swipe recognition, custom whole-frame rate, CSV export for long recordings, 9×9 small-array views and a tutorial) and its lead-acceptance rework: one effective mapping source across profile, wiring, recording and export; explicit confirmation for nested wiring and the 9×9 wizard; a non-modal strip after background update download; and line-resistance, R₀ and temporary-tare recording. The 1.3.2 installer and portable ZIP are on GitHub Releases. Source/offline checks passed; real-board and real-install validation are still pending.

## Short Chinese post

> 找到一个无源电阻传感器阵列读出工具 ArrayReader：Windows 上位机 + L1 V1-mini（12×12）固件，中英双语，支持电阻热图、时序曲线、记录回放、压力标定以及软件更新/扩展中心。1.3.2 已发布，新增传感器库与档案、接线映射/划线识别、自定义整帧率、CSV 长记录导出、9×9 小阵列与教程，并统一映射来源、修复嵌套选接线确认；安装版和便携 ZIP 可用，源码与离线检查通过，实板仍待验证。https://github.com/hachimi-auv/ArrayReader

## Short English post

> ArrayReader reads 12 × 12 passive resistive sensor arrays: a bilingual Windows desktop app (heatmap, recording/replay, calibration, software/extension centres) plus L1 V1-mini firmware. 1.3.2 adds a sensor library and profiles, wiring mapping/swipe recognition, custom whole-frame rate, long-record CSV export, 9×9 small-array views and a tutorial, and fixes mapping and nested-wiring confirmation. The installer and portable ZIP are available; source/offline checks passed, hardware validation is pending. https://github.com/hachimi-auv/ArrayReader

## Where to share

- Anywhere that accepts a link: copy the repository URL or the latest-release URL. For chat groups, the latest-release link lets readers pick the installer or portable ZIP. A screenshot helps: attach `docs/images/arrayreader-main-en-US.png` for English posts or `docs/images/arrayreader-main-zh-CN.png` for Chinese.
- Short posts: add the hashtags below. For a longer post (blog, Zhihu, Bilibili description, LinkedIn) use the one-paragraph description and link the release notes.
- GitHub itself: set About → Description and Topics in the repository settings; upload the hero image as the Social preview (Settings → Social preview) so link cards stay readable.
- For a QR code, generate it from the latest-release URL with any trusted QR tool; no account or token is needed to download a public release.

## Suggested search keywords and hashtags

`#ArrayReader` `#resistive-sensor-array` `#sensor-array` `#data-acquisition` `#heatmap` `#pressure-mapping` `#Windows` `#PySide6` `#STM32H743` `#firmware` `#无源电阻传感器阵列` `#电阻阵列` `#阵列读出` `#压力分布` `#数据采集` `#上位机` `#固件` `#中英双语`

## Please include these caveats

- 1.3.2 is an unsigned Windows x64 build. Verify its SHA-256 before running; installation, upgrade and uninstall have not been exercised on a clean machine. The bilingual comment audit is a documented gap (2,714/2,718 docstrings and 2,340/3,665 comment blocks).
- The signed Stable catalog at `distribution/software/stable.json` still lists 1.3.1 (sequence 3); the 1.3.2 installer and portable ZIP are available directly from this release, and the signed 1.3.2 catalog (sequence 4) is published after the assets.
- Firmware 1.0.1 is an offline-verified candidate. Real L1 hardware, USB/UART, accuracy and long-term stability are untested; the board write path is disabled.
- Previously recorded open issues H03, H04 (host) and F06, F07 (firmware) were not separately retested in 1.3.2. The repository has no project open-source licence yet.
