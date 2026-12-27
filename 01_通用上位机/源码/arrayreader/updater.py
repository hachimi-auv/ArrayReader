"ZH: 仅针对授权模拟目标的模拟固件更新事务。\n\n每个阶段都会记录一个显式的调用计数器。  这里没有打开串行端口，\n与引导加载程序对话或接触闪存：它的存在是为了行使授权\n带有写调用记录器的状态机和恢复路径。\n\nEN: Simulated firmware update transaction for authorised simulated targets only.\n\nEvery stage records an explicit call counter.  Nothing here opens serial ports,\ntalks to a bootloader or touches flash: it exists to exercise the authorisation\nstate machine and recovery paths with a write-call recorder."
from __future__ import annotations
from .i18n import tr as _tr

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
    "ZH: 仅写入模拟账本；从不打电话给真正的程序员。\n\nEN: Writes only into a simulated ledger; never calls a real programmer."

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
            out = UpdateOutcome("rejected", False, "；".join(gate.reasons) or _tr("msg.cbddb5b4cbc6"),
                                0, calls, None, log)
            self.history.append(out)
            return out
        self._c(calls, "quiesce")
        log.append(_tr("msg.c792bbd98745"))
        self._c(calls, "identity_check")
        uid_now = reenum_uid if reenum_uid is not None else device.get("uid_hex", "SIM-UID")
        expect = device.get("uid_hex", "SIM-UID")
        if uid_now != expect:
            out = UpdateOutcome("target_changed", False, _tr("msg.e799b563e6d9"),
                                0, calls, None, log)
            self.history.append(out)
            return out
        if fault == "hash_fail":
            out = UpdateOutcome("failed", False, _tr("msg.fdac2959fd0b"),
                                0, calls, None, log)
            self.history.append(out)
            return out
        if fault == "pre_erase":
            out = UpdateOutcome("aborted", False, _tr("msg.0c90ffaa3cbf"),
                                0, calls, None, log)
            self.history.append(out)
            return out
        self._c(calls, "enter_bootloader")
        log.append(_tr("msg.a805c8b0ff3d"))
        self._c(calls, "erase")
        self._c(calls, "write_blocks")
        if fault == "write_fail":
            out = UpdateOutcome("failed", False, _tr("msg.a4c371c1ef37"), 1, calls, None, log)
            self.history.append(out)
            return out
        if fault in ("power_loss_stage", "power_loss_after_stage"):
            # one committed install transaction; newly written slot is intact but unconfirmed | ZH: 一项已提交的安装事务；新写入的槽位完好但未经确认
            self._c(calls, "verify")
            out = UpdateOutcome("rolled_back", False,
                                _tr("msg.050b562acd54"),
                                1, calls, device.get("app_version"), log)
            self.history.append(out)
            return out
        self._c(calls, "verify")
        self._c(calls, "trial_boot")
        if fault == "trial_boot_fail":
            log.append(_tr("msg.00cb9f3f3330"))
            out = UpdateOutcome("rolled_back", False, _tr("msg.8fc73da1cda8"),
                                1, calls, device.get("app_version"), log)
            self.history.append(out)
            return out
        self._c(calls, "confirm")
        log.append(_tr("msg.cc3a062d99e9"))
        out = UpdateOutcome("success", True, _tr("msg.980d4366f203"),
                            1, calls, target.get("version"), log)
        self.history.append(out)
        return out
