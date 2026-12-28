# 分享与搜索说明

[English](share.md) · 简体中文

## 固定链接

- 仓库：<https://github.com/hachimi-auv/ArrayReader>
- 最新上位机发布：<https://github.com/hachimi-auv/ArrayReader/releases/latest>
- 上位机 1.3.0 发布：<https://github.com/hachimi-auv/ArrayReader/releases/tag/host-v1.3.0>
- 固件 1.0.1 候选：<https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1>
- 主图：[docs/images/arrayreader-main-zh-CN.png](images/arrayreader-main-zh-CN.png)（12 × 12 模拟数据）

## 一段话简介

ArrayReader 是面向无源电阻传感器阵列的 Windows 上位机与 L1 V1-mini 固件。它能显示 12 × 12 电阻热图、记录回放，并在有匹配的传感器标定曲线时估算压力。界面支持简体中文和 English，并提供软件更新中心与板卡扩展中心；1.3.0 带来圆角工作台与页签、可收起的活动栏、多板“停止全部”、双语窄屏修整与改版安装向导。1.3.0 安装器和便携 ZIP 在 GitHub Releases；源码与离线检查已通过，实板验证仍待进行。

## 中文短帖

> 找到一个无源电阻传感器阵列读出工具 ArrayReader：Windows 上位机 + L1 V1-mini（12×12）固件，中英双语，支持电阻热图、时序曲线、记录回放、压力标定以及软件更新/扩展中心。1.3.0 已发布，有安装版和便携 ZIP；源码与离线检查已通过，实板仍待验证。https://github.com/hachimi-auv/ArrayReader

## 英文短帖

> ArrayReader reads 12 × 12 passive resistive sensor arrays: a bilingual Windows desktop app (heatmap, recording/replay, calibration, software/extension centres) plus L1 V1-mini firmware. The 1.3.0 installer and portable ZIP are available; source/offline checks passed, hardware validation is pending. https://github.com/hachimi-auv/ArrayReader

## 发到哪里

- 任何能发链接的地方都可以：复制仓库地址或最新发布地址。群聊里用最新发布链接，读者可以自己选安装器或便携 ZIP。配图更容易看懂：附上 `docs/images/arrayreader-main-zh-CN.png`。
- 短帖加上下面的关键词/标签；长文（博客、知乎、B站简介、朋友圈长文）可用一段话简介，并链接到版本说明。
- GitHub 上：在仓库设置里填写 About 的 Description 和 Topics，并把主图上传为 Social preview（Settings → Social preview），分享卡片更清楚。
- 想要二维码：用任意可信的二维码工具把最新发布地址生成二维码即可，公开 Release 下载无需账号或令牌。

## 建议搜索关键词和标签

`#ArrayReader` `#resistive-sensor-array` `#sensor-array` `#data-acquisition` `#heatmap` `#pressure-mapping` `#Windows` `#PySide6` `#STM32H743` `#firmware` `#无源电阻传感器阵列` `#电阻阵列` `#阵列读出` `#压力分布` `#数据采集` `#上位机` `#固件` `#中英双语`

## 分享时请带上这些限制

- 1.3.0 是未签名的 Windows x64 构建。运行前请核对 SHA-256；安装、升级、卸载没有在干净机器上实际验证。
- 已签名 Stable 清单（`distribution/software/stable.json`）是在线更新提供项的权威列表；1.3.0 安装器和便携 ZIP 可直接从本次 Release 下载。
- 固件 1.0.1 是离线验证候选。真实 L1 硬件、USB/UART、精度和长期稳定性未测；板端写入路径关闭。
- 已知未关闭问题：H03、H04（上位机），F06、F07（固件）。仓库尚未选定开源许可证。
