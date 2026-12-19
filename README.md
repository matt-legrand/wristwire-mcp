![WristWire • Your watch. Your data. Your AI.](wristwire.svg)

# WristWire for Garmin Connect

> “When was my last run over 10 miles? Save the original FIT file and tell me where to find it.”

WristWire lets a local AI assistant answer that question using your Garmin Connect account. It can find activities, read daily metrics and save the original recording from your watch. It uses Garmin’s [official Personal API](https://developer.garmin.com/gc-developer-program/personal/personal-api/).

**One Python file · No pip installs · No server to host · Read-only access to Garmin**

[Get started](#get-started) · [Try a prompt](#try-a-prompt) · [Find your FIT files](#find-your-fit-files) · [Privacy](#privacy) · [Troubleshooting](#troubleshooting)

## How it works

Your assistant starts WristWire in the background when it needs it. They talk through the Model Context Protocol (MCP), a standard way for an assistant to call tools. You keep using the chat window you already have.

| You ask | WristWire returns |
| --- | --- |
| “How far did I run last week?” | Dates, sport types, distances and durations your assistant can add up |
| “What was my overnight HRV yesterday?” | Selected numbers from Garmin’s daily summary, when recorded |
| “Save the original file from Saturday’s ride.” | A verified `.fit` file on your computer and its location in chat |

The bridge can’t edit your account, schedule workouts or upload activities. It saves files locally only when the download tool is called.

## Get started

You need **Python 3.10+**, a Garmin Connect account with Personal API access and a client that can start local MCP servers. Tested on macOS with Codex. The code uses Unix file permissions and should also run on Linux. Native Windows is unsupported. A browser-only chat cannot launch this local server.

### 1. Get WristWire

[Download the project ZIP](https://github.com/matt-legrand/wristwire-mcp/archive/refs/heads/main.zip), unzip it and move the folder somewhere permanent. On a Mac, open Terminal, type `cd` followed by a space, drag that folder into Terminal and press Return.

<details>
<summary>Prefer Git? Clone the repository instead</summary>

```sh
git clone https://github.com/matt-legrand/wristwire-mcp.git
cd wristwire-mcp
```

</details>

Check your Python version in Terminal. If needed, [install Python](https://www.python.org/downloads/) first.

```sh
python3 --version
```

### 2. Connect your Garmin account

Sign in to Garmin Connect on the web and open **Settings → Personal API Key**. Choose **Create Key**, review the terms, select an expiration period and create the key. Garmin displays it once. [Garmin’s setup guide](https://developer.garmin.com/gc-developer-program/personal/personal-api/) links to the key page.

Run this command in the WristWire folder. **Paste your key only at the hidden Terminal prompt.** Nothing appears while you paste. Press Return.

```sh
python3 -I wristwire.py setup
```

Check that Garmin accepts it. This check requests a token without fetching your workouts.

```sh
python3 -I wristwire.py check
```

You should see `Garmin accepted your key. No activities downloaded.`

### 3. Pick your assistant

#### Codex

With the Codex CLI installed, run the following command from the WristWire folder.

```sh
python3 -I wristwire.py codex
```

It prints a complete `codex mcp add wristwire` command with your actual paths. Copy that line into Terminal and run it. Restart Codex and open a fresh chat.

#### Claude Desktop on macOS

```sh
python3 -I wristwire.py claude
```

Copy the JSON it prints. In Claude Desktop, open **Settings → Developer → Edit Config**. If the file is empty, paste the full JSON. If you already have servers, add just the `"wristwire"` entry inside your existing `"mcpServers"` object. Save, fully quit Claude and reopen it. [Local MCP setup guide](https://modelcontextprotocol.io/docs/develop/connect-local-servers)

<details>
<summary>Other local MCP clients</summary>

Use the `stdio` transport. The `claude` command above prints the absolute Python executable and arguments. Copy those values into your client’s local server configuration. The client must run as the user who saved the key. No URL, port, environment variable or public endpoint is needed.

</details>

## Try a prompt

Start with something you can verify against Garmin Connect.

> Use WristWire to list my last seven days of activities. Show local date, sport, distance and duration. Skip downloads.

> Find my longest run last month. Show the top three and flag possible duplicates if I wore two watches.

> Download the original FIT for the longest one. Tell me the file size and whether it passed the checksum. Keep the GPS track out of chat.

> Compare my overnight HRV for the last seven nights. Leave gaps for missing readings.

## Find your FIT files

On a Mac, press **Shift + Command + G** in Finder, paste the following folder path and press Return. The folder appears after your first successful download.

```text
~/.wristwire/fit/
```

Each file is named `activity-<id>.fit`. WristWire opens Garmin’s ZIP in memory, checks the ZIP and FIT checksums and saves the original FIT bytes. An identical file is reused. A different file at the same path is left untouched.

A FIT recording can include GPS, laps, heart rate, power and other samples. The available fields depend on the device and activity. **Downloading and decoding are separate steps.** WristWire returns the local path, file size and verification status. To analyze individual samples, use a local FIT reader or a client with file access and a decoder.

## Privacy

- WristWire’s only network destination is `personal.connectapi.garmin.com`. There’s no hosted WristWire service, telemetry or password login.
- Your personal key lives in a plain-text file at `~/.config/garmin/connect-personal-api-key` with owner-only permissions. Anyone running software as your user may be able to read it. The access token stays in memory.
- Your assistant receives tool results, which can include health metrics, dates, activity IDs and local paths. Your client may send them to its AI provider. Review its privacy settings and tool approvals.
- FIT files may reveal your home, routines and exact routes. The download tool never returns the file contents to chat. Other tools with file access may read them separately.
- To disconnect, remove WristWire from your client and revoke the key in Garmin Connect. Downloaded files remain on your computer.

## Tool reference

| Tool | Arguments | Limits |
| --- | --- | --- |
| `garmin_activities` | `start`, `end`, optional `sport` and `over_miles` | 1–31 inclusive local dates, newest first. Split larger ranges into separate calls. |
| `garmin_day` | `day`, `metric` | One date. Selected metrics, field names and array counts. Up to 20 activity summaries. |
| `garmin_download_fit` | `activity_id` as a string from the activity list | One original FIT per call. Up to 50 MB compressed and 100 MB extracted. |

Use `YYYY-MM-DD` dates. Sports are `all`, `running`, `cycling` and `swimming`. A positive distance filter requires a distance strictly greater than the threshold. Activities from multiple watches stay separate.

Daily metrics are `activities`, `sleep`, `hrv`, `body_battery`, `daily`, `stress` and `heart_rate`. Some responses contain only field names and sample counts.

## Troubleshooting

| Symptom | What to try |
| --- | --- |
| No tools appear | Restart the client. If you moved the folder, regenerate the client configuration with the new path. |
| Terminal looks stuck | Running the script without a command starts the server and waits for MCP input. Press Control + C and use `check` instead. |
| HTTP 401 or 403 | Check the key’s expiration and account access. Run `setup` again to replace an expired key, then run `check`. |
| Empty day | Sync your watch and check the local date in Garmin Connect. |
| No FIT found | Try a watch-recorded activity. A manual entry or imported workout may have no original FIT. |
| Permission error | Check that your user owns the key and destination. Private folders need mode 700 and the key needs mode 600. |

## Contributing

Run the offline tests from the project folder with `python3 -m unittest -v`. They use synthetic data and need no Garmin account. [Open an issue](https://github.com/matt-legrand/wristwire-mcp/issues) with your OS, Python version, MCP client and a redacted error. Please keep keys, FIT files, screenshots with personal data and full API responses private.

WristWire is an independent project by Matt LeGrand. Garmin does not sponsor or endorse it. The [software license](LICENSE) covers this code. Garmin’s [Personal API terms](https://developer.garmin.com/gc-developer-program/personal/personal-faq/) apply separately and limit API use to personal, noncommercial purposes.
