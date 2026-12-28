# Software-update key management and go-live (maintainer)

Use this with [README.en.md](README.en.md). There is no production key yet; never treat test keys, test catalogs or temporary evidence as formal material.

## 1. Keys and file formats

- Algorithm: Ed25519. Signatures keep the client format `ArrayReaderSigned.v1\0 + kind + \0 + environment + \0 + key_id + \0 + payload`; the software purpose fixes `kind=software`, and software catalog envelopes use `kind=software`.
- Encrypted private-key file (`*.key.json`): schema 1, purpose `software`, environment `production` (or `test`), with an encrypted PKCS#8 private PEM (passphrase-encrypted) and public metadata (key_id, public_b64, fingerprint_sha256, created_utc). Encryption uses `cryptography` `serialization.BestAvailableEncryption`; there is no plaintext private-key export command and no command-line passphrase.
- Public trust file (`software_production_trust.json`): schema 1, environment, purpose `software`, `keys` list; each entry has `key_id`, `public_b64`, optional `fingerprint_sha256`. The client `software_update.load_software_trust` checks purpose/environment; firmware/component `firmware.load_trust` rejects `purpose=software` files unless the software loader explicitly permits them. Software keys therefore cannot authorize firmware or components.
- Fingerprint: SHA-256 of the raw 32-byte Ed25519 public key, lowercase hex. `export-public`, `keycheck`, `verify` and `verify_signed` show/return this fingerprint. Give A/C both the public trust file and fingerprint, never the private key.
- Passphrase: at least 12 characters for a new key, entered twice with hidden input; existing passphrases are also read hidden by `keycheck`/draft signing. Never put a passphrase in config files, logs, test evidence or command-line arguments.
- Storage: both primary storage and offline backup must be outside the project root and common cloud-sync folders (OneDrive, Dropbox, Google Drive, iCloud Drive, etc.). The tool refuses the project root, any Git work tree whose target or ancestor contains `.git` (directory or file-based worktree), independent upload clones, sync roots declared by environment variables (including `OneDriveCommercial`/`OneDriveConsumer`) and OneDrive business/personal sync folder names. This is best-effort detection; the maintainer must still confirm the location is truly offline and not synchronised. The private key and passphrase remain under the maintainer only, never GitHub, ZIPs, install directories, sync folders, chat or agents.
- Overwrite protection: keys, public trust, pending manifests, signed catalogs and backups are exclusive-create; existing files are refused. Archive the old file safely before choosing a new path. Never overwrite old release attachments or old sequences.

## 2. Generate, export the public key, back up and drill a restore

1. On an offline/trusted Windows environment, open the menu through this folder's `.cmd` entry. Choose **1**, enter the key path, public trust output path, key ID and passphrase.
2. Save the displayed `key_id` and `fingerprint_sha256`; hand the exported `software_production_trust.json` and fingerprint to the integration owner. The private key and passphrase never leave the maintainer.
3. Choose **3** to copy the encrypted private key and public trust to a second offline medium. The backup is still encrypted.
4. Choose **9**, use the backup encrypted key, backup public trust and passphrase to verify that the passphrase is correct and the public key matches.
5. Before enabling formal updates, A places the public trust in the software-only resource (`resources/software/trust/software_production_trust.json`) and checks the fingerprint; never reference it from firmware/component trust resources.

Equivalent commands (passphrases are still read from hidden prompts at runtime):
~~~powershell
python -B tools\software_release.py keygen --key-file <offline-dir>\software.key.json --trust-out <handoff-dir>\software_production_trust.json
python -B tools\software_release.py export-public --key-file <offline-dir>\software.key.json --trust-out <handoff-dir>\software_production_trust.json
python -B tools\software_release.py backup --key-file <offline-dir>\software.key.json --trust-file <handoff-dir>\software_production_trust.json --out-dir <second-offline-medium>\backup
python -B tools\software_release.py keycheck --key-file <second-offline-medium>\backup\software.key.json --trust-file <second-offline-medium>\backup\software_production_trust.json
~~~

## 3. Manifest generation and pre-sign checks

- Finalize the release files first (versioned filenames such as `ArrayReader-1.2.2-win-x64-setup.exe` and `ArrayReader-1.2.2-win-x64.zip`) and put them in one staging folder. A source version such as the old 1.2.1 cannot simply be relabeled in the manifest; use the actual final files for the declared version.
- `prepare` re-reads final-file bytes and SHA-256; requires exactly one installer named `ArrayReader-<version>-win-x64-setup.exe` (`exe-installer`) and exactly one portable named `ArrayReader-<version>-win-x64.zip` (`zip-portable`), both Windows/x64; checks version and URLs. Official GitHub URLs must use the exact `hachimi-auv/ArrayReader` repository, `host-v<version>` tag segment and real attachment filename; non-GitHub custom HTTPS sources still require no credentials/query/fragment, the version in the path and the real filename as the last segment. EXE/ZIP role swaps, wrong suffixes, wrong tags/repositories, duplicate/missing forms and same-file reuse are rejected while creating the draft and in preview/pre-sign validation. The draft stores only relative filenames, never absolute local paths.
- Each channel keeps an independent increasing `sequence`: explicit first source creation must use `--initial` (or answer the menu 4 first question with `y`/`yes`/`是`), allows only sequence 1 and forbids a previous catalog; every later release must answer `n`/`no`/`否` and supply the previous **same-channel** signed catalog (`--previous`) plus the public trust that verifies it (`--trust-file`). An empty answer safely means no; unrecognized input is asked again. The tool verifies the old catalog signature/structure/channel and requires the new sequence to be strictly greater, otherwise it refuses; `renew` likewise verifies the previous catalog first. A later release can never omit the previous file and present changed content at the same sequence as normal. Same sequence with changed content is never allowed; the client cache also rejects same-sequence different payloads and lower-sequence replay.
- Test/release separation: `--environment production` for production; `--environment test` for isolated tests only. The draft and signed catalog carry the environment; clients accept only matching trust. Test keys must never enter production trust.
- Before signing, the tool rechecks final files; `sign` shows version, channel, sequence, validity, filenames, versioned HTTPS URLs, sizes, SHA-256 and bilingual notes, and proceeds only after the maintainer types `SIGN`. After signing it independently verifies with the public trust only, re-reads final files and checks expiry through `verify_signed`. Any failure leaves no usable output.
- Suggested output names are `stable.json`/`beta.json`, but the tool never overwrites existing files. You may write `stable.signed.json` first, verify it and then place it at the public address in the release order.

## 4. Expiry warning and same-version renewal

- Validity is defined by `issued_at`/`expires_at` (UTC, second precision). Clients return `expired_catalog` for expired catalogs and never recommend/download from them; expired is not "up to date".
- Warning plan: check at least **30**, **14** and **7** days before expiry. Run `verify`/menu **6** on every signed catalog; it reports `days_left` and `expiry_warning` (default `--warn-days 30`, nonzero when expired). Also set a maintainer calendar reminder at expiry and 30 days before.
- Same-version renewal (keep the version, increase sequence and validity): use `renew`/menu **7** before expiry. The tool verifies the old signed catalog, re-reads final attachments against the old catalog's filenames/URLs/install forms/OS/arch, requires filename, bytes and SHA-256 to be exactly identical, and creates a draft with `sequence=old+1` and a new expiry. Then use menu **5** preview/sign and menu **6** independent verification. **Never overwrite old attachments or old catalogs**; publish the new higher-sequence catalog. Old signed catalogs remain verifiable, but clients only accept non-decreasing sequences.
- If final-attachment bytes change during renewal, the tool refuses. If attachments actually change, regenerate and sign a new release version/manifest; never put new bytes into a same-version renewal.
~~~powershell
python -B tools\software_release.py renew --previous <old signed stable.json> --trust-file <public trust> --out <staging-dir>\pending-renew.json --installer <same final setup.exe> --portable <same final zip> --expires-days 180
python -B tools\software_release.py verify --catalog <new signed stable.json> --trust-file <public trust> --warn-days 30
~~~

## 5. Normal key rotation (transition first, then the new key)

1. Keep the old key in primary storage/backup while old clients still trust it. Generate a second key (new `key_id`) and export its single-key public trust; never overwrite the old key file.
2. Use `merge-trust --trust <old public trust> --key-file <new key file> --out <transition public trust>` to build a trust store containing old+new public keys, and independently check both fingerprints. Only public metadata is read from the new key file; no passphrase is needed.
3. **Embed the transition public trust in the next app build first**; deliver that app build through a catalog signed by the old key (which existing clients still trust), or manual instructions. Old clients only embed the old key, so they cannot directly verify a catalog signed with the new key.
4. Once the transition build is released and installed, sign subsequent catalogs with the new key at a **higher sequence** (`prepare`/`sign` with new key + transition public trust). Transition-build clients trust old+new and accept it. Old clients that only trust the old key cannot verify new-key catalogs; they must install the transition build first.
5. After the transition window, later client builds may embed only the new key. Move the old private key to offline archive (not an uncontrolled location); retire it only when no installed versions still need old-key signatures. Do not publish only new-key-signed catalogs while old clients are still widely in use.

## 6. Lost/compromised key and manual upgrades

- **Lost key**: the encrypted private key and all backups are gone, the passphrase is unrecoverable, or the key is compromised. Without the private key no signed software catalog can be produced for the existing trust; a public key cannot restore signing ability, and neither clients nor online services can recover the private key.
- **On compromise**: stop signing new catalogs with the old key. If the old key is still held, use one final higher-sequence catalog signed by it to revoke risky versions and publish a transition/later app build embedding a new public key as soon as possible. If the old key is also lost, no revocation catalog can be signed; say so in the release page/documentation and never fake it with a test key.
- **Steps**:
  1. Do not change/overwrite published attachments or old catalogs. Preserve signed evidence, sequences, fingerprints and timeline.
  2. The maintainer generates a new key at a new offline location and backs it up; hand the new public key and fingerprint to A/C.
  3. Publish a new installer/portable package (manual download instructions or an existing trusted path) embedding the new public-key resource. Old installed clients cannot learn to trust the new key through online updates; users must **manually download and install/extract to a new folder**.
  4. After the new version is live, follow the transition flow and keep the old public key only as long as old catalogs must remain verifiable. Expired old catalogs cannot verify new-key signatures; never pretend online upgrade succeeded.
  5. Record the lost-key cause (without secrets), affected versions, manual upgrade entry and old-key retirement in the release log. Never publish test keys or test catalogs to demonstrate.
- The first line of defence is encrypted offline backup, restore drills and renewal before expiry. Never hand keys to chat, cloud sync or an uncontrolled agent environment.

## 7. Go-live check order

1. Maintainer: export only the software production public trust file and fingerprint; confirm `resources/software/trust/software_production_trust.json` `keys` is filled by the maintainer/integration owner and no test key enters.
2. A: place the public key in the software-only resource and check fingerprint plus the software-only loader; firmware `11_固件分发/trust/production_trust.json` stays unchanged.
3. C/release: confirm the official source in `resources/software/sources.json` is actually live (once Stable is anonymously readable the maintainer sets `launched` to `true`; unopened Beta stays null/not live) and publish attachments before the catalog. Independently verify every signed catalog with public files and match artifacts.
4. Run `software_update_preflight.py --mode formal` (or equivalent). Formal preflight must read the candidate's own `_internal/resources/software/trust/software_production_trust.json` and `_internal/resources/software/sources.json`; external `--trust-file`/`--sources-file` are only approved-value baselines. It verifies the catalog with the candidate actual public key and independently checks both asset forms and exact URLs, so missing resources cannot pass. The declared-target check uses `--target-version` (legacy `--current-version`), `--target-protocol` and `--target-os-version` to declare the old client version and minimum-system baseline (default project Windows x64 / protocol 1.0 / Windows 10.0.22631); installer and portable each call the client `evaluate` and asset-compatibility logic, first-release `up_to_date` still checks asset applicability, and explicitly raising protocol/OS thresholds reports baseline old-client `no_platform_asset`/manual-upgrade impact. Confirm `material_ready`, `target_applicability_ready` and `local_ready/formal_online_ready=true`; these cover local material/target preflight only. `online_live_verified` always stays false, and anonymous official-URL reachability plus byte-for-byte agreement of published catalogs/attachments with approved files must be tested separately. When not ready write "formal channel not open" explicitly and never advertise formal online-update support; development mode (`--mode development`) keeps empty config runnable but is never a go-live conclusion.
5. Do one real-version, user-consented check → bottom-bar notice → download-and-verify run; mark anything not actually tested as unverified in delivery/release notes.

