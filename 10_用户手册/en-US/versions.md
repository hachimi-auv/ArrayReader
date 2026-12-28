# Firmware version description

[Instructions](software.md) · [Maintainer Release Guide](maintainer.md) · Firmware Center Design

## Where does the version come from?

Firmware is reported in optional TLVs in INFO: tag 1 = application firmware SemVer (UTF-8, 1–64 bytes without v and trailing zeros), tag 2 = hardware revision.
The versions and hardware revisions of the two ports must be consistent; missing, duplicate, overlong, control characters, wrong encoding or illegal SemVer will always display "Unknown" or "Conflict".
Don’t fill it in with history or guesswork. The V1.0 boss without a version field displays "firmware version unknown · Unable to determine", and R16 can still be read.

Current candidate sample firmware: L1 Simulation 1.2.0 / V1-mini; SIM for offline draft simulation only. Program version ArrayReader 1.2.2.
Software version, protocol minor, Bootloader version and selected firmware package are not interchangeable.

## Channels and comparisons

- Only the stable channel is viewed by default; beta pre-releases will not be recommended as stable (you need explicit permission to view them).
- SemVer 2.0.0: 1.10.0 > 1.9.9, 1.3.0 > 1.3.0-rc.1; build metadata does not participate in comparison.
- Directory generation is incremented. Downgraded and different content of the same generation are rejected; expired directories are only allowed to be viewed, but installation approval is not allowed.
- Retraction priority reporting: Effective signature directories explicitly retract the current version → "This version has been withdrawn" and will not be automatically downgraded or overwritten.
- The local version is higher than the stable recommendation → "Higher than the recommended version" and will not be automatically downgraded.

## The meaning of the small letters under the device name

| Copywriting | Meaning | Whether it can be installed |
|---|---|---|
| Firmware v1.2.0 · No update source configured | No production source/local snapshot configured | No |
| Firmware v1.2.0 · Not checked | Powered but not checked online, no valid cache | No (unknown if it is the latest) |
| Firmware v1.2.0 · Checking | Background asynchronous query, non-blocking version display | Temporarily unavailable |
| Firmware v1.2.0 · Directory expired | Cache signature is valid but expired | Read only |
| Firmware v1.2.0 · Can be updated to v1.3.0 | There is a compatible recommended version, and the channel is qualified (simulating the state machine branch of the authorization target) | User confirmation is still required |
| Firmware v1.2.0 · New version available, download only | New version compatible but missing installation conditions (default state of L1) | No, download only |
| Firmware v1.3.0 · Already the recommended version | Consistent with the compatible recommended version | — |
| Firmware v1.4.0 · Higher than recommended version | Locally newer than recommended, no automatic downgrade | — || Firmware v1.2.0 · This version has been withdrawn | Valid directory explicitly withdraws the current version | No |
| Firmware v1.2.0 · Update information exception | Signature/source/freshness failed | No |
| Firmware v1.2.0 · No matching version | There is no compatible version for this hardware revision/board family in the catalog | No |
| Unknown firmware version · Unable to determine | No tag1/tag2, duplicate or illegal | No |
| Firmware version conflict · Please check | Dual ports on the same board report different versions | No (read-only) |
| Firmware v1.2.0 · Need to upgrade the host computer | ArrayReader with higher directory requirements | Upgrade the software first |

When using valid signature cache to judge offline, the copy will be suffixed with "(cache)"; details will give the directory generation and expiration time.
Always change only this line of text when checking for updates: no pop-ups, no system notifications, no page jumps, no changes to palettes and focus.

## Key fields of firmware directory/package (schema 1)

- Directory: schema=1, generation, source_id, expires_utc, targets[], revoked[], must_fix[].
- target: model, board_id, revision, version, channel(stable/beta/test), recommended, installable,
  geometry, map_id, protocol_major, min_host, min_boot, component, calibration_schema, asset{url,size,sha256}, notes.
- Signature outer layer: schema, kind(catalog|package), environment(production|test), key_id, payload_b64, sig_b64.
  Ed25519 signature covers domain-separated messages with type+environment+key_id+payload. The official trust store is empty and the test trust store is isolated;
  Test keys/test packages/unsigned directories are never accepted by official sources.
- Package .arfw is ZIP: manifest.json (signed package envelope) + digest-protected file; rejects path traversals, absolute paths, links, and duplicate entries.

## Special instructions for L1 / V1-mini

hardware_writes=false for board.json. The current version L1 only allows viewing and downloading; even though USB1 can capture at high speed and USB2 can communicate,
It does not mean that it can be safely updated according to the whole board version. Do not press the BOOT key combination, select the Flash address, or search for bare bins to flash by yourself.
Maintenance personnel can only handle the problem according to the process verified by the actual board.