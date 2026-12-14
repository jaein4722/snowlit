# Chrome Web Store submission

Snowlit 0.3.0 ships one extension for GitHub and the Chrome Web Store. Use the same `snowlit-extension.zip`
for both. The unpacked extension is in `extension/`.
The store package should contain only that directory's contents, with `manifest.json` at the ZIP root.
Keep store graphics and review notes outside the upload ZIP. The release workflow packages these files once.

## Listing

- The manifest supplies the name and short description. Korean is the default locale, English is also available.
- Homepage [Snowlit](https://jaein4722.github.io/snowlit/), support [GitHub Issues](https://github.com/jaein4722/snowlit/issues).
- Privacy [English](https://jaein4722.github.io/snowlit/privacy.html) and [Korean](https://jaein4722.github.io/snowlit/ko/privacy.html).
  Verify that both live pages describe the submitted version before submission.
- Upload the 128 px icon, then the popup and server settings screenshots in each language (1280 × 800).
  The optional small tile (440 × 280) and marquee (1400 × 560) are shared between locales.

### Long description

Bring a paper from Chrome into a folder in your own Snowlit library. Open an arXiv page, a DOI link or a
direct PDF, click Snowlit, choose a folder and select Import and open. The reader opens in a new tab.
You can also right-click a link or press Alt+Shift+F on the current page if the shortcut is available.

Start the Snowlit 0.3.0 desktop app or your own Snowlit 0.3.0 server first. The default address is http://localhost:8765.
Remote servers require HTTPS. No AI account is needed for importing papers.

Snowlit reads the selected address when you use the extension. It sends an arXiv address, a DOI or a PDF
to your chosen Snowlit server. For direct PDFs, Chrome may use your existing sign-in on the source site.
Chrome asks for access to individual HTTPS sites as needed. For a redirected link, open the final PDF first.
The extension keeps your access token for the browser session. The web reader may ask you to sign in separately.

## Privacy practices and permissions

Single purpose — Import the paper the user selects in Chrome into their own Snowlit library and open it.

| Manifest field | Justification for review |
| --- | --- |
| activeTab | Read the active tab URL on explicit invocation to display it and identify the selected paper. |
| contextMenus | Add page and link actions to import a paper chosen by the user. |
| storage | Save the server and folder in this profile and keep the extension token in session memory. On upgrade, migrate previous preferences and remove the old synced token. |
| http://localhost/* and http://127.0.0.1/* | Connect to the local Snowlit app on its configured port for health checks, folder lists and imports. |
| Optional https://*/* | The user's server and PDF publishers cannot be known in advance. Request only the exact HTTPS host at server setup or direct PDF import. arXiv and DOI resolution needs no grant to the publisher. |

All executable code ships in the package. Remote responses supply data, never scripts.
Review the dashboard's data categories against the final build. Include the selected URLs (web history),
the user-selected paper and folder information (website content) and the optional access token
(authentication information). No passive browsing history, analytics, ad targeting or sale of data.
The browser may attach the publisher's cookies to its own download request. The extension has no cookies API
permission. The configured Snowlit server receives the selected content and manages the library.
The publisher must review and certify actual use in the dashboard.

## Reviewer instructions

1. Install the desktop app from [Snowlit 0.3.0](https://github.com/jaein4722/snowlit/releases/tag/v0.3.0) and start
   it with the default local server. Leave it running. No developer account, AI key or paid subscription is needed.
2. Open [Attention Is All You Need](https://arxiv.org/abs/1706.03762), open the Snowlit toolbar popup,
   choose a folder or leave it unset, then click Import and open. The paper opens in a Snowlit tab.
3. Repeat on the same paper. The reader should reopen the existing entry. Right-click a link to the paper
   and try the Snowlit menu. Test Alt+Shift+F if that shortcut is assigned in Chrome.
4. Try a public [direct PDF](https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf).
   Decline access and verify that no import occurs. Repeat, grant access and verify the file opens.
   Site access can be revoked in Chrome. No institutional credentials are necessary.
5. In Server settings, save the default address. A non-local HTTP address must be rejected.
   An HTTPS server is optional. Never provide personal tokens or a real library to reviewers.

## Before each upload

- Run `node --test tests/extension.test.mjs` with Node 22.12+ and the backend tests. Follow the reviewer
  instructions in a clean Chrome profile. Check both languages, host approval and refusal, a revoked
  grant, browser restart, an unavailable server and a real signed-in PDF source if available.
- Check the versions against the planned release. Use a higher manifest version for a subsequent store upload.
  Compare every unpacked file in the store draft with the release ZIP. If anything changed, replace the
  draft with the release artifact and repeat the checks before submitting.
- Confirm the live help and privacy links, developer account, visibility, countries and contact details.
  Review the store's current [listing](https://developer.chrome.com/docs/webstore/cws-dashboard-listing),
  [privacy fields](https://developer.chrome.com/docs/webstore/cws-dashboard-privacy) and
  [permissions policy](https://developer.chrome.com/docs/webstore/program-policies/permissions).
  Publishing on GitHub does not update the store listing.
