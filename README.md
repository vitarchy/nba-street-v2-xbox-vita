# NBA Street Vol. 2 for PS Vita (Xbox version, native recompilation)

A native PS Vita port of **NBA Street Vol. 2** (2003), made by statically recompiling the
original **Xbox** version to ARM with
[xboxrecomp](https://github.com/sp00nznet/xboxrecomp). It is not an emulator: the
game's code runs natively on the Vita, with its graphics, sound, movies and saves
rebuilt for the console.

> **Not the same as [nba-street-showdown-vita](https://github.com/vitarchy/nba-street-showdown-vita).**
> That one is a port of the **PSP** game, NBA Street Showdown. This one is **NBA Street Vol. 2**, the **Xbox**
> game. They need different game files, and both can be installed at the same time.

> **You need your own copy of the game.** This repository contains no game file,
> no executable from the disc and no recompiled game code. The VPK on the
> Releases page holds the port, with the game's code translated to ARM, but no
> file of the game: it reads everything else from your own copy and does nothing
> without it.

| | |
|---|---|
| ![Rucker Park](screenshots/rucker.jpg) | ![Mosswood](screenshots/mosswood.jpg) |
| ![The Cage](screenshots/cage.jpg) | ![Greenlake](screenshots/greenlake.jpg) |

## Features

- **Targets 60 fps**, with the picture capped at 60. What was measured on a real Vita is in
  [Performance](#performance).
- **Native resolution, 960x544**, with 2x multisampling (MSAA).
- **All 11 courts**, every mode, created ballers and saves.
- **Texts in English and French**, the two languages of the European disc. The game starts in
  French on a console in French, and in English on any other.
- Menus and loading screens over the whole widescreen picture.
- **HD texture pack** (separate download, see below; install it for the port to work as intended): courts, balls,
  jerseys, scoreboard and menus upscaled with AI. The players' faces are the game's own.
- **The Vita's buttons** in the menus, the scoreboard, the loading screens and the controls screen, with or
  without the pack.

## What you need

- A PS Vita with HENkaku / Ensō and
  [VitaShell](https://github.com/TheOfficialFloW/VitaShell). It has only been tested on a
  PCH-1000; nobody has tried it on a PS TV yet.
- **`libshacccg.suprx`**, the Vita's shader compiler, in `ur0:data/` (or
  `ur0:data/external/`). Every vitaGL port needs it, so if you have played other
  ports you most likely have it already. If not, get it from your own console with
  [ShaRKBR33D](https://github.com/Rinnegatamante/ShaRKBR33D).
- **Your own copy of NBA Street Vol. 2 for the original Xbox, European version.** Other regions
  and the PSP, PS2 and GameCube versions do not work: the port checks the game's
  executable at start-up and tells you if yours is a different one.
- **About 2.4 GB free** on `ux0:`: 2.1 GB for the game and 0.3 GB for the HD texture pack.
  `uma0:` and `imc0:` are not looked at.
- **For the best speed:** the processor at **500 MHz**, with an overclocking plugin, and
  **CapUnlocker**, which gives the game the Vita's fourth core. Everything below was
  measured with both. Expect it to be slower without them.

### Getting the files

The port reads the files of the disc, not the disc image. On a computer, take them out
of your own dump with [extract-xiso](https://github.com/XboxDev/extract-xiso):

```
extract-xiso "NBA Street Vol. 2.iso"
```

You get a folder with **`default.xbe`**, some more files and folders like `anim`, `fe`, `music`,
`speech` and `xf`. The port needs all of it.

## Installation

1. **Install the port.** Download `nba-street-v2-xbox-vita-1.0.vpk` from the
   [Releases](../../releases) page, copy it to the Vita and open it in VitaShell to
   install it.
2. **Copy the game's files** to **`ux0:data/nbastreetv2/`** (create the folder if it is
   not there): everything extract-xiso gave you, so that `default.xbe` is directly in it.
3. **Install the HD texture pack**, as explained below.
4. **Start the game** from its bubble.

The port prepares some graphics the first time they are shown and keeps them, so the first
matches can hitch. It goes away by itself.

### HD texture pack

**Please install it: the port is meant to be played with it.** It is how it was tested and measured.

A separate download, `nba-street-v2-xbox-vita-hd-textures-1.0.zip`. It is not kept in this
repository: the links (Google Drive, and MEGA) and its SHA-256 are in the notes of each release.
If you hit MEGA's download limit, use the Google Drive one.

1. Copy the zip to the Vita and open it in VitaShell.
2. Copy the **`nbastreetv2`** folder inside it, go to **`ux0:data/`** and paste. It merges
   with yours; none of the game's files are overwritten.

It adds two files, `hd.pak` and `hd.lst` (310 MB), and they go together. Delete them to
play without the pack.

Without it the pictures are the game's own, with the Vita's buttons in place of the Xbox pad's.

When everything is in place, `ux0:data/nbastreetv2/` looks like this:

```
ux0:data/nbastreetv2/
├── default.xbe       from your disc
├── anim/, fe/, xf/... from your disc
├── hd.pak, hd.lst    the HD texture pack
├── env.txt           options (optional)
├── UDATA/, TDATA/    your saves
└── boot.log          the log of the last run
```

### If something goes wrong

| What you see | What to do |
|---|---|
| "default.xbe is missing" | Copy it to `ux0:data/nbastreetv2/`, not to a folder inside it |
| "The game's data is missing" | Copy every file and folder of your disc next to `default.xbe` |
| "This default.xbe is not the one of NBA Street Vol. 2 for Xbox, European version" | Your copy is of another region or has a modified executable |
| "libshacccg.suprx is not installed" | Get it with ShaRKBR33D (see [What you need](#what-you-need)) |
| Black screen, or it stops while loading | A copy cut short leaves files missing: compare the files on the card with yours, names and sizes, and copy what differs |
| It runs slow | Check that the processor is at 500 MHz and that CapUnlocker is installed |

## Controls

| Vita | Xbox pad |
|---|---|
| Sticks, D-pad | The same |
| Touch the screen, left half / right half | Press the left stick / the right stick |
| Cross / Circle / Square / Triangle | A / B / X / Y |
| L / R | Left trigger / Right trigger |
| START / SELECT | START / BACK |
| Rear touch pad, left half / right half | White / Black |

What each one does in a match is in the game's own controls screen, in the options.

## Performance

On a PCH-1000 at **500 MHz** with **CapUnlocker** and the HD texture pack, capped at 60 fps,
with the buttons pressed by a script:

- **Eight matches of NBA Challenge in a row** in Greenlake: of 285 stretches of play, about five seconds
  each, the average was **59.9 fps**; 3 were under 59, and the lowest was 55.3.
- **Without the cap**, to see what is to spare: one short match in each of the 11 courts. The lowest stretch
  was 63.6 fps, in Rucker Park, the heaviest one, and between 67 and 83 in the others.

The menus are not counted: they can drop to 50 or so for a moment while they load.

## Options

Lines of a text file, `ux0:data/nbastreetv2/env.txt`. The game reads it at start-up.

| Line | Effect |
|---|---|
| `NBA2_LANG=<n>` | Language of the texts, whatever the console's: `1` English, `4` French |

## Known issues

- The menus can drop under 60 fps for a moment while they load.
- The first matches can hitch while the port prepares its graphics.
- One player only.
- The game saves when you go back to the menu: do not close it straight after a match.
- Saves made on a real Xbox have not been tried.
- Only the European version works.

## Reporting a bug

Please attach **`ux0:data/nbastreetv2/boot.log`** and say which court, teams and mode you
were playing and what you were doing.

## How it works

- The game's x86 executable is translated ahead of time to C by xboxrecomp (16,525
  functions), prepared for the Vita by `vita/tools/postgen.py` and compiled with clang,
  link-time optimisation and a profile taken from real matches.
- The Xbox's system calls, sound and controllers are reimplemented in `vita/src/` and
  `vita/ext/`.
- The commands for the Xbox's graphics chip (NV2A) are read as the game writes them and
  drawn with [vitaGL](https://github.com/Rinnegatamante/vitaGL). Its vertex and pixel
  programs become shaders for the Vita.
- The work is split across the cores: the game, the graphics chip's commands, the drawing
  calls with the sound, and the players' animation.

## Building from source

You need Linux (or WSL), `git`, `cmake`, `ninja`, `make`, `python3` with `capstone`,
`clang` and `lld` 23 or newer (the profile in `vita/pgo` was written by LLVM 23 and an
older clang cannot read it; the script checks), and [VitaSDK](https://vitasdk.org) with
`vdpm vitaShaRK math-neon SceShaccCgExt taihen`. Then:

```sh
export VITASDK=/usr/local/vitasdk      # where VitaSDK is installed
scripts/build.sh /path/to/the/folder/with/default.xbe
```

The script checks `default.xbe`, fetches xboxrecomp and vitaGL at pinned commits, applies
the patches of this repository, translates the executable and builds
`build/nbastreetv2.vpk`.

The generated code is a translation of the commercial game: it stays in `build/` and
must not be shared.

## Made with AI

Said plainly, so nobody has to guess:

- **The port's code was written with the help of an AI assistant** (Anthropic's Claude):
  the code of this repository, the tools and most of the debugging on the console. A
  person decided what to do, played it on a real Vita and judged the results.
- **The HD texture pack was made with AI upscaling models** (Real-ESRGAN
  ncnn-vulkan with realesr-animevideov3, 4xLSDIRCompactC3 and 4xNomos8kSC).
- The game itself is EA's own code, translated to ARM by xboxrecomp.

The screenshots here were taken on the port's desktop test build, at the Vita's resolution and
with the HD pack.

## Credits and licences

- [xboxrecomp](https://github.com/sp00nznet/xboxrecomp) by sp00nz and contributors (MIT):
  the recompiler and runtime.
- [DestroyAllHumans2-Vita](https://github.com/arielxflores/DestroyAllHumans2-Vita) by
  arielxflores (MIT): another Xbox game recompiled for the Vita, and the base of this
  port's Vita side. This port would not exist without it.
- [street-nx](https://github.com/xsaja/street-nx) by xsaja (GPL-3.0): the Switch port of
  the first FIFA Street, whose notes helped with the FIFA Street ports this one grew from.
- [vitaGL](https://github.com/Rinnegatamante/vitaGL) and
  [vitaShaRK](https://github.com/Rinnegatamante/vitaShaRK) by Rinnegatamante (LGPL-3.0),
  [math-neon](https://github.com/Rinnegatamante/math-neon) (MIT),
  [SceShaccCgExt](https://github.com/bythos14/SceShaccCgExt) (LGPL-2.1).
- [xemu](https://github.com/xemu-project/xemu) (LGPL-2.1-or-later), by way of xboxrecomp.
- fdlibm, by Sun Microsystems: the sine, cosine and arc tangent in `vita/src/fastmath.c`.
- [VitaSDK](https://vitasdk.org), [VitaShell](https://github.com/TheOfficialFloW/VitaShell)
  and [vitacompanion](https://github.com/devnoname120/vitacompanion), used during
  development.

Details: [THIRD_PARTY.md](THIRD_PARTY.md); licence texts: [LICENSES/](LICENSES/). The
port's own code is under the **GNU GPL, version 3** ([LICENSE](LICENSE)): if you publish
something made with it, publish its source too.

NBA Street Vol. 2 is a trademark of its owners. This project is not affiliated with or endorsed
by Electronic Arts, the NBA, Microsoft or Sony.
