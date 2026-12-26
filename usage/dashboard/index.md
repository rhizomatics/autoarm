# Dashboard

Source: https://autoarm.rhizomatics.org.uk/usage/dashboard/

Auto Arm has a dashboard of its own, for anyone in the house, not only administrators. It shows the alarm panel, what's been happening to it, and Auto Arm's controls and sensors. It needs Home Assistant 2026.12 or later.

## Adding It

1. Go to **Settings** > **Dashboards**, and pick **Add Dashboard**.
1. Under **Custom**, pick **Auto Arm**. The title and icon are filled in for you.
1. Leave **Admin only** off, so that everyone can use it, then **Create**.

The dashboard builds itself each time it's opened, from the alarm panel and Auto Arm's own entities, so there's nothing to keep up to date when the setup changes.

## What It Shows

- **Alarm panel**, at the top left, to arm and disarm by hand, as the panel's own card does.
- **Activity**, at the top right, the logbook of the alarm panel and Auto Arm, including what caused each change.
- **Controls**, **Diagnostics** and **Sensors**, Auto Arm's own entities.
- **Badges** along the top: the alarm state, when it last changed, when Auto Arm last worked it out, the sun, and a link to this help. Administrators also get links to the Auto Arm device and integration pages.

## Controls

| Entity                                    | What it does                                                                                            |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| `button.autoarm_reset`                    | Works out the alarm state again and sets it, as a reset button or the `autoarm.reset_state` action does |
| `switch.autoarm_notify_enabled`           | Turns Auto Arm's notifications on or off                                                                |
| `switch.autoarm_calendar_confirm_changes` | Turns calendar change confirmations on or off                                                           |
| `switch.autoarm_sentence_arm`             | Turns arming and explaining by voice on or off                                                          |

The switches change Auto Arm's options, the same as the options page, and Auto Arm restarts with the change. As only administrators can change the options, only administrators can use the switches, and the dashboard doesn't show them to anyone else. Automations can still use them.

There's no switch for disarming by voice, which would let anyone who can talk to Assist disarm the alarm. It's only in the options.
