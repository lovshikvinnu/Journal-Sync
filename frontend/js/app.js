(() => {
  const STORAGE_TOKEN_KEY = "journal_sync_upload_token";
  const DEFAULT_MAX_UPLOAD_MB = 2048;
  const MIN_JOURNAL_DAY = 1;
  const MAX_JOURNAL_DAY = 100;
  const HEALTH_TIMEOUT_MS = 4000;
  const CONNECTIVITY_POLL_MS = 20000;

  const statusDot = document.getElementById("status-dot");
  const statusText = document.getElementById("connection-status-text");
  const statusMeta = document.getElementById("connection-meta");
  const offlineBanner = document.getElementById("offline-banner");
  const refreshBtn = document.getElementById("refresh-status-btn");

  const authBadge = document.getElementById("auth-badge");
  const authSubtitle = document.getElementById("auth-subtitle");
  const authForm = document.getElementById("auth-form");
  const tokenInput = document.getElementById("upload-token-input");
  const saveTokenBtn = document.getElementById("save-token-btn");
  const authActiveRow = document.getElementById("auth-active-row");
  const authActiveText = document.getElementById("auth-active-text");
  const clearTokenBtn = document.getElementById("clear-token-btn");
  const authFeedback = document.getElementById("auth-feedback");

  const navUploadBtn = document.getElementById("nav-upload-btn");
  const navQueueBtn = document.getElementById("nav-queue-btn");
  const navHistoryBtn = document.getElementById("nav-history-btn");
  const uploadView = document.getElementById("upload-view");
  const queueView = document.getElementById("queue-view");
  const historyView = document.getElementById("history-view");

  const nextDayBadge = document.getElementById("next-day-badge");
  const daySelect = document.getElementById("journal-day-select");
  const selectedDayLabel = document.getElementById("selected-day-label");
  const targetFilenamePreview = document.getElementById("target-filename-preview");
  const dayAvailabilityNote = document.getElementById("day-availability-note");
  const recordingDateInput = document.getElementById("recording-date-input");
  const clearRecordingDateBtn = document.getElementById("clear-recording-date-btn");
  const maxUploadLabel = document.getElementById("max-upload-label");
  const fileInput = document.getElementById("video-file-input");
  const pickerPanel = document.getElementById("picker-panel");
  const selectVideoBtn = document.getElementById("select-video-btn");

  const selectedFilePanel = document.getElementById("selected-file-panel");
  const selectedFilename = document.getElementById("selected-filename");
  const selectedFilesize = document.getElementById("selected-filesize");
  const uploadVideoBtn = document.getElementById("upload-video-btn");
  const queueVideoBtn = document.getElementById("queue-video-btn");
  const clearSelectionBtn = document.getElementById("clear-selection-btn");
  const cancelUploadBtn = document.getElementById("cancel-upload-btn");

  const queueQueuedPanel = document.getElementById("queue-queued-panel");
  const queueQueuedText = document.getElementById("queue-queued-text");
  const openQueueFromNoticeBtn = document.getElementById("open-queue-from-notice-btn");
  const queueAnotherBtn = document.getElementById("queue-another-btn");

  const uploadQueueReminder = document.getElementById("upload-queue-reminder");
  const uploadQueueReminderText = document.getElementById("upload-queue-reminder-text");
  const reminderOpenQueueBtn = document.getElementById("reminder-open-queue-btn");

  const queuePendingCount = document.getElementById("queue-pending-count");
  const queueStorageUsed = document.getElementById("queue-storage-used");
  const queueLastSync = document.getElementById("queue-last-sync");
  const syncQueueBtn = document.getElementById("sync-queue-btn");
  const clearCompletedBtn = document.getElementById("clear-completed-btn");
  const queueSyncFeedback = document.getElementById("queue-sync-feedback");
  const queueEmptyNote = document.getElementById("queue-empty-note");
  const queueList = document.getElementById("queue-list");

  const successPanel = document.getElementById("success-panel");
  const successHeadline = document.getElementById("success-headline");
  const successFilename = document.getElementById("success-filename");
  const successSize = document.getElementById("success-size");
  const uploadAnotherBtn = document.getElementById("upload-another-btn");

  const uploadErrorBanner = document.getElementById("upload-error-banner");
  const progressPercent = document.getElementById("progress-percent");
  const progressTrack = document.getElementById("progress-track");
  const progressFill = document.getElementById("progress-fill");
  const progressStatus = document.getElementById("progress-status");

  const historyLockedPanel = document.getElementById("history-locked-panel");
  const historyLockedTitle = document.getElementById("history-locked-title");
  const historyLockedNote = document.getElementById("history-locked-note");
  const historyLoadingPanel = document.getElementById("history-loading-panel");
  const historyErrorPanel = document.getElementById("history-error-panel");
  const historyErrorText = document.getElementById("history-error-text");
  const historyRetryBtn = document.getElementById("history-retry-btn");
  const historyContent = document.getElementById("history-content");
  const refreshHistoryBtn = document.getElementById("refresh-history-btn");

  const historyCompletedStat = document.getElementById("history-completed-stat");
  const historyRemainingStat = document.getElementById("history-remaining-stat");
  const historyPercentStat = document.getElementById("history-percent-stat");
  const journeyProgressTrack = document.getElementById("journey-progress-track");
  const journeyProgressFill = document.getElementById("journey-progress-fill");
  const historyExcludedNote = document.getElementById("history-excluded-note");
  const historyEmptyNote = document.getElementById("history-empty-note");
  const journeyGrid = document.getElementById("journey-grid");

  const detailDayNumber = document.getElementById("detail-day-number");
  const detailSourceNote = document.getElementById("detail-source-note");
  const detailStatusBadge = document.getElementById("detail-status-badge");
  const detailJournalDay = document.getElementById("detail-journal-day");
  const detailFilename = document.getElementById("detail-filename");
  const detailRecordingDate = document.getElementById("detail-recording-date");
  const detailUploadedAt = document.getElementById("detail-uploaded-at");
  const detailFileSize = document.getElementById("detail-file-size");
  const detailClassificationPanel = document.getElementById("detail-classification-panel");
  const detailEntryTypeSelect = document.getElementById("detail-entry-type-select");
  const saveEntryTypeBtn = document.getElementById("save-entry-type-btn");
  const detailUpdateFeedback = document.getElementById("detail-update-feedback");

  const journeyTimeline = document.getElementById("journey-timeline");
  const timelineEmptyNote = document.getElementById("timeline-empty-note");

  const STATUS_CLASSES = ["status-checking", "status-online", "status-offline"];

  let maxUploadMb = DEFAULT_MAX_UPLOAD_MB;
  let selectedFile = null;
  let activeXhr = null;
  // "authenticated" | "verification_pending" | "locked"
  let authState = "locked";
  // null | "rejected" | "transport_error" | "server_error"
  let authFailureKind = null;
  let isBackendReachable = null;
  let isSyncing = false;
  let pendingQueueCount = 0;
  let queueProgressMap = {};
  let confirmRemoveId = null;
  let reassigningItemState = null; // { queueId, availableDays, nextDay, loading, error }
  let healthPollTimer = null;
  let selectedDay = null;
  let suggestedDay = null;
  let availableDaysSet = null;
  let dayAvailabilityState = "unverified";
  let lastVerifiedNextDayInfo = null;
  let hasManualOfflineDaySelection = false;
  let activeView = "upload";
  let historyData = null;
  let selectedDetailDay = 1;

  function getLocalTodayIso() {
    const now = new Date();
    const yyyy = now.getFullYear();
    const mm = String(now.getMonth() + 1).padStart(2, "0");
    const dd = String(now.getDate()).padStart(2, "0");
    return `${yyyy}-${mm}-${dd}`;
  }

  function formatIsoDate(isoDate) {
    if (!isoDate) {
      return "Not recorded";
    }
    const parts = isoDate.split("-");
    if (parts.length !== 3) {
      return isoDate;
    }
    const parsed = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    if (Number.isNaN(parsed.getTime())) {
      return isoDate;
    }
    return parsed.toLocaleDateString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
    });
  }

  function formatUtcTimestamp(isoTs, isEstimated) {
    if (!isoTs) {
      return "—";
    }
    const parsed = new Date(isoTs);
    if (Number.isNaN(parsed.getTime())) {
      return isoTs;
    }
    const formatted = parsed.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
    return isEstimated ? `${formatted} (Estimated from file)` : formatted;
  }

  function formatStatusLabel(status) {
    if (status === "completed") return "Completed";
    if (status === "missing") return "Missing";
    if (status === "upcoming") return "Upcoming";
    if (status === "test") return "Test";
    if (status === "excluded") return "Excluded";
    return status || "Unknown";
  }

  function isSecureTransportAllowed() {
    if (window.location.protocol === "https:") {
      return true;
    }
    const host = window.location.hostname.toLowerCase();
    return host === "127.0.0.1" || host === "localhost" || host === "::1";
  }

  function formatBytes(bytes) {
    const mb = bytes / (1024 * 1024);
    if (mb >= 1024) {
      return `${(mb / 1024).toFixed(2)} GB`;
    }
    if (mb >= 1) {
      return `${mb.toFixed(2)} MB`;
    }
    const kb = bytes / 1024;
    if (kb >= 1) {
      return `${kb.toFixed(1)} KB`;
    }
    return `${bytes} bytes`;
  }

  function formatLimitMb(limitMb) {
    if (limitMb >= 1024 && limitMb % 1024 === 0) {
      return `${limitMb / 1024} GB (${limitMb} MB)`;
    }
    return `${limitMb} MB`;
  }

  function setStatusState(state, message, metaText) {
    statusDot.classList.remove(...STATUS_CLASSES);
    statusDot.classList.add(state);
    statusText.textContent = message;
    if (metaText) {
      statusMeta.textContent = metaText;
    }
  }

  function setProgress(percent, statusMessage) {
    const clamped = Math.max(0, Math.min(100, Math.round(percent)));
    progressFill.style.width = `${clamped}%`;
    progressPercent.textContent = `${clamped}%`;
    progressTrack.setAttribute("aria-valuenow", String(clamped));
    if (statusMessage !== undefined) {
      progressStatus.textContent = statusMessage;
    }
  }

  function showAuthFeedback(message) {
    if (!message) {
      authFeedback.textContent = "";
      authFeedback.hidden = true;
      return;
    }
    authFeedback.textContent = message;
    authFeedback.hidden = false;
  }

  function showUploadError(message) {
    if (!message) {
      uploadErrorBanner.textContent = "";
      uploadErrorBanner.hidden = true;
      return;
    }
    uploadErrorBanner.textContent = message;
    uploadErrorBanner.hidden = false;
  }

  function getStoredToken() {
    try {
      return window.localStorage.getItem(STORAGE_TOKEN_KEY) || "";
    } catch {
      return "";
    }
  }

  function setStoredToken(token) {
    try {
      if (!token) {
        window.localStorage.removeItem(STORAGE_TOKEN_KEY);
      } else {
        window.localStorage.setItem(STORAGE_TOKEN_KEY, token);
      }
    } catch {
      // Ignore storage failures in restricted contexts.
    }
  }

  function updateDaySummary() {
    if (selectedDay === null || !Number.isInteger(selectedDay)) {
      selectedDayLabel.textContent = "Unverified";
      targetFilenamePreview.textContent = "Auto-assign when laptop connects";
      return;
    }
    if (dayAvailabilityState === "verified") {
      selectedDayLabel.textContent = `Day ${selectedDay}`;
      targetFilenamePreview.textContent = `Day${selectedDay}.mp4`;
    } else {
      selectedDayLabel.textContent = `Day ${selectedDay} (Unverified)`;
      targetFilenamePreview.textContent = `Day${selectedDay}.mp4 (unverified)`;
    }
  }

  function populateDaySelector(nextDayInfo, resetToSuggested = false) {
    const verified =
      Boolean(nextDayInfo) &&
      authState === "authenticated" &&
      isBackendReachable === true;

    daySelect.innerHTML = "";

    if (verified) {
      dayAvailabilityState = "verified";
      lastVerifiedNextDayInfo = nextDayInfo;
      suggestedDay =
        typeof nextDayInfo.next_day === "number" ? nextDayInfo.next_day : null;
      availableDaysSet = Array.isArray(nextDayInfo.available_days)
        ? new Set(nextDayInfo.available_days)
        : null;

      for (let day = MIN_JOURNAL_DAY; day <= MAX_JOURNAL_DAY; day += 1) {
        const option = document.createElement("option");
        option.value = String(day);
        const occupied = availableDaysSet !== null && !availableDaysSet.has(day);
        option.disabled = occupied;

        if (occupied) {
          option.textContent = `Day ${day} (Already saved)`;
        } else if (suggestedDay !== null && day === suggestedDay) {
          option.textContent = `Day ${day} (Suggested)`;
        } else {
          option.textContent = `Day ${day}`;
        }
        daySelect.appendChild(option);
      }

      let nextSelected = selectedDay;
      const currentIsUnavailable =
        nextSelected === null ||
        (availableDaysSet !== null && !availableDaysSet.has(nextSelected));

      if (resetToSuggested || currentIsUnavailable) {
        if (
          suggestedDay !== null &&
          suggestedDay >= MIN_JOURNAL_DAY &&
          suggestedDay <= MAX_JOURNAL_DAY &&
          (availableDaysSet === null || availableDaysSet.has(suggestedDay))
        ) {
          nextSelected = suggestedDay;
        } else if (availableDaysSet !== null && availableDaysSet.size > 0) {
          nextSelected = Math.min(...availableDaysSet);
        } else {
          nextSelected = MIN_JOURNAL_DAY;
        }
      }

      selectedDay = nextSelected;
      daySelect.value = String(selectedDay);
      nextDayBadge.textContent =
        suggestedDay !== null ? `Next: Day ${suggestedDay}` : "Next: Confirmed";
      nextDayBadge.classList.remove("phase-badge-unverified");
      dayAvailabilityNote.textContent = "Confirmed available days loaded from laptop.";
      dayAvailabilityNote.classList.remove("is-unverified");
      dayAvailabilityNote.classList.add("is-verified");
    } else {
      dayAvailabilityState = "unverified";
      suggestedDay = null;
      availableDaysSet = null;

      const unverifiedOpt = document.createElement("option");
      unverifiedOpt.value = "";
      unverifiedOpt.textContent = "Unverified — Connect to laptop (auto on sync)";
      daySelect.appendChild(unverifiedOpt);

      for (let day = MIN_JOURNAL_DAY; day <= MAX_JOURNAL_DAY; day += 1) {
        const option = document.createElement("option");
        option.value = String(day);
        option.textContent = `Day ${day} (Unverified)`;
        daySelect.appendChild(option);
      }

      if (
        !resetToSuggested &&
        hasManualOfflineDaySelection &&
        Number.isInteger(selectedDay) &&
        selectedDay >= MIN_JOURNAL_DAY &&
        selectedDay <= MAX_JOURNAL_DAY
      ) {
        daySelect.value = String(selectedDay);
      } else {
        selectedDay = null;
        daySelect.value = "";
      }

      nextDayBadge.textContent = "Next: Unverified";
      nextDayBadge.classList.add("phase-badge-unverified");
      dayAvailabilityNote.textContent =
        isBackendReachable === false
          ? "Connect to laptop to confirm available days."
          : "Verify upload access with your laptop to confirm available days.";
      dayAvailabilityNote.classList.remove("is-verified");
      dayAvailabilityNote.classList.add("is-unverified");
    }

    updateDaySummary();
  }

  function syncUploadActionState() {
    const uploading = activeXhr !== null;
    const offline = isBackendReachable === false;
    const authenticated = authState === "authenticated";

    selectVideoBtn.disabled = uploading;
    daySelect.disabled = uploading;
    recordingDateInput.disabled = uploading;
    clearRecordingDateBtn.disabled = uploading;
    saveTokenBtn.disabled = uploading;
    tokenInput.disabled = uploading;
    clearTokenBtn.disabled = uploading;

    clearSelectionBtn.hidden = uploading;
    clearSelectionBtn.disabled = uploading;
    cancelUploadBtn.hidden = !uploading;
    cancelUploadBtn.disabled = !uploading;

    uploadVideoBtn.hidden = uploading || offline;
    uploadVideoBtn.disabled =
      uploading ||
      !selectedFile ||
      !authenticated ||
      isBackendReachable !== true ||
      !Number.isInteger(selectedDay);
    if (!uploading && selectedFile && !authenticated) {
      uploadVideoBtn.title =
        authState === "verification_pending"
          ? "Waiting to verify saved token with laptop"
          : "Verify your upload token above before uploading";
    } else {
      uploadVideoBtn.title = "";
    }

    queueVideoBtn.hidden = uploading || !selectedFile;
    queueVideoBtn.disabled = uploading || !selectedFile;
    if (offline) {
      queueVideoBtn.className = "btn-primary";
      queueVideoBtn.textContent = "Queue for Later Sync";
    } else {
      queueVideoBtn.className = "btn-secondary";
      queueVideoBtn.textContent = "Save to Offline Queue";
    }

    syncQueueBtn.disabled =
      isSyncing ||
      uploading ||
      pendingQueueCount === 0 ||
      isBackendReachable !== true ||
      !authenticated;
  }

  function updateHistoryLockedCopy() {
    if (!historyLockedTitle || !historyLockedNote) {
      return;
    }
    if (authState === "verification_pending") {
      historyLockedTitle.textContent =
        isBackendReachable === false
          ? "Waiting for laptop to load Journey"
          : "Verifying upload access...";
      historyLockedNote.textContent =
        "Your upload token is saved locally. Connect to the laptop to verify access and refresh your 100-Day Journey. Local queue access remains available in the Queue tab.";
      return;
    }
    if (isBackendReachable === false) {
      historyLockedTitle.textContent = "Laptop offline — No saved token";
      historyLockedNote.textContent =
        "Connect to your laptop to enter an upload token and load your 100-Day Journey. You can still select videos and manage the local queue.";
      return;
    }
    if (authFailureKind === "rejected") {
      historyLockedTitle.textContent = "Authentication rejected";
      historyLockedNote.textContent =
        "Your Bearer upload token was rejected (HTTP 401). Re-enter a valid upload token above to view your 100-Day Journey.";
      return;
    }
    if (authFailureKind === "transport_error") {
      historyLockedTitle.textContent = "Secure HTTPS required";
      historyLockedNote.textContent =
        "Open Journal Sync over HTTPS on your local network before authenticating or loading Journey history.";
      return;
    }
    historyLockedTitle.textContent = "Verify upload access to view your journey";
    historyLockedNote.textContent =
      "Enter your Bearer upload token above to load progress, the 100-day grid, and your timeline.";
  }

  function applyAuthAndConnectivityUI(nextDayInfo = null, resetDayToSuggested = false) {
    authBadge.classList.remove(
      "status-pill-authenticated",
      "status-pill-locked",
      "status-pill-pending",
      "status-pill-rejected",
      "status-pill-notoken"
    );

    if (authState === "authenticated") {
      authBadge.textContent = "Authenticated";
      authBadge.classList.add("status-pill-authenticated");
      if (authSubtitle) {
        authSubtitle.textContent = "Connected and verified with your Windows laptop.";
      }
      authForm.hidden = true;
      authActiveRow.hidden = false;
      populateDaySelector(nextDayInfo || lastVerifiedNextDayInfo, resetDayToSuggested);
      const effectiveInfo = nextDayInfo || lastVerifiedNextDayInfo;
      if (effectiveInfo && typeof effectiveInfo.next_day === "number") {
        authActiveText.textContent = `Token verified · Suggested: ${effectiveInfo.next_filename}`;
      } else {
        authActiveText.textContent = "Token verified on this device.";
      }
      if (activeView === "history") {
        loadHistory();
      }
    } else if (authState === "verification_pending") {
      authForm.hidden = true;
      authActiveRow.hidden = false;
      if (authFailureKind === "transport_error") {
        authBadge.textContent = "Security Error";
        authBadge.classList.add("status-pill-rejected");
        if (authSubtitle) {
          authSubtitle.textContent = "HTTPS is required to authenticate over the local network.";
        }
        authActiveText.textContent =
          "Token kept locally, not sent over plain HTTP. Open this app via HTTPS.";
      } else if (isBackendReachable === false) {
        authBadge.textContent = "Verification pending";
        authBadge.classList.add("status-pill-pending");
        if (authSubtitle) {
          authSubtitle.textContent = "Token saved locally — waiting for laptop to verify.";
        }
        authActiveText.textContent =
          "Waiting for laptop — saved token preserved locally. Offline queue remains available.";
      } else {
        authBadge.textContent = "Verification pending";
        authBadge.classList.add("status-pill-pending");
        if (authSubtitle) {
          authSubtitle.textContent = "Saved token found — confirming access with laptop.";
        }
        authActiveText.textContent = "Verifying saved upload token with laptop...";
      }
      populateDaySelector(null, false);
      updateHistoryLockedCopy();
      if (activeView === "history") {
        renderHistoryState("locked");
      }
    } else {
      authForm.hidden = false;
      authActiveRow.hidden = true;
      if (authFailureKind === "transport_error") {
        authBadge.textContent = "Security Error";
        authBadge.classList.add("status-pill-rejected");
        if (authSubtitle) {
          authSubtitle.textContent = "HTTPS is required to verify your token over the local network.";
        }
      } else if (isBackendReachable === false) {
        authBadge.textContent = "No saved token";
        authBadge.classList.add("status-pill-notoken");
        if (authSubtitle) {
          authSubtitle.textContent =
            "Offline — no token saved yet. Connect to laptop to verify a token, or manage your local queue.";
        }
      } else if (authFailureKind === "rejected") {
        authBadge.textContent = "Locked";
        authBadge.classList.add("status-pill-rejected");
        if (authSubtitle) {
          authSubtitle.textContent = "Authentication rejected by laptop. Enter a valid upload token.";
        }
      } else {
        authBadge.textContent = "Locked";
        authBadge.classList.add("status-pill-locked");
        if (authSubtitle) {
          authSubtitle.textContent = "Enter your server upload token to unlock uploads.";
        }
      }
      populateDaySelector(null, false);
      historyData = null;
      updateHistoryLockedCopy();
      if (activeView === "history") {
        renderHistoryState("locked");
      }
    }

    syncUploadActionState();
  }

  function clearSelectedFile(resetProgress = true) {
    selectedFile = null;
    fileInput.value = "";
    selectedFilename.textContent = "";
    selectedFilesize.textContent = "";
    selectedFilePanel.hidden = true;
    pickerPanel.hidden = false;
    if (resetProgress) {
      setProgress(0, "Idle — select an MP4 video to begin.");
    }
    syncUploadActionState();
  }

  function showSuccessPanel(data) {
    selectedFile = null;
    fileInput.value = "";
    selectedFilePanel.hidden = true;
    pickerPanel.hidden = true;
    successPanel.hidden = false;

    const day = data.day;
    const filename = data.filename;
    const sizeText = formatBytes(Number(data.size_bytes) || 0);

    successHeadline.textContent = `Day ${day} uploaded successfully.`;
    successFilename.textContent = `Saved as: ${filename}`;
    successSize.textContent = `Uploaded size: ${sizeText}`;
    setProgress(100, `Complete — saved as ${filename}.`);
    syncUploadActionState();
  }

  async function verifyTokenWithBackend(candidateToken, resetDayToSuggested = false) {
    if (!candidateToken) {
      setStoredToken("");
      authState = "locked";
      authFailureKind = null;
      applyAuthAndConnectivityUI(null, false);
      return false;
    }

    if (!isSecureTransportAllowed()) {
      authFailureKind = "transport_error";
      authState = getStoredToken() ? "verification_pending" : "locked";
      showAuthFeedback("Refusing to send upload token over plain HTTP on the network. Use HTTPS.");
      applyAuthAndConnectivityUI(null, false);
      return false;
    }

    saveTokenBtn.disabled = true;
    showAuthFeedback("");

    try {
      const response = await fetch("/api/archive/next", {
        method: "GET",
        headers: {
          Accept: "application/json",
          Authorization: `Bearer ${candidateToken}`,
        },
        cache: "no-store",
      });

      if (response.status === 401) {
        setStoredToken("");
        authState = "locked";
        authFailureKind = "rejected";
        applyAuthAndConnectivityUI(null, false);
        showAuthFeedback("Invalid upload token. Check the token configured on your Windows laptop.");
        return false;
      }

      if (response.status === 403) {
        // Never treat a transport/HTTPS 403 block as an invalid token or wipe local credentials.
        authFailureKind = "transport_error";
        authState = getStoredToken() ? "verification_pending" : "locked";
        applyAuthAndConnectivityUI(null, false);
        showAuthFeedback("HTTPS is required to authenticate over the local network (HTTP 403).");
        return false;
      }

      if (!response.ok) {
        authFailureKind = "server_error";
        authState = getStoredToken() ? "verification_pending" : "locked";
        applyAuthAndConnectivityUI(null, false);
        showAuthFeedback("Server could not verify archive access right now.");
        return false;
      }

      const payload = await response.json();
      if (typeof payload.max_upload_mb === "number" && payload.max_upload_mb > 0) {
        maxUploadMb = payload.max_upload_mb;
        maxUploadLabel.textContent = formatLimitMb(maxUploadMb);
      }

      setStoredToken(candidateToken);
      tokenInput.value = "";
      authState = "authenticated";
      authFailureKind = null;
      hasManualOfflineDaySelection = false;
      applyAuthAndConnectivityUI(payload, resetDayToSuggested);
      return true;
    } catch {
      // Network failure must never wipe a saved token or classify it as invalid.
      isBackendReachable = false;
      offlineBanner.hidden = false;
      setStatusState(
        "status-offline",
        "Waiting for laptop (Offline)",
        "Unable to reach /api/health — local queue remains available"
      );
      authFailureKind = null;
      authState = getStoredToken() ? "verification_pending" : "locked";
      applyAuthAndConnectivityUI(null, false);
      showAuthFeedback(
        authState === "verification_pending"
          ? "Laptop is unreachable. Saved token will be verified when the laptop reconnects."
          : "Cannot reach laptop to verify token. Offline queue access remains available."
      );
      return false;
    } finally {
      saveTokenBtn.disabled = activeXhr !== null;
    }
  }

  async function checkServerHealth() {
    refreshBtn.disabled = true;
    if (isBackendReachable === null) {
      setStatusState("status-checking", "Checking server...", "Requesting GET /api/health");
    }

    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timeoutId = setTimeout(() => {
      if (controller) {
        controller.abort();
      }
    }, HEALTH_TIMEOUT_MS);

    try {
      const response = await fetch("/api/health", {
        method: "GET",
        headers: { Accept: "application/json" },
        cache: "no-store",
        signal: controller ? controller.signal : undefined,
      });

      clearTimeout(timeoutId);
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const data = await response.json();
      const appName = data.application || "Journal Sync";
      const version = data.version ? `v${data.version}` : "unknown version";
      const healthStatus = data.status || "ok";

      if (typeof data.max_upload_mb === "number" && data.max_upload_mb > 0) {
        maxUploadMb = data.max_upload_mb;
        maxUploadLabel.textContent = formatLimitMb(maxUploadMb);
      }

      const recoveringConnection =
        isBackendReachable !== true || authState !== "authenticated";
      isBackendReachable = true;
      offlineBanner.hidden = true;
      setStatusState(
        "status-online",
        `Connected (${healthStatus})`,
        `${appName} ${version} · Max upload ${formatLimitMb(maxUploadMb)}`
      );

      const stored = getStoredToken();
      if (!stored) {
        authState = "locked";
        applyAuthAndConnectivityUI(null, false);
        return;
      }

      if (recoveringConnection) {
        const verified = await verifyTokenWithBackend(
          stored,
          !hasManualOfflineDaySelection
        );
        if (!verified) {
          return;
        }
        await loadHistory();
      } else {
        syncUploadActionState();
      }

      syncQueue();
    } catch {
      clearTimeout(timeoutId);
      isBackendReachable = false;
      offlineBanner.hidden = false;
      setStatusState(
        "status-offline",
        "Waiting for laptop (Offline)",
        "Unable to reach /api/health — local queue remains available"
      );
      authFailureKind = null;
      authState = getStoredToken() ? "verification_pending" : "locked";
      applyAuthAndConnectivityUI(null, false);
    } finally {
      refreshBtn.disabled = false;
    }
  }

  function validatePickedFile(file) {
    if (!file) {
      return "No video file was selected.";
    }

    const lowerName = (file.name || "").toLowerCase();
    if (!lowerName.endsWith(".mp4")) {
      return "Only .mp4 video files are supported.";
    }

    if (file.type && file.type !== "video/mp4" && file.type !== "application/mp4") {
      return "Selected file does not appear to be an MP4 video.";
    }

    if (file.size === 0) {
      return "The selected file is empty (0 bytes).";
    }

    const maxBytes = maxUploadMb * 1024 * 1024;
    if (file.size > maxBytes) {
      return `File is too large (${formatBytes(file.size)}). Maximum allowed size is ${formatLimitMb(maxUploadMb)}.`;
    }

    return null;
  }

  function handleFileSelection(file) {
    showUploadError("");
    successPanel.hidden = true;
    queueQueuedPanel.hidden = true;

    if (!file) {
      return;
    }

    const validationError = validatePickedFile(file);
    if (validationError) {
      clearSelectedFile(true);
      showUploadError(validationError);
      return;
    }

    selectedFile = file;
    selectedFilename.textContent = file.name;
    selectedFilesize.textContent = `Size: ${formatBytes(file.size)}`;
    pickerPanel.hidden = true;
    selectedFilePanel.hidden = false;

    let readyMessage = "Ready — tap Upload Video to start.";
    if (isBackendReachable === false) {
      readyMessage = "Laptop is offline — tap Queue for Later Sync to save on this device.";
    } else if (authState === "verification_pending") {
      readyMessage = "Verifying saved token with laptop — wait a moment or save to offline queue.";
    } else if (authState !== "authenticated") {
      readyMessage = "Selected — verify your upload token above or save to offline queue.";
    }
    setProgress(0, readyMessage);
    syncUploadActionState();
  }

  function mapHttpErrorMessage(status, responseText) {
    let parsedMessage = "";
    try {
      const json = JSON.parse(responseText || "{}");
      if (json && typeof json.message === "string") {
        parsedMessage = json.message;
      }
    } catch {
      parsedMessage = "";
    }

    if (status === 401) {
      setStoredToken("");
      authState = "locked";
      authFailureKind = "rejected";
      applyAuthAndConnectivityUI(null, false);
      return "Authentication failed. Please re-enter your upload token.";
    }
    if (status === 403) {
      authFailureKind = "transport_error";
      authState = getStoredToken() ? "verification_pending" : "locked";
      applyAuthAndConnectivityUI(null, false);
      return "HTTPS is required to upload over the local network (HTTP 403).";
    }
    if (status === 409) {
      return parsedMessage || "Conflict: this day or video already exists in the archive.";
    }
    if (status === 413) {
      return `File too large: exceeds the server limit of ${formatLimitMb(maxUploadMb)}.`;
    }
    if (status === 400 || status === 415) {
      return parsedMessage || "Invalid video file. Please select a valid MP4 recording.";
    }
    if (status >= 500) {
      return "Server error while saving the video. No partial file was kept.";
    }
    return parsedMessage || `Upload failed (HTTP ${status}).`;
  }

  function startUpload() {
    if (activeXhr !== null) {
      return;
    }
    if (!selectedFile) {
      showUploadError("Select an MP4 video before uploading.");
      return;
    }
    if (!isSecureTransportAllowed()) {
      showUploadError("Refusing to send upload credentials over plain HTTP. Open this app via HTTPS.");
      return;
    }

    const token = getStoredToken();
    if (!token) {
      authState = "locked";
      applyAuthAndConnectivityUI(null, false);
      showUploadError("Enter and verify your upload token before uploading.");
      return;
    }
    if (authState !== "authenticated" || !Number.isInteger(selectedDay)) {
      showUploadError("Connect to your laptop and confirm upload access before direct uploading.");
      return;
    }

    showUploadError("");
    successPanel.hidden = true;

    const formData = new FormData();
    formData.append("video", selectedFile);
    formData.append("journal_day", String(selectedDay));
    if (recordingDateInput.value) {
      formData.append("recording_date", recordingDateInput.value);
    }

    const xhr = new XMLHttpRequest();
    activeXhr = xhr;
    syncUploadActionState();
    setProgress(0, `Uploading ${selectedFile.name}...`);

    xhr.upload.addEventListener("progress", (event) => {
      if (!event.lengthComputable || event.total <= 0) {
        progressStatus.textContent = `Uploading ${formatBytes(event.loaded)}...`;
        return;
      }

      const percent = Math.min(100, Math.round((event.loaded / event.total) * 100));
      const statusMsg =
        percent >= 100
          ? "Upload transferred — verifying & saving to archive..."
          : `Uploading ${formatBytes(event.loaded)} of ${formatBytes(event.total)} (${percent}%)`;
      setProgress(percent, statusMsg);
    });

    xhr.addEventListener("load", () => {
      activeXhr = null;

      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          const payload = JSON.parse(xhr.responseText || "{}");
          if (payload && payload.data) {
            showSuccessPanel(payload.data);
            verifyTokenWithBackend(token, true);
            loadHistory();
            return;
          }
        } catch {
          // Fall through to error handling below.
        }
        syncUploadActionState();
        showUploadError("Server returned an unexpected response.");
        setProgress(0, "Upload failed.");
        return;
      }

      const errorMessage = mapHttpErrorMessage(xhr.status, xhr.responseText);
      syncUploadActionState();
      showUploadError(errorMessage);
      setProgress(0, "Upload failed — your selection is preserved to retry or change.");
    });

    xhr.addEventListener("error", () => {
      activeXhr = null;
      isBackendReachable = false;
      offlineBanner.hidden = false;
      setStatusState(
        "status-offline",
        "Waiting for laptop (Offline)",
        "Connection dropped during upload — queue locally to auto-sync later"
      );
      authFailureKind = null;
      authState = getStoredToken() ? "verification_pending" : "locked";
      applyAuthAndConnectivityUI(null, false);
      showUploadError("Network disconnection: unable to complete the upload. You can Queue for Later Sync below.");
      setProgress(0, "Connection lost — tap Queue for Later Sync or retry when online.");
    });

    xhr.addEventListener("abort", () => {
      activeXhr = null;
      syncUploadActionState();
      showUploadError("Upload cancelled. No file was saved to the archive.");
      setProgress(0, "Upload cancelled.");
    });

    xhr.open("POST", "/api/upload", true);
    xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    xhr.send(formData);
  }

  function renderHistoryState(state, errorMessage = "") {
    historyLockedPanel.hidden = state !== "locked";
    historyLoadingPanel.hidden = state !== "loading";
    historyErrorPanel.hidden = state !== "error";
    historyContent.hidden = state !== "ready";
    if (state === "error") {
      historyErrorText.textContent = errorMessage || "Unable to load 100-Day Journey history.";
    }
  }

  function renderDayDetails(dayItem) {
    if (!dayItem) {
      return;
    }
    selectedDetailDay = dayItem.journal_day;

    const cells = journeyGrid.querySelectorAll(".day-cell");
    cells.forEach((cell) => {
      cell.classList.toggle("is-selected", Number(cell.dataset.day) === selectedDetailDay);
    });

    detailDayNumber.textContent = String(dayItem.journal_day);
    detailJournalDay.textContent = `Day ${dayItem.journal_day}`;
    detailStatusBadge.textContent = formatStatusLabel(dayItem.status);
    detailStatusBadge.className = `status-pill status-pill-${dayItem.status}`;

    detailFilename.textContent = dayItem.saved_filename || "—";
    detailRecordingDate.textContent = formatIsoDate(dayItem.recording_date);
    detailUploadedAt.textContent = formatUtcTimestamp(
      dayItem.uploaded_at,
      dayItem.uploaded_at_is_estimated
    );
    detailFileSize.textContent =
      typeof dayItem.file_size_bytes === "number"
        ? formatBytes(dayItem.file_size_bytes)
        : "—";

    if (dayItem.metadata_source === "legacy_migration") {
      detailSourceNote.textContent = "Migrated legacy archive recording.";
    } else if (dayItem.metadata_source === "upload") {
      detailSourceNote.textContent = "Uploaded through Journal Sync.";
    } else if (dayItem.status === "missing") {
      detailSourceNote.textContent = "No recording archived for this day yet.";
    } else {
      detailSourceNote.textContent = "Upcoming challenge day.";
    }

    detailUpdateFeedback.hidden = true;
    if (dayItem.archive_occupied && dayItem.entry_type) {
      detailClassificationPanel.hidden = false;
      detailEntryTypeSelect.value = dayItem.entry_type;
    } else {
      detailClassificationPanel.hidden = true;
    }
  }

  function renderHistoryDashboard(data) {
    historyData = data;
    const totalDays = data.total_days || 100;
    const completed = data.completed_count || 0;
    const remaining = data.remaining_count ?? Math.max(0, totalDays - completed);
    const percent = typeof data.progress_percent === "number" ? data.progress_percent : 0;

    historyCompletedStat.textContent = `${completed} / ${totalDays}`;
    historyRemainingStat.textContent = String(remaining);
    historyPercentStat.textContent = `${percent}%`;
    journeyProgressTrack.setAttribute("aria-valuenow", String(Math.round(percent)));
    journeyProgressFill.style.width = `${Math.max(0, Math.min(100, percent))}%`;

    const nonChallengeParts = [];
    if (data.test_count > 0) {
      nonChallengeParts.push(`${data.test_count} test`);
    }
    if (data.excluded_count > 0) {
      nonChallengeParts.push(`${data.excluded_count} excluded`);
    }
    if (nonChallengeParts.length > 0) {
      historyExcludedNote.textContent = `Excluded from progress: ${nonChallengeParts.join(", ")} recording(s).`;
      historyExcludedNote.hidden = false;
    } else {
      historyExcludedNote.hidden = true;
    }

    const days = Array.isArray(data.days) ? data.days : [];
    const timeline = Array.isArray(data.timeline) ? data.timeline : [];

    historyEmptyNote.hidden = timeline.length > 0;
    timelineEmptyNote.hidden = timeline.length > 0;

    journeyGrid.innerHTML = "";
    days.forEach((dayItem) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `day-cell day-cell-${dayItem.status}`;
      btn.dataset.day = String(dayItem.journal_day);
      btn.textContent = String(dayItem.journal_day);
      btn.setAttribute(
        "aria-label",
        `Day ${dayItem.journal_day}: ${formatStatusLabel(dayItem.status)}`
      );
      btn.addEventListener("click", () => renderDayDetails(dayItem));
      journeyGrid.appendChild(btn);
    });

    journeyTimeline.innerHTML = "";
    timeline.forEach((entry) => {
      const li = document.createElement("li");
      const itemBtn = document.createElement("button");
      itemBtn.type = "button";
      itemBtn.className = "timeline-item";

      const header = document.createElement("div");
      header.className = "timeline-item-header";

      const title = document.createElement("span");
      title.className = "timeline-item-title";
      title.textContent = `Day ${entry.journal_day} · ${entry.saved_filename || ""}`;

      const pill = document.createElement("span");
      pill.className = `status-pill status-pill-${entry.status}`;
      pill.textContent = formatStatusLabel(entry.status);

      header.appendChild(title);
      header.appendChild(pill);

      const meta = document.createElement("div");
      meta.className = "timeline-item-meta";

      const recLine = document.createElement("span");
      recLine.textContent = `Recording date: ${formatIsoDate(entry.recording_date)}`;

      const upLine = document.createElement("span");
      upLine.textContent = `Uploaded: ${formatUtcTimestamp(
        entry.uploaded_at,
        entry.uploaded_at_is_estimated
      )}`;

      meta.appendChild(recLine);
      meta.appendChild(upLine);
      itemBtn.appendChild(header);
      itemBtn.appendChild(meta);

      itemBtn.addEventListener("click", () => {
        renderDayDetails(entry);
        dayDetailsCardScroll();
      });

      li.appendChild(itemBtn);
      journeyTimeline.appendChild(li);
    });

    const selectedItem =
      days.find((d) => d.journal_day === selectedDetailDay) ||
      [...days].reverse().find((d) => d.archive_occupied) ||
      days[0];
    renderDayDetails(selectedItem);
    renderHistoryState("ready");
  }

  function dayDetailsCardScroll() {
    const detailsCard = document.getElementById("day-details-card");
    if (detailsCard && typeof detailsCard.scrollIntoView === "function") {
      detailsCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  async function loadHistory() {
    const token = getStoredToken();
    if (!token || authState !== "authenticated") {
      if (activeView === "history") {
        updateHistoryLockedCopy();
        renderHistoryState("locked");
      }
      return;
    }

    if (!isSecureTransportAllowed()) {
      if (activeView === "history") {
        renderHistoryState("error", "HTTPS is required to load journey history over the network.");
      }
      return;
    }

    if (activeView === "history" && !historyData) {
      renderHistoryState("loading");
    }

    try {
      const response = await fetch("/api/history", {
        method: "GET",
        headers: {
          Accept: "application/json",
          Authorization: `Bearer ${token}`,
        },
        cache: "no-store",
      });

      if (response.status === 401) {
        setStoredToken("");
        authState = "locked";
        authFailureKind = "rejected";
        applyAuthAndConnectivityUI(null, false);
        renderHistoryState("locked");
        return;
      }

      if (response.status === 403) {
        authFailureKind = "transport_error";
        authState = getStoredToken() ? "verification_pending" : "locked";
        applyAuthAndConnectivityUI(null, false);
        if (activeView === "history") {
          renderHistoryState("error", "HTTPS is required to load journey history over the network.");
        }
        return;
      }

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const payload = await response.json();
      renderHistoryDashboard(payload);
    } catch {
      if (activeView === "history") {
        renderHistoryState("error", "Unable to load 100-Day Journey history right now.");
      }
    }
  }

  async function saveDetailEntryType() {
    const token = getStoredToken();
    if (!token) {
      return;
    }
    saveEntryTypeBtn.disabled = true;
    detailUpdateFeedback.hidden = true;

    try {
      const response = await fetch(`/api/history/${selectedDetailDay}`, {
        method: "PATCH",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ entry_type: detailEntryTypeSelect.value }),
      });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      await loadHistory();
      await verifyTokenWithBackend(token, false);
      detailUpdateFeedback.textContent = "Entry status updated.";
      detailUpdateFeedback.hidden = false;
    } catch {
      detailUpdateFeedback.textContent = "Could not update entry status.";
      detailUpdateFeedback.hidden = false;
    } finally {
      saveEntryTypeBtn.disabled = false;
    }
  }

  function formatQueueStatusLabel(status) {
    if (status === "waiting_for_laptop") return "Waiting for laptop";
    if (status === "pending") return "Pending";
    if (status === "uploading") return "Uploading";
    if (status === "day_conflict") return "Day conflict";
    if (status === "ready_to_retry") return "Ready to retry";
    if (status === "retry_required") return "Retry required";
    if (status === "synced") return "Synced";
    return status || "Unknown";
  }

  function queueStatusPillClass(status) {
    if (status === "waiting_for_laptop") return "status-pill-waiting";
    if (status === "pending") return "status-pill-pending";
    if (status === "uploading") return "status-pill-uploading";
    if (status === "day_conflict") return "status-pill-conflict";
    if (status === "ready_to_retry") return "status-pill-ready";
    if (status === "retry_required") return "status-pill-retry";
    if (status === "synced") return "status-pill-synced";
    return "status-pill-upcoming";
  }

  function classifyQueueHttpFailure(status, responseText, journalDay) {
    let parsed = null;
    try {
      parsed = JSON.parse(responseText || "{}");
    } catch {
      parsed = null;
    }
    const parsedMessage = parsed && typeof parsed.message === "string" ? parsed.message : "";
    const errorCode = parsed && typeof parsed.error_code === "string" ? parsed.error_code : "";

    if (status === 401) {
      return {
        status: "retry_required",
        error_category: "auth_error",
        isPermanent: true,
        isAuthError: true,
        message: "Invalid or missing upload token. Re-enter your token above.",
      };
    }

    if (status === 403) {
      return {
        status: "retry_required",
        error_category: "transport_error",
        isPermanent: true,
        isAuthError: false,
        message: "HTTPS is required to sync uploads over the local network.",
      };
    }

    if (status === 409) {
      if (
        errorCode === "DAY_OCCUPIED" ||
        parsedMessage.toLowerCase().includes("already exists")
      ) {
        return {
          status: "day_conflict",
          error_category: "day_conflict",
          isPermanent: true,
          isAuthError: false,
          message: Number.isInteger(journalDay)
            ? `Journal Day ${journalDay} already exists in the archive. Choose an available day below to resolve this conflict.`
            : "Assigned Journal Day already exists in the archive. Choose an available day below to resolve this conflict.",
        };
      }
      return {
        status: "retry_required",
        error_category: "duplicate_content",
        isPermanent: true,
        isAuthError: false,
        message: "Duplicate video content: this recording has already been uploaded to your archive.",
      };
    }

    if (status === 400 || status === 413 || status === 415) {
      return {
        status: "retry_required",
        error_category: "validation_error",
        isPermanent: true,
        isAuthError: false,
        message: parsedMessage
          ? `File validation failed: ${parsedMessage}`
          : "File validation failed. This recording cannot be archived.",
      };
    }

    if (status >= 500) {
      return {
        status: "retry_required",
        error_category: "server_error",
        isPermanent: false,
        isAuthError: false,
        message: "Server error during sync — video preserved safely in queue.",
      };
    }

    return {
      status: "retry_required",
      error_category: "http_error",
      isPermanent: true,
      isAuthError: false,
      message: parsedMessage || `Upload failed (HTTP ${status}).`,
    };
  }

  async function openDayReassignPanel(queueId) {
    if (isSyncing) {
      return;
    }
    if (isBackendReachable !== true) {
      showQueueFeedback("Laptop must be reachable to fetch currently available Journal Days.");
      return;
    }
    const token = getStoredToken();
    if (!token) {
      showQueueFeedback("Verify your upload token above before loading available Journal Days.");
      return;
    }

    showQueueFeedback("");
    confirmRemoveId = null;
    reassigningItemState = {
      queueId,
      availableDays: [],
      nextDay: null,
      loading: true,
      error: null,
    };
    await renderQueue();

    try {
      const response = await fetch("/api/archive/next", {
        method: "GET",
        headers: {
          Accept: "application/json",
          Authorization: `Bearer ${token}`,
        },
        cache: "no-store",
      });

      if (response.status === 401) {
        setStoredToken("");
        authState = "locked";
        authFailureKind = "rejected";
        applyAuthAndConnectivityUI(null, false);
        reassigningItemState = {
          queueId,
          availableDays: [],
          nextDay: null,
          loading: false,
          error: "Invalid upload token. Re-enter your token above.",
        };
        await renderQueue();
        return;
      }

      if (response.status === 403) {
        authFailureKind = "transport_error";
        authState = getStoredToken() ? "verification_pending" : "locked";
        applyAuthAndConnectivityUI(null, false);
        reassigningItemState = {
          queueId,
          availableDays: [],
          nextDay: null,
          loading: false,
          error: "HTTPS is required to fetch available Journal Days.",
        };
        await renderQueue();
        return;
      }

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const payload = await response.json();
      const availableDays = Array.isArray(payload.available_days)
        ? payload.available_days.filter((d) => Number.isInteger(d))
        : [];
      reassigningItemState = {
        queueId,
        availableDays,
        nextDay: typeof payload.next_day === "number" ? payload.next_day : null,
        loading: false,
        error:
          availableDays.length === 0
            ? "No available days (Day 1–Day 100) remain in the archive."
            : null,
      };
      await renderQueue();
    } catch {
      reassigningItemState = {
        queueId,
        availableDays: [],
        nextDay: null,
        loading: false,
        error: "Unable to fetch available Journal Days from the laptop.",
      };
      await renderQueue();
    }
  }

  function showQueueFeedback(message) {
    if (!message) {
      queueSyncFeedback.textContent = "";
      queueSyncFeedback.hidden = true;
      return;
    }
    queueSyncFeedback.textContent = message;
    queueSyncFeedback.hidden = false;
  }

  function updateQueueItemProgressDom(queueId, percent) {
    const itemEl = queueList.querySelector(`[data-queue-id="${queueId}"]`);
    if (!itemEl) {
      return;
    }
    const fillEl = itemEl.querySelector(".progress-fill");
    const pctEl = itemEl.querySelector(".queue-progress-percent");
    if (fillEl) {
      fillEl.style.width = `${percent}%`;
    }
    if (pctEl) {
      pctEl.textContent = `${percent}%`;
    }
  }

  async function renderQueue() {
    if (!window.JournalSyncDB) {
      return;
    }
    try {
      const [items, metadata] = await Promise.all([
        window.JournalSyncDB.getAllQueuedVideos(),
        window.JournalSyncDB.getQueueMetadata(),
      ]);

      const pendingItems = items.filter((item) => item.status !== "synced");
      const syncedItems = items.filter((item) => item.status === "synced");
      pendingQueueCount = pendingItems.length;

      const totalStoredBytes = pendingItems.reduce(
        (acc, item) => acc + (Number(item.file_size_bytes) || 0),
        0
      );

      navQueueBtn.textContent =
        pendingQueueCount > 0 ? `Queue (${pendingQueueCount})` : "Queue";

      if (pendingQueueCount > 0) {
        uploadQueueReminder.hidden = false;
        uploadQueueReminderText.textContent = `${pendingQueueCount} video(s) waiting in local queue (${formatBytes(totalStoredBytes)}).`;
      } else {
        uploadQueueReminder.hidden = true;
      }

      queuePendingCount.textContent = String(pendingQueueCount);
      queueStorageUsed.textContent = formatBytes(totalStoredBytes);
      queueLastSync.textContent = metadata.last_successful_sync
        ? formatUtcTimestamp(metadata.last_successful_sync, false)
        : "Never";

      clearCompletedBtn.disabled = syncedItems.length === 0 || isSyncing;
      queueEmptyNote.hidden = items.length > 0;

      queueList.innerHTML = "";
      items.forEach((item) => {
        const card = document.createElement("div");
        card.className = "queue-item";
        card.dataset.queueId = item.queue_id;

        const header = document.createElement("div");
        header.className = "queue-item-header";

        const title = document.createElement("p");
        title.className = "queue-item-title";
        title.textContent = item.original_filename;

        const pill = document.createElement("span");
        pill.className = `status-pill ${queueStatusPillClass(item.status)}`;
        pill.textContent = formatQueueStatusLabel(item.status);

        header.appendChild(title);
        header.appendChild(pill);
        card.appendChild(header);

        const meta = document.createElement("div");
        meta.className = "queue-item-meta";
        let dayMetaText;
        if (item.journal_day === null || item.journal_day === undefined) {
          dayMetaText = "Day: Auto-assign on sync (Unverified)";
        } else if (item.day_verified === false && item.status !== "synced") {
          dayMetaText = `Day ${item.journal_day} (Unverified)`;
        } else {
          dayMetaText = `Day ${item.journal_day}`;
        }
        const metaParts = [
          dayMetaText,
          `Recording date: ${formatIsoDate(item.recording_date)}`,
          `Size: ${formatBytes(Number(item.file_size_bytes) || 0)}`,
        ];
        if (item.retry_count > 0) {
          metaParts.push(`Retries: ${item.retry_count}`);
        }
        if (item.server_upload_id) {
          metaParts.push(`Saved as: ${item.server_upload_id}`);
        }
        metaParts.forEach((text) => {
          const span = document.createElement("span");
          span.textContent = text;
          meta.appendChild(span);
        });
        card.appendChild(meta);

        if (item.last_error) {
          const errLine = document.createElement("p");
          errLine.className = "queue-item-error";
          errLine.textContent = item.last_error;
          card.appendChild(errLine);
        }

        if (item.status === "uploading") {
          const pct = queueProgressMap[item.queue_id] ?? 0;
          const progWrap = document.createElement("div");
          progWrap.className = "progress-section";

          const progHead = document.createElement("div");
          progHead.className = "progress-header";
          const lbl = document.createElement("span");
          lbl.className = "progress-label";
          lbl.textContent = "Syncing to laptop...";
          const pctSpan = document.createElement("span");
          pctSpan.className = "progress-percent queue-progress-percent";
          pctSpan.textContent = `${pct}%`;
          progHead.appendChild(lbl);
          progHead.appendChild(pctSpan);

          const track = document.createElement("div");
          track.className = "progress-track";
          const fill = document.createElement("div");
          fill.className = "progress-fill";
          fill.style.width = `${pct}%`;
          track.appendChild(fill);

          progWrap.appendChild(progHead);
          progWrap.appendChild(track);
          card.appendChild(progWrap);
        }

        if (item.status !== "uploading") {
          const actions = document.createElement("div");
          actions.className = "queue-item-actions";

          if (item.status === "day_conflict") {
            const changeDayBtn = document.createElement("button");
            changeDayBtn.type = "button";
            changeDayBtn.className = "btn-primary btn-compact queue-change-day-btn";
            changeDayBtn.textContent = "Change Day";
            changeDayBtn.disabled =
              isSyncing || isBackendReachable !== true || authState !== "authenticated";
            changeDayBtn.addEventListener("click", () => {
              openDayReassignPanel(item.queue_id);
            });
            actions.appendChild(changeDayBtn);
          } else if (item.status !== "synced") {
            const retryBtn = document.createElement("button");
            retryBtn.type = "button";
            retryBtn.className =
              item.status === "ready_to_retry"
                ? "btn-primary btn-compact queue-retry-btn"
                : "btn-secondary btn-compact queue-retry-btn";
            retryBtn.textContent = "Retry";
            retryBtn.disabled =
              isSyncing || isBackendReachable !== true || authState !== "authenticated";
            retryBtn.addEventListener("click", () => {
              syncSingleQueueItem(item.queue_id);
            });
            actions.appendChild(retryBtn);

            if (item.status === "ready_to_retry" || item.status === "retry_required") {
              const changeDayBtn = document.createElement("button");
              changeDayBtn.type = "button";
              changeDayBtn.className = "btn-secondary btn-compact queue-change-day-btn";
              changeDayBtn.textContent = "Change Day";
              changeDayBtn.disabled =
                isSyncing || isBackendReachable !== true || authState !== "authenticated";
              changeDayBtn.addEventListener("click", () => {
                openDayReassignPanel(item.queue_id);
              });
              actions.appendChild(changeDayBtn);
            }
          }

          if (reassigningItemState && reassigningItemState.queueId === item.queue_id) {
            const conflictBox = document.createElement("div");
            conflictBox.className = "queue-conflict-box";

            const heading = document.createElement("p");
            heading.className = "queue-conflict-heading";
            heading.textContent = Number.isInteger(item.journal_day)
              ? `Current assigned day: Day ${item.journal_day}`
              : "Current assigned day: Unverified (Auto-assign)";
            conflictBox.appendChild(heading);

            if (reassigningItemState.loading) {
              const loadingMsg = document.createElement("span");
              loadingMsg.textContent = "Fetching available Journal Days...";
              conflictBox.appendChild(loadingMsg);
            } else if (reassigningItemState.error) {
              const errMsg = document.createElement("span");
              errMsg.textContent = reassigningItemState.error;
              conflictBox.appendChild(errMsg);

              const cancelBtn = document.createElement("button");
              cancelBtn.type = "button";
              cancelBtn.className = "btn-secondary btn-compact";
              cancelBtn.textContent = "Close";
              cancelBtn.addEventListener("click", () => {
                reassigningItemState = null;
                renderQueue();
              });
              conflictBox.appendChild(cancelBtn);
            } else {
              const pickerRow = document.createElement("div");
              pickerRow.className = "queue-day-picker-row";

              const dayPicker = document.createElement("select");
              dayPicker.className = "day-select queue-reassign-select";
              dayPicker.setAttribute(
                "aria-label",
                `Select available day for ${item.original_filename}`
              );

              reassigningItemState.availableDays.forEach((dayNum) => {
                const opt = document.createElement("option");
                opt.value = String(dayNum);
                opt.textContent =
                  dayNum === reassigningItemState.nextDay
                    ? `Day ${dayNum} (Suggested)`
                    : `Day ${dayNum}`;
                dayPicker.appendChild(opt);
              });

              if (
                reassigningItemState.nextDay !== null &&
                reassigningItemState.availableDays.includes(reassigningItemState.nextDay)
              ) {
                dayPicker.value = String(reassigningItemState.nextDay);
              }

              const saveDayBtn = document.createElement("button");
              saveDayBtn.type = "button";
              saveDayBtn.className = "btn-primary btn-compact queue-save-day-btn";
              saveDayBtn.textContent = "Save Day";
              saveDayBtn.addEventListener("click", async () => {
                const chosenDay = Number(dayPicker.value);
                await window.JournalSyncDB.reassignQueuedVideoDay(
                  item.queue_id,
                  chosenDay
                );
                reassigningItemState = null;
                await renderQueue();
              });

              const cancelBtn = document.createElement("button");
              cancelBtn.type = "button";
              cancelBtn.className = "btn-secondary btn-compact";
              cancelBtn.textContent = "Cancel";
              cancelBtn.addEventListener("click", () => {
                reassigningItemState = null;
                renderQueue();
              });

              pickerRow.appendChild(dayPicker);
              pickerRow.appendChild(saveDayBtn);
              pickerRow.appendChild(cancelBtn);
              conflictBox.appendChild(pickerRow);
            }

            card.appendChild(conflictBox);
          }

          if (confirmRemoveId === item.queue_id) {
            const confirmBox = document.createElement("div");
            confirmBox.className = "queue-confirm-box";
            const warnText = document.createElement("span");
            warnText.textContent =
              item.status === "synced"
                ? "Remove this completed queue record?"
                : "Warning: Removing this queued video permanently deletes the local video from this device. Continue?";

            const confirmRow = document.createElement("div");
            confirmRow.className = "queue-item-actions";

            const confirmBtn = document.createElement("button");
            confirmBtn.type = "button";
            confirmBtn.className = "btn-danger btn-compact";
            confirmBtn.textContent = "Confirm Remove";
            confirmBtn.addEventListener("click", async () => {
              confirmRemoveId = null;
              await window.JournalSyncDB.removeQueuedVideo(item.queue_id);
              await renderQueue();
            });

            const abortConfirmBtn = document.createElement("button");
            abortConfirmBtn.type = "button";
            abortConfirmBtn.className = "btn-secondary btn-compact";
            abortConfirmBtn.textContent = "Cancel";
            abortConfirmBtn.addEventListener("click", () => {
              confirmRemoveId = null;
              renderQueue();
            });

            confirmRow.appendChild(confirmBtn);
            confirmRow.appendChild(abortConfirmBtn);
            confirmBox.appendChild(warnText);
            confirmBox.appendChild(confirmRow);
            card.appendChild(confirmBox);
          } else {
            const removeBtn = document.createElement("button");
            removeBtn.type = "button";
            removeBtn.className = "btn-secondary btn-compact btn-danger-outline";
            removeBtn.textContent = "Remove";
            removeBtn.disabled = isSyncing;
            removeBtn.addEventListener("click", () => {
              reassigningItemState = null;
              confirmRemoveId = item.queue_id;
              renderQueue();
            });
            actions.appendChild(removeBtn);
            card.appendChild(actions);
          }
        }

        queueList.appendChild(card);
      });

      syncUploadActionState();
    } catch {
      showQueueFeedback("Unable to read local queue storage.");
    }
  }

  async function queueSelectedVideo() {
    if (!selectedFile || !window.JournalSyncDB || activeXhr !== null) {
      return;
    }

    showUploadError("");
    successPanel.hidden = true;
    queueQueuedPanel.hidden = true;
    queueVideoBtn.disabled = true;

    try {
      const quotaCheck = await window.JournalSyncDB.ensureStorageQuotaForFile(
        selectedFile.size
      );
      if (!quotaCheck.ok) {
        const availText =
          quotaCheck.availableBytes !== null
            ? formatBytes(quotaCheck.availableBytes)
            : "insufficient";
        throw new Error(
          `Not enough browser storage to safely queue this video (${availText} available, need ${formatBytes(selectedFile.size)} plus headroom).`
        );
      }

      const initialStatus =
        isBackendReachable === true ? "pending" : "waiting_for_laptop";
      const isDayVerified = dayAvailabilityState === "verified" && Number.isInteger(selectedDay);
      const record = await window.JournalSyncDB.enqueueVideo({
        file: selectedFile,
        journalDay: selectedDay,
        recordingDate: recordingDateInput.value || null,
        dayVerified: isDayVerified,
        status: initialStatus,
      });

      selectedFile = null;
      fileInput.value = "";
      hasManualOfflineDaySelection = false;
      selectedFilePanel.hidden = true;
      pickerPanel.hidden = true;
      queueQueuedPanel.hidden = false;
      if (record.journal_day === null) {
        queueQueuedText.textContent = `${record.original_filename} (${formatBytes(record.file_size_bytes)}) saved locally (Journal Day unverified — will auto-assign when laptop syncs). You can close the app — it will sync automatically when your laptop is reachable.`;
      } else if (!record.day_verified) {
        queueQueuedText.textContent = `${record.original_filename} (${formatBytes(record.file_size_bytes)}) saved locally for Day ${record.journal_day} (unverified). You can close the app — it will sync automatically when your laptop is reachable.`;
      } else {
        queueQueuedText.textContent = `${record.original_filename} (${formatBytes(record.file_size_bytes)}) saved locally for Day ${record.journal_day}. You can close the app — it will sync automatically when your laptop is reachable.`;
      }
      setProgress(0, "Queued locally (Waiting for laptop).");

      if ("serviceWorker" in navigator && "SyncManager" in window) {
        navigator.serviceWorker.ready
          .then((reg) => reg.sync && reg.sync.register("journal-sync-queue"))
          .catch(() => {});
      }

      if (dayAvailabilityState !== "verified") {
        populateDaySelector(null, true);
      }
      await renderQueue();
      if (isBackendReachable === true && authState === "authenticated") {
        syncQueue();
      }
    } catch (error) {
      showUploadError(error.message || "Unable to store video in local queue.");
      syncUploadActionState();
    }
  }

  async function queryQueueUploadStatus(queueId, token) {
    const response = await fetch(
      `/api/upload/status/${encodeURIComponent(queueId)}`,
      {
        method: "GET",
        headers: {
          Accept: "application/json",
          Authorization: `Bearer ${token}`,
        },
        cache: "no-store",
      }
    );
    return response;
  }

  function uploadQueuedBlobXhr(item, token) {
    return new Promise((resolve) => {
      const formData = new FormData();
      formData.append("video", item.video_blob, item.original_filename);
      if (Number.isInteger(item.journal_day)) {
        formData.append("journal_day", String(item.journal_day));
      }
      formData.append("queue_id", item.queue_id);
      if (item.recording_date) {
        formData.append("recording_date", item.recording_date);
      }

      const xhr = new XMLHttpRequest();
      queueProgressMap[item.queue_id] = 0;

      xhr.upload.addEventListener("progress", (event) => {
        if (!event.lengthComputable || event.total <= 0) {
          return;
        }
        const percent = Math.min(100, Math.round((event.loaded / event.total) * 100));
        queueProgressMap[item.queue_id] = percent;
        updateQueueItemProgressDom(item.queue_id, percent);
      });

      xhr.addEventListener("load", () => {
        resolve({ kind: "http", status: xhr.status, responseText: xhr.responseText });
      });
      xhr.addEventListener("error", () => {
        resolve({ kind: "network_error" });
      });
      xhr.addEventListener("abort", () => {
        resolve({ kind: "aborted" });
      });

      xhr.open("POST", "/api/upload", true);
      xhr.setRequestHeader("Authorization", `Bearer ${token}`);
      xhr.send(formData);
    });
  }

  async function processSingleQueueItem(item, token) {
    await window.JournalSyncDB.updateQueuedVideo(item.queue_id, {
      status: "uploading",
      last_error: null,
    });
    queueProgressMap[item.queue_id] = 0;
    await renderQueue();

    // 1. Reconcile by queue_id first in case a prior attempt committed on the
    //    laptop right before the response was lost.
    let statusResp;
    try {
      statusResp = await queryQueueUploadStatus(item.queue_id, token);
    } catch {
      await window.JournalSyncDB.updateQueuedVideo(item.queue_id, {
        status: "waiting_for_laptop",
        last_error: "Laptop became unreachable before sync check completed.",
      });
      isBackendReachable = false;
      offlineBanner.hidden = false;
      return "stop_offline";
    }

    if (statusResp.status === 401) {
      setStoredToken("");
      authState = "locked";
      authFailureKind = "rejected";
      applyAuthAndConnectivityUI(null, false);
      await window.JournalSyncDB.updateQueuedVideo(item.queue_id, {
        status: "retry_required",
        error_category: "auth_error",
        last_error: "Authentication failed — re-enter your upload token.",
      });
      return "stop_auth";
    }

    if (statusResp.status === 403) {
      authFailureKind = "transport_error";
      authState = getStoredToken() ? "verification_pending" : "locked";
      applyAuthAndConnectivityUI(null, false);
      await window.JournalSyncDB.updateQueuedVideo(item.queue_id, {
        status: "retry_required",
        error_category: "transport_error",
        last_error: "HTTPS is required to sync uploads over the local network.",
      });
      return "stop_auth";
    }

    if (statusResp.ok) {
      const statusData = await statusResp.json();
      if (statusData.status === "committed" && statusData.data) {
        const committedDay = Number.isInteger(statusData.data.day)
          ? statusData.data.day
          : item.journal_day;
        await window.JournalSyncDB.updateQueuedVideo(item.queue_id, {
          status: "synced",
          journal_day: committedDay,
          day_verified: true,
          video_blob: null,
          server_upload_id: statusData.data.filename,
          last_error: null,
        });
        await window.JournalSyncDB.updateQueueMetadata({
          last_successful_sync: new Date().toISOString(),
        });
        delete queueProgressMap[item.queue_id];
        return "synced";
      }
    }

    if (!(item.video_blob instanceof Blob)) {
      await window.JournalSyncDB.updateQueuedVideo(item.queue_id, {
        status: "retry_required",
        last_error: "Local video data is missing; please remove and re-select.",
      });
      return "item_failed";
    }

    // 2. Upload via XHR with queue_id for idempotent server persistence.
    const result = await uploadQueuedBlobXhr(item, token);

    if (result.kind === "network_error" || result.kind === "aborted") {
      await window.JournalSyncDB.updateQueuedVideo(item.queue_id, {
        status: "waiting_for_laptop",
        retry_count: (item.retry_count || 0) + 1,
        last_error: "Connection interrupted — waiting for laptop.",
      });
      delete queueProgressMap[item.queue_id];
      return "stop_offline";
    }

    if (result.status >= 200 && result.status < 300) {
      let resolvedDay = item.journal_day;
      let savedFilename = Number.isInteger(resolvedDay) ? `Day${resolvedDay}.mp4` : "Synced";
      try {
        const parsed = JSON.parse(result.responseText || "{}");
        if (parsed && parsed.data) {
          if (Number.isInteger(parsed.data.day)) {
            resolvedDay = parsed.data.day;
          }
          if (parsed.data.filename) {
            savedFilename = parsed.data.filename;
          }
        }
      } catch {
        // Ignore parse issues on 2xx fallback.
      }
      await window.JournalSyncDB.updateQueuedVideo(item.queue_id, {
        status: "synced",
        journal_day: resolvedDay,
        day_verified: true,
        video_blob: null,
        server_upload_id: savedFilename,
        last_error: null,
      });
      await window.JournalSyncDB.updateQueueMetadata({
        last_successful_sync: new Date().toISOString(),
      });
      delete queueProgressMap[item.queue_id];
      return "synced";
    }

    const failure = classifyQueueHttpFailure(
      result.status,
      result.responseText,
      item.journal_day
    );
    if (failure.isAuthError) {
      setStoredToken("");
      authState = "locked";
      authFailureKind = "rejected";
      applyAuthAndConnectivityUI(null, false);
    } else if (failure.error_category === "transport_error") {
      authFailureKind = "transport_error";
      authState = getStoredToken() ? "verification_pending" : "locked";
      applyAuthAndConnectivityUI(null, false);
    }

    const nextRetryCount = failure.isPermanent
      ? item.retry_count || 0
      : (item.retry_count || 0) + 1;

    await window.JournalSyncDB.updateQueuedVideo(item.queue_id, {
      status: failure.status,
      error_category: failure.error_category,
      retry_count: nextRetryCount,
      last_error: failure.message,
    });
    delete queueProgressMap[item.queue_id];
    return failure.isAuthError || failure.error_category === "transport_error"
      ? "stop_auth"
      : "item_failed";
  }

  async function syncQueue(targetQueueId = null, manualTrigger = false) {
    if (isSyncing || activeXhr !== null || !window.JournalSyncDB) {
      return;
    }
    if (isBackendReachable !== true || !isSecureTransportAllowed()) {
      return;
    }
    const token = getStoredToken();
    if (!token) {
      showQueueFeedback("Verify your upload token to sync queued videos.");
      return;
    }
    if (authState !== "authenticated") {
      const ok = await verifyTokenWithBackend(token, !hasManualOfflineDaySelection);
      if (!ok) {
        return;
      }
    }

    isSyncing = true;
    showQueueFeedback("");
    syncUploadActionState();

    let syncedAny = false;
    try {
      const allItems = await window.JournalSyncDB.getAllQueuedVideos();
      const candidates = allItems.filter((item) => {
        if (targetQueueId && item.queue_id !== targetQueueId) {
          return false;
        }
        if (targetQueueId) {
          return item.status !== "synced";
        }
        // Never auto-retry permanent conflicts (day_conflict, duplicate_content,
        // validation_error, auth_error) or user-reassigned items awaiting explicit Retry.
        if (
          item.status === "pending" ||
          item.status === "waiting_for_laptop" ||
          item.status === "uploading"
        ) {
          return true;
        }
        return (
          item.status === "retry_required" &&
          item.error_category === "server_error"
        );
      });

      if (candidates.length === 0) {
        if (
          manualTrigger &&
          !targetQueueId &&
          allItems.some(
            (item) =>
              item.status === "day_conflict" ||
              item.status === "ready_to_retry" ||
              (item.status === "retry_required" &&
                (item.error_category === "duplicate_content" ||
                  item.error_category === "validation_error" ||
                  item.error_category === "auth_error"))
          )
        ) {
          showQueueFeedback("Use Change Day or Retry on individual items below.");
        }
        return;
      }

      await window.JournalSyncDB.updateQueueMetadata({
        last_sync_attempt: new Date().toISOString(),
      });

      for (const item of candidates) {
        const outcome = await processSingleQueueItem(item, token);
        if (outcome === "synced") {
          syncedAny = true;
        } else if (outcome === "stop_offline" || outcome === "stop_auth") {
          break;
        }
      }

      if (syncedAny) {
        await verifyTokenWithBackend(token, false);
        await loadHistory();
      }
    } finally {
      isSyncing = false;
      await renderQueue();
      syncUploadActionState();
    }
  }

  async function syncSingleQueueItem(queueId) {
    return syncQueue(queueId);
  }

  function switchView(viewName) {
    activeView = viewName;
    const isUpload = viewName === "upload";
    const isQueue = viewName === "queue";
    const isHistory = viewName === "history";

    navUploadBtn.classList.toggle("is-active", isUpload);
    navUploadBtn.setAttribute("aria-selected", String(isUpload));
    navQueueBtn.classList.toggle("is-active", isQueue);
    navQueueBtn.setAttribute("aria-selected", String(isQueue));
    navHistoryBtn.classList.toggle("is-active", isHistory);
    navHistoryBtn.setAttribute("aria-selected", String(isHistory));

    uploadView.hidden = !isUpload;
    queueView.hidden = !isQueue;
    historyView.hidden = !isHistory;

    if (isQueue) {
      renderQueue();
    } else if (isHistory) {
      if (authState !== "authenticated") {
        updateHistoryLockedCopy();
        renderHistoryState("locked");
      } else {
        loadHistory();
      }
    }
  }

  function registerServiceWorker() {
    if ("serviceWorker" in navigator) {
      window.addEventListener("load", () => {
        navigator.serviceWorker.register("/sw.js").catch((err) => {
          console.warn("Service worker registration skipped:", err);
        });
      });

      navigator.serviceWorker.addEventListener("message", (event) => {
        if (event.data && event.data.type === "JOURNAL_SYNC_BACKGROUND_SYNC") {
          checkServerHealth();
        }
      });
    }
  }

  function startConnectivityMonitor() {
    if (healthPollTimer !== null) {
      clearInterval(healthPollTimer);
    }
    healthPollTimer = setInterval(() => {
      if (!document.hidden && activeXhr === null) {
        checkServerHealth();
      }
    }, CONNECTIVITY_POLL_MS);

    window.addEventListener("online", () => {
      checkServerHealth();
    });
    window.addEventListener("offline", () => {
      isBackendReachable = false;
      offlineBanner.hidden = false;
      setStatusState(
        "status-offline",
        "Waiting for laptop (Offline)",
        "Offline mode — local queue remains available"
      );
      authFailureKind = null;
      authState = getStoredToken() ? "verification_pending" : "locked";
      applyAuthAndConnectivityUI(null, false);
    });
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) {
        checkServerHealth();
      }
    });
  }

  refreshBtn.addEventListener("click", checkServerHealth);

  authForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const candidate = tokenInput.value.trim();
    if (!candidate) {
      showAuthFeedback("Enter your upload token.");
      return;
    }
    verifyTokenWithBackend(candidate).then((ok) => {
      if (ok) {
        syncQueue();
      }
    });
  });

  clearTokenBtn.addEventListener("click", () => {
    if (activeXhr !== null) {
      return;
    }
    setStoredToken("");
    tokenInput.value = "";
    authFailureKind = null;
    authState = "locked";
    showAuthFeedback("");
    applyAuthAndConnectivityUI(null, false);
    if (selectedFile) {
      setProgress(0, "Selected — verify your upload token above to upload.");
    }
  });

  selectVideoBtn.addEventListener("click", () => {
    if (activeXhr !== null) {
      return;
    }
    queueQueuedPanel.hidden = true;
    fileInput.value = "";
    fileInput.click();
  });

  fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    handleFileSelection(file || null);
  });

  clearSelectionBtn.addEventListener("click", () => {
    if (activeXhr !== null) {
      return;
    }
    showUploadError("");
    clearSelectedFile(true);
  });

  uploadVideoBtn.addEventListener("click", startUpload);
  queueVideoBtn.addEventListener("click", queueSelectedVideo);

  cancelUploadBtn.addEventListener("click", () => {
    if (activeXhr !== null) {
      activeXhr.abort();
    }
  });

  uploadAnotherBtn.addEventListener("click", () => {
    showUploadError("");
    successPanel.hidden = true;
    recordingDateInput.value = getLocalTodayIso();
    clearSelectedFile(true);
  });

  openQueueFromNoticeBtn.addEventListener("click", () => switchView("queue"));
  reminderOpenQueueBtn.addEventListener("click", () => switchView("queue"));
  queueAnotherBtn.addEventListener("click", () => {
    showUploadError("");
    queueQueuedPanel.hidden = true;
    clearSelectedFile(true);
  });

  syncQueueBtn.addEventListener("click", () => syncQueue(null, true));
  clearCompletedBtn.addEventListener("click", async () => {
    if (!window.JournalSyncDB || isSyncing) {
      return;
    }
    await window.JournalSyncDB.clearSyncedVideos();
    await renderQueue();
  });

  clearRecordingDateBtn.addEventListener("click", () => {
    if (activeXhr !== null) {
      return;
    }
    recordingDateInput.value = "";
  });

  navUploadBtn.addEventListener("click", () => switchView("upload"));
  navQueueBtn.addEventListener("click", () => switchView("queue"));
  navHistoryBtn.addEventListener("click", () => switchView("history"));
  refreshHistoryBtn.addEventListener("click", loadHistory);
  historyRetryBtn.addEventListener("click", loadHistory);
  saveEntryTypeBtn.addEventListener("click", saveDetailEntryType);

  daySelect.addEventListener("change", () => {
    if (daySelect.value === "") {
      selectedDay = null;
      hasManualOfflineDaySelection = false;
      updateDaySummary();
      syncUploadActionState();
      return;
    }
    const chosen = Number(daySelect.value);
    if (Number.isInteger(chosen) && chosen >= MIN_JOURNAL_DAY && chosen <= MAX_JOURNAL_DAY) {
      selectedDay = chosen;
      if (dayAvailabilityState !== "verified") {
        hasManualOfflineDaySelection = true;
      }
      updateDaySummary();
      syncUploadActionState();
    }
  });

  recordingDateInput.value = getLocalTodayIso();
  authState = getStoredToken() ? "verification_pending" : "locked";
  applyAuthAndConnectivityUI(null, false);
  renderQueue();
  checkServerHealth();
  startConnectivityMonitor();
  registerServiceWorker();
})();
