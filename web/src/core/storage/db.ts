import type { RecordingMeta, StoredFrame, TempEventRecord } from '../../app/domain';
import { decodeSensorRecordFromStorage, encodeSensorRecord } from './sensorCodec';

// IndexedDB is namespaced by app, schema version and user space.
// IndexedDB 按应用、格式版本与用户空间命名，避免 GitHub Pages 同源项目互相干扰。
export const DB_NAME = 'ArrayReaderWeb_v1_default';
export const DB_VERSION = 1;
export const DB_USER_SPACE = 'default';
export const LOCAL_KEY_PREFIX = 'arrayreader.web.v1.';

export class StorageError extends Error {
  constructor(message: string, readonly causeCode?: string) {
    super(message);
    this.name = 'StorageError';
  }
}

export interface SensorRecord {
  id: string;
  /** External device document (arrayreader.sensor.device) in the current storage format. */
  device: unknown;
  /** Storage codec version; 2 = external device document. Unversioned records are migrated on read. */
  storage_version?: number;
  builtin: boolean;
  sourceName?: string;
  createdAt: string;
  updatedAt: string;
}

export interface WiringPresetRecord {
  id: string;
  name: string;
  preset: unknown;
  createdAt: string;
  updatedAt: string;
}

let dbPromise: Promise<IDBDatabase> | null = null;

function requestToPromise<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error('IndexedDB request failed'));
  });
}

function transactionDone(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error ?? new Error('IndexedDB transaction failed'));
    tx.onabort = () => reject(tx.error ?? new Error('IndexedDB transaction aborted'));
  });
}

function isQuotaError(error: unknown): boolean {
  return error instanceof DOMException && (error.name === 'QuotaExceededError' || error.name === 'NS_ERROR_DOM_QUOTA_REACHED');
}

function wrapError(error: unknown, context: string): Error {
  if (error instanceof StorageError) return error;
  const reason = error instanceof Error ? error.message : String(error);
  return new StorageError(context + ': ' + reason, isQuotaError(error) ? 'quota' : undefined);
}

export function openDb(): Promise<IDBDatabase> {
  if (typeof indexedDB === 'undefined') {
    return Promise.reject(new StorageError('IndexedDB is unavailable in this environment', 'unavailable'));
  }
  if (!dbPromise) {
    dbPromise = new Promise((resolve, reject) => {
      let req: IDBOpenDBRequest;
      try {
        req = indexedDB.open(DB_NAME, DB_VERSION);
      } catch (error) {
        reject(wrapError(error, 'open database'));
        return;
      }
      req.onupgradeneeded = () => {
        const db = req.result;
        // Versioned migration point. Future schema versions extend this switch.
        // 版本迁移入口；未来 schema 升级在此按旧版本迁移。
        if (!db.objectStoreNames.contains('meta')) db.createObjectStore('meta', { keyPath: 'key' });
        if (!db.objectStoreNames.contains('sensors')) db.createObjectStore('sensors', { keyPath: 'id' });
        if (!db.objectStoreNames.contains('wiringPresets')) db.createObjectStore('wiringPresets', { keyPath: 'id' });
        if (!db.objectStoreNames.contains('recordings')) db.createObjectStore('recordings', { keyPath: 'id' });
        if (!db.objectStoreNames.contains('frames')) db.createObjectStore('frames');
        if (!db.objectStoreNames.contains('temps')) db.createObjectStore('temps');
        const meta = req.transaction?.objectStore('meta');
        meta?.put({ key: 'schemaVersion', value: DB_VERSION });
        meta?.put({ key: 'app', value: 'ArrayReaderWeb' });
        meta?.put({ key: 'userSpace', value: DB_USER_SPACE });
        meta?.put({ key: 'createdAt', value: new Date().toISOString() });
      };
      req.onsuccess = () => {
        const db = req.result;
        db.onversionchange = () => {
          db.close();
          dbPromise = null;
        };
        resolve(db);
      };
      req.onerror = () => {
        dbPromise = null;
        reject(wrapError(req.error, 'open database'));
      };
      req.onblocked = () => {
        // Another tab holds an older version. Do not force-close user data.
        // 其他标签页占用旧版本时不强制升级，仅保留拒绝原因。
      };
    });
  }
  return dbPromise;
}

/** Reset cached handle for tests / page teardown. / 仅供测试或关闭页面时重置缓存。 */
export async function closeDb(): Promise<void> {
  if (!dbPromise) return;
  try {
    const db = await dbPromise;
    db.close();
  } catch {
    // ignore
  }
  dbPromise = null;
}

export async function deleteDatabaseForTests(): Promise<void> {
  await closeDb();
  if (typeof indexedDB === 'undefined') return;
  await new Promise<void>((resolve, reject) => {
    const req = indexedDB.deleteDatabase(DB_NAME);
    req.onsuccess = () => resolve();
    req.onerror = () => reject(req.error);
    req.onblocked = () => resolve();
  });
}

async function withStore<T>(
  storeName: string,
  mode: IDBTransactionMode,
  fn: (store: IDBObjectStore, tx: IDBTransaction) => Promise<T> | T
): Promise<T> {
  try {
    const db = await openDb();
    const tx = db.transaction(storeName, mode);
    const store = tx.objectStore(storeName);
    const result = await fn(store, tx);
    await transactionDone(tx);
    return result;
  } catch (error) {
    throw wrapError(error, 'IndexedDB ' + storeName);
  }
}

// ---------------------------------------------------------------------------
// Metadata / 元数据
// ---------------------------------------------------------------------------
export async function getMeta<T = unknown>(key: string): Promise<T | undefined> {
  return withStore('meta', 'readonly', async (store) => {
    const row = (await requestToPromise(store.get(key))) as { key: string; value: T } | undefined;
    return row?.value;
  });
}
export async function putMeta(key: string, value: unknown): Promise<void> {
  await withStore('meta', 'readwrite', async (store) => {
    await requestToPromise(store.put({ key, value }));
  });
}

// ---------------------------------------------------------------------------
// Sensors and wiring presets / 样片与接线预设
// ---------------------------------------------------------------------------
export async function listSensorRecords(): Promise<SensorRecord[]> {
  return withStore('sensors', 'readonly', async (store) => (await requestToPromise(store.getAll())) as SensorRecord[]);
}
export async function getSensorRecord(id: string): Promise<SensorRecord | undefined> {
  return withStore('sensors', 'readonly', async (store) => (await requestToPromise(store.get(id))) as SensorRecord | undefined);
}
export async function putSensorRecord(record: SensorRecord): Promise<void> {
  // Single write entry: always persist the canonical external device document.
  const encoded = encodeSensorRecord(record);
  await withStore('sensors', 'readwrite', async (store) => {
    await requestToPromise(store.put(encoded));
  });
}
export async function deleteSensorRecord(id: string): Promise<void> {
  await withStore('sensors', 'readwrite', async (store) => {
    await requestToPromise(store.delete(id));
  });
}

export async function listWiringPresets(): Promise<WiringPresetRecord[]> {
  return withStore('wiringPresets', 'readonly', async (store) => (await requestToPromise(store.getAll())) as WiringPresetRecord[]);
}
export async function putWiringPresetRecord(record: WiringPresetRecord): Promise<void> {
  await withStore('wiringPresets', 'readwrite', async (store) => {
    await requestToPromise(store.put(record));
  });
}
export async function deleteWiringPresetRecord(id: string): Promise<void> {
  await withStore('wiringPresets', 'readwrite', async (store) => {
    await requestToPromise(store.delete(id));
  });
}

// ---------------------------------------------------------------------------
// Recordings, drafts, frames, temperatures / 记录、草稿、帧与温度
// ---------------------------------------------------------------------------
export async function listRecordings(): Promise<RecordingMeta[]> {
  return withStore('recordings', 'readonly', async (store) => (await requestToPromise(store.getAll())) as RecordingMeta[]);
}
export async function getRecordingMeta(id: string): Promise<RecordingMeta | undefined> {
  return withStore('recordings', 'readonly', async (store) => (await requestToPromise(store.get(id))) as RecordingMeta | undefined);
}
export async function putRecordingMeta(meta: RecordingMeta): Promise<void> {
  await withStore('recordings', 'readwrite', async (store) => {
    await requestToPromise(store.put(meta));
  });
}
export async function deleteRecordingMeta(id: string): Promise<void> {
  await withStore('recordings', 'readwrite', async (store) => {
    await requestToPromise(store.delete(id));
  });
}

/** Append a batch of frames to a blob (recording draft). Atomic per transaction. */
export async function putFramesBatch(blobId: string, frames: StoredFrame[]): Promise<void> {
  if (frames.length === 0) return;
  await withStore('frames', 'readwrite', async (store) => {
    for (const frame of frames) {
      const copy: StoredFrame = {
        index: frame.index,
        seq: frame.seq,
        deviceUsRaw: frame.deviceUsRaw,
        hostRelUs: frame.hostRelUs,
        hostEpochUs: frame.hostEpochUs,
        codes: frame.codes instanceof Uint16Array ? frame.codes : new Uint16Array(frame.codes)
      };
      // Key is [blobId, index]; frame also carries index for easy display.
      // 主键为 [blobId, index]；帧内保留 index 便于直接读取。
      store.put(copy, [blobId, frame.index]);
    }
  });
}

/** Read frames in ascending original index order. / 按升序原帧号读取。 */
export async function getRecordingFrames(blobId: string): Promise<StoredFrame[]> {
  return withStore('frames', 'readonly', async (store) => {
    const range = IDBKeyRange.bound([blobId, 0], [blobId, Number.MAX_SAFE_INTEGER]);
    const rows = (await requestToPromise(store.getAll(range))) as StoredFrame[];
    return rows.map((row) => ({ ...row, codes: row.codes instanceof Uint16Array ? row.codes : new Uint16Array(row.codes) }));
  });
}

/** Iterate frames with a cursor so exports can stream batches without loading everything. */
export async function iterateRecordingFrames(
  blobId: string,
  batchSize: number,
  onBatch: (frames: StoredFrame[]) => Promise<void> | void
): Promise<void> {
  const db = await openDb();
  const tx = db.transaction('frames', 'readonly');
  const store = tx.objectStore('frames');
  const range = IDBKeyRange.bound([blobId, 0], [blobId, Number.MAX_SAFE_INTEGER]);
  let batch: StoredFrame[] = [];
  await new Promise<void>((resolve, reject) => {
    const req = store.openCursor(range);
    req.onerror = () => reject(req.error);
    req.onsuccess = () => {
      const cursor = req.result;
      if (!cursor) {
        Promise.resolve(onBatch(batch))
          .then(() => resolve())
          .catch(reject);
        return;
      }
      const row = cursor.value as StoredFrame;
      batch.push({ ...row, codes: row.codes instanceof Uint16Array ? row.codes : new Uint16Array(row.codes) });
      if (batch.length >= batchSize) {
        const current = batch;
        batch = [];
        Promise.resolve(onBatch(current))
          .then(() => cursor.continue())
          .catch(reject);
      } else {
        cursor.continue();
      }
    };
  });
  await transactionDone(tx);
}

export async function countRecordingFrames(blobId: string): Promise<number> {
  return withStore('frames', 'readonly', async (store) => {
    const range = IDBKeyRange.bound([blobId, 0], [blobId, Number.MAX_SAFE_INTEGER]);
    return requestToPromise(store.count(range));
  });
}

export async function getRecordingFrame(blobId: string, index: number): Promise<StoredFrame | undefined> {
  return withStore('frames', 'readonly', async (store) => {
    const row = (await requestToPromise(store.get([blobId, index]))) as StoredFrame | undefined;
    return row ? { ...row, codes: row.codes instanceof Uint16Array ? row.codes : new Uint16Array(row.codes) } : undefined;
  });
}

export async function putTempsBatch(blobId: string, temps: TempEventRecord[]): Promise<void> {
  if (temps.length === 0) return;
  await withStore('temps', 'readwrite', async (store) => {
    for (const temp of temps) {
      store.put({ ...temp, blobId }, [blobId, temp.seq]);
    }
  });
}

export async function getRecordingTemps(blobId: string): Promise<TempEventRecord[]> {
  return withStore('temps', 'readonly', async (store) => {
    const range = IDBKeyRange.bound([blobId, 0], [blobId, Number.MAX_SAFE_INTEGER]);
    const rows = (await requestToPromise(store.getAll(range))) as Array<TempEventRecord & { blobId?: string }>;
    return rows.map(({ blobId: _blobId, ...rest }) => rest);
  });
}

export async function deleteRecordingBlob(blobId: string): Promise<void> {
  for (const storeName of ['frames', 'temps']) {
    await withStore(storeName, 'readwrite', async (store) => {
      const range = IDBKeyRange.bound([blobId, 0], [blobId, Number.MAX_SAFE_INTEGER]);
      await requestToPromise(store.delete(range));
    });
  }
}

/** Delete a recording metadata row and its frames only if no other meta references the blob. */
export async function deleteRecordingCompletely(id: string): Promise<void> {
  const meta = await getRecordingMeta(id);
  if (!meta) return;
  await deleteRecordingMeta(id);
  const remaining = (await listRecordings()).filter((item) => item.blobId === meta.blobId);
  if (remaining.length === 0) await deleteRecordingBlob(meta.blobId);
}

// ---------------------------------------------------------------------------
// Local backup and restore / 本地备份与恢复
// ---------------------------------------------------------------------------
export interface BackupDocument {
  schema: 'arrayreader.web.backup/1';
  app: 'ArrayReaderWeb';
  userSpace: string;
  exportedUtc: string;
  appVersion: string;
  sensors: SensorRecord[];
  wiringPresets: WiringPresetRecord[];
  recordings: RecordingMeta[];
  frames: Array<{ blobId: string; frame: StoredFrame }>;
  temps: Array<{ blobId: string; temp: TempEventRecord }>;
  meta?: Array<{ key: string; value: unknown }>;
}

export async function exportBackupDocument(appVersion: string): Promise<BackupDocument> {
  const db = await openDb();
  const all = async <T>(storeName: string): Promise<T[]> =>
    new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, 'readonly');
      const req = tx.objectStore(storeName).getAll();
      req.onsuccess = () => resolve(req.result as T[]);
      req.onerror = () => reject(req.error);
    });
  const [sensors, wiringPresets, recordings, rawFrames, rawTemps] = await Promise.all([
    all<SensorRecord>('sensors'),
    all<WiringPresetRecord>('wiringPresets'),
    all<RecordingMeta>('recordings'),
    all<StoredFrame>('frames'),
    all<TempEventRecord & { blobId: string }>('temps')
  ]);
  const frames = rawFrames.map((frame) => ({
    // rawFrames from getAll lose the blobId key; derive from meta by matching index? We need keys.
    blobId: '',
    frame
  }));
  // The frames store uses composite keys, so read with a cursor to recover blobId.
  const framesWithKeys = await new Promise<Array<{ blobId: string; frame: StoredFrame }>>((resolve, reject) => {
    const tx = db.transaction('frames', 'readonly');
    const req = tx.objectStore('frames').openCursor();
    const rows: Array<{ blobId: string; frame: StoredFrame }> = [];
    req.onerror = () => reject(req.error);
    req.onsuccess = () => {
      const cursor = req.result;
      if (!cursor) return resolve(rows);
      const key = cursor.key as [string, number];
      const row = cursor.value as StoredFrame;
      rows.push({
        blobId: key[0],
        frame: {
          ...row,
          codes: row.codes instanceof Uint16Array ? row.codes : new Uint16Array(row.codes)
        }
      });
      cursor.continue();
    };
  });
  const tempsWithKeys = await new Promise<Array<{ blobId: string; temp: TempEventRecord }>>((resolve, reject) => {
    const tx = db.transaction('temps', 'readonly');
    const req = tx.objectStore('temps').openCursor();
    const rows: Array<{ blobId: string; temp: TempEventRecord }> = [];
    req.onerror = () => reject(req.error);
    req.onsuccess = () => {
      const cursor = req.result;
      if (!cursor) return resolve(rows);
      const key = cursor.key as [string, number];
      const { blobId, ...temp } = cursor.value as TempEventRecord & { blobId: string };
      rows.push({ blobId: key[0], temp });
      cursor.continue();
    };
  });
  void frames;
  void rawTemps;
  const meta = [
    { key: 'schemaVersion', value: DB_VERSION },
    { key: 'app', value: 'ArrayReaderWeb' },
    { key: 'userSpace', value: DB_USER_SPACE }
  ];
  return {
    schema: 'arrayreader.web.backup/1',
    app: 'ArrayReaderWeb',
    userSpace: DB_USER_SPACE,
    exportedUtc: new Date().toISOString(),
    appVersion,
    sensors,
    wiringPresets,
    recordings,
    frames: framesWithKeys,
    temps: tempsWithKeys,
    meta
  };
}

/** Validate a backup document before any destructive restore. / 在破坏性恢复前校验备份结构。 */
export function validateBackupDocument(raw: unknown): BackupDocument {
  if (!raw || typeof raw !== 'object') throw new Error('backup is not an object');
  const doc = raw as Partial<BackupDocument>;
  if (doc.schema !== 'arrayreader.web.backup/1' || doc.app !== 'ArrayReaderWeb') throw new Error('unknown backup format');
  if (!Array.isArray(doc.sensors) || !Array.isArray(doc.wiringPresets) || !Array.isArray(doc.recordings)) {
    throw new Error('backup is missing data arrays');
  }
  if (!Array.isArray(doc.frames) || !Array.isArray(doc.temps)) throw new Error('backup is missing frames/temps');
  if (doc.frames.length > 5_000_000) throw new Error('backup has too many frames');
  for (const entry of doc.frames) {
    if (!entry || typeof entry.blobId !== 'string' || !entry.frame || !entry.frame.codes) throw new Error('invalid frame entry');
  }
  return doc as BackupDocument;
}

/** Replace local stores with validated backup content. No half-written state on validation failure. */
export async function restoreBackupDocument(doc: BackupDocument): Promise<void> {
  validateBackupDocument(doc);
  const db = await openDb();
  const stores = ['meta', 'sensors', 'wiringPresets', 'recordings', 'frames', 'temps'];
  const tx = db.transaction(stores, 'readwrite');
  try {
    for (const name of stores) tx.objectStore(name).clear();
    for (const sensor of doc.sensors) {
      // Backups from older versions may contain legacy internal devices; migrate + canonicalize before writing.
      const normalized = decodeSensorRecordFromStorage(sensor).record;
      tx.objectStore('sensors').put(encodeSensorRecord(normalized));
    }
    for (const preset of doc.wiringPresets) tx.objectStore('wiringPresets').put(preset);
    for (const rec of doc.recordings) tx.objectStore('recordings').put(rec);
    for (const entry of doc.frames) {
      const frame = entry.frame;
      const codes = frame.codes instanceof Uint16Array ? frame.codes : Uint16Array.from(frame.codes as number[]);
      tx.objectStore('frames').put(
        {
          index: frame.index,
          seq: frame.seq,
          deviceUsRaw: frame.deviceUsRaw,
          hostRelUs: frame.hostRelUs,
          hostEpochUs: frame.hostEpochUs,
          codes
        },
        [entry.blobId, frame.index]
      );
    }
    for (const entry of doc.temps) {
      tx.objectStore('temps').put({ ...entry.temp, blobId: entry.blobId }, [entry.blobId, entry.temp.seq]);
    }
    await transactionDone(tx);
  } catch (error) {
    try {
      tx.abort();
    } catch {
      // transaction already failed
    }
    throw wrapError(error, 'restore backup');
  }
}

export async function getStorageEstimate(): Promise<{ usage?: number; quota?: number } | null> {
  try {
    if (typeof navigator !== 'undefined' && navigator.storage?.estimate) {
      const estimate = await navigator.storage.estimate();
      return { usage: estimate.usage, quota: estimate.quota };
    }
  } catch {
    // ignore
  }
  return null;
}
