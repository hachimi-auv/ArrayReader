"""Simulated firmware update transaction for authorised simulated targets only.

Every stage records an explicit call counter.  Nothing here opens serial ports,
talks to a bootloader or touches flash: it exists to exercise the authorisation
state machine and recovery paths with a write-call recorder.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import firmware as F


@dataclass
class UpdateOutcome:
    state: str
    ok: bool
    message: str
    sim_installs: int = 0
    calls: dict = field(default_factory=dict)
    new_version: str | None = None
    log: list = field(default_factory=list)


STAGES = ("quiesce", "identity_check", "enter_bootloader", "erase", "write_blocks",
          "verify", "trial_boot", "confirm")


class SimulatedUpdater:
    """Writes only into a simulated ledger; never calls a real programmer."""

    def __init__(self):
        self.total_calls = {s: 0 for s in STAGES}
        self.history = []

    def _c(self, calls, stage):
        calls[stage] = calls.get(stage, 0) + 1
        self.total_calls[stage] += 1

    def install(self, device: dict, target: dict, *, fault: str | None = None,
                reenum_uid: str | None = None) -> UpdateOutcome:
        calls = {}
        log = []
        gate = F.install_gate(device, target)
        if not gate.compatible:
            out = UpdateOutcome("rejected", False, "；".join(gate.reasons) or "不允许安装",
                                0, calls, None, log)
            self.history.append(out)
            return out
        self._c(calls, "quiesce")
        log.append("已请求停止采集并等待空闲（模拟）")
        self._c(calls, "identity_check")
        uid_now = reenum_uid if reenum_uid is not None else device.get("uid_hex", "SIM-UID")
        expect = device.get("uid_hex", "SIM-UID")
        if uid_now != expect:
            out = UpdateOutcome("target_changed", False, "再次核验失败：重枚举后的目标不是锁定板，禁止擦除",
                                0, calls, None, log)
            self.history.append(out)
            return out
        if fault == "hash_fail":
            out = UpdateOutcome("failed", False, "下载后被替换或摘要不符，禁止进入引导",
                                0, calls, None, log)
            self.history.append(out)
            return out
        if fault == "pre_erase":
            out = UpdateOutcome("aborted", False, "擦除前安全检查失败，未写入",
                                0, calls, None, log)
            self.history.append(out)
            return out
        self._c(calls, "enter_bootloader")
        log.append("进入模拟引导环境，目标 UID 锁定")
        self._c(calls, "erase")
        self._c(calls, "write_blocks")
        if fault == "write_fail":
            out = UpdateOutcome("failed", False, "模拟写入失败，保持旧版本", 1, calls, None, log)
            self.history.append(out)
            return out
        if fault in ("power_loss_stage", "power_loss_after_stage"):
            # one committed install transaction; newly written slot is intact but unconfirmed
            self._c(calls, "verify")
            out = UpdateOutcome("rolled_back", False,
                                "模拟断电：未确认的新版未激活，已恢复旧版（未重复提交）",
                                1, calls, device.get("app_version"), log)
            self.history.append(out)
            return out
        self._c(calls, "verify")
        self._c(calls, "trial_boot")
        if fault == "trial_boot_fail":
            log.append("试启动失败，回退到旧版本")
            out = UpdateOutcome("rolled_back", False, "试启动失败，已回退旧版；禁止重复提交",
                                1, calls, device.get("app_version"), log)
            self.history.append(out)
            return out
        self._c(calls, "confirm")
        log.append("重启后重新握手：版本、自检、空闲状态核验通过")
        out = UpdateOutcome("success", True, "模拟升级成功；设备保持空闲，等待用户重新开始采集",
                            1, calls, target.get("version"), log)
        self.history.append(out)
        return out
