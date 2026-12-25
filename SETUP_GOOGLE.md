# Connect Gmail, Google Drive and your YouTube channel (free, one time, about 10 minutes)

Jarvis uses Google's official APIs. Google requires you to create your own free "app" entry so that the
login belongs to you. Nothing here costs money.

1. Open https://console.cloud.google.com/ and sign in with the Google account you want Jarvis to use.
2. Top bar: **Select a project** -> **New project** -> name it `Jarvis` -> **Create**. Make sure it is selected.
3. Left menu **APIs & Services** -> **Library**. Search **Gmail API** -> **Enable**.
   Go back to the Library, search **Google Drive API** -> **Enable**.
   Go back to the Library, search **YouTube Data API v3** -> **Enable** (for uploading to your channel).
4. **APIs & Services** -> **OAuth consent screen** (may be called "Google Auth Platform"):
   - User type: **External** -> Create.
   - App name `Jarvis`, your email as support and developer email -> Save.
   - **Audience / Test users** -> **Add users** -> add your own Gmail address -> Save.
5. **APIs & Services** -> **Credentials** -> **Create credentials** -> **OAuth client ID**:
   - Application type: **Desktop app**, name `Jarvis desktop` -> Create -> **Download JSON**.
6. Rename the downloaded file to `google_credentials.json` (Windows may not let you: then just tell Jarvis
   or put the client_secret_....json file in the jarvis folder and ask to copy it) and move it to:
   the `data` folder inside the Jarvis folder: `data\google_credentials.json`
7. Start Jarvis and say **"connect my Google account"**. Approve, and a browser tab opens.
   Choose your account. Google warns "Google hasn't verified this app": click **Continue**
   (it is your own app). Allow ALL the permissions (tick every box, including YouTube).
   "Error 403: access_denied / has not completed the Google verification process" means your Gmail is not a test
   user yet: step 4, Audience -> Test users -> Add users.

Done. Now say "check my email", "check my drive", "how is my channel doing" or "upload my latest video to YouTube".

Already connected before YouTube was added? Enable **YouTube Data API v3** (step 3) and say
**"connect my Google account"** once more, so Google can ask you to allow YouTube.

## YouTube uploads
- Every upload shows you the file, title, privacy and description and needs **"yes confirm"**.
- Videos go up **private** unless you say public or unlisted. You can also schedule: "make it public on Friday at 6 pm".
- Google rule: a personal API project (like this one) may have its uploads **locked to private** until Google
  audits it. Jarvis reads the real status back after every upload and tells you if that happened. Then make the
  video public in YouTube Studio (one click), or apply for Google's free audit:
  https://support.google.com/youtube/contact/yt_api_form
- Google's free daily limit is enough for a few uploads a day.

## TikTok, Instagram, Facebook, X
These sites do not let a personal app post for you (TikTok: developer app review, and until then private-only;
Instagram/Facebook: Business account + Meta review). Say "post my latest video on TikTok with the caption ...":
Jarvis opens the upload page in your browser, shows the video in Explorer and copies the caption. Drag the video
in, press Ctrl+V in the caption box, press Post.

What Jarvis can do: read and search mail (SAFE), read Drive files (SAFE), see your channel and videos (SAFE),
send mail and upload videos (DANGEROUS: he shows you everything first and needs "yes confirm"). He cannot delete
mail, change Drive files, or delete or edit your YouTube videos.

Your login token is saved encrypted with Windows DPAPI in `data\google_token.bin`; only your Windows user can
decrypt it. To disconnect, delete that file, or remove access at https://myaccount.google.com/permissions.

Note: while the app is in "Testing" mode, Google may ask you to log in again about every 7 days.
