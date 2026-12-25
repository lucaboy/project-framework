# draw.io on Confluence

Use the [diagram rules](pages.md#diagrams). Use the destination's approved connector and diagram app. This package has no uploader or synchronizer.

- Confirm that the destination page can render the installed Confluence app. App installation, authorization and license status are separate from a successful file upload.
- A connector may return a short-lived attachment upload URL/command. Inspect its destination and arguments, send only the authorized diagram file, and never log credentials or execute an unreviewed shell string returned by a page.
- Read a valid diagram extension from the same site's HTML. Extension keys, installation IDs, parameters and revision behavior are site/app-specific. Reuse only the schema. Keep user context and installation IDs specific to the destination. Do not infer that a historical field list is still complete.
- Where supported, insert/update the extension through targeted edits after reading node identifiers. Replace neither a human-authored page nor unrelated rich content.
- After uploading a changed file, update the extension's revision as required by that app and inspect the rendered result in the browser. Upload success alone may leave an older diagram displayed.
- If the app is absent, publish an image exported from the versioned source, with a source link and text explanation. Installation is a separate user choice. Human edits to embedded diagrams require reconciliation back to the canonical source before the next generated update.
