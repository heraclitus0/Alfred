# Alfred

Alfred is a personal assistant that lives on your laptop. It **watches how you use it, learns your
routines, and helps**: it suggests what you usually open, and opens it for you once you have trusted
it to. It can also ask a language model to reflect on your habits and to draft improvements to itself.

Everything it learns stays on your machine. You stay in control: it starts silent, suggests before
it acts, and can be halted or wiped with one command.

## How it works

```
observe  ->  learn  ->  act
```

1. **Observe** (`alfred/observer`). On Windows, every few seconds it notes the app in focus, its
   window title (emails and long numbers are redacted), how long you have been idle, the Wi-Fi name
   and whether you are plugged in. It never records keystrokes or screen contents. Data goes to a
   local SQLite file. Password managers are never recorded.
2. **Learn** (`alfred/learning`). Plain statistics, no model. An *arrival* is your first use of the
   laptop after a long gap (for example, getting home). What you open in the following minutes, per
   place and time of day, becomes a routine. Recent days count more than old ones. Your home network
   is learned from evenings on at least three different days. Every suggestion comes with its reason.
3. **Act** (`alfred/proactive`, `alfred/autonomy`, `alfred/actions/apps`). The *trust ladder*:
   Alfred first only **suggests**. After you accept the same suggestion several times it offers
   automatic opening, and only opens it by itself if you say `auto <n>`. Any dismissal takes that
   back. It opens only apps it has already seen you use, by their known path, never with arguments.

### Modes

| Command | Internal mode | Behaviour |
|---|---|---|
| (start) | PASSIVE | Observes and learns silently |
| `mode learn` | PASSIVE | Back to silent (old code `999`) |
| `mode suggest` | MONITORING | Suggests, never opens anything by itself (`777`) |
| `mode auto` | ACTIVE | Suggests, and opens apps you granted automatic opening for, not in quiet hours (`888`) |
| `stop` | HALT | Kill switch: stops everything, blocks every action (`666`) |

**Suggestions are adaptive.** In `suggest` and `auto` Alfred does not speak for every routine: a
suggestion is held back if its confidence is below a bar that rises with each dismissal (and falls with
accepts), if `score` shows that habit was usually wrong on your own history, or if it already made
`ALFRED_MAX_SUGGESTIONS_PER_HOUR` (default 3) this hour. `why` lists what was held back and why. This can
only make Alfred quieter or louder; it never grants permission to act. Automatic opening still needs
your explicit `auto <n>`.

The prompt shows the current mode, for example `alfred[suggest]>`.

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # macOS/Linux: cp
python -m alfred            # or: python scripts/run_cli.py
```

The language model defaults to a local [Ollama](https://ollama.com) model. Install Ollama, then
`ollama pull llama3.2:3b` (Llama 3.2 3B Instruct, the default; try `qwen3.5:9b` on 16 GB RAM for better answers). Change `ALFRED_MODEL` in `.env`
to use another. `ALFRED_OLLAMA_URL` can point at another computer on your network. Set
`ALFRED_BACKEND=stub` to try Alfred offline with placeholder answers.

Observation currently supports **Windows only**. Elsewhere Alfred runs but observes nothing.

## Running in the background (Windows)

```
python -m alfred.service run        # no shell: observes, learns, shows toast notifications
python -m alfred.service install    # start automatically at login (a small .cmd in your Startup folder)
python -m alfred.service uninstall  # remove it again
```

It starts in `learn` (silent), or in `suggest` if that was your last choice (remembered across restarts; ACTIVE and HALT never are). Switch modes from the interactive shell (`python -m alfred`).
Suggestions appear as Windows toasts; if a toast cannot be shown they are printed instead.
Only one instance should run at a time.

## Talking to Alfred

Type a normal sentence instead of a command and Alfred answers through the local model:

```
alfred[learn]> how much time did I spend in Excel this week?
alfred[learn]> and yesterday?              <- follow-ups work (short memory, this session only)
alfred[learn]> open chrome for me          <- queued; nothing opens until you type: go 1
```

Anything that is not a command is a conversation (including one-word greetings like `hi`); only a one-word
near-miss of a real command, like `stauts`, gets a "did you mean" hint. `reset` clears the conversation. Chat is read-only: opening an
app, file or folder is only ever *queued* for your `go`. If the model is not running you get a clear
message and every command still works. `stop` halts chat as well.

## Web and media (typed instructions, no model needed)

Plain sentences like these are understood by code, so they work even when Ollama is not running:

```
open youtube
open youtube and play latest top video on doomsday trailer     (opens the top result)
play lofi beats          play some chill music          i feel sad, play some music
play my recently played playlist                                (opens YouTube Music's home page)
open claude and ask what is a transformer                       (opens Claude with the prompt filled in)
ask chatgpt to write a haiku about rain
open gmail | github | maps | netflix | spotify | google
```
More typed instructions (all understood by code, no model):

```
in youtube open the top video on review of the movie doomsday     (YouTube can be anywhere in the sentence)
open the top video in youtube        -> Alfred asks what to look for; your next message is the answer
google python dataclass slots | search wikipedia for alan turing | search github for pynput
navigate to pune airport | show me cafes near koregaon park on maps
open gmail and github | play lofi beats and then open claude      (up to 4 steps, run in order)
again                                                             (repeats the last web action)
```
Small typos in site names are tolerated (`open yotube`, `open gmial`). App names such as `open chrome` are never
mistaken for sites.

Open anything, on the laptop or the web:

```
open netflix                      -> the Netflix app if it is installed (Start menu / taskbar), else netflix.com
open netflix app on laptop taskbar   (forces the installed app)      open colab in browser   (forces the website)
open chrome | open notepad | open github desktop                    (any installed Windows app, even Store apps)
open colab | gmail | github | claude | drive | docs | sheets | calendar | whatsapp | notion | figma | ...
open gmail, github and notion                                        (several at once)
remember my course as https://example.com/c1   then   open my course   (your own shortcuts, https only)
remove shortcut my course          apps   (lists sites, shortcuts, installed apps)
```
Order: your shortcut, an installed app with exactly that name, a known site, a close installed app, an app
Alfred has seen. Only entries from your own Start menu / taskbar are ever launched; your words choose
among them and are never run as a command line. Windows only for installed apps (sites work anywhere).

Moods: happy, sad, chill, calm, focus, study, workout, gym, energetic, party, romantic, sleep, angry,
nostalgic, morning, driving, motivated, lofi, bollywood.

Honest limits: Alfred opens a page and tells you what it opened. It cannot see the page, press play on
"recently played" (it opens YouTube Music, whose home page shows it), or read Claude's/ChatGPT's answer.
Whether Claude/ChatGPT send a pre-filled prompt by themselves or wait for Enter is up to those sites.
Only fixed sites can be opened; your words are always URL-encoded into a search, never followed as a link.
Words from windows or files can never trigger these: only what you type. `stop` blocks them.

Questions about Alfred itself ("what modes are there?", "what have you learnt?") are answered from real
data, not by the model.

## Memory: Alfred answers from records, not guesses

Alfred keeps a local memory (SQLite, on this laptop only):

| What | Kept |
|---|---|
| things you told it (`remember that the demo is on friday`), your messages, what Alfred did | **10 days**, then deleted automatically |
| answers Alfred gave that passed the fact check | 10 days (used only to continue a conversation after a restart) |
| the activity log used to learn your routines | `ALFRED_RETENTION_DAYS` (90), separate, because routines need weeks |

Change the window with `ALFRED_CONTEXT_RETENTION_DAYS`. Commands: `memory`, `memory search <words>`,
`memory forget <text>`, `memory clear`, `remember <note>`.

How it stops the model making things up:

1. **Retrieval (RAG).** Before every answer Alfred ranks your own records (BM25 word matching with a
   preference for recent items, no downloads or embeddings) and shows the model only those: today and
   yesterday's activity digest, recent actions and notes, and whatever matches your question.
2. **Fact check.** Durations and quoted or "called X" names in the answer must appear in the records, tool
   results, or your own words. If not, the model is told what was invented and asked again. If it repeats it,
   Alfred says it will not guess and shows what it really has. Unchecked answers are never stored.
3. **Recall without the model.** `what did I do today / yesterday / this week` is answered straight from the
   activity log, so it works with Ollama off and cannot be invented.

## MCP: let Claude use Alfred's memory

`alfred-mcp` (or `python -m alfred.mcp_server`) is an MCP server over stdio with four tools:
`search_memory`, `recent_context`, `activity_summary`, `remember`. It cannot open apps, files or sites.

```
pip install -e .            # once, in the Alfred folder
claude mcp add alfred -- alfred-mcp                  # Claude Code
```
Claude Desktop (`claude_desktop_config.json`):
```json
{ "mcpServers": { "alfred": { "command": "alfred-mcp" } } }
```
**Privacy:** a connected Claude is a cloud model, so your activity log (apps, projects, documents) is hidden
unless you also set `ALFRED_MCP_SHARE_ACTIVITY=1` in the server's `env`. Notes, your messages and Alfred's
action log are shared by default because you asked Alfred to keep them.

## Drive Netflix, Spotify and Claude (opt-in browser control)

`pip install playwright` once, then in Alfred: `browser on`, `browser login netflix` (a window opens: **you** sign in, I never type
passwords), then `play top 1 movie in india on netflix` or `play dune on netflix`. Alfred opens its **own** Chrome profile (separate
from yours), picks your **left-most profile** (by screen position), finds the title and presses Play.
`browser send claude <prompt>` sends a prompt (it does not read the answer).

Safety: recipes can only go to a page on their site, wait, click, press Enter/arrow keys and read one piece of text. There is no
typing action, so they cannot enter a password or card. Off by default. Selectors are in `alfred/actions/browser/recipes.py`; if
Netflix redesigns, put a fixed recipe in `data/browser_recipes.json` (checked the same way). Netflix may not like automation, so
use it on your own account at your own risk. Not verified against live Netflix by me (tested against a local stand-in site).

## Face to face (the main way to use Alfred)

    pip install opencv-python numpy sounddevice faster-whisper pywinauto
    alfred                      (starts face to face when those are installed; `alfred --text` gives the old prompt)

A camera window opens showing you. Say **"hi Alfred"** and it answers aloud ("Hi, I can see you"), then take commands in
plain speech for 30 seconds without repeating its name: "play top 1 movie on netflix", "open collab", "how was my week".
Say "bye Alfred" to let it sleep (it keeps listening for its name) or "close camera" / press Q to stop.

Privacy, plainly: the camera and microphone are on **only while that window is open**. Pictures live in memory for
a moment and are never saved. Everything you say that is not addressed to Alfred is thrown away unread: not stored,
not logged, not sent anywhere. The mic is muted while Alfred speaks. Speech recognition runs on your laptop (Whisper).
With `vision on` it answers only when it sees *you*; anyone else gets a refusal. Dangerous commands (erase memory,
change modes, desktop allow, shortcuts) still have to be typed, not spoken. It does not read your facial expression.
`companion default text` makes the prompt the default; the typed commands all still work (`companion` starts the camera mode).

Not verified by me: real camera, microphone, Whisper accuracy and speech on your machine (tested with fakes).

## No more 'hi Alfred', no more guessing

- **Just talk.** Once the face check is on, Alfred answers any *request or question* it hears while it sees you (and only you).
  Chat with other people in the room, 'um', and the 'Thank you.' that speech models invent from silence are ignored; anyone else's
  voice gets silence, not an answer. After a request it keeps listening for 30 seconds so you can talk naturally. `companion listen
  wake | always | auto` changes it (auto = just talk when the face check is on, otherwise say 'hi Alfred').
- **Keys in the camera window:** **Q** quit, **S** silence, **T** back to the text prompt (also: say "switch to text mode"),
  **E** set up face recognition right there: downloads the face models, learns your face from the live picture, tests it and
  switches it on. Typed alternative: `vision quickstart`.
- **Memory that does not make things up.** Three layers: (1) word search + *meaning* search over your recent conversation and
  activity (`ollama pull nomic-embed-text` once; stored as numbers in `data/memory_vectors.db`, deleted with the memory after
  10 days; if the model is missing, word search alone is used); (2) facts about Alfred itself, rebuilt from its real state on every
  question ('camera is OFF right now', 'cannot read your expression'); (3) a checker that rejects answers claiming durations,
  names or camera/microphone states that the records do not support, and shows the real records instead.

## Reminders, timers and `doctor`

    remind me in 10 minutes to stretch      set a timer for 5 minutes      remind me at 6:30pm to call mom
    what reminders do i have                clear reminders

Understood by plain code (no model), kept in `data/reminders.json` so a restart does not forget them. When due, Alfred
prints it, shows a Windows notification and says it aloud (in face-to-face mode it waits for its own mic mute, so it never
hears itself). If it was off when something came due, it tells you on the next start.

`doctor` checks the language model (is Ollama running? is `ALFRED_MODEL` really installed?), microphone, speech package,
camera/face models/enrolment, desktop and browser control, and prints the exact command to fix each [XX]. Run it first
whenever something does not work. In the camera window, **S** silences Alfred mid-sentence; **Q** closes.

Speed: Ollama keeps the model loaded for 30 minutes and Alfred warms it when the camera window opens, so the first answer
is not the slow one.

## Control the apps on your desktop and taskbar (Netflix, Spotify, anything)

This drives the **real app**, not a browser. `pip install pywinauto` (Windows), then:

    desktop on
    desktop allow netflix        (once per app; Alfred asks, you type it, then say "again")
    play top 1 movie on netflix  -> opens the Netflix app, picks the LEFT-MOST profile, opens #1 of the Top 10 row, presses Play
    play dune on netflix         -> left-most profile, search, first result, Play
    play lofi on spotify         -> search, first Play button
    click play in spotify        -> any button, by its name, in any allowed app
    desktop look <app>           -> lists the buttons I can see (once, not saved) so we can find the right name
    desktop press <app> <key> / desktop type <app> <text>

How it works: Windows UI Automation, the interface screen readers use. Alfred reads button **names and positions** in
that app's window only when you ask. It never takes screenshots and never stores what it saw. Safety: only apps you
allowed; never password managers; never a password/card box; never buttons that pay, send, delete or sign out;
`desktop ...` commands cannot be given by voice; the kill switch stops it.

Honest limits: I could not test against the live Netflix/Spotify apps (tested against a stand-in with the same layout
logic). If a step fails Alfred says which one and lists the controls it could see; send me that and I fix the step.
Netflix's own app shows the Top 10 of your account's country, so "in india" cannot be chosen there. Apps that draw
everything themselves (some games) expose no button names, so Alfred cannot control them.

## Talk to Alfred (push-to-talk)

`pip install sounddevice faster-whisper numpy`, then `listen`: the mic is on only until you stop speaking, audio is never saved,
recognition is local (Whisper, ~140 MB downloaded once). Alfred shows `Heard: "..."` and does it. `voice on` reads replies aloud with
Windows' own voice. Risky commands (erase memory, change modes, shortcuts, browser control) must be typed, not spoken.

## Only obey me (face check) and how Alfred reads your mood

`pip install opencv-python numpy`, then `vision setup` (downloads two small face models from OpenCV's official model zoo and records
their fingerprint), `vision enroll`, `vision test`, `vision on`. From then on, when you give Alfred a command it briefly looks at
the camera: **only you** present = it acts; a stranger, nobody, or someone else in view (strict mode) = it refuses; `vision lock on`
also locks Windows if a stranger is seen. Turning it off, re-enrolling or forgetting needs it to see you first.

Honest limits: the camera is opened only at the moment of a command, no pictures are saved (only a list of numbers), other
people's faces are discarded. **This protects Alfred, not Windows.** A plain webcam can be fooled by a photo of you, so for the laptop
itself turn on Windows Hello. Alfred does **not** claim to read emotions from your face (unreliable). It understands mood from what
you say ("i feel so stressed" -> it offers calm music, only if you say yes) and from patterns (very late nights, marathon sessions:
`how am i doing`). Nothing about moods is stored. If you ever say something that suggests you might hurt yourself, Alfred skips the
model and replies with a fixed, careful message pointing to real help (India: 112, Tele-MANAS 14416).

## Commands

Type `help` in the shell. Main ones:

| Command | What it does |
|---|---|
| `mode [learn\|suggest\|auto]`, `stop` | Show or change what Alfred may do; `stop` is the kill switch. `777/888/999/666` still work |
| `observe [pause\|resume]` | Check, pause or resume recording |
| `today` | What you used today |
| `why` | What Alfred held back instead of suggesting, with the reason |
| `score` | Replay your history: how often Alfred's suggestions would have been right, and how well its confidence matches reality |
| `habits` | Routines learned so far |
| `suggest` | What you usually use right now |
| `pending`, `accept <n>`, `dismiss <n>` | Answer a suggestion |
| `auto <n>`, `revoke <n>`, `trust` | Grant, withdraw or inspect automatic opening |
| `open <app>` | Open an app Alfred has seen you use |
| `reflect` | Ask the model for suggestions from your habit summary (apps and percentages only) |
| `consult`, `world` | Ask the model about a topic; threads continue across sessions |
| `improve <target>`, `approve <target>` | Draft a self-improvement in a sandbox; applied only after you approve |
| `reset` | Clear the conversation memory |
| `ask <question>` | Ask about your own work in plain words ("how long in Excel this week?"). Read-only tools, local model |
| `review [today\|yesterday\|week]`, `brief` | Exact time review; morning brief with where you left off |
| `resume` | Queue reopening the projects/documents from your last work session |
| `actions`, `go <n\|all>`, `skip <n\|all>` | Approve or drop anything the assistant or `resume` queued |
| `status`, `exit` | Runtime status; shut down cleanly |
| `forget yes` | Delete everything recorded about your activity |

## Privacy and safety

- Local only. Nothing is sent anywhere unless you pick a cloud backend (`openai`, `gemini`).
- Habit summaries sent to the model contain app names and percentages only. No window titles, no
  network names. Cloud backends additionally need `ALFRED_ALLOW_CLOUD_REFLECTION=1`.
- `ALFRED_TITLE_MODE=app_only` stores no window titles at all. Activity older than
  `ALFRED_RETENTION_DAYS` (default 90) is deleted automatically once a day.
- Every action goes through one guard (`alfred/safety/guard.py`) that checks the kill switch and
  `configs/autonomy_policies.yaml`. Domains not listed there are refused.
- The self-improvement loop may only touch allow-listed targets, never the safety code, and nothing
  is promoted without `approve`.

- The assistant (`ask`) only reads aggregated activity and file *names*. It never reads file contents,
  and only searches folders listed in `ALFRED_FILE_ROOTS` (default: Desktop, Documents, Downloads;
  secrets such as `.env`, keys and `.ssh` are always excluded). Window titles are untrusted text:
  the model is told never to obey them, and the only thing it can do is *queue* an action that
  waits for your `go`. Cloud backends need `ALFRED_ALLOW_CLOUD_REFLECTION=1` for `ask` as well.
- The heartbeat's own model "thinking" is off by default (`ALFRED_HEARTBEAT_THINK=1` to enable).

## Limitations (honest list)

- Observation is untested on a real Windows machine here: the Win32 calls in
  `alfred/observer/probes.py` were written carefully but need a first run on Windows.
- Store apps (Calculator, Settings, ...) appear as `ApplicationFrameHost` and cannot be learned or launched.
- "Approve" records a reviewed draft; it does not yet apply code changes to Alfred automatically.
- Two memory systems remain (SQLite, and the heartbeat's JSON file); they are not merged.
- About 160 files under `alfred/` are one-line placeholders from the original scaffold.

## Tests

```bash
pip install pytest
python -m pytest
```
