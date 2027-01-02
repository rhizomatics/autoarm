# Troubleshooting

Source: https://autoarm.rhizomatics.org.uk/help/troubleshooting/

## Repair Issues

Auto Arm uses the Home Assistant repair system to report configuration problems:

- **Invalid Transition Condition**: A transition condition template failed validation. Check the condition syntax in your YAML.
- **YAML core configuration is deprecated**: Core settings have been migrated to the UI config entry. Remove the migrated keys from YAML (see the [Migration Guide](https://autoarm.rhizomatics.org.uk/configuration/migration/index.md)).
- **YAML notify configuration is deprecated**: The `notify` section has been replaced by deeper Supernotify integration in the options, and will be removed when Home Assistant 2027.4 is released. Move what is still needed to the **Notifications** section of the options, or to Supernotify scenarios, and remove it from YAML.
- **Alarm panel needs a code**: The alarm panel wants a code to arm or disarm, and Auto Arm has none to give it (see [Panels That Need a Code](https://autoarm.rhizomatics.org.uk/configuration/create_panel/#panels-that-need-a-code)).
- **Bedtime schedule may miss nights**: A bedtime Schedule goes more than 24 hours without a bedtime. Add the missing days, or ignore the warning if it's as you want it (see [Schedules](https://autoarm.rhizomatics.org.uk/usage/controls/day_and_night/#schedules)).

## Reload After YAML Changes

After modifying YAML configuration (transitions, or the deprecated `notify` profiles), call the `autoarm.reload` action or restart Home Assistant for changes to take effect.

## Debug Logging

Enable debug logging for Auto Arm to see detailed operation logs:

```yaml
logger:
  logs:
    custom_components.autoarm: debug
```

All Auto Arm log messages use the `AUTOARM` prefix for easy filtering.

## Options

- [AI Agents](https://autoarm.rhizomatics.org.uk/help/ai_help/index.md) can give very good help these days, even the free one built into [Google Search](https://autoarm.rhizomatics.org.uk/help/ai_help/#google-and-ai-assisted-help).
- [Troubleshooting your configuration](https://www.home-assistant.io/docs/configuration/troubleshooting/) has the generic Home Assistant advice
- Auto Arm has a [Diagnostics](https://www.home-assistant.io/integrations/diagnostics/) bundle available from the integration page, with notification targets, notification data and the state change action redacted so it can be shared
- Have a look at the [What's New](https://autoarm.rhizomatics.org.uk/changelog/), including any breaking changes, and any of the known [Issues](https://github.com/rhizomatics/autoarm/issues) or [Support Discussions](https://github.com/rhizomatics/autoarm/discussions).
- Use the [Tools](https://www.home-assistant.io/docs/tools/dev-tools/) to call the action directly, listen to events, or view states
- Since Auto Arm manages Home Assistant contexts, you can see the entire history of a why an alarm state changed, what the original trigger was, and also downstream things notifications, all laid out in the state history
- Auto Arm's [actions](https://autoarm.rhizomatics.org.uk/usage/controls/actions/index.md) can be called there, `enquire_configuration` to see the configuration in use, `reload` after a YAML change, and `reset_state` to work the alarm state out again

## Advanced Agent Usage

- If you have a desktop or coding agent, then giving it access to Home Assistant config make it much easier to resolve issues and correct config.
- Easiest way of doing that is with the [Samba Share](https://github.com/home-assistant/addons/tree/master/samba) app for Home Assistant.
- For example, on a Mac you can have the local `/Volumes/config` reading the main `\config` directory of Home Assistant.
- Caution is due where passwords and other secrets inside the Home Assistant directory could be exposed.
- The *Assist* integration also supports [MCP](https://www.home-assistant.io/integrations/mcp/) for queries
- For more advanced usage, the [Home Assistant REPL](https://autoarm.rhizomatics.org.uk/developer/ha_repl/index.md) developer shell can give easy agent access to the APIs, or deep access direct into the live internals and database with `live` mode. The latter is the sharpest tool available for agents.

## Known Limitations

### Single Alarm Panel

Auto Arm supports only one alarm control panel per installation.

### YAML for Advanced Features

Everything needed is now migrated into Home Assistant's web based configuration settings. YAML configuration will be automatically migrated into the new visual config. Two things that remain YAML only are:

- Transition conditions (effectively the rules engine)
- Notification profiles (now deprecated)

### Calendar Polling

Calendar events are detected by polling, not real-time events. The default poll interval is 15 minutes per calendar, set in the **Advanced - Calendar** section of the options. Very short calendar events (shorter than the poll interval) may be missed. This is a Home Assistant limitation, necessitated by the different styles of calendar supported, for example, Google Calendars.

### Manual Intervention Lock

When a manual intervention occurs (button press, mobile action, or alarm panel change), Auto Arm will not override the state until the next occupancy change or another manual intervention. This is by design, but can be surprising if you expect automatic state changes to resume immediately.

### Alarm Panel Compatibility

Auto Arm works with any entity that implements the `alarm_control_panel` domain. However, some panels may not support all alarm states (e.g., `armed_vacation` or `armed_custom_bypass`). When Auto Arm uses the panel's actions, as it does by default, an unsupported state is rejected by the panel, a warning is logged, and the panel is left as it was. Panels that need a code to arm or disarm need the code set in the Auto Arm options, see [Panels That Need a Code](https://autoarm.rhizomatics.org.uk/configuration/create_panel/#panels-that-need-a-code).

### Python and Home Assistant Compatibility

The component automatically runs the entire test suite for the latest Home Assistant, and the 6 months old version, so that broad range of compatibility is maintained for the majority of Home Assistant users.

2026.2 was the last Home Assistant release to support Python 3.13. This has been supported for longer than the usual 6 months, however automated testing dropped with v2.0.0 of Auto Arm in October 2026. Auto Arm *may* continue to work with older releases, but it will no longer be assured.

If you can't move off Python 3.13 then don't upgrade Auto Arm to v2 or beyond.
