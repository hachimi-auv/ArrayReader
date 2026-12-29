# Sharing and search notes

English · [简体中文](share.zh-CN.md)

## Canonical links

- Repository: <https://github.com/hachimi-auv/ArrayReader>
- Latest desktop release: <https://github.com/hachimi-auv/ArrayReader/releases/latest>
- Desktop 1.3.1 release: <https://github.com/hachimi-auv/ArrayReader/releases/tag/host-v1.3.1>
- Firmware 1.0.1 candidate: <https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1>
- Hero images (simulated 12 × 12 data): [English: docs/images/arrayreader-main-en-US.png](images/arrayreader-main-en-US.png) · [Chinese: docs/images/arrayreader-main-zh-CN.png](images/arrayreader-main-zh-CN.png)

## One-paragraph description

ArrayReader is a Windows desktop application and L1 V1-mini firmware for reading passive resistive sensor arrays. It can show a live 12 × 12 resistance heatmap, record and replay data, and estimate pressure when a matching sensor calibration curve is supplied. The interface is available in Simplified Chinese and English, with a software update centre and a board-extension centre in addition to heatmap, recording/replay and calibration; 1.3.1 adds safe running-instance handoff during installer upgrades, streamed update downloads with progress/cancel/retry, controlled exit with round-bound close requests, 14 built-in themes with a searchable picker, a shared timeline, workbench menus and high-contrast tooltips. The 1.3.1 installer and portable archive are on GitHub Releases. Source and offline checks passed, but real-board validation is still pending.

## Short Chinese post

> 找到一个无源电阻传感器阵列读出工具 ArrayReader：Windows 上位机 + L1 V1-mini（12×12）固件，中英双语，支持电阻热图、时序曲线、记录回放、压力标定以及软件更新/扩展中心。1.3.1 已发布，有安装版和便携 ZIP；源码与离线检查已通过，实板仍待验证。https://github.com/hachimi-auv/ArrayReader

## Short English post

> ArrayReader reads 12 × 12 passive resistive sensor arrays: a bilingual Windows desktop app (heatmap, recording/replay, calibration, software/extension centres) plus L1 V1-mini firmware. The 1.3.1 installer and portable ZIP are available; source/offline checks passed, hardware validation is pending. https://github.com/hachimi-auv/ArrayReader

## Where to share

- Anywhere that accepts a link: copy the repository URL or the latest-release URL. For chat groups, the latest-release link lets readers pick the installer or portable ZIP. A screenshot helps: attach `docs/images/arrayreader-main-en-US.png` for English posts or `docs/images/arrayreader-main-zh-CN.png` for Chinese.
- Short posts: add the hashtags below. For a longer post (blog, Zhihu, Bilibili description, LinkedIn) use the one-paragraph description and link the release notes.
- GitHub itself: set About → Description and Topics in the repository settings; upload the hero image as the Social preview (Settings → Social preview) so link cards stay readable.
- For a QR code, generate it from the latest-release URL with any trusted QR tool; no account or token is needed to download a public release.

## Suggested search keywords and hashtags

`#ArrayReader` `#resistive-sensor-array` `#sensor-array` `#data-acquisition` `#heatmap` `#pressure-mapping` `#Windows` `#PySide6` `#STM32H743` `#firmware` `#无源电阻传感器阵列` `#电阻阵列` `#阵列读出` `#压力分布` `#数据采集` `#上位机` `#固件` `#中英双语`

## Please include these caveats

- 1.3.1 is an unsigned Windows x64 build. Verify its SHA-256 before running; installation, upgrade and uninstall have not been exercised on a clean machine.
- The signed Stable catalog at `distribution/software/stable.json` is the authoritative list of online update offers; the 1.3.1 installer and portable ZIP are available directly from this release.
- Firmware 1.0.1 is an offline-verified candidate. Real L1 hardware, USB/UART, accuracy and long-term stability are untested; the board write path is disabled.
- Previously recorded open issues H03, H04 (host) and F06, F07 (firmware) were not separately retested in 1.3.1. The repository has no project open-source licence yet.
