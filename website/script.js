(() => {
  const apkLink = document.getElementById("apk-link");
  const apkMeta = document.getElementById("apk-meta");
  const downloadBtn = document.getElementById("download-btn");
  const versionLabel = document.getElementById("app-version");

  const fallbackDownload =
    "https://github.com/LukViper/NEB_Tutor/releases/download/v1.0.6/NEB_Tutor_1.0.6.apk";

  let appVersion = "1.0.6";

  function setDownload(version, href) {
    const file = `NEB_Tutor_${version}.apk`;
    if (apkLink) {
      apkLink.href = href;
      apkLink.setAttribute("download", file);
    }
    if (downloadBtn) downloadBtn.href = "#download";
    if (apkMeta) apkMeta.textContent = `v${version} · Android APK`;
    if (versionLabel) versionLabel.textContent = `v${version}`;
  }

  async function loadVersion() {
    try {
      const res = await fetch("/version.json", { cache: "no-store" });
      if (res.ok) {
        const data = await res.json();
        if (data?.version) appVersion = String(data.version);
      }
    } catch {
      /* keep default */
    }

    const releaseUrl = `https://github.com/LukViper/NEB_Tutor/releases/download/v${appVersion}/NEB_Tutor_${appVersion}.apk`;
    setDownload(appVersion, releaseUrl);

    // Prefer the tagged release asset when it exists; otherwise keep the same path.
    try {
      const head = await fetch(releaseUrl, { method: "HEAD" });
      if (!head.ok) setDownload(appVersion, fallbackDownload);
    } catch {
      setDownload(appVersion, fallbackDownload);
    }
  }

  loadVersion();
})();
