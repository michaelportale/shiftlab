# Design

> Product design from 2026-09-22, saved from an unpublished draft and only partly built. `docs/ARCHITECTURE.md` describes what is built.

Settled 2026-09-22, after a week of verifying mechanisms without ever
specifying the product. This is the spec the daemon and UI are built to.

## What it does

One recurring nightly block. Roughly 22:30 to 07:00. Nothing else fires on its
own.

Apps are **hidden, never deleted**. They come back with all their data when the
window ends. Nothing is re-downloaded, nothing is re-logged-into.

## The three rules

1. **Locked means locked.** Once the window starts it runs to the end. Not
   endable from the phone, and not from the Mac either. That is the entire
   point: the version that can be turned off at 23:40 is not worth building.
2. **There is an emergency exit, documented and slightly awkward.** A single
   command on the Mac. Not exposed in the UI, because a button is something you
   press at 1am and a command you have to look up is not.
3. **Controlled from a Mac menu bar app.** State visible at a glance without
   typing anything. The CLI remains the real interface underneath.

## The hard part: the Mac is a laptop

A nightly schedule needs the Mac awake at 22:30 to push the profile, and awake
at 07:00 to remove it. A closed laptop means the block silently never starts,
which is the worst possible failure for a commitment device.

Three mitigations, in order of how much they buy:

### 1. Scheduled wake

```sh
sudo pmset repeat wakeorpoweron MTWRFSU 22:25:00
```

macOS wakes the Mac before the window, launchd's 60 second reconcile fires, the
profile lands. Works with the lid closed **when on power**. On battery with the
lid shut it will not wake reliably, so the practical rule is: plug the laptop in
at night, which most people do anyway.

### 2. Profile self-expiry, UNVERIFIED

A configuration profile can carry `RemovalDate` or `DurationUntilRemoval`. If
those work, iOS removes the profile by itself at 07:00 and the morning unblock
needs no Mac at all. That would halve the exposure to a sleeping laptop.

Credible reports say `DurationUntilRemoval` does not fire, and an Apple
developer forum thread on it is unresolved. **Assume it does not work until we
watch a profile disappear on its own.** This is now worth testing properly,
because it changes the reliability story.

### 3. Wireless control

Check 07 is no longer optional. If the daemon can only reach the phone over USB,
the nightly window requires the phone to be cabled to the Mac every night. Over
Wi-Fi it just needs to be on the same network.

Last run: Bonjour discovery worked, the lockdown session failed only because
duplicate candidates meant `--udid` was required. That fix is written and
untested. **Retest as soon as the phone is supervised again.**

## Failure behavior

| Situation | What happens |
| --- | --- |
| Mac asleep at 22:30 | With scheduled wake, it wakes and fires. Without, the window is missed |
| Mac asleep at 07:00 | Apps stay hidden until the Mac next reconciles. Annoying, not harmful |
| Phone off the network | `reassert = true` re-pushes when it reappears, so leaving is not a bypass |
| Mac dies entirely | See docs/RECOVERY.md. This is why the supervision identity lives in a password manager and on a second machine |
| Profile removed out of band | Re-asserted on the next reconcile |

Deliberately: the failure mode is **stuck blocked**, never **silently
unblocked**. Wrong in the safe direction.

## Menu bar app

Python with `rumps`, same venv, no new language and no new runtime. It shells
into the existing CLI rather than duplicating logic.

Shows:

- current state, blocked or clear
- if blocked, when it ends, and whether it is locked
- next scheduled window
- whether the phone was reachable on the last reconcile, which is the thing that
  silently breaks

Offers:

- start an ad hoc block (not in the spec, but free once the CLI exists)
- open the log
- **no unblock button while locked.** By design.

## Still to do

1. Erase, supervise, skip the restore. Still the prerequisite for everything.
2. Retest check 07 wireless with `--udid`. Now load-bearing.
3. Test `RemovalDate` and `DurationUntilRemoval` honestly. Changes the design if
   they work.
4. Build the blocklist from the real inventory. One list, `night`.
5. Set up scheduled wake.
6. Build the menu bar app.
