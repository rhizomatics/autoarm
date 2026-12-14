---
tags:
  - developer
icon: material/language-python
title: Primary Classes
description: Outline of the primary Python classes in the AutoArm architecture and selected methods and attributes
---
# Primary Classes

## Automation

::: custom_components.autoarm.const.ChangeSource
    handler: python
    heading_level: 4
    options:
        show_if_no_docstring: true

::: custom_components.autoarm.autoarming.Intervention
    handler: python
    heading_level: 4

## Conditions

::: custom_components.autoarm.const.ConditionVariables
    handler: python
    heading_level: 4
    options:
        merge_init_into_class: true

## Calendar

::: custom_components.autoarm.calendar_events.TrackedCalendar
    handler: python
    heading_level: 4

::: custom_components.autoarm.calendar_events.TrackedCalendarEvent
    handler: python
    heading_level: 4

## Times of the Day and Schedules

::: custom_components.autoarm.time_of_day.TrackedTimeOfDay
    handler: python
    heading_level: 4
