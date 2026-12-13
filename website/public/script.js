(() => {
  const apkLink = document.getElementById("apk-link");
  const apkMeta = document.getElementById("apk-meta");
  const apkNote = document.getElementById("apk-note");
  const downloadBtn = document.getElementById("download-btn");
  const versionLabel = document.getElementById("app-version");

  const releaseApi = "https://api.github.com/repos/LukViper/NEB_Tutor/releases/latest";

  let appVersion = "1.0.4";

  async function loadVersion() {
    try {
      const res = await fetch("/version.json", { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      if (data?.version) {
        appVersion = String(data.version);
        if (versionLabel) {
          versionLabel.textContent = `v${appVersion}`;
        }
        if (apkMeta && !apkMeta.dataset.fromRelease) {
          apkMeta.textContent = `v${appVersion} · Android APK`;
        }
      }
    } catch {
      /* keep default */
    }
  }

  async function resolveDownload() {
    try {
      const res = await fetch(releaseApi, {
        headers: { Accept: "application/vnd.github+json" },
      });
      if (!res.ok) return;
      const data = await res.json();
      const asset = (data.assets || []).find((a) =>
        /\.apk$/i.test(a.name || "")
      );
      if (!asset?.browser_download_url) return;
      apkLink.href = asset.browser_download_url;
      apkLink.removeAttribute("download");
      const tag = data.tag_name || `v${appVersion}`;
      apkMeta.textContent = `${tag} · ${formatBytes(asset.size)}`;
      apkMeta.dataset.fromRelease = "1";
      downloadBtn.href = asset.browser_download_url;
      if (versionLabel && data.tag_name) {
        versionLabel.textContent = data.tag_name;
      }
    } catch {
      if (apkNote) {
        apkNote.hidden = false;
        apkNote.textContent =
          "Using the site download link. If it fails, check the GitHub release page.";
      }
    }
  }

  function formatBytes(n) {
    if (!n) return "~52 MB";
    const mb = n / (1024 * 1024);
    return `${mb.toFixed(mb >= 10 ? 0 : 1)} MB`;
  }

  loadVersion().then(resolveDownload);
})();
