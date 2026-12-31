# Sharing and search notes

English · [简体中文](share.zh-CN.md)

## Canonical links

- Repository: <https://github.com/hachimi-auv/ArrayReader>
- Latest desktop release: <https://github.com/hachimi-auv/ArrayReader/releases/latest>
- Desktop 1.3.3 release: <https://github.com/hachimi-auv/ArrayReader/releases/tag/host-v1.3.3>
- Firmware 1.0.1 candidate: <https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1>
- Hero images (simulated 12 × 12 data): [English: docs/images/arrayreader-main-en-US.png](images/arrayreader-main-en-US.png) · [Chinese: docs/images/arrayreader-main-zh-CN.png](images/arrayreader-main-zh-CN.png)

## One-paragraph description

ArrayReader is a Windows desktop application and L1 V1-mini firmware for reading passive resistive sensor arrays. It shows a live 12 × 12 resistance heatmap, records and replays data, and estimates pressure when a matching sensor calibration curve is supplied. The bilingual interface includes software-update and board-extension centres. The 1.3.2 release added the workbench 01 feature set (board centre, sensor library and reusable profiles, wiring mapping with optional swipe recognition, custom whole-frame rate, CSV export for long recordings, 9×9 small-array views and a tutorial). 1.3.3 fixes the installer's Preparing-stage `Out Of Range` failure on upgrade, hardens Restart Manager occupancy queries and exception prompts, and otherwise keeps the 1.3.2 protocol, recording and update behaviour. The 1.3.3 installer and portable ZIP are on GitHub Releases; source/offline checks and package self-checks passed, while real-board, real-install and candidate-package acceptance are still pending. The signed Stable catalog remains 1.3.2 (sequence 4); 1.3.3 online-update signing is pending.

## Short Chinese post

> 找到一个无源电阻传感器阵列读出工具 ArrayReader：Windows 上位机 + L1 V1-mini（12×12）固件，中英双语，支持电阻热图、时序曲线、记录回放、压力标定以及软件更新/扩展中心。1.3.3 已发布，修复安装器升级准备阶段的 Out Of Range，加固占用查询、会话清理与异常阻断，其余协议与更新行为沿用 1.3.2；安装版和便携 ZIP 可用，源码与离线检查通过，实板与真实安装仍待验证。https://github.com/hachimi-auv/ArrayReader

## Short English post

> ArrayReader reads 12 × 12 passive resistive sensor arrays: a bilingual Windows desktop app (heatmap, recording/replay, calibration, software/extension centres) plus L1 V1-mini firmware. 1.3.3 fixes the installer Preparing-stage Out Of Range, hardens Restart Manager occupancy queries, session cleanup and exception prompts, and otherwise keeps 1.3.2 behaviour. The installer and portable ZIP are available; source/offline checks passed, while hardware and real-install validation are pending. https://github.com/hachimi-auv/ArrayReader

## Where to share

- Anywhere that accepts a link: copy the repository URL or the latest-release URL. For chat groups, the latest-release link lets readers pick the installer or portable ZIP. A screenshot helps: attach `docs/images/arrayreader-main-en-US.png` for English posts or `docs/images/arrayreader-main-zh-CN.png` for Chinese.
- Short posts: add the hashtags below. For a longer post (blog, Zhihu, Bilibili description, LinkedIn) use the one-paragraph description and link the release notes.
- GitHub itself: set About → Description and Topics in the repository settings; upload the hero image as the Social preview (Settings → Social preview) so link cards stay readable.
- For a QR code, generate it from the latest-release URL with any trusted QR tool; no account or token is needed to download a public release.

## Suggested search keywords and hashtags

`#ArrayReader` `#resistive-sensor-array` `#sensor-array` `#data-acquisition` `#heatmap` `#pressure-mapping` `#Windows` `#PySide6` `#STM32H743` `#firmware` `#无源电阻传感器阵列` `#电阻阵列` `#阵列读出` `#压力分布` `#数据采集` `#上位机` `#固件` `#中英双语`

## Please include these caveats

- 1.3.3 is an unsigned Windows x64 build. Verify its SHA-256 before running; installation, upgrade, uninstall and candidate-package acceptance have not been exercised on a clean machine. The bilingual comment audit is a documented gap (2,743/2,747 docstrings and 2,362/3,687 comment blocks).
- The signed Stable catalog at `distribution/software/stable.json` still lists 1.3.2 (sequence 4, issued 2026-12-29T17:34:23Z, expires 2027-06-27T17:34:23Z). The 1.3.3 installer and portable ZIP are available directly from this release; the 1.3.3 Stable catalog (sequence 5) awaits signing and switchover.
- Firmware 1.0.1 is an offline-verified candidate. Real L1 hardware, USB/UART, accuracy and long-term stability are untested; the board write path is disabled.
- Previously recorded open issues H03, H04 (host) and F06, F07 (firmware) were not separately retested in 1.3.3. The repository has no project open-source licence yet.
