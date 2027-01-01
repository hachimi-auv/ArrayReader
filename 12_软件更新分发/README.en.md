# ArrayReader offline software-update tool (maintainer)

This folder is independent of the client and **is not shipped in the installer**. It lets the maintainer generate/keep a software-update key offline, export the public trust and fingerprint, build a pending manifest from final files, preview/confirm signing, independently verify, renew the same version, and merge a transition trust store for key rotation. The client already embeds the software-only production public key (**the private key/passphrase are not in the project**); the official Stable source is live and 1.2.2, 1.3.0, 1.3.1, 1.3.2 and 1.3.3 are publicly released. 1.3.4’s installer and portable ZIP are published as `host-v1.3.4`, with an unsigned pending catalog under `08_验证/待复验/发布1.3.4_取消一致性/signing`; formal signing and publishing remain maintainer steps.

## Start here

1. Use the project-pinned Python 3.13 environment (requires `cryptography`, already present on the development/build machine).
2. Double-click [`ArrayReader_SoftwareUpdate_Tool.cmd`](ArrayReader_SoftwareUpdate_Tool.cmd) in Explorer to open the numbered menu.
3. Or run from this folder:

~~~powershell
python -B tools\software_release.py interactive
python -B tools\software_release.py --help
~~~

The Windows launcher calls the same tool; subcommands are listed below. Generation and formal signing always ask the maintainer for the passphrase interactively; no passphrase is accepted on the command line.

## Current status (report honestly)

- The software-only production trust resource `01_通用上位机/源码/resources/software/trust/software_production_trust.json` contains one maintainer-exported software production public key (key ID `arrayreader-software-prod-2026`, fingerprint `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`); **the production private key/passphrase are not in the project, installer or evidence**.
- Official source config `resources/software/sources.json`: Stable points to the formal GitHub Raw URL and is live (`launched=true`); Beta is not open. `distribution/software/stable.json` is the signed catalog currently listing the published 1.3.3 (sequence 5, SHA-256 `5ccabbd52a2b47a620c1730db9186660a1de14be21029f40e76b5774bf515287`); 1.3.4’s installer and portable ZIP are published as `host-v1.3.4`, with an unsigned pending catalog at `08_验证/待复验/发布1.3.4_取消一致性/signing/pending-stable-1.3.4.json` (sequence 6); offline signing by the maintainer and catalog switchover are still required before online 1.3.4 updates are enabled.
- Key drills can still run in temporary isolated directories or test storage: generate → export → backup → pending → sign → independent verify → renew → merge. The real production key was generated and is held offline by the maintainer.
- Temporary test keys are not production keys; never copy a test key/output into the production trust resource. `resources/software/trust/software_production_trust.json` contains only the production public key and must stay that way.

## First go-live: two things only the maintainer does

### 1. Generate and back up the software-update key

1. Choose an offline location outside the repository, desktop sync and cloud-sync folders (for example an offline USB drive or dedicated local folder). Never place the private key in the project, OneDrive/Dropbox or similar sync folders, logs or chat.
2. Double-click the Windows entry and choose **1 Generate software update key and export public trust**. Enter the encrypted key-file path, public trust output path and optional key ID; enter a passphrase of at least 12 characters twice at the hidden prompts.
3. Record the **key ID and public-key fingerprint SHA-256 (SHA-256 of the raw 32-byte Ed25519 public key)** shown on screen. Hand the exported `software_production_trust.json` and fingerprint to the integration/release owner (A). **Hand over only the public trust file and fingerprint, never the private key or passphrase.**
4. Use menu **3 Back up encrypted key and public trust** to make a second offline copy. Keep backups in a safe place containing only encrypted files.
5. Use menu **9 Restore drill**: select the backup encrypted key and public trust, enter the passphrase, and confirm that it reports a matching key. This step never outputs or saves a plaintext private key.

### 2. Sign offline only when a formal release is requested

1. A embeds the software-only public key into the client and checks its fingerprint; C confirms the official source is anonymously readable and the publish order is correct. Do not claim formal online updates until both are done.
2. Put the final installer `ArrayReader-<version>-win-x64-setup.exe` and portable `ArrayReader-<version>-win-x64.zip` into one staging folder (never put the private key there). Use menu **4**: answer the first-source question with `y`/`yes`/`是` for first source creation (sequence 1 only, no previous catalog); for every later release answer `n`/`no`/`否` and supply the verified same-channel previous signed catalog and its matching **public** trust. An empty answer safely means no; unrecognized input is asked again. Then enter channel, version, increasing sequence, final file paths, release notes and validity to create `pending-*.json`.
3. Use menu **5 Preview and confirm signing**: the tool re-reads final files and recomputes bytes/SHA-256, then shows version, channel, sequence, validity, versioned HTTPS URLs, filenames, sizes, SHA-256 and bilingual notes. After checking, type `SIGN` and enter the passphrase at the hidden prompt. Only the signed public catalog is written; signing is followed by independent verification using public files only.
4. Use menu **6 Independently verify and check expiry**, then hand the **signed public catalog and final attachments** to the release owner. Publish version attachments first and check them anonymously, then publish/switch the signed catalog. If any attachment changes, regenerate and re-sign; never overwrite a catalog with the same sequence.
5. After each release/renewal, record the new sequence, expiry, catalog SHA-256, public-key fingerprint and verification result in the release log. **Never send private keys or passphrases, and never place an encrypted private-key file in release assets.**

## Menu and command reference

| Menu | Subcommand | Purpose |
|---|---|---|
| 1 | `keygen --key-file ... --trust-out ... [--key-id ...] [--environment production]` | Generate an encrypted Ed25519 private key and software-only public trust (hidden passphrase; refuse overwrite/unsafe locations) |
| 2 | `export-public --key-file ... --trust-out ...` | Export a single-key public trust and fingerprint from public key-file metadata (no passphrase, no plaintext private key) |
| 3 | `backup --key-file ... --trust-file ... --out-dir ...` | Copy encrypted key and public trust to an offline backup folder without overwriting |
| 4 | `prepare --out ... --channel ... --version ... --sequence ... --installer ... --portable ... --notes-zh ... --notes-en ... (--initial | --previous ... --trust-file ...)` | Build a pending manifest after explicit first-time selection (sequence 1 only) or verified same-channel previous catalog; menu first question accepts y/yes/是 or n/no/否 (Enter=no, unknown re-asks); check exact official filenames/forms/platform/URLs; refuse overwrite, same/lower sequence, duplicate/missing forms and same-file reuse |
| 5 | `sign --draft ... --key-file ... --trust-file ... --out ...` | Rehash → show summary → require SIGN → decrypt key with hidden passphrase → sign → verify with public trust only → refuse overwrite |
| 6 | `verify --catalog ... --trust-file ... [--warn-days 30]` | Independent signature/structure verification and expiry warning; nonzero when expired |
| 7 | `renew --previous ... --trust-file ... --out ... --installer ... --portable ... [--expires-days 180]` | Same-version renewal: sequence+1, re-read final files and require exact same bytes as the old catalog, new validity draft |
| 8 | `merge-trust --trust ... --key-file ... --out ...`; `rotation-plan` | Build old+new transition public trust and print the rotation plan; reject same key_id with different public key |
| 9 | `keycheck --key-file ... --trust-file ...` | Decrypt with hidden passphrase and confirm the key's public bytes are trusted; restore/backup drill |

Final files for `prepare` must be inside the directory tree containing the pending draft; the draft records only relative filenames, never absolute local paths. `--notes-zh @path`/`--notes-en @path` read UTF-8 notes from files. `--environment test` is for isolated tests only and must never be written into production trust.

Release sequence rules: `--initial` is only for explicit first source creation and requires `sequence=1` with no `--previous`; later releases must provide `--previous <same-channel signed catalog>` plus `--trust-file <public trust that verifies it>`. The tool verifies signature, structure, channel and strictly increasing sequence, so a later release can never omit the previous file and treat changed content at the same sequence as normal. `renew` likewise requires the verified previous signed catalog.

Asset rules: the installer must be `ArrayReader-<version>-win-x64-setup.exe` (`exe-installer`) and the portable must be `ArrayReader-<version>-win-x64.zip` (`zip-portable`); both must be Windows/x64 and exactly one of each. Official GitHub asset URLs must be exactly `https://github.com/hachimi-auv/ArrayReader/releases/download/host-v<version>/<actual attachment name>`; non-GitHub custom HTTPS sources still require no credentials/query/fragment, the version in the path and the actual filename as the last segment. EXE/ZIP role swaps, wrong suffixes, wrong tags/repositories, duplicate or missing forms and the same file reused twice are rejected while creating the pending draft and while previewing/rechecking before signing; the independent go-live preflight checks them again.

Private-key/backup location checks: the tool refuses the project root, any Git work tree whose target or ancestor contains `.git` (directory or file-based worktree), independent upload clones, sync roots declared by environment variables (including `OneDriveCommercial`/`OneDriveConsumer`) and common OneDrive business/personal sync folder names. Detection is best-effort and still requires the maintainer to confirm the destination is truly offline and not synchronised; tests use temporary folders and simulated paths only.

## Go-live preflight (read-only)

Run formal mode before claiming "formal online updates" support and when packaging is approved:

~~~powershell
python -B ..\01_通用上位机\源码\tools\software_update_preflight.py --mode formal --trust-file <approved software production trust> --sources-file <approved official sources> --catalog <signed stable.json> --expected-version <version> --target-version <target old client version> --target-protocol 1.0 --target-os-version 10.0.22631 --candidate-dir <candidate folder> --installer <setup.exe> --portable <zip> --json-out preflight.json
~~~

`--trust-file`/`--sources-file` are the **approved-value baseline** and never substitute for resources inside the candidate. Formal mode must read the candidate's own `_internal/resources/software/trust/software_production_trust.json` and `_internal/resources/software/sources.json`; a missing file fails. Preflight independently checks: candidate resources exist; schema/environment=production/purpose=software; keys are non-empty raw 32-byte Ed25519 public keys and not known repository test keys; candidate fingerprint set/key-ID mapping equals the approved baseline; the target channel exists, its URL is HTTPS, `launched=true`, and the URL matches the approved baseline; the external approved trust is also non-empty with the same purpose/environment. The catalog is verified with the **candidate actual public key**, never falling back to the external key. It must be production, target channel/version, unexpired, exactly one installer and one portable, with valid filenames/formats/OS/arch/version naming and exact official GitHub repository/tag/attachment URLs; final installer and ZIP must separately match their form asset filename/bytes/SHA-256, and the two final paths must not be the same file. The candidate also needs `ArrayReader.exe`, matching `_internal/resources/build_info.json` and no `install_form.json`.

Preflight also runs a **declared-target applicability** check. The default baseline is the project Windows x64 / protocol 1.0 / Windows 10.0.22631; `--target-version` (or legacy `--current-version`), `--target-protocol` and `--target-os-version` explicitly declare the old client version and minimum system convention for each release. Installer and portable each call the real client `evaluate` and asset-compatibility logic: the target client must actually receive the specified catalog version and the corresponding form asset. On official first release when the catalog version equals the old client version, `up_to_date` is correct but protocol/minimum-OS applicability of both assets is still checked. Raising protocol or OS thresholds is never hardcoded for future releases: when the maintainer explicitly raises them, `target_requirement_change` reports whether project-baseline clients become `no_platform_asset`/not applicable and may need a manual upgrade.

`material_ready` covers **material verification** only (candidate resources, approved baseline, signature, asset and final-file hashes); `target_applicability_ready` covers **whether the declared target client receives the specified version with a compatible asset**; `formal_online_ready`/`local_ready` require both, while `online_live_verified` always stays false. Anonymous reachability of official URLs and byte-for-byte agreement of published catalogs/attachments with approved files must be tested and reported separately; preflight never accesses the network. Formal mode returns nonzero with stable machine-readable `errors`/`error_codes` (grouped as `material_errors`/`target_errors`) on any missing or inconsistent item. `--mode development` remains runnable with the current empty configuration and returns 0, but still reports not-ready and never claims live. Current source resources have no production key, official Stable is not live, and there is no formal signed catalog/artifacts, so formal preflight now honestly reports not ready.

## Key storage, renewal, rotation and lost key

See [key-management.en.md](key-management.en.md) (Chinese: [密钥管理.md](密钥管理.md)). Key rules: the private key exists only as passphrase-encrypted PKCS#8 PEM in primary storage plus an offline backup; plaintext private-key export is refused; passphrases are at least 12 characters and hidden input only; never put private keys, passphrases or tokens in the repository, sync folders, installer, logs, test evidence or chat; re-read final files before every signature and verify with public files only afterwards.

## Boundaries

- This tool does not access the network, upload, create a GitHub Release, edit a remote, change client code or modify production trust. Production key generation, custody and publication remain the maintainer's go-live actions.
- The Windows entry and tool logic were tested in isolation on this machine. No real production key was generated and no real official site/release environment was verified; no real installation/packaging was performed in this round.
- Every release still needs the app package, candidate validation, real installed/portable tests and release review. This tool only covers the offline catalog and public-key workflow.
