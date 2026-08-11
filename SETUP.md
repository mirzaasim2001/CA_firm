# Setting up CA Workbench

A step-by-step guide for getting this running on a new computer. No prior
experience with any of these tools is assumed.

**If you only read one thing:** install Docker Desktop and Node.js, then run
`.\setup.ps1`. That script does everything else.

---

## What you are installing, in plain terms

This project is not a single program. It is four pieces that talk to each other:

| Piece | What it does | Where it runs |
| --- | --- | --- |
| **Database** | Stores your clients, deadlines and extracted data | Inside Docker |
| **AI model** | Reads bank statements and invoices | Inside Docker, on your machine |
| **Backend** | All the actual logic and calculations | Inside Docker |
| **Web page** | What you click on | Your computer, started manually |

**Docker** is the thing that runs the first three. Think of it as a way to run
software in sealed boxes so it does not conflict with anything already on your
computer. You install Docker once, and it handles the database, the AI and the
backend without you ever installing those individually.

Nothing here sends data anywhere. The AI model runs on your own machine.

---

## Step 1 — Install the two prerequisites

### Docker Desktop

Download from **https://www.docker.com/products/docker-desktop** and install it.

Two things people get caught by:

- **Restart your computer after installing.** Docker needs a Windows feature
  (WSL2) that only activates after a reboot. Skipping this causes confusing
  errors later.
- **Docker must be *running*, not just installed.** After the restart, open
  Docker Desktop from the Start menu. Wait until the whale icon in the bottom-right
  system tray stops animating — roughly a minute. If you skip this, everything
  fails with "cannot connect to the Docker daemon".

**Give Docker enough memory.** The AI model needs about 4 GB. In Docker Desktop:
**Settings → Resources → Memory**, set it to at least **6 GB**, then **Apply &
Restart**. If your computer has 8 GB total, this project will work but will be
slow; 16 GB is comfortable.

### Node.js

Download the **LTS** version from **https://nodejs.org** and install it with all
the default options. Version 20 or newer is required.

After installing, **close any PowerShell windows you have open and open a new
one.** New programs are not visible to windows that were already open — this is
the single most common "but I just installed it" problem.

Check both are working. Open PowerShell and run:

```powershell
docker --version
node --version
```

Both should print a version number. If either says "not recognized", the install
did not finish or you need to open a fresh PowerShell window.

---

## Step 2 — Get the code

```powershell
cd $HOME\Desktop
git clone https://github.com/mirzaasim2001/CA_firm.git
cd CA_firm
```

If you do not have `git`, download the project as a ZIP from the GitHub page
(green **Code** button → **Download ZIP**), extract it, and open PowerShell
inside the extracted folder.

---

## Step 3 — Run the setup script

```powershell
.\setup.ps1
```

If Windows refuses to run it with a message about execution policies, use:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

This takes **20 to 40 minutes on the first run**, almost all of it downloading.
It will:

1. Check Docker and Node.js are installed and running
2. Create the configuration files, generating fresh random passwords
3. Download and start the database, AI service and backend
4. Download the AI model (about 2 GB)
5. Install the web page's components

It prints a green tick for each step. It is safe to run again if it stops
partway — it picks up where it left off and will not overwrite your settings.

> **Why a script and not just instructions?** The configuration files contain
> passwords, so they are deliberately not stored in the project. Every machine
> generates its own. The script does that for you.

---

## Step 4 — Start it

```powershell
cd apps\web
npm run dev
```

**Leave this window open.** Closing it stops the web page. It is meant to keep
running while you use the system — you will see it print a line saying
`Local: http://localhost:3000`.

Now open **http://localhost:3000** in your browser.

The first time, it asks you to **create an account**. Use any email address and
password you like — this is stored only on your own machine, and there is no
sign-up or verification. Write the password down; there is no reset.

---

## Using it day to day

Once set up, starting the system takes two commands:

```powershell
# 1. Start the background services (only if your computer has restarted)
cd path\to\CA_firm\infra
docker compose up -d

# 2. Start the web page, and leave the window open
cd ..\apps\web
npm run dev
```

Then open http://localhost:3000.

To stop everything: close the `npm run dev` window, and run
`docker compose down` in the `infra` folder. Your data is kept.

**Which address is which:**

| Address | What it is |
| --- | --- |
| **http://localhost:3000** | The app. This is the only one you need. |
| http://localhost:8000/docs | The technical backend. Only for troubleshooting. |

---

## When something goes wrong

| What you see | What it means | What to do |
| --- | --- | --- |
| "Cannot connect to the Docker daemon" | Docker Desktop is not running | Open Docker Desktop, wait for the whale icon to settle, try again |
| "docker: not recognized" | Docker not installed, or PowerShell window is stale | Reinstall, restart the computer, open a **new** PowerShell |
| "npm: not recognized" | Node.js not installed, or stale window | Install Node.js, open a **new** PowerShell |
| Setup stops at "port is already allocated" | Another program is using a port | Open `infra\.env`, change `API_PORT=8000` to `8001` (or `POSTGRES_PORT`/`OLLAMA_PORT`), run setup again |
| Page won't load at localhost:3000 | The `npm run dev` window was closed | Reopen it and run `npm run dev` again |
| Tools page says **"no model"** | The AI model was not downloaded | `cd infra` then `docker compose exec ollama ollama pull qwen2.5:3b-instruct` |
| Everything is very slow, or crashes | Docker does not have enough memory | Docker Desktop → Settings → Resources → Memory → 6 GB+ → Apply & Restart |
| A tool spins for minutes | **This is normal** | The AI runs on your processor. A bank statement takes 3-5 minutes, an invoice about a minute |
| "Could not reach the API" after a long wait | The request outran its time limit | Try a smaller file, or switch to Claude (see below) |

**To see what the system is actually doing** when something looks stuck:

```powershell
cd infra
docker compose logs -f api
```

Press `Ctrl+C` to stop watching. This shows every request as it is handled.

**A full health check**, which tells you whether the database, AI model and
scanned-document reader are all working:

```powershell
curl http://localhost:8000/health
```

---

## Starting over completely

If the setup has become confused and you want a clean slate:

```powershell
cd infra
docker compose down -v      # -v also deletes the database. All data is lost.
cd ..
Remove-Item infra\.env
.\setup.ps1
```

This wipes clients, deadlines and extracted documents. Only do it if you have
nothing worth keeping.

---

## Optional: making the AI much more accurate

By default this runs a small open-source AI model on your own machine. That is
free, private, and nothing leaves the computer — but it is a small model, and it
makes mistakes. The system's arithmetic checks catch most of them, which is why
you see "needs review" warnings.

For substantially better accuracy you can switch to Claude. It costs money per
use and sends documents to a third party, so it is a real decision — for client
financial data, the privacy of the local model may matter more.

To switch, open `infra\.env` and change:

```
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-...your key here...
```

Then apply it:

```powershell
cd infra
docker compose up -d api
```

Nothing else changes — the same buttons work, just faster and more accurately.

**If your machine is struggling**, go the other way and use a smaller model:

```powershell
cd infra
docker compose exec ollama ollama pull qwen2.5:1.5b-instruct
```

then set `OLLAMA_MODEL=qwen2.5:1.5b-instruct` in `infra\.env` and run
`docker compose up -d api`.

---

## What to read next

- **[docs/how-to-use.md](docs/how-to-use.md)** — what each tool does and how to
  use it, in plain language
- **[README.md](README.md)** — what the project is and how it is built
- **[docs/api-endpoints.md](docs/api-endpoints.md)** — the technical interface,
  if you are building against it
