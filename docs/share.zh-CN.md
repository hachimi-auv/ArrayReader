# 分享与搜索说明

[English](share.md) · 简体中文

## 固定链接

- 仓库：<https://github.com/hachimi-auv/ArrayReader>
- 最新上位机发布：<https://github.com/hachimi-auv/ArrayReader/releases/latest>
- 上位机 1.3.4 发布：<https://github.com/hachimi-auv/ArrayReader/releases/tag/host-v1.3.4>
- 固件 1.1.0 双目标候选（layout01；未实板；预发布）：<https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.1.0>
- 固件 1.0.1 历史候选（旧布线；不能用于 layout01）：<https://github.com/hachimi-auv/ArrayReader/releases/tag/fw-L1-V1-mini-v1.0.1>
- 主图（12 × 12 模拟数据）：[中文：docs/images/arrayreader-main-zh-CN.png](images/arrayreader-main-zh-CN.png) · [English：docs/images/arrayreader-main-en-US.png](images/arrayreader-main-en-US.png)

## 一段话简介

ArrayReader 是面向无源电阻传感器阵列的 Windows 上位机与 L1 V1-mini 固件。它能显示 12 × 12 电阻热图、记录回放，并在有匹配的传感器标定曲线时估算压力。界面支持简体中文和 English，并提供软件更新中心与板卡扩展中心。1.3.2 已加入工作台 01 功能集（板卡中心、传感器库与可复用档案、接线映射与可选划线识别、自定义整帧率、长记录 CSV 导出、9×9 小阵列视图与教程）；1.3.3 修复了安装器升级准备阶段 Out Of Range。1.3.4 纳入更新交接并发与重复退出保护、启动器就绪确认与普通复用/准备非阻塞提示、取消一致性与迟到安装防护，以及状态栏任务项、非模态详情与侧栏四格修正，其余协议、记录与更新行为沿用 1.3.3。1.3.4 安装器和便携 ZIP 在 GitHub Releases；源码/离线检查与包自检已通过，实板、真实安装与候选包验收仍待进行。已签名 Stable 清单现已登记 1.3.4（序号 6）；1.3.4 在线更新已开通。2027-01-02 网页工作台更新了 V1.1 双固件/高速采集与只读固件身份面板，并预发布未实板的 L1 V1-mini 1.1.0 双目标固件候选；桌面版仍为 1.3.4。

## 中文短帖

> 找到一个无源电阻传感器阵列读出工具 ArrayReader：Windows 上位机 + L1 V1-mini（12×12）固件，中英双语，支持电阻热图、时序曲线、记录回放、压力标定以及软件更新/扩展中心。1.3.4 已发布，纳入更新交接并发/重复退出保护、启动器就绪确认、非阻塞复用提示、取消一致性与迟到安装防护，以及状态栏任务项、非模态详情与侧栏四格修正；安装版和便携 ZIP 可用，源码与离线检查通过，已签 Stable 清单已登记 1.3.4（序号 6）并开放在线更新，实板与真实安装仍待验证。https://github.com/hachimi-auv/ArrayReader

## 英文短帖

> ArrayReader reads 12 × 12 passive resistive sensor arrays: a bilingual Windows desktop app (heatmap, recording/replay, calibration, software/extension centres) plus L1 V1-mini firmware. 1.3.4 adds update-handoff concurrency and duplicate-exit protection, launcher readiness confirmation with non-blocking reuse/preparing notices, cancellation consistency and late-install protection, plus a status-bar task item, non-modal details and sidebar four-state fixes. The installer and portable ZIP are available and the signed Stable catalog now lists 1.3.4 (sequence 6) with online updates enabled; source/offline checks passed, while hardware and real-install validation are pending. https://github.com/hachimi-auv/ArrayReader

## 发到哪里

- 任何能发链接的地方都可以：复制仓库地址或最新发布地址。群聊里用最新发布链接，读者可以自己选安装器或便携 ZIP。配图更容易看懂：中文帖附 `docs/images/arrayreader-main-zh-CN.png`，英文帖附 `docs/images/arrayreader-main-en-US.png`。
- 短帖加上下面的关键词/标签；长文（博客、知乎、B站简介、朋友圈长文）可用一段话简介，并链接到版本说明。
- GitHub 上：在仓库设置里填写 About 的 Description 和 Topics，并把主图上传为 Social preview（Settings → Social preview），分享卡片更清楚。
- 想要二维码：用任意可信的二维码工具把最新发布地址生成二维码即可，公开 Release 下载无需账号或令牌。

## 建议搜索关键词和标签

`#ArrayReader` `#resistive-sensor-array` `#sensor-array` `#data-acquisition` `#heatmap` `#pressure-mapping` `#Windows` `#PySide6` `#STM32H743` `#firmware` `#无源电阻传感器阵列` `#电阻阵列` `#阵列读出` `#压力分布` `#数据采集` `#上位机` `#固件` `#中英双语`

## 分享时请带上这些限制

- 1.3.4 是未签名的 Windows x64 构建。运行前请核对 SHA-256；安装、升级、卸载及候选包验收没有在干净机器上实际验证。双语注释审计是已记录缺口（2,882 个文档字符串中 2,875 个、3,925 个注释块中 2,423 个为双语）。
- 已签名 Stable 清单（`distribution/software/stable.json`）现已登记 1.3.4（序号 6，签发 2027-01-01T04:03:12Z，到期 2027-06-30T04:03:12Z）；安装器和便携 ZIP 也可直接从本次 Release 下载。未实际执行已安装客户端的提示/下载。
- 固件 1.1.0 是面向 layout01 的离线验证、未实板候选（H750VB/H743VI），以预发布提供；非生产签名、不是在线更新源，板端写入路径仍关闭。固件 1.0.1 是旧布线的历史候选，不能用于 layout01 硬件。真实 L1 硬件、USB/UART、精度和长期稳定性仍未测。
- 1.3.3 及更早版本（包括 1.3.3）不包含 1.3.4 的更新交接、启动器就绪确认、取消一致性、状态栏与侧栏修复。若旧版提示“另一个更新交接仍在进行”，不要删除交接锁/状态；请停止采集/录制、正常退出，手动安装 1.3.4 后再使用后续在线更新。
- 此前记录的未关闭问题 H03、H04（上位机）与 F06、F07（固件）在 1.3.4 未单独复测。仓库尚未选定开源许可证。
