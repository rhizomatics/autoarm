---
description: Actions offered by AutoArm
icon: material/play-box-outline
---

# Actions

Auto Arm has three actions, which can be called from automations, scripts or **Settings** > **Developer Tools** > **Actions**. None of them take any data.

### Reset State

`autoarm.reset_state` works out the alarm state again and sets it, in the same way as a reset button. It counts as a manual intervention, so it's also the way to hand control back to Auto Arm after a manual change. A live calendar event, or a Times of the Day sensor or Schedule that's on, still decides the state.

It returns the alarm state it leaves the panel in as `change`, or `NO_CHANGE` if it couldn't work one out:

```yaml
action: autoarm.reset_state
response_variable: reset
```

### Enquire Configuration

`autoarm.enquire_configuration` returns the configuration Auto Arm is using, from the options and any YAML, for checking or troubleshooting. Only an administrator can call it, as the configuration includes notification targets such as phone numbers and email addresses.

### Reload

`autoarm.reload` reads the `autoarm` section of the YAML configuration again, and restarts Auto Arm with it, without restarting Home Assistant. It's also on the **YAML** tab of **Settings** > **Developer Tools**. Only an administrator can call it.
