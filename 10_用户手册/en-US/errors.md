# Error codes and troubleshooting

[Instructions for use](software.md) · [Firmware version instructions](versions.md) ·[Update wiring](wiring.md)

## ACK result code (0x80 response)

| Value | Name | Symptom/Cause | Next | Forbidden |
|---|---|---|---|---|
| 0 | OK | Success. START success means sid is non-0, the actual mHz is in ACK | Wait for the first frame | Do not treat ACK as DATA |
| 1 | BUSY | Another session occupies this board | Read-only wait; wait for owner to stop before starting manually | Do not preempt or change ports to continue purchasing |
| 2 | BAD_SESSION | Boot, interface ownership or sid do not match | Re-read INFO / STATUS, verify and then start manually | Do not use the old boot to send new commands |
| 3 | RATE_LIMIT | Exceeds the mode/interface/budget upper limit | Reduce the speed according to the upper limit or change USB1 (L1) | Do not bypass the host pre-check and send the actual product beyond the limit START |
| 4 | UNSUPPORTED | Unsupported mode, format, reserved bits, or command | View INFO caps/mode table | Do not use START_DIR or backscan for L1 |
| 5 | NOT_READY | Clock, power, calibration or USB status not ready | Wait for board to be ready and try again | Do not reset repeatedly || 6 | BAD_ARGUMENT | Illegal parameter length or value | Check mode, rate, single flag | Do not replay requests with the same seq but different content |
| 7 | FAULT | Hardware abnormality | Read STATUS, see counts, save diagnostics | Do not continue collecting or try to write |

## Status word

| word | meaning | next step |
|---|---|---|
| To be collected | Handshake, idle | Can select mode/rate to start |
| Starting / Started, waiting for the first frame | START has been sent or ACK is successful, no DATA yet | If it exceeds 1.5 s and there is no first frame, it will turn to timeout; check the status and link |
| Collecting | Data received | — |
| Stop waiting for confirmation | STOP Sent, not received ACK | Waiting for response/watchdog; do not open another session immediately |
| Stop without acknowledgment | STOP retry without ACK | Wait for 2 s heartbeat timeout on the board end; read STATUS and verify again |
| Data flow interruption | No valid frame beyond the ACK-period-adjusted watchdog (at least max(2 s, 3T+margin); lost connection/timeout) | Keep the last frame as history; re-handshake, no automatic resumption |
| Disconnected | The port was unplugged or the user disconnected | Handshake again after reconnection; old temperature/old session has been cleared |
| Read-only/Conflict | Inconsistent information on dual ports on the same board, duplicate roles, unregistered board type or unknown configuration | Read-only viewing, identity comparison; no startup, no writing |

## Temperature status (TEMP status)

0 Valid (including the real 0.0 °C); 1 Initializing; 2 Not connected; 3 Sampling failure; 4 Calibration abnormality; 5 Out of range; 6 Expired (determined by host or board end).
When it is not 0, the interface does not display the value; do not treat it as 0 °C. When the old firmware does not have a 0x20 temperature declaration, it does not send GET_TEMP and the interface displays "Not supported/Not declared".
"Not equipped" means that this board does not have this type of temperature source (L1 does not have a sensor body to measure temperature).

##Common startup/import error copy

| Copywriting | Reason | Next Step |
|---|---|---|
| Requesting 500 Hz exceeds the current declared upper limit of the port by 10 Hz | USB2's INFO currently declares an upper limit of 10000 mHz (declared value, not measured) | Slow down to ≤10 Hz or change to USB1 |
| The interface is not open for continuous acquisition | INFO caps bit1 is not set | Only single or exchange of open interfaces can be used |
| This board is a fixed row transmitter and column receiver, and does not support reverse direction | L1 only has FWD | Only uses FWD; do not send START_DIR |
| Bidirectional draft commands must not be used on real serial ports | Bidirectional is a draft, only for analog boards | Stop using it and report it as incompatible |
| Unregistered board type · Read-only | INFO model is not in the registered list | Do not unlock control; save INFO for maintainer to check |
| Unknown L1 map or size · read-only | model=1 but size/map_id/fmt is not a registered L1 | read-only and report |
| Dual-port information on the same board is inconsistent/firmware version conflict | Two-port signatures are inconsistent | Read-only; do not start or update || Unable to create the recording directory | The path is not writable/no location selected | Select a writable directory; recording should be stopped if the disk is slow/full and the written prefix should be retained |
| Import failed: The read unit is unknown | There is no Ω/kΩ/MΩ or Pa/kPa/MPa in the header | Complete the unit column name and then import |
| Pressure is not monotonic with conductance / Pressure values are repeated / Repeated resistance values correspond to different pressures | Curve data does not satisfy monotonic interpolation | Return to the original table for correction, uneven bad points |
| The same file contains two directions: loading and unloading | A curve cannot represent loading and unloading at the same time | Split a file according to the direction, and indicate the direction when importing |
| Unscaled (outside curve coverage) | R outside curve G coverage | No extrapolation; supplement coverage points or just use Ω |
| Unknown recording format version | Recording schema is not arrayreader.recording/1 | Read-only prompt, no automatic upgrade |

## INFO related error codes (internal/log)

- version_state=missing: Old V1.0 does not have tag1/tag2 → displays "Unknown firmware version · Unable to determine".
- version_state=duplicate: tag1/tag2 duplicate → unknown.
- version_state=invalid: field is too long, control character, wrong encoding, SemVer is illegal or the field is incomplete → unknown.
- temp_problem is not empty: 0x20 The temperature statement is repeated/the length is wrong/the source ID is repeated/the period is not within 100–60000 ms → do not declare the temperature source and do not send GET_TEMP.
- bidir_problem non-empty: 0x10–0x13 missing, duplicate, port out of bounds/duplicate, illegal rate table → do not use START_DIR.

## How to give a reproducible problem report

1. Write down the time, board name, last 4 digits of UID, firmware version, interface and status word.
2. Open the diagnostic page and "Copy desensitization diagnostic information" (excluding full UID, local path, and key).
3. Provide the latest record directory (or manifest and count), exported selected points CSV, and log text.
4. Use [Problem Feedback Template](feedback.md). Do not attach real keys, personal paths, or screenshots that have not been desensitized.