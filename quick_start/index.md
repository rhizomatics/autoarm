# Quick Start

Source: https://autoarm.rhizomatics.org.uk/quick_start/

Install Auto Arm from the [Home Assistant Marketplace](https://www.home-assistant.io/integrations/marketplace): go to **Settings → Marketplace** and search for **Auto Arm**. It's a default repository, so there's no need to add a custom repository. Before Home Assistant 2026.11, install it from [HACS](https://hacs.xyz) instead.

Auto Arm needs Home Assistant 2026.7 or later. The [dashboard](https://autoarm.rhizomatics.org.uk/usage/dashboard/index.md) needs 2026.12 or later.

Notifications will work with any HomeAssistant notification implementation, with additional support for [Supernotify](https://supernotify.rhizomatics.org.uk) for multi-channel notifications with mobile actions.

## Configuration

Auto Arm is set up using the Home Assistant Integrations page, with additional advanced configuration available via YAML.

### UI Setup

1. Go to **Settings** > **Devices & Services** > **Add Integration** and search for **Auto Arm**.
1. Choose **Quick setup (recommended)**, which follows the [recommended recipe](https://autoarm.rhizomatics.org.uk/configuration/recommended_recipe/index.md) and only asks for what it uses, or **Advanced setup** for every option up front.
1. Select your **Alarm Control Panel** entity (any [Alarm Control Panel Integration](https://www.home-assistant.io/integrations/?search=alarm+control+panel) will work). If you don't have one, see [Create an Alarm Panel](https://autoarm.rhizomatics.org.uk/configuration/create_panel/index.md).
1. Optionally select a **Bedtime sensor or schedule**, **Calendar** and **Person** entities, as used by the [recommended recipe](https://autoarm.rhizomatics.org.uk/configuration/recommended_recipe/index.md). Everyone known to Home Assistant is selected to start with.
1. Adjust defaults in **Options** at any time (calendar entities, person entities, times of the day sensors and schedules, triggers, occupancy defaults, calendar end modes).

### Typical Day / Night

There's a recommended [recipe](https://autoarm.rhizomatics.org.uk/configuration/recommended_recipe/index.md) to follow for a classic alarm setup:

- `ARMED_NIGHT` at bedtime
- `DISARMED` during the day
- `ARMED_HOME` between sunset and bedtime.
- `ARMED_AWAY` if nobody home
- `ARMED_VACATION` if away on holidays

If that's not quite how you like, its still a good starting place for an easy to configure, zero YAML, low maintenance setup.

## Frigate

Set up [Frigate Profiles](https://docs.frigate.video/configuration/profiles/) for the alarm states you want to tune the configuration.

Easiest thing is to create a `disarmed` profile to reduce noisy alerts. Switch on Frigate integration in the Auto Arm integration settings.

More on how to configure and use it at [Frigate Profile Switching](https://autoarm.rhizomatics.org.uk/configuration/frigate/index.md).
