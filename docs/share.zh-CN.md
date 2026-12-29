# 分享与搜索说明

[English](share.md) · 简体中文

## 固定链接

- 仓库：<https://github.com/hachimi-auv/ArrayReader>
- 最新上位机发布：<https://github.com/hachimi-auv/ArrayReader/releases/latest>
- 上位机 1.3.2 发布：<https://github.com/hachimi-auv/ArrayReader/releases/tag/host-v1.3.2>
- 固件 1.0.1 候选：<https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1>
- 主图（12 × 12 模拟数据）：[中文：docs/images/arrayreader-main-zh-CN.png](images/arrayreader-main-zh-CN.png) · [English：docs/images/arrayreader-main-en-US.png](images/arrayreader-main-en-US.png)

## 一段话简介

ArrayReader 是面向无源电阻传感器阵列的 Windows 上位机与 L1 V1-mini 固件。它能显示 12 × 12 电阻热图、记录回放，并在有匹配的传感器标定曲线时估算压力。界面支持简体中文和 English，并提供软件更新中心与板卡扩展中心。1.3.2 新增工作台 01 功能集（板卡中心、传感器库与可复用档案、接线映射与可选划线识别、自定义整帧率、长记录 CSV 导出、9×9 小阵列视图与教程）及其主验收复修：档案/接线/录制/导出统一使用同一生效映射；嵌套选接线与 9×9 向导需显式确认；后台更新下载完成后以非模态底栏提示；并可记录线阻、R₀ 基线与临时调零。1.3.2 安装器和便携 ZIP 在 GitHub Releases；源码与离线检查已通过，实板与真实安装验证仍待进行。

## 中文短帖

> 找到一个无源电阻传感器阵列读出工具 ArrayReader：Windows 上位机 + L1 V1-mini（12×12）固件，中英双语，支持电阻热图、时序曲线、记录回放、压力标定以及软件更新/扩展中心。1.3.2 已发布，新增传感器库与档案、接线映射/划线识别、自定义整帧率、CSV 长记录导出、9×9 小阵列与教程，并统一映射来源、修复嵌套选接线确认；安装版和便携 ZIP 可用，源码与离线检查通过，实板仍待验证。https://github.com/hachimi-auv/ArrayReader

## 英文短帖

> ArrayReader reads 12 × 12 passive resistive sensor arrays: a bilingual Windows desktop app (heatmap, recording/replay, calibration, software/extension centres) plus L1 V1-mini firmware. 1.3.2 adds a sensor library and profiles, wiring mapping/swipe recognition, custom whole-frame rate, long-record CSV export, 9×9 small-array views and a tutorial, and fixes mapping and nested-wiring confirmation. The installer and portable ZIP are available; source/offline checks passed, hardware validation is pending. https://github.com/hachimi-auv/ArrayReader

## 发到哪里

- 任何能发链接的地方都可以：复制仓库地址或最新发布地址。群聊里用最新发布链接，读者可以自己选安装器或便携 ZIP。配图更容易看懂：中文帖附 `docs/images/arrayreader-main-zh-CN.png`，英文帖附 `docs/images/arrayreader-main-en-US.png`。
- 短帖加上下面的关键词/标签；长文（博客、知乎、B站简介、朋友圈长文）可用一段话简介，并链接到版本说明。
- GitHub 上：在仓库设置里填写 About 的 Description 和 Topics，并把主图上传为 Social preview（Settings → Social preview），分享卡片更清楚。
- 想要二维码：用任意可信的二维码工具把最新发布地址生成二维码即可，公开 Release 下载无需账号或令牌。

## 建议搜索关键词和标签

`#ArrayReader` `#resistive-sensor-array` `#sensor-array` `#data-acquisition` `#heatmap` `#pressure-mapping` `#Windows` `#PySide6` `#STM32H743` `#firmware` `#无源电阻传感器阵列` `#电阻阵列` `#阵列读出` `#压力分布` `#数据采集` `#上位机` `#固件` `#中英双语`

## 分享时请带上这些限制

- 1.3.2 是未签名的 Windows x64 构建。运行前请核对 SHA-256；安装、升级、卸载没有在干净机器上实际验证。双语注释审计是已记录缺口（2,718 个文档字符串中 2,714 个、3,665 个注释块中 2,340 个）。
- 已签名 Stable 清单（`distribution/software/stable.json`）现已登记 1.3.2（序号 4，签发 2026-12-29T17:34:23Z，到期 2027-06-27T17:34:23Z）；安装器和便携 ZIP 也可直接从本次 Release 下载。
- 固件 1.0.1 是离线验证候选。真实 L1 硬件、USB/UART、精度和长期稳定性未测；板端写入路径关闭。
- 此前记录的未关闭问题 H03、H04（上位机）与 F06、F07（固件）在 1.3.2 未单独复测。仓库尚未选定开源许可证。
