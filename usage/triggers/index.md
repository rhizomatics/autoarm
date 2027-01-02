# Automation Triggers

Source: https://autoarm.rhizomatics.org.uk/usage/triggers/

The **Alarm state changed by Auto Arm** trigger starts an automation whenever Auto Arm sets the alarm panel to a new state. In the automation editor, pick **Add trigger**, then **Auto Arm**.

This could be useful to get notified whenever anyone overrides the alarm state by a voice chat, mobile phone action etc.

It doesn't trigger when someone changes the panel themselves, at the panel or from its card. Use **State** trigger on the panel for those.

Two optional fields narrow it down. Leave them empty to trigger on every change:

- **To state**: only changes to these alarm states, such as *Armed away* and *Armed vacation*.
- **Caused by**: only changes for these causes, such as a calendar event, sunset, a button or a voice command.

```yaml
triggers:
  - trigger: autoarm.state_changed
    options:
      to_state:
        - armed_away
        - armed_vacation
      source:
        - calendar
```

The automation can use these variables:

| Variable              | What it holds                                                                                                                                                               |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `trigger.alarm_panel` | The alarm panel's entity id                                                                                                                                                 |
| `trigger.from_state`  | The state before the change, such as `disarmed`                                                                                                                             |
| `trigger.to_state`    | The new state, such as `armed_away`                                                                                                                                         |
| `trigger.source`      | The cause: `calendar`, `tod` (a Times of the Day sensor or Schedule), `occupancy`, `sunrise`, `sunset`, `button`, `mobile`, `voice`, `action`, `startup` or `zombification` |
| `trigger.occupied`    | Whether anyone was home                                                                                                                                                     |
| `trigger.night`       | Whether it was night                                                                                                                                                        |
