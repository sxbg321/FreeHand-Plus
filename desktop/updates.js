// Release discovery is separate from installation: preview releases need not have a prerelease SemVer suffix.
const semver = require("semver");
const DEFAULT_REPO = "microsoft/FreeHand";
const REPO_PATTERN = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;

function releaseBase(repo = DEFAULT_REPO) {
  const safe = typeof repo === "string" && REPO_PATTERN.test(repo) ? repo : DEFAULT_REPO;
  return {
    releases: `https://github.com/${safe}/releases`,
    api: `https://api.github.com/repos/${safe}/releases`,
  };
}

async function publishedReleases(channel, request = fetch, repo = DEFAULT_REPO) {
  if (!["preview", "stable"].includes(channel)) throw new Error("Invalid update channel");
  const { api } = releaseBase(repo);
  const response = await request(channel === "stable" ? `${api}/latest` : `${api}?per_page=100`, {
    headers: { Accept: "application/vnd.github+json", "User-Agent": "Freehand-desktop" },
    signal: AbortSignal.timeout(20000),
  });
  if (response.status === 404 && channel === "stable") return [];
  if (!response.ok) throw new Error("Release discovery failed");
  const data = await response.json();
  if (channel === "stable") return [data];
  if (!Array.isArray(data)) throw new Error("Invalid release response");
  return data;
}

function latestRelease(releases, current, channel) {
  if (!semver.valid(current) || !["preview", "stable"].includes(channel)) throw new Error("Invalid update settings");
  return releases.filter((release) => {
    const version = typeof release.tag_name === "string" ? release.tag_name.slice(1) : "";
    return !release.draft && release.tag_name === `v${version}` && semver.valid(version) === version
      && (channel === "preview" || (!release.prerelease && !semver.prerelease(version)))
      && semver.gt(version, current);
  }).sort((a, b) => semver.rcompare(a.tag_name.slice(1), b.tag_name.slice(1)))[0] || null;
}

function installerNames(version, platform, arch, packageType) {
  if (platform === "darwin" && arch === "arm64") return [`Freehand-${version}-arm64.dmg`];
  if (platform === "darwin" && arch === "x64") return [`Freehand-${version}.dmg`];
  if (platform === "win32" && arch === "x64") {
    if (packageType === "portable") {
      return [`FreeHand-Plus-${version}-win-x64.zip`, `Freehand-Windows-${version}-x64.zip`,
        `Freehand-${version}-win-x64.zip`, `Freehand-Setup-${version}.exe`];
    }
    return [`Freehand-Setup-${version}.exe`, `Freehand-${version}-x64.exe`];
  }
  if (platform === "linux" && arch === "x64") {
    if (packageType === "deb") return [`freehand-desktop_${version}_amd64.deb`];
    if (packageType === "rpm") return [`freehand-desktop-${version}.x86_64.rpm`];
    return [`Freehand-${version}.AppImage`];
  }
  return [];
}

function installerURL(release, platform, arch, packageType, repo = DEFAULT_REPO) {
  const { releases } = releaseBase(repo);
  const names = installerNames(release.tag_name.slice(1), platform, arch, packageType);
  for (const name of names) {
    const url = `${releases}/download/${release.tag_name}/${encodeURIComponent(name)}`;
    if (release.assets?.some((asset) => asset.name === name && asset.browser_download_url === url)) return url;
  }
  return null;
}

// With autoInstallOnAppQuit=false, downloading the ZIP does not yet ask Squirrel to validate/stage it.
// Wait for the native confirmation before stopping the local service, without enabling install-on-quit.
function prepareMacInstall(nativeUpdater, timeoutMs = 120000) {
  return new Promise((resolve, reject) => {
    const finish = (error) => {
      clearTimeout(timer);
      nativeUpdater.removeListener("update-downloaded", done);
      nativeUpdater.removeListener("error", fail);
      if (error) reject(error); else resolve();
    };
    const done = () => finish(), fail = (error) => finish(error);
    const timer = setTimeout(() => fail(new Error("Native update validation timed out")), timeoutMs);
    nativeUpdater.once("update-downloaded", done);
    nativeUpdater.once("error", fail);
    try { nativeUpdater.checkForUpdates(); } catch (error) { fail(error); }
  });
}

function createUpdates({ currentVersion, channel, platform, arch, packageType, macSigned,
  repo = DEFAULT_REPO, language = "en",
  getUpdater, showDialog, openExternal, callService, saveDrafts, prepareInstall, recoverService,
  releases = (ch) => publishedReleases(ch, fetch, repo) }) {
  let pending = null, ready = null, autoUpdater = null, failed = false, prepared = false;
  const { releases: releasesRoot } = releaseBase(repo);
  const t = (en, zh) => (language === "zh" ? zh : en);

  function updater() {
    if (!autoUpdater) {
      autoUpdater = getUpdater();
      autoUpdater.logger = null;
      autoUpdater.autoDownload = false;
      autoUpdater.autoInstallOnAppQuit = false;
      autoUpdater.allowPrerelease = channel === "preview";
      autoUpdater.channel = "latest";
      // Setting channel enables downgrades in electron-updater, so override it afterwards.
      autoUpdater.allowDowngrade = false;
      autoUpdater.on("error", () => { failed = true; ready = null; });
    }
    return autoUpdater;
  }

  async function manual(release, reason) {
    const url = installerURL(release, platform, arch, packageType, repo);
    const version = release.tag_name.slice(1);
    const answer = await showDialog({ type: "info",
      message: t(`Freehand ${version} is available`, `发现新版本 Freehand ${version}`),
      detail: `${reason}\n${url
        ? t("Download the installer for this computer, then install it manually.",
          "下载适用于本机的安装包或便携包，然后替换或安装即可，原有设置与会话会保留。")
        : t("No matching installer was found. Open the release page to review supported platforms.",
          "未找到匹配的安装包，请打开版本发布页面查看可用包。")}`,
      buttons: [url ? t("Open installer download", "下载新版本") : t("Open release page", "打开发布页面"),
        t("Later", "稍后")], cancelId: 1 });
    if (answer.response !== 0) return { message: t("Update postponed.", "已推迟更新。") };
    await openExternal(url || `${releasesRoot}/tag/${release.tag_name}`);
    return { message: t("Opened the official download. Finish tasks and close Freehand before replacing the app.",
      "已打开官方下载链接。请在当前任务结束后关闭 Freehand 再安装或替换新版本。") };
  }

  async function install() {
    const release = ready;
    const version = ready.tag_name.slice(1);
    let stopped = false;
    const answer = await showDialog({ type: "info",
      message: t(`Freehand ${version} is ready`, `Freehand ${version} 已准备就绪`),
      detail: t("Installation waits until tasks and integrated terminals are finished.",
        "安装会在正在运行的任务和内置终端结束后进行。"),
      buttons: [t("Restart and install", "重启并安装"), t("Later", "稍后")], cancelId: 1 });
    if (answer.response !== 0) {
      return { message: t("Update downloaded. Check for updates again when ready to install.",
        "更新已下载。准备好安装时可再次点击“检查更新”。") };
    }
    try {
      const health = await callService("/api/ping");
      if (health.busy !== false) {
        return { message: t("Finish running tasks and close integrated terminals before installing.",
          "请先等待正在运行的任务结束并关闭内置终端，然后再安装更新。") };
      }
      if (platform === "darwin" && !prepared) {
        await prepareInstall();
        prepared = true;
      }
      if (failed || !ready) throw new Error("Update is no longer ready");
      await saveDrafts();
      await callService("/api/shutdown", {});
      stopped = true;
      updater().quitAndInstall(false, true);
      if (failed) throw new Error("Installer refused the update");
      return { message: t("Restarting to install the update.", "正在重启并安装更新…") };
    } catch {
      if (stopped) {
        try { await recoverService(); } catch { /* the existing Service Health panel offers recovery */ }
      }
      if (!ready) return manual(release,
        t("Update verification or installation failed. No automatic update was installed.",
          "更新校验或安装失败，未执行自动更新。"));
      return { message: t("Installation could not start. Your update is kept; check Service Health and try again.",
        "无法启动安装程序，已保留更新包。请检查服务健康状态后重试。") };
    }
  }

  async function check() {
    if (ready) return install();
    const release = latestRelease(await releases(channel), currentVersion, channel);
    if (!release) {
      return { message: t(`You're up to date on the ${channel} channel.`,
        `当前已是 ${channel} 通道的最新版本（${currentVersion}）。`) };
    }
    const winAuto = platform === "win32" && packageType === "nsis";
    if (platform === "win32" && !winAuto) {
      if (!installerURL(release, platform, arch, packageType)) {
        return { message: t("No matching Windows installer is available. Update local builds from source.",
          "没有找到匹配的 Windows 安装包，请从源码或发布页手动更新。") };
      }
      return manual(release, t("Windows updates require manual installation.",
        "Windows 便携版更新需要手动下载并解压替换。"));
    }
    if ((platform === "darwin" && !macSigned)
      || (platform === "linux" && !["AppImage", "deb"].includes(packageType))
      || !installerNames(release.tag_name.slice(1), platform, arch, packageType).length) {
      return manual(release, platform === "darwin"
        ? t("This Mac build cannot install updates in place: a Developer ID signature is required.",
          "此 Mac 版本未签名，无法原位自动更新。")
        : platform === "win32"
          ? t("Portable Windows builds update by downloading the new archive; your settings and sessions are kept.",
            "Windows 便携版可通过下载新版压缩包进行更新，原有设置和会话会自动保留。")
          : t("This package cannot install updates in place.", "此安装包类型不支持原位自动更新。"));
    }
    try {
      failed = false;
      const engine = updater();
      // Pin the metadata and downloads to the selected release, not GitHub's stable-only /latest redirect.
      engine.setFeedURL({ provider: "generic", url: `${releasesRoot}/download/${release.tag_name}/`,
        channel: "latest", useMultipleRangeRequest: false });
      const found = await engine.checkForUpdates();
      if (!found || found.updateInfo.version !== release.tag_name.slice(1)) throw new Error("Missing update metadata");
      if (platform === "darwin" && found.updateInfo.freehandMacSigned !== true) {
        return manual(release, "This release is not marked Developer ID signed; automatic installation is disabled.");
      }
      const version = release.tag_name.slice(1);
      const expectedList = platform === "darwin"
        ? [`Freehand-${version}${arch === "arm64" ? "-arm64" : ""}-mac.zip`]
        : installerNames(version, platform, arch, packageType);
      // MacUpdater otherwise permits an Intel fallback when a broken feed omits the Apple Silicon ZIP.
      if (!found.updateInfo.files?.some((file) => expectedList.includes(file.url) && typeof file.sha512 === "string")) {
        throw new Error("Missing update for this architecture and package");
      }
      if (found.isUpdateAvailable === false) {
        return manual(release, t("This update cannot be installed automatically on this system.",
          "此更新无法在当前系统上自动安装。"));
      }
      const answer = await showDialog({ type: "info",
        message: t(`Freehand ${found.updateInfo.version} is available`, `发现新版本 Freehand ${found.updateInfo.version}`),
        detail: t("Download the update? You will be asked again before restarting to install.",
          "是否现在下载更新？下载完成后会在重启安装前再次询问。"),
        buttons: [t("Download", "下载"), t("Later", "稍后")], cancelId: 1 });
      if (answer.response !== 0) return { message: t("Update postponed.", "已推迟更新。") };
      await engine.downloadUpdate();
      if (failed) throw new Error("Update download failed");
      ready = release;
      prepared = false;
    } catch {
      return manual(release, t("Automatic update failed. Check your connection or use the official installer.",
        "自动更新失败，请检查网络连接或手动下载安装包。"));
    }
    return install();
  }

  return function checkUpdates() {
    if (!pending) pending = check().catch(() => ({
      message: t("Update check failed. Check your connection and try again; no update was installed.",
        "检查更新失败，请检查网络连接后重试；未安装任何更新。"),
    })).finally(() => { pending = null; });
    return pending;
  };
}

module.exports = { createUpdates, publishedReleases, latestRelease, installerNames, installerURL, prepareMacInstall };
