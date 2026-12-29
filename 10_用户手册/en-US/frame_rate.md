# Custom whole-frame rate

After choosing a board you can type the **whole frame rate (Hz)** you want directly — no need to hunt for a settings page, calculate serial bandwidth or work in mHz. The rate is governed by the capability declared for the current board, interface, mode and direction. This page covers entry, caps, quantisation preview, slow capture and changing the rate at runtime.

Applies to module 09. Related: [Boards and the two simulators](boards.md) · [CSV export and long recordings](csv_export.md) · [Error codes and troubleshooting](errors.md).

## 1 Choose a board before setting the rate

- **Without a concrete board, the frame-rate box and presets are disabled**, showing “Select a board first”. Board introduction pages only show ranges; nothing is editable and the first board is never operated by default.
- After selecting a connected real or simulated board with a complete handshake and control ownership, the capture-settings title shows the board name, short ID, source and current control port.
- Replay/demo, disconnection, declaration conflict, waiting for handshake, read-only or no control permission disable the control with a reason.
- Mode and frame rate are independent: B / P2 / F define scanning, while Hz is the whole frame rate. **Changing the rate never changes the mode for you**, and changing mode never silently changes the chosen Hz.
- First use takes the effective default from the board (currently 10 Hz, subject to the INFO cap). In single-read mode the box is greyed but the continuous value is retained; the command sends rate 0.

## 2 Entry and validation

With Continuous selected the UI shows **Frame rate [ 123.456 ▾ ] Hz**: select-all and type, paste, or step with the keyboard; the dropdown lists common values supported by this board, recent values and “Current cap”.

- Decimals are allowed without forcing a slider or fixed steps; Up/Down steps by 1 Hz, Shift by 10 Hz and Ctrl by 0.1 Hz (see the control hints), clamped to the capability range.
- **The mouse wheel never edits the value**; Enter only confirms the entry and sends no command by itself.
- Below the box the UI always shows the range, limit source and frame period, e.g. “Range 0.001–10 Hz (0.001 Hz is protocol resolution, not a hardware minimum) · Limit source: interface output limit max_port · Frame period ≈ 133.3 ms”. The limit source may be the board acquisition limit `max_acq`, interface output limit `max_port`, current mode limit or bidirectional mode/direction limit.
- Invalid input is explained in place and Start is disabled: empty, negative, zero in Continuous, non-finite, exponent notation (`1e2`), ambiguous thousands separators (commas/spaces/underscores), more than 3 decimals, outside the protocol-encodable mHz range, etc.
- The decimal separator follows the UI language; 0.001 Hz is the protocol resolution (at most 3 decimals); internally it converts to integer mHz with decimal fixed-point arithmetic and never promises hardware steps.
- **A zero limit forbids continuous capture** and is never skipped to pick another positive number. Interfaces/modes/directions that do not offer continuous or single capture are explicitly disabled.
- If 500 Hz was selected and the control port changes to a 10 Hz-only interface, the value is kept and marked “Above current limit”, with a “Use 10 Hz” button; it takes effect only after you confirm.
- Each source, board instance, interface, mode and direction keeps its own **last successful requested value**; returning to the original board restores it. A quantised ACK is never stored as the user preference. Without a reliable board identity only session preferences are kept.

## 3 Requested, acknowledged and received; quantisation preview

After starting, the UI shows **Requested {req} → board confirmed {ack} Hz**, received rate, dropped frames and drawing FPS separately; before ACK it shows “waiting for confirmation”. Compact layouts keep the ack value and expand for details.

### 3.1 Who decides the ACK

- **Simulators** ACK the requested value without timer quantisation; real boards are governed by the board ACK.
- **L1 V1-mini candidate-firmware timer model**: B/P2 modes use an 80 µs tick, F uses 41 µs, with 24 ticks per frame. For example, requesting 123.456 Hz → 102 ticks → about 122.549 Hz acknowledged; 499 Hz → 480.769 Hz; 500 Hz → 500 Hz.
- When the timer model is reliably detected the UI shows “Requested 123.456 → expected 122.549 Hz; board ACK is authoritative”, lists nearby achievable values and lets you pick one in a click. **The preview never alters the simulator ACK or the board timer.**
- With an unknown timer model the UI shows “Timer model unknown: board ACK is authoritative”. Future boards that support only discrete values or steps are presented by capability, never with a global fixed step.
- These L1 numbers come from the candidate-firmware model and are examples, **not product guarantees or measured board values**. Simulated USB1 ACKs about 520.833 Hz and USB2 10 Hz; the simulated 32×32 P2 ACKs 10 Hz in both directions. The effective range always follows the current INFO.
- A zero limit always forbids continuous capture; before start the same board, interface generation and latest declarations are re-validated; missing handshake, declaration conflicts or unknown combinations cannot start.

### 3.2 Data-volume basis

The “estimated data per minute for the current configuration” link opens [CSV export and long recordings](csv_export.md). Estimates state whether they use the requested or acknowledged rate; native recording budget and CSV export size are separate. Changing drawing refresh, dropping frames, interpolation or CSV extraction never fakes board tuning.

## 4 Single read vs continuous capture

- **Single read**: sends no rate (command rate 0); the box is greyed while the continuous value is retained; one START → one DATA frame → automatic end, never retried a second time.
- **Continuous**: captures at the requested whole frame rate until stopped; inter-frame waits follow the ACK period plus jitter margin so low-rate capture is not falsely declared offline.

## 5 Slow capture

The former “1.5 s to first frame / 2 s between frames” watchdog now follows the ACK period and jitter margin: first frame at least max(1.5 s, 2T + margin), between frames at least max(2 s, 3T + margin), where T is the acknowledged period. Control ACK, PING, port removal and disconnect criteria stay independent, so a slow board is never reported lost only after minutes.

- Below 1 Hz the UI shows time since the last frame and a multi-cycle received estimate; with too few samples it shows “waiting for the next frame” instead of declaring a disconnect after one quiet second.
- The effective protocol and declared capability set the lower bound; 0.001 Hz is representation/protocol precision, not a rate every board can run at.
- Simulated clock, full-chain watchdogs, cancelling before the first frame, status statistics and long-interval rollover are covered by offscreen tests; very low real-board rates remain untested on hardware.

## 6 Changing the rate at runtime

While capturing, the box cannot be edited directly. Click **Adjust frame rate…**, edit the pending value and confirm the warning “Stops this board and restarts in a new session”. The confirmed flow is **STOP → successful ACK → revalidate the same board → START / START_DIR → successful ACK**, producing a new sid and an explicitly segmented timeline.

- While recording, end recording and handle the draft per task 07 first; otherwise the rate change is blocked with a reason.
- You may cancel before confirmation and no STOP is sent. If STOP is already in flight, cancelling cannot recall it, but **no new session will start**.
- Waiting for commands, disconnection, target switching, lost control ownership, ACK failure or timeout never starts twice or touches other boards; if the old session is already stopped the UI says so truthfully.
- Late ACKs are ignored; a failed change reports the reason and the old session may already be stopped. Seamless rate changes are not promised for boards that do not support them.
- Two boards run independently: a rate change affects only the current board while the other keeps capturing/recording.

## 7 Boundaries and untested items

- This round changes only the host app, simulator and tests; **firmware and wire protocol are unchanged**.
- L1 candidate-firmware ticks and quantisation results are model previews only; real-board rates (USB1/USB2 measured rates, timer jitter, very low rates and runtime rate changes) have not been hardware-verified.
- The 32×32 is planned hardware and currently simulation-only (10 Hz simulated cap); this is not a claim about future real hardware.
- See evidence folder `08_验证/待复验/工作台交互与传感器库01/09_帧率/` and integration `未测项.md` for details.
