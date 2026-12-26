# Jarvis

A voice assistant for Windows that does things: it opens apps, uses the screen, researches, writes documents, organizes files, reminds you, and **makes games, websites and apps when you ask**. Talk or type, in English or Arabic. You bring your own AI key; a free one is enough.

## Install

1. **[Download Jarvis.zip](../../releases/latest/download/Jarvis.zip)** (or take it from the [Releases page](../../releases/latest)) and unpack it (right click, **Extract All**) to a short place such as `C:\Jarvis`.
2. Double-click **Install Jarvis.bat**. If Windows shows "Windows protected your PC", that is because the file is not signed: press **More info**, then **Run anyway**. You can read `install.ps1` first; it is short.
3. The setup window opens. Enter your name, add a key, choose how Jarvis listens. Done.

You need Windows 10 or 11 (64-bit, Intel or AMD), 8 GB of memory, about 6 GB of disk space and internet. An NVIDIA graphics card makes speech recognition faster and more accurate, but is not needed. A microphone is not needed either: you can type.

Everything goes into the Jarvis folder. To remove Jarvis, delete the folder and the two shortcuts.

## Update

1. Quit Jarvis: right click the icon next to the clock, **Quit Jarvis**. Closing the window is not enough.
2. Download the new `Jarvis.zip` and unpack it over the old one, so that the files land in the same Jarvis folder. The zip holds a folder called `Jarvis`: if yours is `C:\Jarvis`, unpack to `C:\`. Say yes to **Replace the files**.
3. Start Jarvis as always. If he does not start, run **Install Jarvis.bat** once.

Do not delete the old folder first. Your settings, keys, voice training and data are in it, and the zip does not contain or replace them.

## He does not hear "Hey Jarvis"

1. **Is it the right microphone?** Jarvis uses the default microphone of Windows: Settings, System, Sound, Input. Speak and watch the level move. Restart Jarvis after you change it.
2. **Is it allowed?** Windows Settings, Privacy & security, Microphone: turn on access for desktop apps. In Jarvis, the microphone must not be switched off.
3. **Teach him your voice:** Settings, **Train my wake word** (about 2 minutes). At the end he asks you to say it once more and shows if he heard you.
4. **Does he hear one person but not another?** In Settings, switch off **Only my voice: ignore other people**.
5. **Still nothing, or a strong accent?** In Settings, set **Microphone** to `always`: he then looks for his name in your words. Or choose `push_to_talk` and hold the key while you speak.

## Keys

Jarvis thinks with AI services, using **your** key. Add one in the setup window or later in **Settings**; every key is tested before it is saved.

| Service | Cost | Good to know |
|---|---|---|
| [Google Gemini](https://aistudio.google.com/apikey) | free plan | the best start, can see the screen |
| [Groq](https://console.groq.com/keys) | free plan | very fast |
| [OpenRouter](https://openrouter.ai/keys) | free models | a daily limit |
| [NVIDIA](https://build.nvidia.com), [Z.ai](https://z.ai/manage-apikey/apikey-list), [Cloudflare](https://dash.cloudflare.com), [Cohere](https://dashboard.cohere.com/api-keys) | free plans | more backups |
| [Claude](https://platform.claude.com/keys/api-keys), [OpenAI](https://platform.openai.com/api-keys) | paid by use | used first when you add them |

Free plans have limits per minute and per day, and the services change them. With several keys, Jarvis goes on with the next service when one is used up.

## Try this

- "Hey Jarvis, **make me a space game**" (then: "make the enemies faster", "undo the last change")
- "Build a website for my bakery"
- "What's on my screen?"
- "Research the best laptops under 800 dollars and make a Word document"
- "In the settings, turn on night light and make the text bigger" (he uses the mouse himself, looks if it worked, and goes on with what is missing)
- "Tidy up my Downloads folder" (you see a preview first, and it can be undone)
- "Remind me in 10 minutes to stretch"
- "Let's play chess" (on the live board you can premove, and draw arrows with the right mouse button)
- "Give me the best move every move" while you play a **bot** on chess.com in Brave, Chrome or Edge (never in games against people)
- "Teach me the Caro-Kann", "test me on the London System", "how do I play against the Danish Gambit"
- "Open my Videos folder", "what fills my C drive?"

To stop him: say **stop**, press **Esc twice**, or press the red STOP button.

### Games with Unity

Say "make me a small racing game **with Unity**". Jarvis writes the game in C#, builds it with the Unity editor on your PC (no window opens), plays it himself, repairs it and starts it. You get the finished `Build\Game.exe` and a normal Unity project that you can open in Unity Hub. You need Unity 6 with *Windows Build Support*, installed with Unity Hub, and a free Unity licence. These are small games made from simple shapes. Without Unity he tells you so and offers a web game.

### Chess lessons

Ask for **any opening or gambit by name** (about 3,700 are known), or press **Learn** on the chess board. You play every move yourself: Jarvis shows it with an arrow, says why, answers for the other side, and explains a wrong move and takes it back. There are three levels, other lines, traps, common mistakes and the plan of both sides. **Test me** gives no help, **Show me** plays the line for you, **Play on** makes a real game of it. **Explain** describes any position: who is better, the threat, the best moves and why.

32 popular openings are ready-made. Any other one is worked out on your PC: the first line in some seconds, the rest in one or two minutes. Lines and reasons come from the opening book and Stockfish, not from an AI's memory. They are sound, but a chess book by a master explains more.

On the board: **premove** by moving while Jarvis thinks (several in a row are fine, a right click cancels them). **Right mouse button**: drag for an arrow, click for a circle; Shift, Ctrl and Alt change the colour, a left click clears them.

### Big requests, follow-ups and mistakes

- **Specialists.** For a request with several larger parts ("find the price and battery life of these two phones, then make a Word document that compares them") Jarvis can split the work between a researcher, analyst, file helper, writer, secretary and screen operator. Lookups run at the same time. Each report is compared with what the tools really did, and he tells you which part failed. Specialists ask for permission exactly as Jarvis does.
- **Follow-ups.** After a stopped, refused or failed request, "yes, delete it" or "try again" means that request. Risky steps still ask first.
- **"Did you finish?"** He answers from what is really running, and never starts the job a second time or makes up a time.
- **Learning from mistakes.** When one way failed and another worked, or you correct him, he keeps a short note on your PC and uses it for similar requests. Ask "what did you learn from your mistakes?", or tell him to forget it. Switch: `memory.learn_from_mistakes` in `config.yaml`.
- **"Done" means checked.** After a job with several parts he compares his answer with what the tools really did, and goes on when a part is missing. When a message was sent but no answer came back, he checks before he sends it again. Switch: `agent.assess`.
- **Guides.** For common jobs (tidy a folder, fill in a form, get a file, write a document, change a setting, fix a problem) he follows a short guide from the `guides` folder. Put your own in `data\guides\<name>\SKILL.md`. Switch: `agent.guides`.
- **"Don't ask me, try until it works"** lets him try three times as long before he stops. It does not switch off the questions before risky actions.

### Several monitors, games with anti-cheat, connected services

- **Monitors.** "How many monitors do I have?", "look at the left screen", "put Discord on my second monitor". Jarvis works on the screen that has the window in front, also with different scaling, and stops when a screen is plugged in or out in the middle of a job.
- **Online games with anti-cheat** (Valorant, League of Legends, Fortnite, CS2 and others). Jarvis opens them, goes through menus, changes ordinary settings and explains what is on the screen. He never presses Start, never plays, aims or moves, gives no advice during a match, and never touches the anti-cheat program: the makers forbid that, and it can cost you your account.
- **MCP servers with a login.** Add the address under `mcp_servers` in `config.yaml` and say "log in to ...". You log in on the page of the service; Jarvis never sees your password and keeps the login encrypted with Windows. Test, permissions, log in and log out are also under **Tools & Plugins**.

### How making things works

Jarvis writes the program with the strongest AI you have a key for, opens it in a hidden browser, plays it or presses its buttons, sends the errors back to be repaired, looks at pictures of it, and opens the result. It takes a few minutes. Everything is saved in `Documents\Jarvis Creations`, with every earlier version. Stronger AI services make better games; with free plans a big wish can come out simpler than you imagined, or fail when the day's limit is used up.

## Privacy and safety

- Your voice is turned into text on your PC. Settings, memories, calendar and money notes stay in the `data` folder on your PC. Nothing is sent to the makers of Jarvis: there is no account, no server and no tracking.
- What you ask, and pictures of the screen when a request needs them, goes to the AI service that answers. Free plans may use it for training: read the terms of the service, and do not say secrets.
- The natural voice sends the sentences Jarvis speaks to Microsoft's speech service. Settings, Voice, `sapi` keeps that on the PC too.
- Keys are stored encrypted with Windows (DPAPI): only your Windows user can read them.
- Jarvis can use your mouse, keyboard and files. Deleting, sending, buying and publishing always ask first. When a page, mail or file contains orders for him, he tells you and asks before every action that follows. AI makes mistakes: read what he asks before you say yes.

## More

- Gmail, Google Drive and YouTube: see [SETUP_GOOGLE.md](SETUP_GOOGLE.md).
- Open the setup window again: `env\Scripts\python.exe jarvis.py --setup`. Check everything: `env\Scripts\python.exe jarvis.py --check`.
- Your own tools: copy `plugins\example_dice`. All settings with explanations: `config.yaml`.
- Jobs on the screen are done by [Freefall](https://github.com/walidboulanouar/freefall), which the installer adds. It needs a Gemini key, because it has to see the screen. Watch it with important things: it can still press a wrong button. Switch it off in the page Tools & Plugins.
- The Minecraft player needs [Node.js](https://nodejs.org).
- If something goes wrong, look in the `logs` folder. It can hold things you said, so read it before you share it.

## Source code

This repository is the complete program; `Jarvis.zip` holds the same files. To run it from a clone, double-click **Install Jarvis.bat** in the cloned folder. Your settings, keys and data are created on your PC and are ignored by git.

## Licence

GPL-3.0, see [LICENSE](LICENSE). It includes three.js (MIT) and the IBM Plex Sans Arabic font (OFL). The installer adds Freefall (MIT). The names of the chess openings are from [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) (CC0). Jarvis downloads Stockfish (GPL-3.0) and the speech models when they are first needed. Parts of the reliability work are adapted from or modelled on [NVIDIA NOCA](https://github.com/NVIDIA/NOCA) (Apache-2.0); what exactly is in [NOTICE](NOTICE). Not connected to Marvel, to NVIDIA, or to any of the AI services.
