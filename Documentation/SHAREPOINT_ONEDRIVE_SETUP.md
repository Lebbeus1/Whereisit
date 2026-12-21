# Search a SharePoint folder with Whereisit

Whereisit can index folders that OneDrive makes visible in Windows File Explorer.
If you can already browse the folder there, go straight to **Add the folder to Whereisit**.

## Make the folder visible in File Explorer

1. Open OneDrive on Windows and sign in with an account that has access to the library.
2. In a browser, open the SharePoint document library and select the folder you want to search.
3. If available, choose **Add shortcut to OneDrive**. Alternatively, use **Sync**
   for a library that supports it. Use one method for the same folder.
4. Press **Windows + E** and look for the folder under the corresponding account.
   Wait until you can browse the filenames in File Explorer.

Available options depend on the account, folder permissions and sync configuration.
See [Microsoft’s guide to SharePoint files in File Explorer](https://support.microsoft.com/en-us/onedrive/sync/documents-and-library/view-sharepoint-files-in-file-explorer)
for more information.

## Add the folder to Whereisit

1. Choose **Add folder** and select the folder in File Explorer. Select a subfolder
   if you only want to index part of a library.
2. Click **Update index** or press **F5**. Wait for the scan to finish.
3. Search for a filename you saw in File Explorer. Double-click a result to locate it.

Whereisit stores file and folder metadata locally. OneDrive handles sign-in and
sync. Whereisit does not need your Microsoft password or a SharePoint site URL.
Treat the index as private because names and paths can reveal sensitive information.

## Search and offline access

- A result can remain in the index after the original file moves or access changes.
  Refresh the index after OneDrive finishes syncing.
- Opening an online-only file may download it. For offline use, choose
  **Always keep on this device** in File Explorer while connected and wait for
  OneDrive to finish. See [Files On-Demand](https://learn.microsoft.com/en-us/onedrive/files-on-demand-windows).
- Changing or deleting files in a synced folder can affect other people who share it.
  To stop searching a folder, remove its location in Whereisit settings. Leave the
  files in File Explorer in place.

## Troubleshooting

| Symptom | Check |
|---|---|
| The folder is missing in File Explorer | Check the signed-in account, permissions, and OneDrive sync status. |
| The folder appears in Explorer but search misses a file | Confirm the folder is included in Whereisit and press **F5** after sync finishes. |
| A result will not open | Try the file in File Explorer and check whether it needs a connection or additional permissions. |
| Activity shows a change you did not make | Activity records changes observed during indexing. Use SharePoint version history, where available, to check who edited a file. |

See the [Whereisit user guide](USER_GUIDE.md) for search filters and index settings.
