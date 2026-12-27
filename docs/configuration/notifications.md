---
title: Notifications
description: Setting up, configuring, tuning and using notifications for changes to alarm state
icon: material/bell-cog-outline
---
# Notifications

Notifications is set up via the integration settings.

![Notification Options](../assets/images/config_flow_options_notifications.png)

Two notifications are sent:

- Alarm status has changed, by any means
- A button has been pressed, and the arm status will be actioned with a few seconds delay

### Next Change

When a calendar event, Times of the Day sensor or Schedule has set the alarm for a while, the notification also says what's expected to happen when it ends:

> Alarm state changed from Armed home to Armed night by Bedtime schedule. Expected to change to Disarmed at 07:00

The date is given too if it's a day or more away. It presumes that whoever is home stays home, and whoever is out stays out, so it's an expectation rather than a promise. It's in notifications of changes made by hand as well, such as arming from the alarm panel during bedtime.

With [Supernotify](#supernotify), voice announcements such as on Alexa devices leave this out and only say what has changed, as it's sent as a separate `spoken_message`. A `spoken_message` of your own, in the extra data or in Supernotify, is used instead.

It's left out where it couldn't be relied on, or there's nothing to say:

- No calendar event, sensor or Schedule is live, for example when the alarm was set by sunset or by everyone leaving
- The alarm will stay as it is when the event or period ends
- Another calendar event, sensor or Schedule overlaps, or is due to start first
- It's the last day of an away or vacation event, which someone coming home would end early
- Your own [transition conditions](./advanced/rules_engine.md) would decide what comes next
- A delayed change, such as from a button, is still on its way
- A calendar can't be read, or takes more than two seconds

### Basic Notification

If Supernotify is not installed then only the standard Home Assistant [Send Message](https://www.home-assistant.io/actions/notify.send_message/) is supported, which offers only a *message* to a configured *Notify Entity*.

### Supernotify

If [Supernotify](https://supernotify.rhizomatics.org.uk) is installed, its `supernotify.notify` action is offered first in
the **Notification Action** list, and is preselected on new installs have it already selected.

It offers:

- [Mobile Actions](mobile_actions.md) to disarm, reset or arm away from pop-up actions on the mobile app  notification.
- Automatic targets  - leave the targets blank to let Supernotify choose who to notify based on its auto-discovery of mobile apps
- Defined targets - Add targets from a list of Home Assistant notifiable entities, selectors like *area* or *label*, email addresses or other types like `discord` or SMS numbers that Supernotify can be configured for.
- Voice notifications - using Alexa devices, or the `tts` integration
- Delivery choice - custom select which deliveries you want, from a list populated automatically from what the local Supernotify can do
- Automatic selection of Supernotift **scenarios**

#### Priority

- **Priority** can be set separately for three kinds of change
    - **Scheduled changes** - Times of the Day sensor, Schedule, calendar, sunrise or sunset, `low` unless changed
    - **Occupancy changes** - people arriving or leaving, `medium` unless changed
    - **Manual changes** - alarm panel, button, mobile action or voice, `medium` unless changed

#### Scenarios

**Scenarios** are automatically sent for each notification, which a name based on the new alarm state and an `autoarm-` prefix, such as `autoarm-armed_away` or `autoarm-disarmed`. For convenience, all armed states all supply a `autoarm-armed` scenario.

Define any of these as [Supernotify Scenarios](https://supernotify.rhizomatics.org.uk/latest/configuration/scenarios/) to tune the deliveries, sounds, actions or wording for that state, the ones not defined there are ignored

#### Source

Each notification tells Supernotify where it came from, as its [source](https://supernotify.rhizomatics.org.uk/latest/usage/notifying/#saying-where-a-notification-came-from): Auto Arm sent it, and it's about whatever caused the change, where that's an entity, such as the button pressed, the calendar, the Times of the Day sensor or Schedule, or the alarm panel when changed by hand. A calendar event or Times of the Day sensor gives its name as well.

```yaml
source:
  caller:
    integration: autoarm
  origin:
    entity_id: calendar.family
    name: Holiday in Spain
```

Supernotify keeps it in its archive, and it can be used in Supernotify's conditions as `notification_source`, for example to treat notifications from Auto Arm differently. A `source` given in the extra data is sent instead. Needs Supernotify 2.22.0 or later, and isn't sent to older versions.

#### Mobile Actions

**Mobile Actions** have their titles in the Home Assistant language, and leave out any that would do nothing, so there's no *Disarm* when the alarm has just been disarmed, nor *Arm Away* when it has just been armed away

### YAML Notification Configuration

This is a left-over from when everything was in YAML, and is now deprecated. The details are in the [advanced configuration](./advanced/advanced_config.md#yaml-notifications).
