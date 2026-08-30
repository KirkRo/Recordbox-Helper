# rbmate — your DJ helper

**rbmate helps you decide when to start a transition and which track to play next.**

The app listens to the audio playing on your computer, recognises the track, and counts down to a suitable transition point. It does not control your decks and it is not meant to replace the DJ: the decision is always yours. Its purpose is to give you a timely suggestion and explain why the next track fits.

rbmate works alongside rekordbox 7, but rekordbox is not required. If your music is stored in a normal folder, rbmate can read and prepare it on its own.

> **This is a test version.** All features are currently free. Some things may still be inaccurate, especially with unusual audio devices or a large music collection. If something behaves strangely, does not work, or is unclear, please tell us. Your feedback makes the app better.

Send feedback or report a problem: [GitHub Issues](https://github.com/KirkRo/Recordbox-Helper/issues/new).

---

## Installation

1. Open the [rbmate website](https://rbmate.netlify.app) and click **Download for Windows**.
2. Run the downloaded `rbmate-setup.exe` file.
3. Follow the short installation wizard. Administrator access is not required.
4. When installation is complete, find **rbmate** in the Windows Start menu and open it.

Windows may display a SmartScreen warning the first time you run the app. This is normal for a new test application that has not yet built a reputation with Microsoft. Click **More info**, then **Run anyway**.

rbmate requires Windows 10 or Windows 11. You do not need to install Python, extra libraries, or rekordbox separately.

---

## First launch

When rbmate opens for the first time, it shows three setup steps. You can complete them right away or return later through **Settings → First launch wizard**.

### 1. Choose where your music comes from

You have two options.

- **From rekordbox.** Choose this if you already use rekordbox and have analysed your tracks there. Fully close rekordbox before reading the collection: rbmate only opens its database for reading.
- **From a music folder.** Click **Choose folder…**, select the folder that contains your tracks, then click **Use this folder**. The app will determine the available track data itself. This takes longer and the beat grid is usually less accurate than rekordbox analysis.

If you move your music to another drive or change the folder structure, read the collection again. To recognise a track, rbmate must be able to find the actual file where it expects it.

### 2. Prepare your collection

Click **Prepare** or **Do everything**. rbmate will:

1. read the list of tracks;
2. find intros, outros, phrases, and energy changes;
3. create audio fingerprints for live recognition.

The first preparation may take several minutes. Keep the window open; progress is shown on screen.

### 3. Choose what rbmate listens to

Live mode needs an audio input. It is usually called **Stereo Mix**, **Loopback**, or something similar. This kind of input sends everything playing on your computer to rbmate.

Click the device marked with a star, if one appears. If Stereo Mix is not available, the library and next-track recommendations will still work. Only recognition of the track currently playing will be unavailable.

---

## What the app can do

### Now

This is the main screen for playing. When live mode is enabled, rbmate:

- recognises the current track from audio;
- shows how much time remains until the next phrase boundary;
- highlights when it is time to begin a transition;
- suggests the next track and explains the choice using tempo, key, energy, and vocal-overlap risk.

If a track is not recognised, first check the selected audio input and playback volume. Then make sure the track file was not moved after the collection was prepared.

### Library

Use this screen to search tracks by title or artist, open a track card, and view BPM, key, length, energy, and structure. It is a useful place to prepare a set before you play.

### Folders used for recommendations

In **Settings**, you can limit recommendations to particular folders. For example, select only `AfroHouse` and `Chill House 2026` so the app does not suggest hip-hop in the middle of a house set.

Click the folders you want in the **Choose folders for recommendations** section. Click again to remove a selection. If no folders are selected, recommendations use your whole collection.

### Sessions

rbmate can record a played session and analyse its transitions afterwards. The analysis points out where the tempo drifted, the transition did not start on a phrase boundary, or two vocals overlapped. For recurring mistakes, the app suggests an exercise.

Treat early analyses as guidance, not as a rating of you as a DJ. The thresholds and wording in this test version are still being checked against real sets.

### Data

Use this screen to change the music source, read the collection again, recalculate track structure, or recreate fingerprints. Do this after a significant change to your collection: after adding a lot of music, moving folders, or reanalysing tracks in rekordbox.

### Settings

Settings contains:

- audio-input selection;
- interface language: **Русский** or **English**;
- folders used for recommendations;
- the first-launch wizard;
- technical information about your data and app version.

Your language choice is saved in settings. If you open rbmate from a tablet on the same network, the interface uses the chosen language as well.

---

## Important notes

- rbmate never writes to the rekordbox database. The collection is opened for reading only.
- Your music and collection cache stay on your computer.
- Update checks remain off until you turn them on in Settings.
- A DJ controller is not required. The app listens to computer audio or to the selected input on your audio interface.
- A track cannot be recognised if its file is no longer on the drive. Put it back in place and read the collection again.

---

## If something does not work

Start with **Settings → Service panel**. It shows whether a collection was found, how many tracks are ready for recommendations, whether fingerprints exist, and which audio input is selected.

When sending feedback, please include:

- your rbmate version;
- whether you use Windows 10 or Windows 11;
- whether you use rekordbox or a music folder;
- what you did;
- what you expected to happen;
- what happened instead;
- a screenshot, if it helps explain the issue.

Please do not attach music files, the rekordbox database, licence keys, passwords, or personal data.

Thank you for trying rbmate. The sooner you tell us about a confusing or inconvenient moment, the sooner this test version can become a reliable working tool.
