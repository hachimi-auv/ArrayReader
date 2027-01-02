# Sharing and search notes

English · [简体中文](share.zh-CN.md)

## Canonical links

- Repository: <https://github.com/hachimi-auv/ArrayReader>
- Latest desktop release: <https://github.com/hachimi-auv/ArrayReader/releases/latest>
- Desktop 1.3.4 release: <https://github.com/hachimi-auv/ArrayReader/releases/tag/host-v1.3.4>
- Firmware 1.1.0 dual-target candidate (layout01; hardware unverified; pre-release): <https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.1.0>
- Firmware 1.0.1 historical candidate (older wiring; not for layout01): <https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1>
- Hero images (simulated 12 × 12 data): [English: docs/images/arrayreader-main-en-US.png](images/arrayreader-main-en-US.png) · [Chinese: docs/images/arrayreader-main-zh-CN.png](images/arrayreader-main-zh-CN.png)

## One-paragraph description

ArrayReader is a Windows desktop application and L1 V1-mini firmware for reading passive resistive sensor arrays. It shows a live 12 × 12 resistance heatmap, records and replays data, and estimates pressure when a matching sensor calibration curve is supplied. The bilingual interface includes software-update and board-extension centres. The 1.3.2 release added the workbench 01 feature set (board centre, sensor library and reusable profiles, wiring mapping with optional swipe recognition, custom whole-frame rate, CSV export for long recordings, 9×9 small-array views and a tutorial); 1.3.3 fixed the installer Preparing-stage `Out Of Range` failure. 1.3.4 adds update-handoff concurrency and duplicate-exit protection, launcher readiness confirmation with non-blocking reuse/preparing notices, cancellation consistency with late-install protection, and the status-bar task item, non-modal details and sidebar four-state fixes, while otherwise keeping 1.3.3 protocol, recording and update behaviour. The 1.3.4 installer and portable ZIP are on GitHub Releases; source/offline checks and package self-checks passed, while real-board, real-install and candidate-package acceptance are still pending. The signed Stable catalog now lists 1.3.4 (sequence 6); 1.3.4 online updates are enabled. On 2027-01-02 the web workbench was updated with V1.1 dual-firmware/high-speed acquisition and a read-only firmware identity panel, and the hardware-unverified L1 V1-mini 1.1.0 dual-target firmware candidate was published as a pre-release; desktop remains 1.3.4.

## Short Chinese post

> 找到一个无源电阻传感器阵列读出工具 ArrayReader：Windows 上位机 + L1 V1-mini（12×12）固件，中英双语，支持电阻热图、时序曲线、记录回放、压力标定以及软件更新/扩展中心。1.3.4 已发布，纳入更新交接并发/重复退出保护、启动器就绪确认、非阻塞复用提示、取消一致性与迟到安装防护，以及状态栏任务项、非模态详情与侧栏四格修正；安装版和便携 ZIP 可用，源码与离线检查通过，已签 Stable 清单已登记 1.3.4（序号 6）并开放在线更新，实板与真实安装仍待验证。https://github.com/hachimi-auv/ArrayReader

## Short English post

> ArrayReader reads 12 × 12 passive resistive sensor arrays: a bilingual Windows desktop app (heatmap, recording/replay, calibration, software/extension centres) plus L1 V1-mini firmware. 1.3.4 adds update-handoff concurrency and duplicate-exit protection, launcher readiness confirmation with non-blocking reuse/preparing notices, cancellation consistency and late-install protection, plus a status-bar task item, non-modal details and sidebar four-state fixes. The installer and portable ZIP are available and the signed Stable catalog now lists 1.3.4 (sequence 6) with online updates enabled; source/offline checks passed, while hardware and real-install validation are pending. https://github.com/hachimi-auv/ArrayReader

## Where to share

- Anywhere that accepts a link: copy the repository URL or the latest-release URL. For chat groups, the latest-release link lets readers pick the installer or portable ZIP. A screenshot helps: attach `docs/images/arrayreader-main-en-US.png` for English posts or `docs/images/arrayreader-main-zh-CN.png` for Chinese.
- Short posts: add the hashtags below. For a longer post (blog, Zhihu, Bilibili description, LinkedIn) use the one-paragraph description and link the release notes.
- GitHub itself: set About → Description and Topics in the repository settings; upload the hero image as the Social preview (Settings → Social preview) so link cards stay readable.
- For a QR code, generate it from the latest-release URL with any trusted QR tool; no account or token is needed to download a public release.

## Suggested search keywords and hashtags

`#ArrayReader` `#resistive-sensor-array` `#sensor-array` `#data-acquisition` `#heatmap` `#pressure-mapping` `#Windows` `#PySide6` `#STM32H743` `#firmware` `#无源电阻传感器阵列` `#电阻阵列` `#阵列读出` `#压力分布` `#数据采集` `#上位机` `#固件` `#中英双语`

## Please include these caveats

- 1.3.4 is an unsigned Windows x64 build. Verify its SHA-256 before running; installation, upgrade, uninstall and candidate-package acceptance have not been exercised on a clean machine. The bilingual comment audit is a documented gap (2,875/2,882 docstrings and 2,423/3,925 comment blocks).
- The signed Stable catalog at `distribution/software/stable.json` now lists 1.3.4 (sequence 6, issued 2027-01-01T04:03:12Z, expires 2027-06-30T04:03:12Z); the installer and portable ZIP are also available directly from this release. The installed-client GUI prompt/download was not exercised.
- Firmware 1.1.0 is an offline-verified, hardware-unverified candidate for layout01 (H750VB/H743VI), published as a pre-release; it is not production-signed, not an online-update source and the board write path remains disabled. Firmware 1.0.1 is a historical candidate for older wiring and must not be used on layout01 hardware. Real L1 hardware, USB/UART, accuracy and long-term stability remain untested.
- 1.3.3 and earlier, including 1.3.3, do not contain the 1.3.4 update-handoff, launcher-readiness, cancellation, status-bar or sidebar fixes. If an older build reports “another update handoff is in progress”, do not delete handoff locks/state; stop capture/recording, exit normally and install 1.3.4 manually before using later online updates.
- Previously recorded open issues H03, H04 (host) and F06, F07 (firmware) were not separately retested in 1.3.4. The repository has no project open-source licence yet.
