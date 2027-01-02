# Rules Engine

Source: https://autoarm.rhizomatics.org.uk/configuration/advanced/rules_engine/

## Automated Transitions

YAML-only

Transition conditions are configured entirely in YAML.

If nothing else is configured ( occupancy, buttons, calendars ) then arming will still happen by the state of the sun. The rules for this, and how occupancy is used, are all defined as Home Assistant [Conditions](https://www.home-assistant.io/docs/scripts/conditions/) and can be overridden as you need.

| Diurnal State | Occupancy State | Alarm State       |
| ------------- | --------------- | ----------------- |
| day           | occupied        | DISARMED(\*)      |
| day           | empty           | ARMED_AWAY        |
| night         | occupied        | ARMED_NIGHT(\*\*) |
| night         | empty           | ARMED_AWAY        |

(\*) Set with **Occupied state between morning and evening** in the **Advanced - Diurnal** section of the options, for example if you prefer `armed_home` when people are home and it's daylight.

(\*\*) When a bedtime sensor, Schedule or `armed_night` calendar event sets `armed_night` for bedtime, the evening before it is **Occupied state between evening and bedtime**, and the dark after it **Occupied state between bedtime and morning**, both `armed_home` on a new install. See [Bedtime](https://autoarm.rhizomatics.org.uk/usage/controls/day_and_night/#bedtime).

Two other states, `armed_vacation` and `armed_custom_bypass`, are only set manually, by buttons, or by calendar.

If you need more predictability, especially for high latitudes where sunrise varies wildly through the year, set up a calendar and define exactly when you want disarming or arming to happen.

### Algorithm Conditions

Each alarm state has a default transition, the conditions under which Auto Arm picks that state. They're `DEFAULT_TRANSITIONS` in [`const.py`](https://github.com/rhizomatics/autoarm/blob/main/custom_components/autoarm/const.py). A transition you define replaces the default for its state only, and the others keep their defaults.

Each transition has a `conditions` key, and optionally an `alias`. A list of conditions must all be true, and template shortcuts can be mixed with any other kind of condition. For example, to stop arming away while an `input_boolean.guests_staying` helper is on:

```yaml
autoarm:
  transitions:
    armed_away:
      alias: Away only when the house is empty and no guests are staying
      conditions:
        - "{{ autoarm.computed }}"
        - "{{ not autoarm.occupied and autoarm.occupied is not none }}"
        - condition: state
          entity_id: input_boolean.guests_staying
          state: "off"
```

Reload with the `autoarm.reload` action, or from the **YAML** tab of **Settings** > **Developer Tools**, after changing them. A condition that fails validation raises an **Invalid Transition Condition** repair.

Conditions have an `autoarm` field added to the context, with these values. The template conditions above are in the [shortcut template style](https://www.home-assistant.io/docs/scripts/conditions/#template-condition-shorthand-notation), though any other style of `condition` can be used, along with other Jinja2 features and Home Assistant extras, including AND/OR/NOT logic.

| Field                        | Type                                                                                                                                                     | Usage                                                                            |
| ---------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| daytime                      | bool                                                                                                                                                     | It is daytime, between morning and evening                                       |
| day                          | bool                                                                                                                                                     | The same as `daytime`                                                            |
| night                        | bool                                                                                                                                                     | It is night, between evening and morning                                         |
| bedtime                      | bool                                                                                                                                                     | A bedtime sensor or Schedule is on, or an `armed_night` calendar event is live   |
| after_bedtime                | bool                                                                                                                                                     | Bedtime has ended since the sun last set                                         |
| programmed_bedtime           | bool                                                                                                                                                     | There is a bedtime sensor or Schedule, or an `armed_night` calendar event today  |
| occupied                     | bool or none                                                                                                                                             | If any of the `person` entities have state `home`, none if no people are chosen  |
| at_home                      | list[str]                                                                                                                                                | List of occupancy entities at home                                               |
| not_home                     | list[str]                                                                                                                                                | List of occupancy entities not at home                                           |
| manual                       | bool                                                                                                                                                     | Alarm Panel is in vacation or 'custom bypass' mode                               |
| computed                     | bool                                                                                                                                                     | No calendar event is live, and the panel isn't in vacation or custom bypass mode |
| vacation                     | bool                                                                                                                                                     | Shortcut for Alarm Panel state being ARMED_VACATION                              |
| bypass                       | bool                                                                                                                                                     | Shortcut for Alarm Panel state being ARMED_CUSTOM_BYPASS                         |
| disarmed                     | bool                                                                                                                                                     | Shortcut for Alarm Panel state being DISARMED                                    |
| state                        | str                                                                                                                                                      | Current alarm control panel state                                                |
| calendar_event               | [CalendarEvent](https://github.com/home-assistant/core/blob/56a71e6798ada65e9c99f92f64bd4168e98b935b/homeassistant/components/calendar/__init__.py#L364) | Most recent active Calendar Event                                                |
| calendar_event.start         | datetime                                                                                                                                                 | Event start date/time                                                            |
| calendar_event.end           | datetime                                                                                                                                                 | Event end date/time                                                              |
| calendar_event.summary       | str                                                                                                                                                      | Event summary                                                                    |
| calendar_event.description   | str                                                                                                                                                      | Event description                                                                |
| calendar_event.location      | str                                                                                                                                                      | Event location                                                                   |
| occupied_daytime_state       | str                                                                                                                                                      | Default state for occupied in day time                                           |
| occupied_nighttime_state     | str                                                                                                                                                      | Default state for occupied between evening and bedtime                           |
| occupied_after_bedtime_state | str                                                                                                                                                      | Default state for occupied between bedtime and morning                           |

The default conditions use `programmed_bedtime` and `after_bedtime` to pick the occupied state for the night: `armed_night` if no bedtime is programmed, `occupied_after_bedtime_state` once bedtime has ended, otherwise `occupied_nighttime_state`. Conditions of your own that replace the defaults need to do the same if they want that behaviour, as `occupied_nighttime_state` is now always the configured value.
