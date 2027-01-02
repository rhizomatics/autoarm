---
icon: material/application-settings
description: Every option, and whether it's set in the UI or in YAML
---

# Options

All of the configuration options, and where to find them.

## UI vs YAML Settings

With the config flow, most settings are now managed in the UI:

| Setting | Where | Notes |
|---------|-------|-------|
| Alarm panel entity | UI (setup) | Selected when adding the integration |
| Change state using panel actions | UI (options, Advanced) | On for new installs, see [Create Panel](./create_panel.md) |
| Arm and explain by voice, Disarm by voice | UI (options) | Voice and chat commands, see [Automated Arming](../usage/controls/assist.md#built-in-agent-sentences) |
| Bedtime sensor | UI (setup, options) | Times of the Day sensor or Schedule for `armed_night`, see [Recommended Recipe](recommended_recipe.md) |
| Calendar entities | UI (setup, options) | Which calendars to use |
| Person entities | UI (setup, options) | Which persons to track for occupancy |
| Occupied states | UI (options, Advanced - Diurnal) | Alarm state when occupied by day, after bedtime and before bedtime |
| Times of the Day sensors and Schedules | UI (options) | Sensors and schedules that set any other alarm state while on |
| Calendar end modes | UI (options, Advanced - Calendar) | What happens when an armed or disarmed calendar event ends |
| Triggers | UI (options, Advanced - Diurnal and Advanced - Occupancy) | Whether sunrise, sunset and people arriving or leaving re-evaluate the state |
| Sunrise and sunset | UI (options, Advanced - Diurnal) | **Morning** and **Evening** earliest and latest times |
| Calendar match rules | UI (options, Advanced - Calendar) | Regex patterns matching calendar events to alarm states, copied from YAML if already there |
| Calendar poll interval | UI (options, Advanced - Calendar) | How often to check the calendars, 15 minutes unless changed |
| Notification grace period | UI (options, Advanced - Calendar) | How long to wait so calendar changes close together are notified as one, 60 seconds unless changed, see [Notification Coalescing](./advanced/advanced_config.md#notification-coalescing) |
| Confirm calendar changes | UI (options, Advanced - Calendar) | Notify when an event is added or changed so it will set the alarm, on unless changed, see [Create a Calendar](./create_calendar.md#confirming-calendar-changes) |
| Arm-only calendars | UI (options, Advanced - Calendar) | Calendars whose events can only arm away or for vacation, see [Arm-only Calendars](./create_calendar.md#arm-only-calendars) |
| Calendar states presence can override | UI (options, Advanced - Occupancy) | Calendar states that give way to `armed_away` when everyone is out |
| Coming home ends Away and Vacation events | UI (options, Advanced - Occupancy) | On unless changed, see [Occupancy Control](../usage/how_it_works.md#occupancy-control) |
| Occupancy delays | UI (options, Advanced - Occupancy) | Seconds to wait after someone arrives (0) or leaves (120) before working out the state |
| Alarm panel code | UI (advanced setup, options) | For panels that need a code, see [Panels That Need a Code](./create_panel.md#panels-that-need-a-code) |
| Frigate profiles | UI (setup, options, Advanced - Frigate) | See [Frigate Profile Switching](./frigate.md) |
| Mobile action users | UI (options, Notifications) | Who may use the mobile actions, see [Mobile Actions](./mobile_actions.md#who-can-use-mobile-actions) |
| Action to call when the state changes | UI (options, Advanced - Other) | See [Call Action When Alarm State Changes](./advanced/advanced_config.md#call-action-when-alarm-state-changes) |
| Transitions | YAML | Condition templates for state transitions |
| Buttons | UI (options, Buttons) | Physical button entities and delays, copied from YAML if already there |
| Notifications | UI (options) | Notification service and targets, and priorities for Supernotify |
| Notification Profiles | YAML | **Deprecated**, replaced by deeper Supernotify integration in the options, and will be removed when Home Assistant 2027.4 is released |
| Rate limit | UI (options, Advanced - Other) | Throttling for arm calls, copied from YAML if already there |
