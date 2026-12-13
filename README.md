# Upkeep

A maintenance tracker for your home and vehicles. It stores equipment details,
calculates what is due, and records each completed job.

## Run locally

Requires Python 3.9 or newer. No application packages are needed.

```sh
cd upkeep
python3 upkeep.py
```

Open [Upkeep locally](http://127.0.0.1:8765/). The database is created at
`data/upkeep.sqlite3`. Set `UPKEEP_TIMEZONE` or pass `--timezone` to change the
default of `America/Toronto`. To use a different database, pass `--db /path/to/file`.
Use the same database path after a restart.

## Add your first jobs

1. Open **Equipment** and fill in the brand, model number, and any filter part
   numbers for the starter Furnace and Refrigerator entries.
2. Open **Schedule** and set the interval and first due date for each filter.
   If you know when you last changed it, use **Mark done** and enter that date.
   The next date will be calculated from that completion.
3. Open **Vehicles** to add a car. Enter its current odometer in kilometres.
   Use **Task ideas → Vehicles** for oil and filter service, tire rotations,
   brake inspections, and seasonal tire changes. Use the schedule for your
   actual model and driving conditions.

Ideas stay out of the schedule until you save them. The catalog draws on
[CMHC’s home checklist](https://assets.cmhc-schl.gc.ca/sf/project/cmhc/pdfs/content/en/66687.pdf#page=13),
[Home Maintenance Pro’s template approach](https://github.com/TomSelander/ha-home-maintenance#using-the-template-library),
and [Ontario’s vehicle maintenance guidance](https://www.ontario.ca/document/official-mto-drivers-handbook/maintaining-your-vehicle).

## How scheduling works

- **After completion** uses calendar days or months from the most recent
  service date. Month-end dates move to the last day of shorter months. Set
  a first due date to start tracking before the first recorded service.
- **Annual date** starts at the next occurrence of the month and day
  you choose. It stays overdue across New Year until completed. A completion up to
  30 days early counts toward the upcoming occurrence.
- **One time** is finished after one completion. Find it under the Completed
  filter or in Service history.
- **Vehicle distance** tracks a first due odometer and a repeat interval in km
  from the last recorded service odometer. When both a date and distance apply,
  the earlier one determines when the task is due. Update the current odometer
  manually in Vehicles. Completing service with a higher reading also updates
  the vehicle. A task becomes overdue after its due date or odometer is passed.
- An **archived** task keeps its history. Archiving equipment or a vehicle also
  hides its tasks from the open schedule and overdue digest. Restore the record
  to see them again.

## Use in Home Assistant

Upkeep adds a sidebar panel with the full editor. It uses your Home Assistant
session and is available to Home Assistant administrators, including in the
Companion app. It requires Home Assistant 2026.11 or later.

### Install

[Open Upkeep in your Home Assistant Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=mfazalul&repository=upkeep&category=integration)

On Home Assistant 2026.11 or later, open **Settings → Marketplace → Add from link**
and enter `https://github.com/mfazalul/upkeep` as an integration. Alternatively,
copy `custom_components/upkeep/` from the release ZIP into your Home Assistant
config directory under `custom_components/`, then restart Home Assistant.

After installing:

1. Open **Settings → Devices & services → Add integration → Upkeep**.
2. Choose **Store in Home Assistant** to start a new tracker. The database is
   stored at `<config>/upkeep/upkeep.sqlite3`. Choose **Connect to an existing
   Upkeep server** to keep using its records.
3. Select Companion app phones and a time for your daily overdue digest.
   Leave the phone list empty to skip reminders. Change these settings later
   under **Settings → Devices & services → Upkeep → Configure**. If you
   already use the YAML reminder automation, choose one reminder method.
4. Open **Upkeep** from the sidebar to add equipment, vehicles and maintenance.

[Marketplace install instructions](https://www.home-assistant.io/integrations/marketplace#custom-repositories)

### Native dashboards and to-do lists

Add **Upkeep overdue tasks** to an Entities or Tile card, or use its count of
overdue tasks in automations. Open **To-do lists → Upkeep** to see open tasks
and check them off. Checking a task records today's date and the saved
odometer for its vehicle when available. A task with a distance interval
needs the current odometer before you check it off. Upkeep advances repeating
tasks to their next due date.

The native list follows Home Assistant's permissions for to-do entities and
shows task names and due dates. Use the administrator-only Upkeep sidebar to
edit schedules, equipment details and history. The list supports completion
only. It does not accept new tasks or edits to task details.

### Connect to an existing server

On the already-running standalone server, set `UPKEEP_HA_TOKEN` to a strong
random value and restart Upkeep with that setting. Enter the server base address
and the same token in the integration setup. The address must be reachable from
Home Assistant itself. For two Linux containers on the same host using host
networking, `http://127.0.0.1:8765` works. Home Assistant keeps the token on the
server and uses its own authenticated connection to the app on your phone.

If Home Assistant and Upkeep run on different hosts, bind Upkeep to an address
reachable from Home Assistant and use HTTPS via a trusted reverse proxy if the
network is shared or untrusted. A non-loopback Upkeep binding serves the
token-authenticated API only. For direct dashboard access, keep a loopback bind
and use the Home Assistant panel or SSH forwarding.

An existing automation that calls `/api/reminders` can keep using
`UPKEEP_REMINDER_TOKEN`. The integration also provides an action for either
storage mode:

```yaml
actions:
  - action: upkeep.get_overdue
    response_variable: upkeep_result
  - condition: template
    value_template: "{{ upkeep_result.overdue | length > 0 }}"
  - action: notify.mobile_app_replace_me
    data:
      title: Overdue maintenance
      message: "{{ upkeep_result.overdue | map(attribute='title') | join(', ') }}"
```

Set the automation's trigger to the time you want and replace
`notify.mobile_app_replace_me` with your actual device action. The fuller
standalone example in `home-assistant/upkeep.yaml` includes elapsed days and km.
The reminder feed excludes tasks due today, completed tasks, and archived tasks.

### Run the standalone server in Docker

For Linux host networking, run these commands from the project directory:

```sh
mkdir -p data
chmod 700 data
docker build -t upkeep:local .
docker run -d --name upkeep --restart unless-stopped --network host \
  --user "$(id -u):$(id -g)" --env-file .env --mount "type=bind,src=$(pwd)/data,dst=/data" upkeep:local
```

Create `.env` before starting the container and set its permissions to
`0600`. Put the server connection token in `UPKEEP_HA_TOKEN`. The optional
`UPKEEP_TIMEZONE` defaults to `America/Toronto`.

## Data and checks

Use SQLite’s online backup API or stop the app briefly before copying the
database. The SQLite file contains the equipment details, tasks and history.

Run the scheduling and storage checks with `python3 -B -m unittest -v`.
