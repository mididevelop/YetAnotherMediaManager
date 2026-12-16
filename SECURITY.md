# Security Policy

## Supported versions

YAMM is developed by one person. Security fixes go into the next release only; older
versions are not patched. Please check that the problem still exists in the
[latest release](https://github.com/mididevelop/YetAnotherMediaManager/releases/latest)
or on `main`.

## Reporting a vulnerability

**Please do not report security problems in public issues, pull requests or
discussions.**

Report them privately through GitHub instead:
[Security → Report a vulnerability](https://github.com/mididevelop/YetAnotherMediaManager/security/advisories/new).
Only the maintainer sees the report.

Please include:

- the affected version (release tag or commit) and how YAMM runs (container or native,
  operating system)
- the component involved, e.g. the web server (`yamm-thumbnails`), the upscale agent
  (`yamm-upscale-agent`), the backup or the import
- steps to reproduce, or a proof of concept
- what an attacker gains, and what they need for it (network access, a password,
  a prepared file in a media folder, …)

## What to expect

This is a spare-time project, so answers are best effort:

- a first answer within about two weeks
- a fix or a decision after that, depending on severity and effort
- credit in the release notes once a fix is released, unless you prefer not to be named

Please give a reasonable time for a fix before publishing details.

## Security model

YAMM is made for one person or one household. Some behaviour is intended and not a
vulnerability by itself:

- **Local by default.** The web server listens on `127.0.0.1:8001`, PostgreSQL on
  `127.0.0.1:5432`, the upscale agent on `127.0.0.1:8010`. Opening them to the network
  is an explicit setting (see README, "Access from other devices").
- **One shared password, no accounts.** Everyone who knows the password (HTTP Basic,
  `<ThumbnailViewer> Password`) can do everything, including deleting images. Without a
  password nobody who reaches the server is stopped; the server warns about this at
  start when it listens beyond localhost.
- **No HTTPS of its own.** Without a reverse proxy that adds HTTPS, the password and
  images cross the network unencrypted.
- **Default database password.** The setup templates use `yamm`/`yamm`, which is fine
  only while PostgreSQL listens on localhost.
- **Upscale agent token.** The agent accepts every request unless
  `<Upscaler> AgentToken` is set on both sides; set it whenever the agent listens beyond
  localhost.
- **Media files are trusted input to some degree.** Images, videos, PDFs and PSDs are
  decoded by Pillow, PyAV/FFmpeg, pypdfium2 and similar libraries. Problems in those
  libraries should go to their projects; tell us if YAMM uses them in an unsafe way or
  should update them.

Still in scope, for example: getting past the password, changing data from another web
site (the cross-site check), reading or writing files outside the media roots and YAMM's
own folders, running commands through crafted input, or leaking the password or tokens.
