(() => {
  const DB_NAME = "journal_sync_offline_db";
  const DB_VERSION = 1;
  const STORE_VIDEOS = "queued_videos";
  const STORE_METADATA = "queue_metadata";
  const METADATA_RECORD_ID = "state";
  const STORAGE_HEADROOM_FACTOR = 1.1;

  function openDatabase() {
    return new Promise((resolve, reject) => {
      if (!("indexedDB" in window)) {
        reject(new Error("IndexedDB is not supported in this browser."));
        return;
      }

      const request = window.indexedDB.open(DB_NAME, DB_VERSION);

      request.onupgradeneeded = (event) => {
        const db = event.target.result;

        if (!db.objectStoreNames.contains(STORE_VIDEOS)) {
          const videoStore = db.createObjectStore(STORE_VIDEOS, { keyPath: "queue_id" });
          videoStore.createIndex("status", "status", { unique: false });
          videoStore.createIndex("created_at", "created_at", { unique: false });
        }

        if (!db.objectStoreNames.contains(STORE_METADATA)) {
          db.createObjectStore(STORE_METADATA, { keyPath: "id" });
        }
      };

      request.onsuccess = (event) => {
        const db = event.target.result;
        resolve(db);
      };

      request.onerror = () => {
        reject(request.error || new Error("Unable to open local queue storage."));
      };

      request.onblocked = () => {
        reject(new Error("Local queue storage is blocked by another open tab."));
      };
    });
  }

  function runTransaction(storeName, mode, operation) {
    return openDatabase().then(
      (db) =>
        new Promise((resolve, reject) => {
          const tx = db.transaction(storeName, mode);
          const store = tx.objectStore(storeName);
          let opResult;

          tx.oncomplete = () => {
            db.close();
            resolve(opResult);
          };

          tx.onerror = () => {
            const err = tx.error || new Error("Local storage transaction failed.");
            db.close();
            reject(err);
          };

          tx.onabort = () => {
            const err = tx.error || new Error("Local storage transaction was aborted.");
            db.close();
            reject(err);
          };

          try {
            const req = operation(store, tx);
            if (req && typeof req === "object" && "onsuccess" in req) {
              req.onsuccess = () => {
                opResult = req.result;
              };
            } else {
              opResult = req;
            }
          } catch (err) {
            reject(err);
          }
        })
    );
  }

  function generateQueueId() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID();
    }
    const bytes = new Uint8Array(16);
    if (window.crypto && typeof window.crypto.getRandomValues === "function") {
      window.crypto.getRandomValues(bytes);
    } else {
      for (let i = 0; i < bytes.length; i += 1) {
        bytes[i] = Math.floor(Math.random() * 256);
      }
    }
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0"));
    return `${hex.slice(0, 4).join("")}-${hex.slice(4, 6).join("")}-${hex.slice(6, 8).join("")}-${hex.slice(8, 10).join("")}-${hex.slice(10).join("")}`;
  }

  async function ensureStorageQuotaForFile(fileSizeBytes) {
    let persisted = null;
    if (navigator.storage && typeof navigator.storage.persist === "function") {
      try {
        persisted = await navigator.storage.persist();
      } catch {
        persisted = null;
      }
    }

    if (navigator.storage && typeof navigator.storage.estimate === "function") {
      try {
        const estimate = await navigator.storage.estimate();
        if (
          typeof estimate.quota === "number" &&
          typeof estimate.usage === "number"
        ) {
          const available = Math.max(0, estimate.quota - estimate.usage);
          const requiredWithHeadroom = Math.ceil(fileSizeBytes * STORAGE_HEADROOM_FACTOR);
          return {
            ok: available >= requiredWithHeadroom,
            availableBytes: available,
            quotaBytes: estimate.quota,
            usageBytes: estimate.usage,
            persisted,
          };
        }
      } catch {
        // Proceed to IndexedDB write which still handles QuotaExceededError.
      }
    }

    return {
      ok: true,
      availableBytes: null,
      quotaBytes: null,
      usageBytes: null,
      persisted,
    };
  }

  function mapStorageError(error) {
    if (error && (error.name === "QuotaExceededError" || error.code === 22)) {
      return new Error(
        "Browser storage quota exceeded. Free up space on your phone or clear synced items before queuing this video."
      );
    }
    return error instanceof Error ? error : new Error("Failed to store video in local queue.");
  }

  async function enqueueVideo({
    file,
    journalDay,
    recordingDate,
    dayVerified = true,
    status = "waiting_for_laptop",
  }) {
    let normalizedDay = null;
    if (journalDay !== null && journalDay !== undefined && journalDay !== "") {
      const parsedDay = Number(journalDay);
      if (!Number.isInteger(parsedDay) || parsedDay < 1 || parsedDay > 100) {
        throw new Error("Journal Day must be an integer between 1 and 100.");
      }
      normalizedDay = parsedDay;
    }

    const record = {
      queue_id: generateQueueId(),
      video_blob: file,
      original_filename: file.name || "recording.mp4",
      journal_day: normalizedDay,
      day_verified: Boolean(dayVerified),
      recording_date: recordingDate || null,
      file_size_bytes: Number(file.size) || 0,
      sha256: null,
      created_at: new Date().toISOString(),
      status,
      retry_count: 0,
      last_error: null,
      server_upload_id: null,
    };

    try {
      await runTransaction(STORE_VIDEOS, "readwrite", (store) => store.add(record));
      return record;
    } catch (error) {
      throw mapStorageError(error);
    }
  }

  async function getAllQueuedVideos() {
    const items = await runTransaction(STORE_VIDEOS, "readonly", (store) => store.getAll());
    return (Array.isArray(items) ? items : []).sort((a, b) =>
      String(a.created_at || "").localeCompare(String(b.created_at || ""))
    );
  }

  async function getQueuedVideo(queueId) {
    return runTransaction(STORE_VIDEOS, "readonly", (store) => store.get(queueId));
  }

  async function updateQueuedVideo(queueId, updates) {
    return openDatabase().then(
      (db) =>
        new Promise((resolve, reject) => {
          const tx = db.transaction(STORE_VIDEOS, "readwrite");
          const store = tx.objectStore(STORE_VIDEOS);
          let updatedRecord = null;

          tx.oncomplete = () => {
            db.close();
            resolve(updatedRecord);
          };

          tx.onerror = () => {
            const err = tx.error || new Error("Unable to update queued video.");
            db.close();
            reject(err);
          };

          const getReq = store.get(queueId);
          getReq.onsuccess = () => {
            const existing = getReq.result;
            if (!existing) {
              updatedRecord = null;
              return;
            }
            updatedRecord = Object.assign({}, existing, updates);
            store.put(updatedRecord);
          };
        })
    );
  }

  async function reassignQueuedVideoDay(queueId, newJournalDay) {
    const dayNum = Number(newJournalDay);
    if (!Number.isInteger(dayNum) || dayNum < 1 || dayNum > 100) {
      throw new Error("Journal Day must be an integer between 1 and 100.");
    }

    return openDatabase().then(
      (db) =>
        new Promise((resolve, reject) => {
          const tx = db.transaction(STORE_VIDEOS, "readwrite");
          const store = tx.objectStore(STORE_VIDEOS);
          let updatedRecord = null;

          tx.oncomplete = () => {
            db.close();
            resolve(updatedRecord);
          };

          tx.onerror = () => {
            const err = tx.error || new Error("Unable to reassign Journal Day.");
            db.close();
            reject(err);
          };

          tx.onabort = () => {
            const err = tx.error || new Error("Day reassignment transaction was aborted.");
            db.close();
            reject(err);
          };

          const getReq = store.get(queueId);
          getReq.onsuccess = () => {
            const existing = getReq.result;
            if (!existing) {
              updatedRecord = null;
              return;
            }
            updatedRecord = Object.assign({}, existing, {
              journal_day: dayNum,
              day_verified: true,
              status: "ready_to_retry",
              last_error: null,
              error_category: null,
            });
            store.put(updatedRecord);
          };
        })
    );
  }

  async function removeQueuedVideo(queueId) {
    return runTransaction(STORE_VIDEOS, "readwrite", (store) => store.delete(queueId));
  }

  async function clearSyncedVideos() {
    const all = await getAllQueuedVideos();
    const syncedIds = all.filter((item) => item.status === "synced").map((item) => item.queue_id);
    if (syncedIds.length === 0) {
      return 0;
    }

    await openDatabase().then(
      (db) =>
        new Promise((resolve, reject) => {
          const tx = db.transaction(STORE_VIDEOS, "readwrite");
          const store = tx.objectStore(STORE_VIDEOS);
          tx.oncomplete = () => {
            db.close();
            resolve();
          };
          tx.onerror = () => {
            const err = tx.error || new Error("Unable to clear synced records.");
            db.close();
            reject(err);
          };
          syncedIds.forEach((id) => store.delete(id));
        })
    );
    return syncedIds.length;
  }

  async function getQueueMetadata() {
    const existing = await runTransaction(STORE_METADATA, "readonly", (store) =>
      store.get(METADATA_RECORD_ID)
    );
    return (
      existing || {
        id: METADATA_RECORD_ID,
        schema_version: DB_VERSION,
        last_sync_attempt: null,
        last_successful_sync: null,
      }
    );
  }

  async function updateQueueMetadata(updates) {
    const current = await getQueueMetadata();
    const next = Object.assign({}, current, updates, {
      id: METADATA_RECORD_ID,
      schema_version: DB_VERSION,
    });
    await runTransaction(STORE_METADATA, "readwrite", (store) => store.put(next));
    return next;
  }

  window.JournalSyncDB = {
    DB_NAME,
    DB_VERSION,
    ensureStorageQuotaForFile,
    enqueueVideo,
    getAllQueuedVideos,
    getQueuedVideo,
    updateQueuedVideo,
    reassignQueuedVideoDay,
    removeQueuedVideo,
    clearSyncedVideos,
    getQueueMetadata,
    updateQueueMetadata,
  };
})();
