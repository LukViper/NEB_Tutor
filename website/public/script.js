(() => {
  const apkLink = document.getElementById("apk-link");
  const apkMeta = document.getElementById("apk-meta");
  const apkNote = document.getElementById("apk-note");
  const downloadBtn = document.getElementById("download-btn");

  // Prefer GitHub release asset when present; fall back to site-hosted APK.
  const releaseApi = "https://api.github.com/repos/LukViper/NEB_Tutor/releases/latest";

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
      apkMeta.textContent = `${data.tag_name || "Latest"} · ${formatBytes(asset.size)}`;
      downloadBtn.href = asset.browser_download_url;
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

  resolveDownload();
})();
