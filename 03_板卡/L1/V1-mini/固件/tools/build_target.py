"""ZH: 可复现的 STM32H743VIT6 目标构建（arm-none-eabi-gcc + ST HAL/CMSIS）。

用法:
  python -B tools/build_target.py --gcc <ARM GNU bin 目录或 arm-none-eabi-gcc.exe>
默认寻找 PATH 上的 arm-none-eabi-gcc，或环境变量 ARM_GCC_BIN。
输出: build/target/firmware.elf/.map/.hex/.bin 与 build_target.log
EN: Reproducible STM32H743VIT6 target build (arm-none-eabi-gcc + ST HAL/CMSIS).

Usage:
  python -B tools/build_target.py --gcc <ARM GNU bin dir or arm-none-eabi-gcc.exe>
By default it looks for arm-none-eabi-gcc on PATH or the ARM_GCC_BIN environment variable.
Outputs: build/target/firmware.elf/.map/.hex/.bin and build_target.log
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.path.abspath(__file__)).parent.parent  # ZH: 若经 ASCII junction 运行则保留该路径。 EN: keep ASCII junction path if used


def pick_gcc(arg: str | None) -> Path:
    cand = []
    if arg:
        p = Path(arg)
        cand += [p, p / "arm-none-eabi-gcc.exe", p / "bin" / "arm-none-eabi-gcc.exe"]
    if os.environ.get("ARM_GCC_BIN"):
        p = Path(os.environ["ARM_GCC_BIN"])
        cand += [p, p / "arm-none-eabi-gcc.exe", p / "bin" / "arm-none-eabi-gcc.exe"]
    w = shutil.which("arm-none-eabi-gcc")
    if w:
        cand.append(Path(w))
    for p in cand:
        if p.is_file() and p.name.lower().startswith("arm-none-eabi-gcc"):
            return p
    raise SystemExit("arm-none-eabi-gcc not found. Pass --gcc <bin-dir> or set ARM_GCC_BIN. "
                     "Candidate checked: " + ", ".join(map(str, cand)))


def run(cmd: list[str], log: list[str], cwd: Path, env: dict) -> None:
    log.append("$ " + " ".join(str(x) for x in cmd))
    r = subprocess.run(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    log.append(r.stdout)
    if r.returncode != 0:
        (ROOT / "build").mkdir(exist_ok=True)
        (ROOT / "build" / "build_target.log").write_text("\n".join(log), encoding="utf-8")
        print("\n".join(log[-80:]))
        raise SystemExit("command failed (%d): %s" % (r.returncode, " ".join(map(str, cmd))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gcc", default=None)
    ap.add_argument("--out", default=str(ROOT / "build" / "target"))
    ap.add_argument("--full-assert", action="store_true",
                    help="F01 debug build: add -DUSE_FULL_ASSERT and drop -DNDEBUG")
    args = ap.parse_args()
    gcc = pick_gcc(args.gcc)
    bindir = gcc.parent
    gxx = str(gcc)
    objcopy = str(bindir / "arm-none-eabi-objcopy.exe")
    size = str(bindir / "arm-none-eabi-size.exe")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    obj = out / "obj"
    obj.mkdir(exist_ok=True)
    tmp = ROOT / "build" / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["TEMP"] = str(tmp); env["TMP"] = str(tmp)
    log: list[str] = []
    r = subprocess.run([gxx, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, errors="replace")
    log.append(r.stdout)

    incs = [
        ROOT / "src" / "core", ROOT / "src" / "target",
        ROOT / "third_party" / "stm32h7xx_hal_driver" / "Inc",
        ROOT / "third_party" / "cmsis_device_h7" / "Include",
        ROOT / "third_party" / "cmsis_core",
        ROOT / "third_party" / "stm32_usb_device" / "Core" / "Inc",
        ROOT / "third_party" / "stm32_usb_device" / "Class" / "CDC" / "Inc",
    ]
    cflags = ["-mcpu=cortex-m7", "-mthumb", "-mfpu=fpv5-d16", "-mfloat-abi=hard",
              "-std=c11", "-O2", "-g3", "-ffunction-sections", "-fdata-sections",
              "-Wall", "-Wextra", "-Wno-unused-parameter", "-Wno-sign-compare",
              "-DSTM32H743xx", "-DUSE_HAL_DRIVER"]
    if not args.full_assert:
        cflags.append("-DNDEBUG")
    else:
        cflags.append("-DUSE_FULL_ASSERT=1")
    cflags += ["-I" + str(i) for i in incs]

    hal = ROOT / "third_party" / "stm32h7xx_hal_driver" / "Src"
    hal_names = ["stm32h7xx_hal.c", "stm32h7xx_hal_cortex.c", "stm32h7xx_hal_rcc.c",
                 "stm32h7xx_hal_rcc_ex.c", "stm32h7xx_hal_gpio.c", "stm32h7xx_hal_dma.c",
                 "stm32h7xx_hal_dma_ex.c", "stm32h7xx_hal_pwr.c", "stm32h7xx_hal_pwr_ex.c",
                 "stm32h7xx_hal_flash.c", "stm32h7xx_hal_flash_ex.c", "stm32h7xx_hal_adc.c",
                 "stm32h7xx_hal_adc_ex.c", "stm32h7xx_hal_tim.c", "stm32h7xx_hal_tim_ex.c",
                 "stm32h7xx_hal_uart.c", "stm32h7xx_hal_uart_ex.c", "stm32h7xx_hal_pcd.c",
                 "stm32h7xx_hal_pcd_ex.c", "stm32h7xx_hal_rng.c", "stm32h7xx_hal_iwdg.c",
                 "stm32h7xx_hal_exti.c", "stm32h7xx_ll_usb.c"]
    cs = [ROOT / "src" / "core" / x for x in ("proto.c", "r16.c", "temp_cal.c", "fw_core.c")]
    cs += [ROOT / "src" / "target" / x for x in ("main.c", "board_pins.c", "clock.c", "timebase.c",
                                                 "scan.c", "temp_service.c", "serial.c",
                                                 "usb_app.c", "usbd_conf.c", "usbd_desc.c",
                                                 "usbd_cdc_if.c", "stm32h7xx_it.c", "assert_failed.c")]
    cs += [hal / x for x in hal_names]
    cs += [ROOT / "third_party" / "cmsis_device_h7" / "system_stm32h7xx.c"]
    usb = ROOT / "third_party" / "stm32_usb_device"
    cs += [usb / "Core" / "Src" / x for x in ("usbd_core.c", "usbd_ctlreq.c", "usbd_ioreq.c")]
    cs += [usb / "Class" / "CDC" / "Src" / "usbd_cdc.c"]
    missing = [str(x) for x in cs if not x.exists()]
    if missing:
        raise SystemExit("missing sources:\n" + "\n".join(missing))

    objs: list[Path] = []
    for s in cs:
        o = obj / (s.stem + ".o")
        run([gxx] + cflags + ["-c", str(s), "-o", str(o)], log, ROOT, env)
        objs.append(o)
    start = ROOT / "third_party" / "cmsis_device_h7" / "startup_stm32h743xx.s"
    so = obj / "startup_stm32h743xx.o"
    run([gxx] + cflags + ["-c", str(start), "-o", str(so)], log, ROOT, env)
    objs.append(so)

    elf = out / "firmware.elf"
    mapf = out / "firmware.map"
    ldflags = ["-mcpu=cortex-m7", "-mthumb", "-mfpu=fpv5-d16", "-mfloat-abi=hard",
               "-T", str(ROOT / "linker" / "STM32H743VITX_FLASH.ld"),
               "-Wl,--gc-sections", "-Wl,--print-memory-usage", "-Wl,--cref", "-Wl,--no-warn-rwx-segments",
               "-Wl,-Map=" + str(mapf), "--specs=nano.specs", "--specs=nosys.specs"]
    run([gxx] + ldflags + [str(x) for x in objs] + ["-lm", "-o", str(elf)], log, ROOT, env)
    run([objcopy, "-O", "ihex", str(elf), str(out / "firmware.hex")], log, ROOT, env)
    run([objcopy, "-O", "binary", str(elf), str(out / "firmware.bin")], log, ROOT, env)
    run([size, str(elf)], log, ROOT, env)

    logname = "build_target_assert.log" if args.full_assert else "build_target.log"
    (ROOT / "build" / logname).write_text("\n".join(log), encoding="utf-8")
    (out / "build.log").write_text("\n".join(log), encoding="utf-8")
    for x in ("firmware.elf", "firmware.map", "firmware.hex", "firmware.bin"):
        p = out / x
        print("%-15s %d bytes" % (x, p.stat().st_size))
    print("OK build_target")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())