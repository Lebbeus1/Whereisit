# SharePoint + OneDrive Setup Guide

A simple, step-by-step guide for linking your SharePoint document libraries to OneDrive so they appear directly inside **Windows File Explorer** — no extra software, no third-party apps.

---

## Table of Contents

1. [What this guide covers](#what-this-guide-covers)
2. [Prerequisites](#prerequisites)
3. [Step 1 — Sign in to OneDrive](#step-1--sign-in-to-onedrive)
4. [Step 2 — Open the SharePoint site](#step-2--open-the-sharepoint-site)
5. [Step 3 — Add the library to OneDrive](#step-3--add-the-library-to-onedrive)
6. [Step 4 — Confirm it appears in File Explorer](#step-4--confirm-it-appears-in-file-explorer)
7. [How the integration works](#how-the-integration-works)
8. [Functionality at a glance](#functionality-at-a-glance)
9. [Why this route is recommended](#why-this-route-is-recommended)
10. [Troubleshooting](#troubleshooting)
11. [FAQ](#faq)

---

## What this guide covers

This guide explains how to:

- Link any SharePoint document library you have access to into your **OneDrive** folder.
- Make the library appear in **Windows File Explorer** alongside your local files.
- Open, edit, and save files as if they were on your local drive — while everything stays in SharePoint.

By the end you will have your team's SharePoint files browsable from Explorer, with no need to install anything beyond what is already on a managed Windows device.

> Once these libraries are visible in File Explorer, the **Whereisit** desktop app can index them alongside your local drives and network shares — see the [user guide](USER_GUIDE.md) for details.

On first use, Whereisit suggests local folders, mapped drives and OneDrive roots.
Review the checked locations and select **Start indexing** only for locations
you are authorised to use. Mapped drives are suggested without being checked.
An initial scan can take substantial time for millions of items; the app shows
progress and elapsed time, and the source list is available before searching.

---

## Prerequisites

Before you start, please check:

- You are using a **Windows 10 or Windows 11** device.
- You are signed into Windows with your **work (Microsoft 365) account**.
- The **OneDrive** app is installed and signed in (it is pre-installed on all managed devices).
- You have at least **read** access to the SharePoint site you want to link.
- You are using **Microsoft Edge** or **Google Chrome** to access SharePoint.

> If any of the above is missing, contact your device administrator before continuing — do **not** install any third-party sync tool.

---

## Step 1 — Sign in to OneDrive

1. Click the **OneDrive cloud icon** in the system tray (bottom-right of the taskbar). If you cannot see it, click the small ▲ "Show hidden icons" arrow.
2. If you see "Sign in", enter your **work email address** and password.
3. Wait until the cloud icon shows a small **blue cloud with a tick** — this means OneDrive is ready.

You should now have a folder called something like `OneDrive - <account>` in File Explorer.

---

## Step 2 — Open the SharePoint site

1. Open your browser and go to the SharePoint site, for example:
   `https://<tenant>.sharepoint.com/sites/<sitename>`
2. From the left-hand navigation, click **Documents** (or the specific document library you want to link).
3. Make sure you can see the file list — if you get an "access denied" message, request access first.

---

## Step 3 — Add the library to OneDrive

You have two options. **Option A is preferred** because it is more flexible.

### Option A — Add shortcut to OneDrive (recommended)

1. In the document library, click the **library name** at the top, or select the top-level folder you want.
2. Click **Add shortcut to OneDrive** in the toolbar (it has a small cloud icon with an arrow).
3. Wait a few seconds — you will see a confirmation banner: *"Shortcut added"*.

That's it. The library will now appear inside your OneDrive folder.

### Option B — Sync (older method)

1. In the document library, click **Sync** in the toolbar.
2. Your browser may ask permission to open OneDrive — click **Allow** / **Open OneDrive**.
3. OneDrive will start syncing the library; a new folder will appear under your account name in File Explorer.

> **Tip:** Use *Add shortcut* whenever possible. It works better with shared libraries, follows the file when it is moved in SharePoint, and makes mobile access easier.

---

## Step 4 — Confirm it appears in File Explorer

1. Open **File Explorer** (Windows key + E).
2. In the left-hand pane, click your **OneDrive - <account>** entry.
3. You should see the SharePoint library listed as a folder, often with a small **link icon** (Option A) or **building icon** (Option B).
4. Double-click to browse — files inside will show one of three status icons:

| Icon | Meaning |
|------|---------|
| ☁ Blue cloud | File is online-only — opens on demand, takes no disk space |
| ✅ Green tick (outline) | File is available locally when you open it, then frees space automatically |
| ✅ Green tick (filled) | File is "Always keep on this device" — available offline |

You can right-click any file or folder to switch between **Free up space** and **Always keep on this device**.

---

## How the integration works

When OneDrive **Files On-Demand is enabled**, a shortcut or synced library can
show online-only items in Explorer:

- Explorer can show names and folder structure without downloading every file's contents.
- An **online-only** file may be downloaded when opened; pinned or previously opened
  files can already have a local copy.
- When you open an online-only file, OneDrive can download and cache it locally.
- When you save, OneDrive synchronises the change back to SharePoint when it can
  connect; conflict handling and retention follow Microsoft 365 policy.
- Other people see your changes the next time they open the file, just like working in SharePoint directly.

The synced folder is a local view of SharePoint, and downloaded files can remain
as local copies. Treat the device cache and the Whereisit metadata index as
sensitive under your device and data-handling policy. See [Microsoft's Files
On-Demand states](https://learn.microsoft.com/en-us/onedrive/files-on-demand-windows).

---

## Functionality at a glance

Once linked, you can:

- **Browse SharePoint in Explorer** — same right-click menu, drag-and-drop, search, and keyboard shortcuts as local files.
- **Open files in any app** — Word, Excel, PowerPoint, PDF readers, AutoCAD, etc., all work without changes.
- **Co-author** — multiple people can edit the same Office file simultaneously; changes merge automatically.
- **Work offline** — pin folders/files with **Always keep on this device**; they will sync when you reconnect.
- **Recover previous versions** — right-click → **Version history** to roll back any file.
- **Restore deleted files** — items go to the SharePoint **Recycle Bin** for up to 93 days (default; your tenant may differ).
- **Share without attachments** — right-click → **Share** to send a SharePoint link, instead of emailing the file.
- **Use it on mobile** — the OneDrive mobile app shows the same shortcut, so the same files are available on your phone.

---

## Why this route is recommended

Use the built-in OneDrive route instead of installing unsupported third-party sync tools. Here is why:

### 1. It uses Microsoft's supported sync client

OneDrive is Microsoft's supported sync client for OneDrive and SharePoint.
Its installation, updates and permitted sync scope should follow your IT policy.

### 2. Authentication uses your work account

- Sign-in goes through your Microsoft 365 identity flow; whether
  MFA is required depends on tenant policy.
- Whereisit does not receive, store or manage OneDrive credentials or tokens.

### 3. Permissions are honoured

SharePoint controls online access to the library. Permission changes, sync and
revocation can take time to reach a device, and files already downloaded may
remain locally available until endpoint policy removes them. Ask IT to handle
urgent revocation and device cleanup; do not treat the Whereisit index as an
access-control mechanism.

### 4. Data handling follows tenant and endpoint policy

- Microsoft 365 transport, storage and audit controls depend on the tenant's
  configuration and licence.
- Downloaded files and the local Whereisit index exist on the device; they are
  subject to its disk encryption, access controls and retention policy.
- Confirm applicable DLP, sensitivity labels, audit coverage and external
  sharing rules with IT before indexing sensitive libraries.
- Whereisit's **Activity → Recent changes** shows differences found by local
  indexing or sync. An Added or Removed row does not mean you personally made
  that change. It cannot identify the SharePoint editor; use the Microsoft 365 version-history or audit tools when attribution is required.

### 5. No untrusted code on your machine

An unsupported sync tool adds a separate code and permission path that your
administrator has not reviewed. Use the client and configuration required for your environment.

### 6. Compliance and recovery

- SharePoint version history and retention remain subject to tenant policy.
- If a device is lost, notify IT so it can apply the endpoint controls actually
  deployed for that device. Do not assume a remote wipe has occurred.

Microsoft [recommends the shortcut route when available](https://support.microsoft.com/en-us/onedrive/sync/documents-and-library/view-sharepoint-files-in-file-explorer).
Confirm the permitted library and device configuration with IT.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| No **Add shortcut to OneDrive** button | You are using an older SharePoint page — use **Sync** instead, or ask IT to enable modern view. |
| **OneDrive icon shows a red X** | Click the icon → read the error. Usually fixed by signing out and back in. |
| Library does not appear in Explorer | Restart OneDrive: right-click tray icon → **Quit OneDrive**, then re-launch from the Start menu. |
| **"You're already syncing this library"** | The library is already linked — check `OneDrive - <account>` for the folder. |
| Files show ☁ but won't open offline | Right-click → **Always keep on this device** while online, then disconnect. |
| Sync is paused | Click the OneDrive icon → **... → Resume syncing**. Sync auto-pauses on metered or battery-saver networks. |
| File conflict (`-Copy`) appears | Two people saved at once — open both, merge changes, delete the copy. |

If a problem persists, contact your device administrator and include a screenshot of the OneDrive **Activity Center** (click the cloud icon).

---

## FAQ

**Q: Will this fill up my hard drive?**
Files On-Demand can keep items online-only, but pinned and opened files occupy
local space. Check OneDrive status icons and your device's storage policy.

**Q: Can I work on a plane / train?**
Yes — pin the folders you'll need with **Always keep on this device** before going offline. Edits sync when you reconnect.

**Q: What happens if I delete a file from the OneDrive folder?**
It is deleted from SharePoint for everyone. Use the SharePoint **Recycle Bin** to restore (default retention is 93 days; your tenant may differ).

**Q: Is this the same as mapping a network drive?**
No. A mapped drive uses a network filesystem connection; OneDrive sync uses a
local folder with cloud synchronisation and optional offline copies. Choose
the method appropriate for that library and use case.

**Q: Can I link multiple SharePoint sites?**
Yes — repeat the steps for each library. They will all appear under your OneDrive folder.

**Q: I already use a third-party tool — what should I do?**
Stop using it, uninstall it, and follow this guide. If you need help migrating, contact your device administrator.

---

*Update the tenant-specific steps and settings for your own environment before distribution.*
