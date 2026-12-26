---
name: get-file
description: Downloading a file or installing a program.
words: download|install|نزل|حمل(?:ي|لي)?(?!\w)|ثبت
---
- Take it from the maker's own site or the Microsoft Store, not from download portals. Say which site it is.
- In the automation browser: click the download, then browser_downloads until it says complete.
- Never start an installer without his yes.

## Verification
- The file is there with its full size (find_files or browser_downloads says complete). Started is not finished.
- For a program: it opens, or it is in the list of installed apps.
