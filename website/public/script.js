(() => {
  const apkLink = document.getElementById("apk-link");
  const apkMeta = document.getElementById("apk-meta");
  const apkNote = document.getElementById("apk-note");
  const downloadBtn = document.getElementById("download-btn");
  const versionLabel = document.getElementById("app-version");

  let appVersion = "1.0.5";

  function setLocalDownload(version) {
    const file = `NEB_Tutor_${version}.apk`;
    const href = `/downloads/${file}`;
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
      if (!res.ok) return;
      const data = await res.json();
      if (data?.version) {
        appVersion = String(data.version);
      }
    } catch {
      /* keep default */
    }
    setLocalDownload(appVersion);
  }

  loadVersion();
})();
