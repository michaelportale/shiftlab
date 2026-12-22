# Architecture decision

> Research and decision from 2026-09-22, saved from an unpublished draft. Where it differs from `2026-09-22-product-design.md` (the menu bar tool), this one is later. `docs/ARCHITECTURE.md` describes what is built.

Four research passes, 2026-09-22. Everything here is sourced; the open items
are marked.

## The finding that changes the shape of the problem

**iOS has no recurring scheduling of any kind.** Confirmed against
`apple/device-management` at Release-v27.0, not inferred: no payload takes a
time window, no DDM activation can be predicated on wall-clock time (there is no
time status item to predicate on, and predicates re-evaluate on device-state
change, which the passage of time is not), and `com.apple.applicationaccess` has
no date input anywhere in its 4,932 lines.

Apple built exactly the primitive we want, twice, and shipped neither to iOS:
`com.apple.familycontrols.timelimits.v2` has literal `weekday-curfew` start/end
keys, macOS only. `com.apple.configuration.services.background-tasks` hands
launchd job definitions to the device, macOS only. This is deliberate.

**But one half is free.** `RemovalDate` and `DurationUntilRemoval` are top-level
Configuration keys, and crucially **neither is supervised-only** (unlike
`PayloadRemovalDisallowed` eleven lines above them in the same schema file,
which is annotated `supervised: true`). If they fire, iOS removes the profile by
itself.

So the best achievable split is:

| Edge | Who does it |
| --- | --- |
| 22:30 block | Host, every night. Irreducible |
| 07:00 unblock | **iOS, natively, via `RemovalDate`** |

That halves the scheduling burden and, more importantly, means a host failure at
07:00 is impossible rather than merely unlikely.

**There is no way to pre-load a week.** A profile takes effect the instant it
installs; there is no `NotBefore`, `ValidFrom` or `StartDate` anywhere in the
schema. Seven stacked profiles with staggered `RemovalDate`s produce a monotonic
staircase that only ever loosens, never a square wave.

### Evidence on whether expiry actually fires

**For:** Apple's own diagnostic logging profiles, distributed from
developer.apple.com and installed through the same manual MCInstall path we use,
set both keys and make a user-facing promise in their consent text: *"This
profile will expire after 3 days."*

**Against:** Apple Developer Forums thread 774996, a specific reproducible-
sounding report that `DurationUntilRemoval` never fires, on both MDM and
Configurator delivery, on a supervised device. Zero replies, no DTS response.

**Mitigation:** set `RemovalDate` as an absolute timestamp AND
`DurationUntilRemoval` as a secondary, which is exactly what Apple's own profiles
do. Earliest wins. Then test it, which is check 12.

## The finding that kills the current plan

**A closed-lid MacBook cannot be relied on for this.** Three independent
failures, any one fatal:

1. A lid-closed scheduled wake is a **dark wake lasting 15 to 60 seconds**.
   Measured: 21s, 22s, 6-15s in real logs; Apple DTS says "Maintenance Sleep
   within a minute". A lockdown session plus a profile install does not reliably
   fit, and the machine re-sleeps mid-run.
2. Whether launchd even *launches* a `StartCalendarInterval` job with the lid
   closed is disputed. A developer's testing on macOS 15/26 reports jobs do not
   run at all until the lid is opened. Apple DTS (Quinn): *"launchd doesn't
   guarantee anything about the power state of the system when it starts your
   job."*
3. `caffeinate` **cannot** hold a closed-lid MacBook awake. That is a macOS
   restriction, not a tool limitation.

And launchd catch-up is a trap, not a safety net: it coalesces N missed
intervals into **one** run, and fires it into a dark wake where it gets killed
with no error. There is a well-documented post-mortem of exactly this failure
shape (orca #22286) where every sleep-killed run was recorded as a success.

Also worth knowing: `pmset repeat` supports **exactly one** power-on event. We
now only need one, because 07:00 is handled by `RemovalDate`. Lucky fit.

## Options for the 22:30 edge

| Option | Reliability | Cost | Keeps the lock? |
| --- | --- | --- | --- |
| MacBook, lid closed, pmset wake | **Poor**, see above | £0 | yes |
| MacBook, clamshell on AC + display or HDMI dummy plug | **Good**, Apple-supported full wake | ~$8 | yes |
| Always-on Mac mini or Raspberry Pi on the LAN | **Good** | $50-80 once | yes |
| Commercial MDM + cron anywhere | **Best**, APNs reaches the phone on cellular | ~$30/yr | **no, see below** |
| Self-hosted NanoMDM | Best, if you could run it | $175-190/yr | no |

### Why not self-hosted MDM

It is architecturally the right answer and it is gated on a certificate we
probably cannot get. An APNs MDM push certificate requires an Apple-granted MDM
Vendor CSR Signing Certificate. Apple's current help page says the Developer
Program (not just Enterprise) is nominally sufficient, but there is no
self-service path and no confirmed report of an *individual* account being
granted one. mdmcert.download still exists and still states plainly that "Apple
specifically excludes individual use and personal devices". Plus two separate
annual certificate renewals, either of which silently breaks everything.

### Why not commercial MDM, despite being the most reliable

SimpleMDM is ~$30/yr, holds the vendor cert for you, enrolls an
already-Configurator-supervised phone by link while **keeping** supervised
capabilities, and exposes assign/unassign as two HTTP calls that a cron
anywhere can make. It genuinely removes the laptop from the loop and works when
the phone is on cellular.

**It also weakens the thing the project exists for.** Profiles delivered by MDM
are removed when the MDM enrollment is removed, and on a non-ABM device the
enrollment is user-removable from Settings in two taps. Our keybag-installed
profile has no Remove button at all; check 10 proved that. So the commercial
route trades the lock for reliability, which is the wrong trade for a
commitment device.

(`allowUIConfigurationProfileInstallation: false` might close that hole. Apple
documents it as blocking *installation*; neither Apple source says it blocks
removal. Unverified, and worth an experiment if reliability ever wins out.)

## Decision

**Phase 1, now, ~$0.** `RemovalDate` handles 07:00. The MacBook handles 22:30,
run on AC, and the phone on its cable next to it overnight. Accept that a night
can be missed; the menu bar tells you when it was. Worst case is a missed block,
never a stuck phone.

**Phase 2, if the habit sticks.** Move the 22:30 job to an always-on host on the
LAN. A Raspberry Pi is $50-80 once, runs the identical pymobiledevice3 script,
keeps the keybag lock, involves no third party and no subscription. That is the
end state.

Deliberately not doing: self-hosted MDM, commercial MDM, or trusting a
closed-lid pmset wake.

## Front end: a SwiftBar plugin

One executable Python file that prints a menu. No app bundle, no code signing,
no packaging step, no launch-at-login plumbing.

It also solves a constraint we would otherwise have hit hard: **a launchd daemon
cannot post a macOS notification at all.** `UNUserNotificationCenter` throws
`bundleProxyForCurrentProcess is nil` in any non-bundled process, and Apple DTS
has confirmed twice that LaunchAgents and CLI tools are unsupported callers.
Apple's own recommended pattern is agent-does-work, bundled-app-posts-notice.
SwiftBar is an already-signed, already-running bundle, so
`open -g "swiftbar://notify?..."` gets us "the block did not start" banners for
free.

State updates push rather than poll: the daemon calls
`open -g swiftbar://refreshplugin?name=shiftd` after each atomic write, the
filename interval catches anything missed, and `refreshOnOpen` means the menu
you are looking at was computed when you opened it.

The "no unblock while locked" rule becomes `if not locked:` around one print,
which is the least error-prone form of it. **The menu is an affordance, not the
lock.** `shiftd unshift` must refuse on its own.

Rejected: rumps (PyPI frozen at 2022, notifications built on an API deprecated
at Big Sur, and a bare python process is exactly the "unusual process
configuration" that broke status items on macOS 26), SwiftUI MenuBarExtra
(correct technology, but owning an Xcode project forever to render five strings
is a worse trade than the rest of the project), Platypus, Electron.

## Open items, in priority order

1. **Does `RemovalDate` fire?** Check 12. Testable today, on the current
   unsupervised phone. Then retest across a reboot, and across the phone being
   powered off over the removal time.
2. **Does keybag silent install work over Wi-Fi lockdown**, as opposed to USB?
   Undocumented. Decides whether the phone must be cabled.
3. **Does a sleeping iPhone answer over Wi-Fi lockdown at all?** Reports say it
   often does not. Keeping it on a charger helps.
4. Does `allowUIConfigurationProfileInstallation: false` block removal as well
   as installation? Only matters if the MDM route is revisited.
