# Installing Elmonium on the Lenovo: step by step

This guide takes you from a **freshly installed Ubuntu 24.04 LTS** on the Lenovo ThinkCentre M600 to a running
Elmonium tracker: it takes an hourly snapshot of Elmonium's "online now" list with **your own account**, and gives
you a dashboard with a **sign-in page** that you open from your laptop and phone.

You type a few commands by hand (parts B–D). Then a wizard (`deploy/setup.sh`) does the rest and asks you simple
questions (part E).

Every step has three parts:

- **Do:** what to type or click. Boxes marked `powershell` go in PowerShell on your Windows laptop. Boxes marked
  `bash` go in the terminal on the Lenovo (directly, or over SSH from PowerShell after part C).
- **You should see:** what a good result looks like.
- **If not:** what to try. More fixes are in [H. Troubleshooting](#h-troubleshooting).

In the examples, `myuser` is your Ubuntu username and `192.168.1.57` is the Lenovo's address. Use your own values.

## Contents

- [0. Overview and time](#0-overview-and-time)
- [What you need](#what-you-need)
- [A. Check the repo on github.com](#a-check-the-repo-on-githubcom)
- [B. Prepare the Lenovo](#b-prepare-the-lenovo)
- [C. Connect from Windows over SSH](#c-connect-from-windows-over-ssh)
- [D. Deploy key and download (clone)](#d-deploy-key-and-download-clone)
- [E. Run the setup wizard](#e-run-the-setup-wizard)
- [F. Sign in and check that it works](#f-sign-in-and-check-that-it-works)
- [G. Everyday use](#g-everyday-use)
- [H. Troubleshooting](#h-troubleshooting)
- [Appendix: install without GitHub (tarball + scp)](#appendix-install-without-github-tarball--scp)

---

## 0. Overview and time

**Time:** about 45 minutes in total, most of it waiting for downloads.

| Part | What | Where | Time |
|---|---|---|---|
| A | Check the repo | Browser on the laptop | 2 min |
| B | BIOS setting, fixed address | At the Lenovo (monitor + keyboard) | 10 min |
| C | Connect over SSH | PowerShell on the laptop | 5 min |
| D | Deploy key + download the code | SSH + browser | 5 min |
| E | Setup wizard | SSH | 15–20 min |
| F | Sign in, tests, reboot test | Browser, phone, SSH | 10 min |

**How the pieces fit:**

```text
GitHub (repo tortod/elmonium)
   │  git clone / git pull   (read-only deploy key ~/.ssh/elmonium_deploy)
   ▼
Lenovo  ~/elmonium  ── sudo bash deploy/setup.sh ──►  /opt/elm-online-tracker   (installed app, owned by user "elm")
                                                       ├─ .env               your settings (private file, mode 600)
                                                       ├─ data/elm.sqlite    the collected data
                                                       └─ data/backups/      7 daily backup copies
   services:  elm-tracker.timer (collection, every 60 min) · elm-web (dashboard, port 8080) · elm-backup.timer (04:10)
```

- `~/elmonium` is only the downloaded source code. The running app lives in `/opt/elm-online-tracker`.
- **The Elmonium address, your Elmonium login and the admin password exist only on the Lenovo**, in
  `/opt/elm-online-tracker/.env`. They are never in `~/elmonium` and never on GitHub. The admin password is not even
  stored there: only a one-way *hash* of it (`ELM_ADMIN_PASSWORD_HASH`), which cannot be turned back into the
  password.
- **Where are the admin credentials set?** In the wizard (part E, step 5). Change them later with
  `sudo elmctl admin-password` ([G](#change-the-admin-password)).

---

## What you need

- The Lenovo with **Ubuntu 24.04 LTS** installed (Server or Desktop), connected to the router with a network cable
  (recommended) or Wi-Fi.
- A monitor and keyboard on the Lenovo for **part B and step C1 only**. After that you work from the laptop.
- Your Windows laptop on the same home network (not on the company VPN while you do this).
- Your **Ubuntu username and password** (chosen when you installed Ubuntu).
- Your **github.com login**, to add a deploy key to the repo `tortod/elmonium`.
- The **Elmonium address** (the web address of the Elmonium section you use, for example
  `https://www.site.example/section/`), and your **Elmonium username and password**.
- An **admin username and password** for the dashboard that you choose (or let the wizard generate a strong one).
  Have your password manager ready.
- Optional: the external 4 TB USB disk for a second copy of the backups. The wizard **never formats or erases it**;
  your existing files stay as they are.
- Optional: the **Tailscale** app on your phone, for access from outside your home.

---

## A. Check the repo on github.com

**Do:**

1. Open https://github.com/tortod/elmonium in your browser and sign in.
2. Look at the label next to the repo name, and at the file list.

**You should see:**

- The label **Private** next to `tortod/elmonium`.
- Folders `deploy`, `elm_tracker`, `frontend`, `tests` and files such as `INSTALL.md`, `README.md`, `.env.example`,
  `requirements.txt`.
- In `deploy`: `setup.sh`, `install.sh`, `elmctl`, `envfile.py`, `elm-backup` and the `.service` / `.timer` files.
- **No** file called `.env` (only `.env.example`), **no** `data` folder, **no** `.sqlite` or `.har` files.

**If not:**

- The label says **Public**: click **Settings → General**, scroll to **Danger Zone → Change repository visibility →
  Change visibility → Make private**, and confirm. Do this before you continue.
- You see a `.env`, `.har` or `.sqlite` file: it may contain a password or personal data. Stop here, delete the file
  on GitHub, change your Elmonium password, and get help cleaning the git history.
- `deploy/setup.sh` is missing: the latest version has not been pushed yet. Push it from the laptop first.

---

## B. Prepare the Lenovo

### B1. BIOS: switch on again by itself after a power cut

**Do:**

1. Switch the Lenovo on and press **F1** repeatedly until **Setup** (the BIOS) opens.
2. Go to **Power → After Power Loss** and set it to **Power On**.
3. Press **F10**, then choose **Yes** to save and exit.

(**F12** at power-on opens the **boot menu**. You need it only to boot from a USB stick, for example to reinstall
Ubuntu.)

**You should see:** the Lenovo restarts and boots Ubuntu.

**If not:** the names differ slightly between BIOS versions. Look under *Power* or *Startup* for "After Power Loss",
"AC Power Recovery" or "Automatic Power On".

### B2. Ubuntu Server or Ubuntu Desktop?

Both work. The only differences:

| | Ubuntu Server | Ubuntu Desktop |
|---|---|---|
| What you see | Black text screen with `login:` | Graphical login screen |
| Terminal | You are already in it after logging in | Log in, then press **Ctrl+Alt+T** |
| SSH server | Usually installed (you ticked *Install OpenSSH server*). If not, install it in C1 | Not installed. Install it in C1 |
| Sleep / suspend | Not an issue | Ubuntu Desktop suspends by itself after about 20 minutes without keyboard or mouse use, even while you work over SSH. Switch this off in C1, **before** you leave the Lenovo. The wizard switches it off for good later (step 3). |

### B3. Give the Lenovo a fixed address (recommended)

Your router hands out addresses (for example `192.168.1.57`). They can change after a restart, and then your
bookmark and SSH command stop working.

**Do:** after step C1 (when you know the address), open your router's admin page (often http://192.168.1.1 or
http://192.168.0.1; the address and password are usually on a sticker on the router). Find **DHCP reservation**
(also called *Static lease*, *Address reservation* or *Fixed IP*). Pick the Lenovo from the device list, keep the
address it has now, and save.

**You should see:** the Lenovo listed with the same address as `hostname -I` shows.

**If not:** skip it. Everything works without it. If the address changes later, run `hostname -I` on the Lenovo
again. With Tailscale (step E9) you also get a name that never changes.

---

## C. Connect from Windows over SSH

### C1. Find the Lenovo's address (at the Lenovo's own keyboard)

**Do:** log in at the Lenovo with your Ubuntu username and password (on Desktop, open the Terminal with
**Ctrl+Alt+T**), then type:

```bash
hostname -I
```

**Ubuntu Desktop** (and Server if you did not tick *OpenSSH server* during installation): also run this. It asks for
your Ubuntu password; nothing appears while you type, that is normal.

```bash
sudo apt update && sudo apt install -y openssh-server
```

**Ubuntu Desktop only:** stop the automatic suspend now. Otherwise the Lenovo goes to sleep about 20 minutes after you
last touched its keyboard or mouse, and your SSH session (and a running installation) freezes. Run:

```bash
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
```

(Or in the graphical settings: **Settings → Power → Automatic Suspend → Off**.) The wizard does the same again in
step 3; doing it twice is harmless.

**Optional: give the Lenovo a short name.** Check its current name with `hostnamectl hostname`. Ubuntu Desktop often
suggests something long like `myuser-ThinkCentre-M600`. Tailscale (step E9) uses this name, so `lenovo` is handier.
To rename it:

```bash
sudo hostnamectl set-hostname lenovo
sudo sed -i 's/^127\.0\.1\.1.*/127.0.1.1 lenovo/' /etc/hosts
```

This guide uses `lenovo` as the name. If you keep another name, use yours wherever the guide says `lenovo`.

**You should see:** one or more addresses, for example `192.168.1.57 fd12:3456::1`. **Write down the first one**
(four numbers with dots). This guide calls it `<ip>`.

**If not:**

- No address, or only `127.0.0.1`: the network cable is not plugged in or Wi-Fi is not set up. Plug in the cable and
  run `hostname -I` again.
- `Could not get lock /var/lib/dpkg/lock-frontend ... held by process ... (unattended-upgr)` or `Waiting for cache
  lock`: Ubuntu is installing its own updates, which is normal right after the first start. Wait 10 minutes and run the
  `apt` line again.
- `E: Unable to locate package openssh-server`: the package list is empty (for example, Ubuntu was installed without a
  network connection). Check that `hostname -I` shows an address, then run `sudo apt update` and the `apt` line again.

From here on you can work from the laptop. You may unplug the monitor and keyboard.

### C2. Connect from the laptop

**Do:** open **PowerShell** on the laptop (Start menu → type *PowerShell* → Enter). Use your Ubuntu username and the
address from C1:

```powershell
ssh myuser@192.168.1.57
```

The first time, it asks:

```text
The authenticity of host '192.168.1.57 (192.168.1.57)' can't be established.
ED25519 key fingerprint is SHA256:....
Are you sure you want to continue connecting (yes/no/[fingerprint])?
```

Type `yes` and press Enter. Then type your Ubuntu password (nothing appears while you type).

**You should see:** a welcome text and a prompt like `myuser@lenovo:~$`. You are now typing on the Lenovo.

Copy and paste: copy on Windows as usual (**Ctrl+C**), then **right-click** in the PowerShell window to paste. To copy
*from* the PowerShell window, select the text with the mouse and press **Enter** (classic PowerShell window) or
**Ctrl+C** (Windows Terminal).

**If not:**

| Message | Fix |
|---|---|
| `Connection timed out` | Wrong address, or the laptop is on another network (guest Wi-Fi, company VPN). Check `hostname -I` on the Lenovo; disconnect the VPN. |
| `Connection refused` | The SSH server is not installed. At the Lenovo: `sudo apt install -y openssh-server` |
| `Permission denied, please try again` | Wrong username or password. The username is the Ubuntu login name, in lower case. |
| `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED` | Ubuntu was reinstalled, so the Lenovo has a new key. In PowerShell: `ssh-keygen -R 192.168.1.57`, then connect again. |
| `ssh` is not recognized | Windows' SSH client is missing: **Settings → System → Optional features → Add a feature → OpenSSH Client**. |

---

## D. Deploy key and download (clone)

The repo is private, so the Lenovo needs a key to download it. You create a **deploy key**: a key that can **only
read this one repo** and cannot change anything in it.

### D1. Install git and create the key (on the Lenovo, over SSH)

**Do:** paste these lines one at a time:

```bash
sudo apt update && sudo apt install -y git
```

```bash
ssh-keygen -t ed25519 -C "lenovo-elmonium" -f ~/.ssh/elmonium_deploy -N ""
```

```bash
cat ~/.ssh/elmonium_deploy.pub
```

**You should see:** after the last command, **one line** that starts with `ssh-ed25519 AAAA` and ends with
`lenovo-elmonium`. Select the whole line and copy it.

**If not:** `ssh-keygen` says the file already exists and asks `Overwrite (y/n)?`: answer `n` and just run the `cat`
line. The existing key is fine.

`~/.ssh/elmonium_deploy` (without `.pub`) is the private half: it never leaves the Lenovo. The `.pub` line is safe to
paste into GitHub.

### D2. Add the deploy key on github.com (in the browser)

**Do:**

1. Open https://github.com/tortod/elmonium.
2. Click **Settings** (the gear tab at the right end of the repo's top menu; you see it because you own the repo).
3. In the left menu, under **Security**, click **Deploy keys**.
4. Click the green **Add deploy key** button.
5. **Title:** `lenovo`
6. **Key:** paste the line from D1.
7. Leave **Allow write access** **unticked**.
8. Click **Add key**. GitHub may ask you to confirm with your password, passkey or 2FA code.

**You should see:** a key called `lenovo` in the list, marked **Read-only**.

**If not:** `Key is already in use`: this key was already added to another repo or to your personal account. On the
Lenovo, create a new one with another file name (`-f ~/.ssh/elmonium_deploy2`), add that one, and use that name in D3.

### D3. Download the code

**Do:** on the Lenovo (one line):

```bash
git clone -c core.sshCommand="ssh -i ~/.ssh/elmonium_deploy -o IdentitiesOnly=yes" git@github.com:tortod/elmonium.git ~/elmonium
```

The first time, SSH asks whether you trust github.com:

```text
The authenticity of host 'github.com (140.82.121.4)' can't be established.
ED25519 key fingerprint is SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU.
Are you sure you want to continue connecting (yes/no/[fingerprint])?
```

Compare the fingerprint with the one GitHub publishes on
[GitHub's SSH key fingerprints](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints).
For ED25519 it is:

```text
SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU
```

If it matches **exactly**, type `yes`. If not, type `no` and stop: something on your network is intercepting the
connection.

**You should see:** `Cloning into '/home/myuser/elmonium'...` and a few lines ending in `done.` Check with:

```bash
ls ~/elmonium
```

You should see `deploy  elm_tracker  frontend  INSTALL.md  README.md ...`.

The `-c core.sshCommand=...` part is saved inside `~/elmonium`, so later a plain `git pull` uses the same key.

**If not:**

| Message | Fix |
|---|---|
| `Permission denied (publickey)` | The deploy key is missing, on another repo, or pasted incompletely. Repeat D2 with the full line from `cat ~/.ssh/elmonium_deploy.pub`. Check that the clone command says `~/.ssh/elmonium_deploy` (without `.pub`). |
| `ERROR: Repository not found` | Typo in `tortod/elmonium`, or the key was added to a different repo. |
| `fatal: destination path '/home/myuser/elmonium' already exists` | You cloned before. Use it: `cd ~/elmonium && git pull` |
| `Could not resolve hostname github.com` | No internet. Check the cable, then `ping -c 3 github.com` |

---

## E. Run the setup wizard

The wizard installs everything, asks a few questions and tests each part. It is safe to run again: if you stop it or
something fails, fix the problem and run the same command again. It keeps what is already done.

**Do:**

```bash
cd ~/elmonium && sudo bash deploy/setup.sh
```

Type your Ubuntu password when `sudo` asks. (Use `sudo bash ...` exactly like this; without `sudo` it stops at once.)

**How to read its output:**

```text
[3/12] Keeping the computer always on
  ✓ sleep / suspend / hibernate disabled (the computer stays awake)
  ! a warning - read it, you can continue
  ✗ something failed
    How to fix: ...
```

- `[n/12] Title`: which of the 12 steps it is on.
- `✓`: done, fine.
- `!`: a warning. Read it, but you can continue.
- `✗`: a problem. The line below it says **How to fix** in plain English.

When a question shows a value in brackets, for example `[60]`, `[Y/n]` or `[admin]`, pressing **Enter** accepts it
(the capital letter is the default). **Passwords are never shown while you type**, and you type them twice. A record of
the run without any passwords is saved in `/var/log/elm-setup.log`. **Ctrl+C** stops the wizard at any time; it tells
you how to continue (run the same command again).

### The 12 steps, every question in order

| Step | What it asks / does | What to answer | You should see |
|---|---|---|---|
| **1. Checking this computer** | Checks sudo, Ubuntu version, internet (github.com, pypi.org), free disk, memory, clock | Nothing | `✓` lines. It switches on clock synchronisation if it was off. |
| **2. System packages** | Installs Python, SQLite, rsync, curl, the firewall tool and automatic security updates | Nothing; 1–5 minutes | `✓ packages installed`, `✓ automatic security updates are on` |
| **3. Always on** | Switches off sleep / suspend / hibernate | Nothing | `✓ sleep / suspend / hibernate disabled` |
| **4. Time zone** | `Time zone [Europe/Sofia]` | **Enter** (or e.g. `Europe/Berlin`) | `✓ time zone: Europe/Sofia` |
| **5. Your settings (Elmonium login, schedule, dashboard admin login)** | The questions in [E5](#e5-your-settings-the-questions) below | See E5 | `✓ settings saved in /opt/elm-online-tracker/.env (private file, mode 600)` |
| **6. Installing the program** | Copies the code to `/opt/elm-online-tracker`, creates the `elm` user, the Python environment and the services | Nothing; 1–3 minutes | `✓ installed in /opt/elm-online-tracker`, `✓ services: elm-web ..., elm-tracker.timer ..., elm-backup.timer ...` |
| **7. Test: one snapshot from Elmonium** | `Run the test now? [Y/n]` – logs in to Elmonium **once** with your account, 10–60 seconds | **Enter** | `✓ logged in and saw 412 people online right now` (your number differs) |
| **8. Dashboard check** | Checks that the dashboard answers (`/healthz`) and that your admin sign-in works | Nothing | `✓ the dashboard answers on port 8080`, `✓ signing in as admin works` (on a re-run with a kept password: `✓ the sign-in page is active ...`) |
| **9. Remote access with Tailscale (optional)** | `Set up Tailscale now? [Y/n]` | **Enter** (see [E9](#e9-tailscale-remote-access-from-anywhere)) | A login link, then `✓ Tailscale connected: http://100.x.y.z:8080` |
| **10. Firewall** | `Turn on the firewall? [Y/n]` | **Enter** | `✓ SSH allowed`, `✓ dashboard allowed from the home network ...`, `✓ firewall is on` |
| **11. External USB disk (optional)** | `Set up backups to an external disk now? [y/N]` | **Enter** to skip, or **y** (see [E11](#e11-backups-to-the-external-usb-disk-optional)) | `✓ disk mounted at /mnt/elm-backup ...` or nothing (skipped) |
| **12. Final check** | Runs `elmctl doctor`, prints the summary box, offers a restart test | Read and save the summary | See [E12](#e12-the-summary) |

### E5. Your settings: the questions

The wizard explains that it logs in to **Elmonium** with **your own account** to read the "online now" list, and that
everything is stored only on this computer.

| # | Question (roughly) | What to type | Notes |
|---|---|---|---|
| 1 | `Elmonium address` | The address of the Elmonium section, **only up to and including the section name**, e.g. `https://www.site.example/section/` | Must start with `https://` (or `http://`), no spaces. The wizard adds the final `/` if you leave it out. If you copy it from the browser's address bar, the bar usually shows a longer address such as `https://www.site.example/section/screen/online`: the wizard cuts off everything from `screen/` onward (and anything after `?` or `#`) and shows what it saved, e.g. `✓ Elmonium address: https://www.site.example/section/`. **Check that line**: it must end with the section name and `/`. The example address itself is not accepted. |
| 2 | `Your Elmonium username (or the e-mail you log in with)` | Your Elmonium username or e-mail | |
| 3 | `Your Elmonium password (hidden while typing)` | Your Elmonium password, then the same again | Hidden while typing. |
| 4 | `Collection interval in minutes [60]` | **Enter** = every hour | Allowed: 5 10 15 20 30 60 120 180 240 360 480 720 1440. Change later with `sudo elmctl interval`. |
| 5 | `Admin username [admin]` | **Enter**, or a name you prefer | The name you sign in to the dashboard with. Use only letters, digits and `. _ @ -` (no spaces), so that `sudo elmctl admin-password` accepts it later too. |
| 6 | `Admin password, at least 10 characters (Enter = create a strong one for me)` | Your own password (twice), **or just Enter** to have a strong one generated | You see `✓ admin password saved (only a secure hash of it is stored)`. With **Enter**, a box shows the generated password (20 letters and digits in groups of 4, e.g. `abcd-efgh-jkmn-pqrs-tuvw`, without look-alikes like `l`/`1` or `o`/`0`) right away: save it in a password manager, then press **Enter**. |

The wizard also creates a random secret key (`ELM_SECRET_KEY`) that protects the sign-in cookies. You don't need to do
anything with it.

**When you run the wizard again** and settings already exist, it shows them (passwords masked) and asks
`Keep these settings? [Y/n]`. **Enter** keeps them. Answer **n** to type new values; for a password, **Enter** keeps
the current one.

**If not:** `Please type the full address, starting with https:// (no spaces).` – copy the address again from the
browser. Passwords don't match, or the admin password is shorter than 10 characters: the wizard simply asks again.

### E7. If the test snapshot fails

| You see | Meaning | What to do |
|---|---|---|
| `✗ Elmonium did not accept the username / password` | Wrong Elmonium login (`login_failed`) | The wizard asks to type them again: answer **Enter** (yes) and retype carefully. Check them by signing in on the Elmonium website in your browser. |
| `✗ not tried: several logins failed recently ...` | After 3 failed logins the tracker waits 6 hours to protect your account (`login_backoff`) | Fix the password (run the wizard again, answer **n** at *Keep these settings?*); it resumes by itself. |
| `✗ the snapshot failed: ...` | Elmonium was unreachable, the address is wrong, or Elmonium's layout changed | Check the Elmonium address (E5 question 1: only up to and including the section name, nothing from `screen/` on). Details: `journalctl -u elm-tracker -n 100 --no-pager` |

### E9. Tailscale (remote access from anywhere)

Tailscale creates a **private network between your own devices**. Nothing is opened to the internet and you don't
change your router. It is free for personal use.

1. The wizard installs Tailscale and prints a link like `https://login.tailscale.com/a/1a2b3c4d`.
2. Open that link on your laptop or phone and sign in with a **personal** account (Google, Microsoft, GitHub or
   Apple). Remember which one: you use the same account in the phone app.
3. Click **Connect**. The wizard notices it and continues by itself (it waits up to 10 minutes).
4. It shows the Tailscale address, for example `http://100.101.102.103:8080`, and a name such as `http://lenovo:8080`
   (when MagicDNS is on, the default). The name is the Lenovo's computer name (see C1), so yours may differ.
   **Write both down.**

If Tailscale is already connected (a re-run), the wizard just shows the addresses.

> Your company laptop probably doesn't allow VPN clients like Tailscale, and it shouldn't carry this data anyway. Use
> your phone or a personal device for remote access. At home, the laptop uses the home-network address (for the
> dashboard and for SSH). The Tailscale name and `100.x.y.z` address work **only on devices that run Tailscale**.

**Never forward port 8080 on your router to the internet.** The dashboard holds personal data about other people;
Tailscale gives you the same convenience without exposing it.

### E10. The firewall

The wizard **allows SSH first**, so you cannot lock yourself out. Then it allows the dashboard (port 8080) only from
your home network (it detects the range, for example `192.168.1.0/24`) and from Tailscale, and blocks everything else
coming in.

### E11. Backups to the external USB disk (optional)

Skip this if the disk isn't plugged in; you can add it later by running the wizard again.

The wizard **never formats, partitions or erases anything**. Your files on the disk stay untouched; it only adds a
folder `elm-backups`. Supported formats: **NTFS** and **exFAT** (as used by Windows) and **ext4**.

1. Plug the disk into a USB port of the Lenovo and wait 10 seconds.
2. Answer **y**. The wizard lists the external partitions it finds, for example:

   ```text
     1) /dev/sdb1   3.6T  ntfs   My Passport   (usb)
   ```

3. Type the **number** and press Enter, then confirm `Use /dev/sdb1 ... for backups? Nothing on it will be deleted.`
   with **Enter**. The Lenovo's own system disk is never offered.
4. It mounts the disk at `/mnt/elm-backup` (also automatically after every restart), creates
   `/mnt/elm-backup/elm-backups`, checks it can write there and makes a first backup.

**You should see:** `✓ disk mounted at /mnt/elm-backup ...`, `✓ the tracker can write to ...`, `✓ first backup made`.

Every night at 04:10 a dated copy (`elm-2026-12-21.sqlite`) goes to the disk; the newest 60 are kept. If the disk is
unplugged, the normal copy on the Lenovo is still made and the disk is just skipped.

### E12. The summary

At the end the wizard runs `elmctl doctor` and prints a box like this (layout may differ slightly):

```text
+----------------------------------------------------------------------+
| Elmonium is installed.                                               |
|                                                                      |
| Dashboard sign-in page - open in a browser:                          |
|   at home:        http://192.168.1.57:8080                           |
|   from anywhere:  http://100.101.102.103:8080   (Tailscale)          |
|                   http://lenovo:8080                                 |
| Sign in with user admin                                              |
|   password:       abcd-...   <- keep it in a password manager        |
|   change it:      sudo elmctl admin-password                         |
|                                                                      |
| Collection: every 60 minutes, automatically, also after a restart    |
| ...                                                                  |
+----------------------------------------------------------------------+
```

**If the admin password was generated, save it in your password manager** (you were already shown it in step 5; the
summary repeats it on screen). It is never written to the log. If you lose it, set a new one with
`sudo elmctl admin-password`.

Then it asks `Restart the computer now to test that everything comes back by itself? [y/N]`. Answer **y** if you can
wait 2 minutes, or do it later ([F5](#f5-reboot-test)).

**If something shows ✗:** read the *How to fix* line, fix it, and run `cd ~/elmonium && sudo bash deploy/setup.sh`
again (answer **Enter** to *Keep these settings?*). Common cases are in [H](#h-troubleshooting).

---

## F. Sign in and check that it works

### F1. Sign in on the laptop (at home)

**Do:** in the browser on your laptop, open the *at home* address from the summary, for example
`http://192.168.1.57:8080`. Bookmark it.

**You should see:** the **Sign in to Elmonium** page. Type the admin username (`admin`) and password and click
**Sign in**. Tick **Keep me signed in for 30 days** on your own devices only; otherwise you stay signed in for 12
hours. After signing in you see the **Overview** page with "online now" and a first point on the chart from the test
snapshot. The charts fill up as snapshots arrive; hour-of-day patterns become meaningful after about a week.

The top bar shows your username and a **Sign out** button.

**If not:**

- `Wrong username or password`: check both (the username is case-sensitive). After 5 wrong tries the page says
  `Too many attempts. Try again in N minutes.` – wait 15 minutes, or reset the password with
  `sudo elmctl admin-password`.
- The page doesn't open at all, or shows `Admin login not configured`: see the *Dashboard* rows in
  [H](#h-troubleshooting).

The address is `http://`, not `https://`. That is fine at home and over Tailscale (Tailscale encrypts the connection
itself). The browser may show "Not secure" in the address bar; that is expected.

### F2. Sign in on the phone (from anywhere, with Tailscale)

**Do:**

1. Install the **Tailscale** app from the App Store or Google Play.
2. Sign in with the **same** account you used in step E9, and switch the connection **on**.
3. Switch Wi-Fi off (use mobile data) to prove it works from outside.
4. Open the Tailscale name from the summary, for example `http://lenovo:8080` (or the `http://100.x.y.z:8080`
   address from the summary), in the phone's browser and sign in.

**You should see:** the same sign-in page and dashboard, laid out for the small screen.

**If not:** check that Tailscale is **on** in the app. If the name doesn't work, use the `100.x.y.z` address
(`tailscale ip -4` on the Lenovo shows it).

### F3. The Data page: exports

**Do:** in the dashboard, click **Data** in the menu.

**You should see:** an explanation of what is stored, and download buttons:

| Download | What it contains | Opens in |
|---|---|---|
| **profiles.csv** | One row per person seen: profile id, name, age, gender, seeking, city, country, first / last seen | Excel (Cyrillic shows correctly) |
| **sessions.csv** (period: 30 days / 90 days / all) | Online sessions: who, from when to when, number of snapshots, estimated minutes | Excel |
| **Full database (.sqlite)** | Everything, as a copy of the database, named `elmonium-YYYY-MM-DD.sqlite` | *DB Browser for SQLite* or Python |

Text cells that start with `=`, `+`, `-` or `@` get a leading apostrophe (`'`) in the CSV exports, so spreadsheet
programs don't run them as formulas.

The files go to your laptop's **Downloads** folder. **They contain personal data about other people: keep them
private**, don't put them on shared drives or in mail, and delete them when you no longer need them.

**On a phone:** better do exports on the laptop. A phone cannot open the `.sqlite` file anyway. On an **iPhone**,
Safari saves downloads to **Files → iCloud Drive → Downloads** by default, which uploads them to Apple's cloud and
your other Apple devices. To keep them on the phone, first set **Settings → Apps → Safari → Downloads → On My
iPhone**. On **Android** they go to **Files → Downloads**. Delete the files on the phone when you are done.

### F4. Health check

**Do:**

```bash
sudo elmctl doctor
```

**You should see:** a list of `✓` lines: settings file is private, `ELM_SITE_URL is set`, `ELM_SITE_USERNAME is set`,
`ELM_SITE_PASSWORD is set`, `ELM_ADMIN_PASSWORD_HASH is set`, `ELM_SECRET_KEY is set` (values are never shown),
collection switched on, interval, timer and next run, last snapshot ok, dashboard answering, disk space, database
size, backups, Tailscale, firewall, sleep disabled, clock synchronised. Some `!` warnings are normal on the first day,
for example `no local backup yet (the first one runs at 04:10)`.

**If not:** every `✗` or `!` line has a *How to fix* hint below it.

### F5. Reboot test

**Do:**

```bash
sudo reboot
```

Your SSH session closes. Wait about 2 minutes, then in PowerShell:

```powershell
ssh myuser@192.168.1.57
```

```bash
sudo elmctl doctor
```

**You should see:** the same `✓` lines as before. The dashboard works again without you doing anything (you may need
to sign in again if you didn't tick *Keep me signed in*). If the USB disk was set up, the external backup disk line
says `mounted`.

**Optional power-cut test:** pull the power cable, wait 10 seconds, plug it back in, **don't** press the power button.
The Lenovo should switch on by itself; if not, repeat [B1](#b1-bios-switch-on-again-by-itself-after-a-power-cut).

### F6. Delete the browser recordings (HAR files)

Once everything runs, **delete the browser recordings (`.har` files) that were made of the Elmonium website while the
tracker was being developed** from your OneDrive, and then empty the OneDrive recycle bin (on the OneDrive website:
**Recycle bin → Empty recycle bin**) and the Windows Recycle Bin. A login recording contains your Elmonium password in
plain text. Search OneDrive for `*.har` to find them.

---

## G. Everyday use

Connect from PowerShell with `ssh myuser@192.168.1.57` (the home-network address), then use these commands. (From a
personal device that runs Tailscale you can also use the Tailscale name from the summary, for example
`ssh myuser@lenovo`. The company laptop has no Tailscale, so use the home-network address there.)

### Control: status, pause, resume, interval, run, doctor

| What | Command |
|---|---|
| Show state, interval, next and last runs | `sudo elmctl status` |
| Full health check with fix hints | `sudo elmctl doctor` |
| **Stop all collection** (the off switch) | `sudo elmctl pause` |
| Start collecting again | `sudo elmctl resume` |
| Change how often it runs (minutes) | `sudo elmctl interval 30` |
| Take one snapshot now | `sudo elmctl run` |
| Set a new admin username / password | `sudo elmctl admin-password` |
| Show the update command | `sudo elmctl update` |

- **Pause** stops a running snapshot and switches the timer off. Nothing contacts Elmonium until you resume, also
  after restarts. The dashboard keeps working and shows *Collection paused*. `sudo elmctl run` is refused while
  paused.
- **Interval:** `5`, `10`, `15`, `20`, `30`, `60` (default), `120`, `180`, `240`, `360`, `480`, `720`, `1440` (once a
  day).
- Don't edit `/etc/systemd/system/elm-tracker.timer` by hand: `elmctl` rewrites it. If you edit `ELM_PAUSED` or
  `ELM_INTERVAL_MINUTES` in `.env` directly, run `sudo elmctl apply` afterwards.

### Change the admin password

**Do:**

```bash
sudo elmctl admin-password
```

It asks `Admin username [admin]:` (**Enter** keeps the current one; letters, digits and `. _ @ -` only), then
`New admin password (at least 10 characters, not shown):` and `Type it again:`. It saves only the hash and restarts
the dashboard.

**You should see:** `Admin login saved for user 'admin'. Everyone who was signed in must sign in again.` All devices
are signed out; sign in again with the new password.

**If not:** `Too short` or `The two passwords are different`: it asks again. `elmctl: run with sudo`: put `sudo` in
front.

### Change the Elmonium address, username or password

Run the wizard again and answer **n** at *Keep these settings?*:

```bash
cd ~/elmonium && sudo bash deploy/setup.sh
```

Type the new values; press **Enter** to keep a value or password you don't want to change. Then test with
`sudo elmctl run` and `sudo elmctl status`. (Don't put passwords on a command line, and don't edit `.env` with an
editor unless you know dotenv quoting rules: the wizard quotes values safely for you.)

### Command-line reports

The app folder belongs to the `elm` user, so reports run as that user. Add a shortcut once: run `nano ~/.bashrc`, add
this line at the end, save with **Ctrl+O, Enter**, exit with **Ctrl+X**, then run `source ~/.bashrc`:

```bash
elm() { sudo -u elm sh -c 'cd /opt/elm-online-tracker && exec .venv/bin/python -m elm_tracker.report "$@"' elm "$@"; }
```

Then for example:

```bash
elm summary
elm hours --days 7
elm top --days 30 --gender F
elm profile <uid>
```

For spreadsheets, the **Data** page in the dashboard ([F3](#f3-the-data-page-exports)) is easier.

### Logs

| What | Command |
|---|---|
| Last collection runs | `journalctl -u elm-tracker -n 50 --no-pager` |
| Dashboard (sign-ins, errors) | `journalctl -u elm-web -n 50 --no-pager` |
| Backups | `journalctl -u elm-backup -n 20 --no-pager` |
| Follow live (stop with Ctrl+C) | `journalctl -u elm-tracker -f` |
| Setup wizard record | `sudo less /var/log/elm-setup.log` (quit with `q`) |

### Backups and restore

- **On the Lenovo:** every day at 04:10, 7 rolling copies in `/opt/elm-online-tracker/data/backups/`
  (`elm-Mon.sqlite` … `elm-Sun.sqlite`).
- **On the USB disk** (if set up in E11): a dated copy every day in `/mnt/elm-backup/elm-backups/`
  (`elm-2026-12-21.sqlite`); the newest 60 are kept.
- **On your laptop:** download the full database from the **Data** page whenever you like.

Make a backup now: `sudo systemctl start elm-backup`. List them:

```bash
sudo ls -lh /opt/elm-online-tracker/data/backups/ /mnt/elm-backup/elm-backups/
```

**Restore a backup** (replace `elm-Mon.sqlite` with the copy you want):

```bash
sudo elmctl pause
sudo systemctl stop elm-web
sudo -u elm sh -c 'cd /opt/elm-online-tracker/data && cp elm.sqlite elm.sqlite.before-restore'
sudo -u elm sh -c 'cd /opt/elm-online-tracker/data && for f in elm.sqlite-wal elm.sqlite-shm; do [ ! -e "$f" ] || mv "$f" "$f.before-restore"; done'
sudo -u elm cp /opt/elm-online-tracker/data/backups/elm-Mon.sqlite /opt/elm-online-tracker/data/elm.sqlite
sudo systemctl start elm-web
sudo elmctl resume
```

The fourth line moves any leftover `elm.sqlite-wal` / `elm.sqlite-shm` files aside (they exist after a crash or power
cut). If they stayed, the database would replay old changes onto the restored copy and could become damaged. From the
USB disk, use `/mnt/elm-backup/elm-backups/elm-2026-12-21.sqlite` in the fifth line instead.

**Copy a backup to Windows** without the dashboard (PowerShell on the laptop):

```powershell
scp myuser@192.168.1.57:/mnt/elm-backup/elm-backups/elm-2026-12-21.sqlite .
```

(`/opt/elm-online-tracker/data` is readable only by `elm`. To download from there, first copy the file to your home
folder on the Lenovo: `sudo cp /opt/elm-online-tracker/data/backups/elm-Mon.sqlite ~/ && sudo chown $USER ~/elm-Mon.sqlite`,
then `scp myuser@192.168.1.57:elm-Mon.sqlite .` – and delete `~/elm-Mon.sqlite` afterwards.)

### Update to a new version

When new code has been pushed to GitHub:

```bash
cd ~/elmonium && git pull && sudo bash deploy/setup.sh --update
```

**You should see:** `git pull` lists the changed files, then the wizard runs **without questions** in 5 steps
(computer check, packages, checking your settings, installing, final check): it keeps your settings, reinstalls the code, Python packages and services, restarts them and runs `elmctl doctor`, ending with
`Update finished. Settings and data were kept.` If an old installation still had a plain dashboard password, the
update converts it to an admin password hash and removes the plain text.

If `git pull` says `Already up to date.`, there is nothing new. (`sudo elmctl update` prints the command if you forget
it.) After an update, refresh the dashboard page in the browser (**Ctrl+F5**).

### Uninstall

This removes the app, its services and **all collected data**. Download the database from the Data page first if you
want to keep it.

```bash
sudo systemctl disable --now elm-tracker.timer elm-tracker.service elm-web.service elm-backup.timer
sudo rm -f /etc/systemd/system/elm-tracker.* /etc/systemd/system/elm-web.service /etc/systemd/system/elm-backup.*
sudo systemctl daemon-reload
sudo rm -f /usr/local/bin/elmctl /usr/local/bin/elm-backup
sudo rm -rf /opt/elm-online-tracker
sudo userdel elm
rm -rf ~/elmonium ~/.ssh/elmonium_deploy ~/.ssh/elmonium_deploy.pub
```

If you set up the USB disk: the copies in `/mnt/elm-backup/elm-backups/` stay on the disk. To stop mounting it, run
`sudo nano /etc/fstab` and delete the line that contains `/mnt/elm-backup` (and the comment line above it). Finally,
delete the `lenovo` deploy key on github.com (repo **Settings → Deploy keys → Delete**).

---

## H. Troubleshooting

Run `sudo elmctl doctor` first: most problems show up there as `✗` with a fix hint.

| Where / symptom | What it means | Fix |
|---|---|---|
| **SSH:** `Connection timed out` | Wrong address, other network, or company VPN | Check `hostname -I` at the Lenovo; disconnect the VPN; be on the same network as the Lenovo |
| **SSH:** `Connection refused` | SSH server not installed | At the Lenovo: `sudo apt install -y openssh-server` |
| **SSH:** `REMOTE HOST IDENTIFICATION HAS CHANGED` | Ubuntu was reinstalled | PowerShell: `ssh-keygen -R 192.168.1.57`, then connect again |
| **SSH:** stopped working one day | The address changed (no DHCP reservation) | Find the new address: run `hostname -I` at the Lenovo's console, or look for the Lenovo in your router's device list. Then set up [B3](#b3-give-the-lenovo-a-fixed-address-recommended) so it doesn't change again. (`ssh myuser@lenovo` with the Tailscale name works only from a device that runs Tailscale, not from the company laptop.) The firewall always allows SSH. |
| **Clone / pull:** `Permission denied (publickey)` | Deploy key missing, on another repo, or wrong file name | `cat ~/.ssh/elmonium_deploy.pub` and repeat [D2](#d2-add-the-deploy-key-on-githubcom-in-the-browser); check the key is on `tortod/elmonium`. For `git pull`, check you are in `~/elmonium` |
| **Clone:** fingerprint doesn't match | Connection intercepted, or a typo while comparing | Answer `no`. Try another network; compare again with GitHub's page |
| **Wizard:** `This wizard needs administrator rights` | Started without `sudo` | `cd ~/elmonium && sudo bash deploy/setup.sh` |
| **Wizard step 1:** `✗ Cannot open github.com` / `pypi.org` | No internet or DNS problem | `ping -c 3 github.com`; check the cable / router; run the wizard again |
| **Wizard step 1:** `! clock not synchronised` | The clock is wrong; HTTPS and statistics suffer | Usually fixes itself within minutes. Check `timedatectl` for `System clock synchronized: yes` |
| **Wizard step 2:** waits long, or `Could not get lock /var/lib/dpkg/lock` | Ubuntu is installing its own updates | Wait (the wizard waits up to 15 minutes), then run it again |
| **Wizard:** any other `✗` line | See its *How to fix* line | Fix, then run the wizard again; it keeps what is done. Details in `sudo less /var/log/elm-setup.log` |
| **Collection:** `login_failed` | Elmonium did not accept your Elmonium username / password | Check them by signing in on the Elmonium website in the browser; then [change them](#change-the-elmonium-address-username-or-password) |
| **Collection:** `login_backoff` | 3 failed logins in a row; waits 6 hours to protect your account | Fix the password; it resumes by itself |
| **Collection:** `ELM_SITE_URL is not set` | The Elmonium address is missing in `.env` | Run the wizard again and enter the Elmonium address |
| **Collection:** `error` / `layout changed` | Elmonium unreachable, wrong address, or Elmonium changed its pages | `journalctl -u elm-tracker -n 100 --no-pager`. A layout change needs a code update |
| **Dashboard:** `Wrong username or password` | Wrong admin username or password | Username is case-sensitive. Forgot it? `sudo elmctl admin-password` |
| **Dashboard:** `Too many attempts. Try again in N minutes.` | 5 wrong passwords from your device within 15 minutes | Wait 15 minutes. Or reset with `sudo elmctl admin-password` (restarting the dashboard also clears the lock) |
| **Dashboard:** `Admin login not configured: run sudo elmctl admin-password` (503) | No admin password hash or secret key in `.env` | `sudo elmctl admin-password`; or run the wizard again |
| **Dashboard:** signed out unexpectedly | The 12-hour session ended, the admin password was changed, or the browser deleted cookies | Sign in again; tick *Keep me signed in for 30 days* on your own devices |
| **Dashboard:** page doesn't load at all | Service down, wrong address, or firewall | `systemctl status elm-web`; `journalctl -u elm-web -n 30 --no-pager`; check the address; `curl -s http://127.0.0.1:8080/healthz` should print `{"ok":true}`; `sudo ufw status` should list port 8080 |
| **Dashboard:** works at home, not on the phone | Tailscale is off on the phone, or a different account | Switch Tailscale on; same account on both; use the `100.x.y.z` address |
| **Dashboard:** shows *Collection paused* | You paused it | `sudo elmctl resume` |
| **Dashboard:** no "Open on Elmonium" link on profiles | The Elmonium address is not set | Run the wizard again and enter the Elmonium address |
| **Tailscale:** wizard waits at the login link | The link was not opened or approved | Open it, sign in, click **Connect**. Or Ctrl+C and run the wizard again |
| **Tailscale:** `http://lenovo:8080` doesn't open | The Lenovo has another name (use the name from the summary, see C1), MagicDNS off, or Tailscale off on that device | Use the `100.x.y.z` address (`tailscale ip -4` on the Lenovo) |
| **USB disk:** doctor says not mounted | Disk unplugged, or slow to start | Plug it in, then `sudo mount -a`; check with `mountpoint /mnt/elm-backup` |
| **USB disk:** not in the wizard's list | Not detected, or not an external disk | Replug, wait 10 s, check `lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINT,TRAN`, run the wizard again |
| **USB disk:** NTFS won't mount ("dirty" / "hibernated") | Windows didn't release it (Fast Startup) | Connect it to Windows, use **Eject**, turn off Fast Startup; then `sudo mount -a` on the Lenovo |
| **Clock / times wrong** in the dashboard | Wrong time zone or no time sync | `timedatectl`; run the wizard again and pick the right time zone at step 4 |
| `elmctl: command not found` | The app is not installed yet | `cd ~/elmonium && sudo bash deploy/setup.sh` |

Still stuck? Look at `/var/log/elm-setup.log` (`sudo less /var/log/elm-setup.log`). It contains no passwords, so you
can share it when asking for help (it does contain the Elmonium address).

---

## Appendix: install without GitHub (tarball + scp)

Use this only if the Lenovo cannot reach GitHub. You copy the code from the laptop instead.

**Do (PowerShell on the laptop):** go to the folder with your local copy of the repo (the folder that contains
`deploy`, `elm_tracker`, `INSTALL.md`), then pack the committed files and copy them over. `git archive` takes only
files that are in git, so no `.env`, data or `.har` files can slip in:

```powershell
cd "$env:USERPROFILE\path\to\elm-online-tracker"
git archive --format=tar.gz --prefix=elmonium/ -o "$env:TEMP\elmonium.tgz" HEAD
scp "$env:TEMP\elmonium.tgz" myuser@192.168.1.57:~/
ssh myuser@192.168.1.57
```

**Do (on the Lenovo):**

```bash
rm -rf ~/elmonium && tar xzf ~/elmonium.tgz -C ~ && rm ~/elmonium.tgz
cd ~/elmonium && sudo bash deploy/setup.sh
```

**You should see:** the same wizard as in [part E](#e-run-the-setup-wizard). Continue from there.

**To update** later, repeat both blocks, but run `sudo bash deploy/setup.sh --update` instead. Your settings and data
in `/opt/elm-online-tracker` are kept. (Uncommitted changes on the laptop are not included: commit first.)
